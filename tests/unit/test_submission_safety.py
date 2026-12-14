"""Dispatch is at-most-once; missing acknowledgements never prove cancellation."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier, Event

import pytest
from conftest import make_home

from rcf.core.config import Config
from rcf.core.errors import Conflict, HostUnreachable, SchedulerError
from rcf.core.ids import now_utc
from rcf.core.models import (
    JobHandle,
    JobStatus,
    PlannedCommand,
    RunPlan,
    RunRecord,
    RunRequest,
    RunState,
    SubmissionReceipt,
)
from rcf.core.runner import CommandResult, ScriptedRunner
from rcf.executors.slurm_exec import SlurmExecutor
from rcf.executors.ssh import SshTransport
from rcf.executors.ssh_exec import SshExecutor
from rcf.runs.store import Store
from rcf.service import RcfService


@pytest.fixture
def service(tmp_path):
    home = make_home(tmp_path, nodes='[nodes.test]\nkind = "local"\n')
    svc = RcfService(Config.load(home), actor="test")
    yield svc
    svc.close()


def save_plan(service, *, gpu=False, old=False):
    plan = RunPlan(
        plan_id="plan_safety",
        run_id="run_safety",
        created_at=now_utc() - timedelta(hours=2) if old else now_utc(),
        request=RunRequest(project_id="demo"),
        node_id="test",
        node_kind="local",
        executor="local",
        command=PlannedCommand(argv=["never-execute"], workdir="/review"),
        workdir="/review",
        run_dir=str(service.config.home / "runs" / "run_safety"),
        gpu_leases=["GPU-0"] if gpu else [],
        fingerprint="safety",
    )
    service.store.save_plan(plan)
    return plan


class LiveExecutor:
    def __init__(self):
        self.submissions = 0

    def submit(self, spec):
        self.submissions += 1
        return SubmissionReceipt(
            handle=JobHandle(kind="local", node_id="test", job_id=str(self.submissions)),
            state=RunState.RUNNING,
        )

    def status(self, handle):
        return JobStatus(state=RunState.RUNNING, observed_at=now_utc())


def test_two_service_connections_dispatch_only_once(service, monkeypatch):
    plan = save_plan(service, gpu=True)
    other = RcfService(Config.load(service.config.home), actor="test-other")
    gate = Barrier(2)
    executor = LiveExecutor()
    # Initialize lazy collaborators before exercising cross-connection writes.
    managers = [service.runs, other.runs]
    monkeypatch.setattr("rcf.runs.manager.build_executor", lambda *a: executor)

    def submit(manager):
        gate.wait(timeout=10)
        return manager.submit(plan.plan_id, confirmed=True)

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            records = list(pool.map(submit, managers))
        assert executor.submissions == 1
        assert {record.run_id for record in records} == {plan.run_id}
    finally:
        other.close()


@pytest.mark.parametrize("observation_fails", [False, True])
def test_stale_observation_cannot_resurrect_cancelled_run(service, monkeypatch, observation_fails):
    plan = save_plan(service, gpu=True)
    record = RunRecord(
        run_id=plan.run_id, node_id="test", executor="local", state="pending", created_at=now_utc(),
        handle=JobHandle(kind="local", node_id="test", workdir=plan.run_dir),
    )
    service.store.insert_run(record)
    service.store.acquire_leases(run_id=record.run_id, node_id="test", keys=["GPU-0"])
    observing, cancelled = Event(), Event()

    class DelayedObservation(LiveExecutor):
        def status(self, handle):
            observing.set()
            assert cancelled.wait(timeout=10)
            if observation_fails:
                raise HostUnreachable("stale observation failed")
            return JobStatus(state=RunState.RUNNING, observed_at=now_utc())

        def cancel(self, handle):
            return JobStatus(state=RunState.CANCELLED, observed_at=now_utc())

    monkeypatch.setattr("rcf.runs.manager.build_executor", lambda *a: DelayedObservation())
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(service.runs.refresh, record.run_id)
        try:
            assert observing.wait(timeout=10)
            assert service.runs.cancel(record.run_id, confirmed=True).state is RunState.CANCELLED
        finally:
            cancelled.set()
        assert future.result(timeout=10).state is RunState.CANCELLED
    persisted = service.store.get_run(record.run_id)
    assert persisted.state is RunState.CANCELLED
    assert persisted.finished_at is not None
    assert service.store.active_leases("test") == {}


def test_store_rejects_stale_write_from_another_connection(tmp_path):
    path = tmp_path / "cas.db"
    first, second = Store(path), Store(path)
    try:
        initial = RunRecord(run_id="run_cas", node_id="test", executor="local", state="running", created_at=now_utc())
        first.insert_run(initial)
        stale = second.get_run(initial.run_id)
        terminal = first.get_run(initial.run_id)
        terminal.state = RunState.CANCELLED
        terminal.finished_at = now_utc()
        assert first.update_run(terminal)
        assert not second.update_run(stale)
        assert second.get_run(initial.run_id).state is RunState.CANCELLED
    finally:
        first.close()
        second.close()


def test_repeated_live_plan_dispatches_only_once(service, monkeypatch):
    plan = save_plan(service)
    executor = LiveExecutor()
    monkeypatch.setattr("rcf.runs.manager.build_executor", lambda *a: executor)
    first = service.runs.submit(plan.plan_id, confirmed=True)
    second = service.runs.submit(plan.plan_id, confirmed=True)
    assert executor.submissions == 1
    assert second.handle.job_id == first.handle.job_id


def test_existing_run_is_returned_even_after_plan_expiry(service, monkeypatch):
    plan = save_plan(service, old=True)
    service.store.insert_run(
        RunRecord(run_id=plan.run_id, node_id="test", executor="local", state="running", created_at=now_utc())
    )
    monkeypatch.setattr("rcf.runs.manager.build_executor", lambda *a: pytest.fail("must not dispatch"))
    assert service.runs.submit(plan.plan_id, confirmed=True).state is RunState.RUNNING


def test_unknown_submit_is_not_retried_and_keeps_recovery_handle(service, monkeypatch):
    plan = save_plan(service, gpu=True)

    class DroppedReply(LiveExecutor):
        def submit(self, spec):
            self.submissions += 1
            raise HostUnreachable("reply lost; job may have started")

    executor = DroppedReply()
    monkeypatch.setattr("rcf.runs.manager.build_executor", lambda *a: executor)
    with pytest.raises(HostUnreachable):
        service.runs.submit(plan.plan_id, confirmed=True)
    record = service.runs.submit(plan.plan_id, confirmed=True)
    assert executor.submissions == 1
    assert record.state is RunState.UNKNOWN
    assert record.handle.workdir == plan.run_dir
    assert service.store.active_leases("test") == {"GPU-0": plan.run_id}


def test_cancel_without_handle_never_releases_unknown_lease(service):
    plan = save_plan(service, gpu=True)
    service.store.insert_run(
        RunRecord(run_id=plan.run_id, plan_id=plan.plan_id, node_id="test", executor="local",
                  state="unknown", created_at=now_utc())
    )
    service.store.acquire_leases(run_id=plan.run_id, node_id="test", keys=["GPU-0"])
    with pytest.raises(Conflict, match="confirm|recover|unknown"):
        service.runs.cancel(plan.run_id, confirmed=True)
    assert service.store.get_run(plan.run_id).state is RunState.UNKNOWN
    assert service.store.active_leases("test") == {"GPU-0": plan.run_id}


def test_nonterminal_cancel_result_keeps_lease(service, monkeypatch):
    plan = save_plan(service, gpu=True)
    record = RunRecord(
        run_id=plan.run_id, node_id="test", executor="local", state="running", created_at=now_utc(),
        handle=JobHandle(kind="local", node_id="test", workdir=plan.run_dir),
    )
    service.store.insert_run(record)
    service.store.acquire_leases(run_id=plan.run_id, node_id="test", keys=["GPU-0"])

    class NotCancelled(LiveExecutor):
        def cancel(self, handle):
            return JobStatus(state=RunState.PENDING, observed_at=now_utc(), detail="still queued")

    monkeypatch.setattr("rcf.runs.manager.build_executor", lambda *a: NotCancelled())
    result = service.runs.cancel(plan.run_id, confirmed=True)
    assert not result.state.terminal
    assert result.finished_at is None
    assert service.store.active_leases("test") == {"GPU-0": plan.run_id}


def test_claim_and_gpu_reservation_are_atomic_across_connections(tmp_path):
    path = tmp_path / "state.db"
    stores = [Store(path), Store(path)]
    gate = Barrier(2)
    record = RunRecord(run_id="run_claim", node_id="test", executor="local", state="submitting", created_at=now_utc())

    def claim(store):
        gate.wait(timeout=10)
        return store.claim_submission(record, keys=["GPU-0"])

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(claim, stores))
        assert sorted(claimed for _, claimed in results) == [False, True]
        assert stores[0].active_leases("test") == {"GPU-0": record.run_id}
    finally:
        for store in stores:
            store.close()


def test_failed_claim_rolls_back_partial_gpu_reservation(tmp_path):
    store = Store(tmp_path / "state.db")
    try:
        store.acquire_leases(run_id="other", node_id="test", keys=["GPU-b"])
        record = RunRecord(run_id="run_claim", node_id="test", executor="local", state="submitting", created_at=now_utc())
        with pytest.raises(Conflict):
            store.claim_submission(record, keys=["GPU-a", "GPU-b"])
        assert store.get_run(record.run_id) is None
        assert store.active_leases("test") == {"GPU-b": "other"}
    finally:
        store.close()


def test_sbatch_success_without_id_is_unknown_not_retryable(tmp_path, monkeypatch):
    home = make_home(tmp_path, nodes='[nodes.hpc]\nkind = "slurm"\nssh_alias = "never-connect"\n[nodes.hpc.slurm]\ndefault_partition = "cpu"\n')
    service = RcfService(Config.load(home), actor="test")
    try:
        plan = RunPlan(
            plan_id="plan_slurm", run_id="run_slurm", created_at=now_utc(),
            request=RunRequest(project_id="demo"), node_id="hpc", node_kind="slurm", executor="slurm",
            command=PlannedCommand(argv=["true"], workdir="/review"), workdir="/review", run_dir="/review/run",
        )
        service.store.save_plan(plan)
        ok = CommandResult(argv=(), returncode=0, stdout="")
        runner = ScriptedRunner([ok, ok, ok, ok])
        executor = SlurmExecutor(service.config.node("hpc"), SshTransport("never-connect", runner))
        monkeypatch.setattr("rcf.runs.manager.build_executor", lambda *a: executor)
        with pytest.raises(SchedulerError, match="no job id"):
            service.runs.submit(plan.plan_id, confirmed=True)
        record = service.runs.submit(plan.plan_id, confirmed=True)
        assert record.state is RunState.UNKNOWN
        assert record.handle.workdir == plan.run_dir
        assert len(runner.calls) == 2
    finally:
        service.close()


def test_slurm_cancel_rejection_is_not_reported_as_cancelled():
    from rcf.core.models import NodeSpec

    node = NodeSpec(id="hpc", kind="slurm", ssh_alias="never-connect", slurm={})
    runner = ScriptedRunner([CommandResult(argv=(), returncode=1, stderr="permission denied")])
    executor = SlurmExecutor(node, SshTransport("never-connect", runner))
    with pytest.raises(SchedulerError):
        executor.cancel(JobHandle(kind="slurm", node_id="hpc", job_id="123", workdir="/review"))


def test_ssh_cancel_without_pid_does_not_claim_success(monkeypatch):
    from rcf.core.models import NodeSpec

    node = NodeSpec(id="ws", kind="ssh", ssh_alias="never-connect")
    runner = ScriptedRunner([
        CommandResult(argv=(), returncode=0, stdout="cancelled=no_pid\nstate=NOT_RUNNING\n"),
        CommandResult(argv=(), returncode=0, stdout="state=STARTING\n"),
    ])
    ticks = iter([0.0, 4.0])
    monkeypatch.setattr("rcf.executors.ssh_exec.time.monotonic", lambda: next(ticks))
    executor = SshExecutor(node, SshTransport("never-connect", runner))
    result = executor.cancel(JobHandle(kind="ssh", node_id="ws", workdir="/review"))
    assert result.state is RunState.UNKNOWN


def test_slurm_status_recovers_persisted_job_id():
    from rcf.core.models import NodeSpec

    node = NodeSpec(id="hpc", kind="slurm", ssh_alias="never-connect", slurm={})
    ok = lambda text="": CommandResult(argv=(), returncode=0, stdout=text)
    runner = ScriptedRunner([ok(), ok("123\n"), ok(), ok("PENDING|0:00|node001|Priority\n")])
    executor = SlurmExecutor(node, SshTransport("never-connect", runner))
    handle = JobHandle(kind="slurm", node_id="hpc", workdir="/review")
    assert executor.status(handle).state is RunState.PENDING
    assert handle.job_id == "123"


def test_unknown_empty_run_directory_stays_unknown(service, monkeypatch):
    plan = save_plan(service, gpu=True)
    service.store.insert_run(RunRecord(
        run_id=plan.run_id, node_id="test", executor="local", state="unknown", created_at=now_utc(),
        handle=JobHandle(kind="local", node_id="test", workdir=plan.run_dir,
                         extra={"submission_uncertain": True}),
    ))
    service.store.acquire_leases(run_id=plan.run_id, node_id="test", keys=["GPU-0"])

    class Starting(LiveExecutor):
        def status(self, handle):
            return JobStatus(state=RunState.PENDING, observed_at=now_utc())

    monkeypatch.setattr("rcf.runs.manager.build_executor", lambda *a: Starting())
    assert service.runs.refresh(plan.run_id).state is RunState.UNKNOWN
    with pytest.raises(Conflict):
        service.runs.cancel(plan.run_id, confirmed=True)
    assert service.store.active_leases("test") == {"GPU-0": plan.run_id}


@pytest.mark.parametrize("backend", ["ssh", "slurm"])
@pytest.mark.parametrize("raw", ["garbage", "0_0", "999999999999"])
def test_invalid_remote_exit_is_not_a_terminal_result(backend, raw):
    from rcf.core.models import NodeSpec
    from rcf.core.runner import ok

    node = NodeSpec(id="test", kind=backend, ssh_alias="never-connect",
                    slurm={} if backend == "slurm" else None)
    stdout = raw if backend == "slurm" else "state=EXITED\nexit_code=" + raw
    transport = SshTransport("never-connect", ScriptedRunner([ok(stdout)]))
    executor = (SlurmExecutor if backend == "slurm" else SshExecutor)(node, transport)
    result = executor.status(JobHandle(node_id="test", kind=backend, workdir="/fixture"))
    assert result.state is RunState.UNKNOWN and result.exit_code is None


def test_concurrent_clients_repeated_exclusive_claims_and_release(service):
    clients = [RcfService(home=service.config.home, actor=actor) for actor in ("cli", "mcp", "mcp")]
    stores = [client.store for client in clients]
    gate = Barrier(len(stores))

    def claim(iteration, index):
        record = RunRecord(run_id=f"run_{iteration}_{index}", node_id="test", executor="local",
                           state="running", created_at=now_utc())
        gate.wait(timeout=10)
        try:
            return stores[index].claim_submission(record, keys=[f"private-{index}", "GPU-1"])[0]
        except Conflict:
            return None

    try:
        with ThreadPoolExecutor(max_workers=len(stores)) as pool:
            for iteration in range(20):
                results = list(pool.map(claim, [iteration] * len(stores), range(len(stores))))
                winner, = [r for r in results if r is not None]
                for store in stores:
                    leases = store.active_leases("test")
                    assert len(leases) == 2 and set(leases.values()) == {winner.run_id}
                    assert [r.run_id for r in store.active_runs()] == [winner.run_id]
                winner.state = RunState.SUCCEEDED
                winner.finished_at = now_utc()
                winner.exit_code = 0
                assert service.store.update_run(winner)
                assert all(not s.active_leases("test") for s in stores)
        assert len(service.store.list_runs(limit=100)) == 20
    finally:
        for client in clients:
            client.close()


def test_long_outage_and_controller_restart_recover_without_resubmit(tmp_path, monkeypatch):
    home = make_home(tmp_path, nodes='[nodes.test]\nkind = "local"\n')
    client = RcfService(home=home)
    plan = save_plan(client, gpu=True, old=True)
    age = now_utc() - timedelta(days=3)
    initial = RunRecord(run_id=plan.run_id, node_id="test", executor="local", state="running",
                        plan_id=plan.plan_id, created_at=age, submitted_at=age, state_observed_at=age,
                        handle=JobHandle(kind="local", node_id="test", workdir=plan.run_dir))
    client.store.claim_submission(initial, keys=plan.gpu_leases)
    client.close()
    executor = LiveExecutor()
    monkeypatch.setattr("rcf.runs.manager.build_executor", lambda *args: executor)

    def unavailable(handle):
        raise HostUnreachable("lost connection")

    for phase in ("offline", "alive", "done"):
        client = RcfService(home=home)
        try:
            assert client.runs.submit(plan.plan_id, confirmed=True).run_id == initial.run_id
            if phase == "offline":
                executor.status = unavailable
                assert client.get_run(initial.run_id)["stale"]
            elif phase == "alive":
                executor.status = lambda h: JobStatus(state="running", observed_at=now_utc())
                client.runs.reconcile(limit=1)
                recovered = client.get_run(initial.run_id, refresh=False)
                assert not recovered["stale"] and not recovered["error"]
            else:
                assert not client.get_run(initial.run_id, refresh=False)["stale"]
                executor.status = lambda h: JobStatus(state="succeeded", exit_code=0, observed_at=now_utc())
                assert client.get_run(initial.run_id)["state"] == "succeeded"
            assert bool(client.store.active_leases("test")) == (phase != "done")
            assert executor.submissions == 0
        finally:
            client.close()


@pytest.mark.parametrize("reply", ["state=LOST\npid=42", "state=RUNNING\npid_marker=mismatch"])
def test_ssh_disappearance_or_pid_reuse_without_exit_is_unknown(reply):
    from rcf.core.models import NodeSpec
    from rcf.core.runner import ok

    node = NodeSpec(id="test", kind="ssh", ssh_alias="never-connect")
    transport = SshTransport("never-connect", ScriptedRunner([ok(reply)]))
    handle = JobHandle(node_id="test", kind="ssh", workdir="/fixture")
    assert SshExecutor(node, transport).status(handle).state is RunState.UNKNOWN


def test_ssh_confirmed_signal_and_disappearance_cancel():
    from rcf.core.models import NodeSpec
    from rcf.core.runner import ok

    node = NodeSpec(id="test", kind="ssh", ssh_alias="never-connect")
    replies = ScriptedRunner([ok("cancelled=term\nstate=CANCELLED"), ok("state=LOST\npid=42")])
    executor = SshExecutor(node, SshTransport("never-connect", replies))
    handle = JobHandle(node_id="test", kind="ssh", workdir="/fixture")
    assert executor.cancel(handle).state is RunState.CANCELLED


@pytest.mark.parametrize("raw", ["", "0:invalid", "0.0:0", "0:0 extra", "999:0"])
def test_slurm_completed_requires_valid_accounting_exit(raw):
    from rcf.core.models import NodeSpec
    from rcf.core.runner import ok

    node = NodeSpec(id="test", kind="slurm", slurm={}, ssh_alias="never-connect")
    replies = ScriptedRunner([ok(), ok(f"12|COMPLETED|{raw}|00:01:00|start|end\n")])
    executor = SlurmExecutor(node, SshTransport("never-connect", replies))
    handle = JobHandle(node_id="test", kind="slurm", job_id="12", workdir="/fixture")
    assert executor.status(handle).state is RunState.UNKNOWN
