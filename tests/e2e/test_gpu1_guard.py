"""Real SSH scripts in a sandbox, separate batch processes and deterministic queue."""

import json
import os
import shlex
import subprocess
import time
from pathlib import Path

import pytest
from conftest import FIXTURES, PYTHON, posix_fs, to_win

from rcf.core.config import Config
from rcf.core.errors import Conflict, HostUnreachable, UnsupportedOperation
from rcf.core.models import Gpu1Guard, SlurmCommands
from rcf.executors.slurm_exec import SlurmExecutor
from rcf.executors.ssh import SshTransport
from rcf.service import RcfService

pytestmark = pytest.mark.e2e
BAD = "GPU-bd17870f-8f01-9f88-1b77-98947b9ae960"
GOOD = "GPU-12345678-1234-1234-1234-123456789abc"
PROBE = """
    assert Path.cwd().name in ('a', 'b')
    Path('arrived').touch()
    if os.environ.get('BARRIER'):
        for _ in range(200):
            if len(list(Path('..').glob('*/arrived'))) == 2:
                break
            time.sleep(.05)
        else:
            raise RuntimeError('missing competing process')
    if os.environ['TEST_GPU'] == 'error':
        raise RuntimeError('CUDA failed')
    return os.environ['TEST_GPU']
"""


@pytest.fixture
def cluster(slurm_home, ssh_sandbox, monkeypatch):
    # Preserve the generated shell, pilot, journal and arbitration. Only CUDA
    # and the scheduler are synthetic. Record even attempts to enter run_dir.
    original = SshTransport.write_file_command

    def upload(path, content):
        if path.endswith("/guard.py"):
            content = content.replace("def cuda_uuid():", "def cuda_uuid():" + PROBE)
        if path.endswith("/candidate.sh"):
            content = content.replace("run=", 'echo "$SLURM_JOB_ID" >> entered\nrun=')
        return original(path, content)

    monkeypatch.setattr(SshTransport, "write_file_command", staticmethod(upload))
    (to_win(ssh_sandbox.project_path) / "hello.py").write_text("""
import os
from pathlib import Path
with Path('launches').open('a') as stream:
    print(os.environ['SLURM_JOB_ID'], file=stream)
root = os.environ['RCF_OUTPUT_DIR']
if os.name == 'nt' and root.startswith('/'):
    root = root[1] + ':' + root[2:]
Path(root, 'result.txt').write_text('solver output')
""")

    def connect(mode="race"):
        cfg = Config.load(slurm_home)
        slurm = cfg.node("lab-hpc").slurm
        slurm.gpu1_guard = Gpu1Guard(mode=mode, denied_uuids=[BAD], hold_seconds=2, queue_seconds=90)
        slurm.commands = SlurmCommands(
            **{
                tool: shlex.join([Path(PYTHON).as_posix(), (FIXTURES / "fake_gpu1.py").as_posix(), tool])
                for tool in ("squeue", "sacct", "scancel", "sbatch")
            }
        )
        return RcfService(cfg, actor="test")

    return connect


def plan(service):
    p = service.plan_run(
        {
            "project_id": "hello",
            "node_id": "lab-hpc",
            "params": {"seed": 1},
            "requirements": {"gpus": 1, "time_minutes": 1, "partition": "gpu", "gpu1_guard": True},
        }
    )
    assert not [c for c in p["checks"] if c["status"] == "fail"], p["checks"]
    return p


def start(diag, slot, gpu, barrier=False):
    home = diag.parents[3]
    env = dict(
        os.environ,
        SLURM_JOB_ID={"a": "101", "b": "102"}[slot],
        SLURM_JOB_NAME=json.loads((diag / slot / "allocation").read_text())[1],
        SLURMD_NODENAME="gpu1",
        SLURM_JOB_NODELIST="gpu1",
        TEST_GPU=gpu,
        BASH_ENV=posix_fs(home / "bin" / "env.sh"),
        BARRIER="1" if barrier else "",
    )
    return subprocess.Popen(
        [env["RCF_TEST_BASH"], "../candidate.sh", slot],
        cwd=diag / slot,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def finish(diag, procs):
    for slot, proc in procs.items():
        output, _ = proc.communicate(timeout=20)
        (diag / slot / "returncode").write_text(str(proc.returncode))
        assert proc.returncode in (0, 82, 83, 85, 86), (output, proc.returncode, list(diag.iterdir()))


def assert_clean(diag, project, winner=None):
    for path in diag.glob("*/allocation"):
        assert (path.parent / "cancelled").exists() or (path.parent / "returncode").exists()
    for path in (diag / "entered", project / "launches"):
        assert (path.read_text().splitlines() if path.exists() else []) == ([winner] if winner else [])
    assert diag.with_suffix("").exists() == bool(winner)


@pytest.mark.parametrize(
    "case",
    [
        "good_first",
        "bad_first",
        "both_good",
        "probe_failure",
        "queue_timeout",
        "second_rejected",
        "cancel",
        "verify",
    ],
)
def test_guarded_run(case, cluster, ssh_sandbox, monkeypatch, tmp_path):
    svc = cluster("verify" if case == "verify" else "race")
    p = plan(svc)
    project = to_win(ssh_sandbox.project_path)
    run_id = p["run_id"]
    diag = to_win(p["run_dir"] + ".gpu1")
    if case == "second_rejected":
        monkeypatch.setenv("FAIL_SECOND", "1")
    if case in ("cancel", "good_first"):
        submit = SlurmExecutor.submit

        def lost_reply(self, spec):
            submit(self, spec)
            raise HostUnreachable("lost accepted reply")

        monkeypatch.setattr(SlurmExecutor, "submit", lost_reply)
        with pytest.raises(HostUnreachable):
            svc.submit_run(p["plan_id"], confirm=True)
    else:
        svc.submit_run(p["plan_id"], confirm=True)
    svc.close()
    # New connection, config now OFF. The saved plan must not dispatch again.
    svc = cluster("off")
    try:
        assert svc.submit_run(p["plan_id"], confirm=True)["run_id"] == run_id
        if case == "cancel":
            monkeypatch.setenv("IGNORE_CANCEL", "1")
            assert svc.cancel_run(run_id, confirm=True)["state"] not in {"succeeded", "cancelled", "failed"}
            monkeypatch.delenv("IGNORE_CANCEL")
            assert svc.cancel_run(run_id, confirm=True)["state"] == "cancelled"
        elif case == "both_good":
            finish(diag, {s: start(diag, s, GOOD[:-1] + s, barrier=True) for s in "ab"})
        elif case in ("good_first", "verify"):
            assert svc.get_run(run_id)["state"] == "pending"
            finish(diag, {"a": start(diag, "a", GOOD)})
            monkeypatch.setenv("HIDE_ACCOUNTING", "1")
            assert svc.get_run(run_id)["state"] == "unknown"
            monkeypatch.delenv("HIDE_ACCOUNTING")
        elif case == "bad_first":
            a = start(diag, "a", BAD)
            for _ in range(150):
                probe = diag / "a/probe"
                if probe.exists() and json.loads(probe.read_text()).get("uuid") == BAD:
                    break
                time.sleep(0.04)
            assert a.poll() is None and not diag.with_suffix("").exists()
            finish(diag, {"a": a, "b": start(diag, "b", GOOD)})
        elif case == "queue_timeout":
            finish(diag, {"a": start(diag, "a", BAD)})
        elif case == "probe_failure":
            finish(diag, {s: start(diag, s, "error") for s in "ab"})
        result = svc.get_run(run_id)
        receipt = result["handle"]["extra"]["gpu1_guard"]
        candidates = receipt["candidates"]
        assert len(candidates) == (1 if case == "verify" else 2)
        winner = receipt["winner"]
        if case in ("bad_first", "both_good", "good_first", "verify"):
            assert result["state"] == "succeeded", (result["error"], receipt)
            assert winner in {"101", "102"} and winner == result["handle"]["job_id"]
            if case == "bad_first":
                assert winner == "102" and candidates["a"]["uuid"] == BAD
            if case == "both_good":
                assert all(c["uuid"] for c in candidates.values())
            if case == "good_first":
                assert candidates["b"]["cancel"]["reason"] == "lost_race"
                assert svc.run_manifest(run_id)["run"]["gpu1_guard"] == receipt
                dest = tmp_path / "returned"
                copy = svc.fetch_results(run_id, dest=str(dest), confirm=True)["copy_receipt"]
                assert copy["verified"] and copy["gpu1_guard"] == receipt
                assert (dest / "result.txt").read_text() == "solver output"
        else:
            assert result["state"] == ("cancelled" if case == "cancel" else "failed"), receipt
            assert not winner
            if case == "second_rejected":
                assert "second rejected" in receipt["submission_error"]
            if case == "queue_timeout":
                assert candidates["b"]["cancel"]["reason"] == "hold_timeout"
            if case == "probe_failure":
                assert all("probe_failed" in c["reason"] for c in candidates.values())
            with pytest.raises(UnsupportedOperation):
                svc.fetch_results(run_id, dest=str(tmp_path / "returned"), confirm=True)
        assert_clean(diag, project, winner)
    finally:
        svc.close()


@pytest.mark.parametrize("case", ["lost_id", "both_pending", "cancel_held"])
def test_incomplete_dispatch(case, cluster, ssh_sandbox, monkeypatch):
    svc = cluster()
    try:
        p = plan(svc)
        run_id = p["run_id"]
        diag = to_win(p["run_dir"] + ".gpu1")
        if case == "lost_id":
            monkeypatch.setenv("LOST_ID", "1")
        svc.submit_run(p["plan_id"], confirm=True)
        if case == "both_pending":
            cutoff = json.loads((diag / "journal").read_text())["cutoff"]
            for slot in "ab":
                deadline = (diag / slot / "deadline").read_text()
                assert deadline == time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(cutoff + 60))
            monkeypatch.setenv("EXPIRED_QUEUE", "1")
            result = svc.get_run(run_id)
            assert result["state"] == "failed"
            receipt = result["handle"]["extra"]["gpu1_guard"]
            assert all(c["scheduler"] == "DEADLINE" for c in receipt["candidates"].values())
            assert not (diag / "entered").exists()
            assert not diag.with_suffix("").exists()
            return
        if case == "cancel_held":
            proc = start(diag, "a", BAD)
            for _ in range(150):
                if (diag / "a/probe").exists():
                    break
                time.sleep(0.04)
            assert proc.poll() is None
            svc.cancel_run(run_id, confirm=True)
            finish(diag, {"a": proc})
            assert svc.get_run(run_id)["state"] == "cancelled"
        else:
            assert svc.get_run(run_id)["state"] == "unknown"
            assert svc.submit_run(p["plan_id"], confirm=True)["state"] == "unknown"
        assert_clean(diag, to_win(ssh_sandbox.project_path))
    finally:
        svc.close()


def test_guard_settings_frozen(cluster):
    svc = cluster()
    try:
        p = plan(svc)
        svc.config.node("lab-hpc").slurm.gpu1_guard.mode = "verify"
        with pytest.raises(Conflict, match="(guard|configuration) changed"):
            svc.submit_run(p["plan_id"], confirm=True)
        assert not to_win(p["run_dir"] + ".gpu1").exists()
    finally:
        svc.close()
