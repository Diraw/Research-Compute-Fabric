"""Opt-in lab-hpc gpu1 policy, diagnostic staging and single-run reconciliation."""

from __future__ import annotations

import json
import posixpath
import re
from pathlib import Path
from typing import TYPE_CHECKING

from ..core.errors import SchedulerError, SubmissionUncertain
from ..core.ids import now_utc, short_job_name
from ..core.models import (
    Check,
    JobHandle,
    JobSpec,
    JobStatus,
    NodeKind,
    NodeSpec,
    PlannedCommand,
    ProbeStatus,
    ResourceRequirements,
    RunState,
    SubmissionReceipt,
)
from ..core.runner import shquote
from ..resources import parsers
from .base import map_slurm_state

if TYPE_CHECKING:
    from .slurm_exec import SlurmExecutor


def guard_check(
    node: NodeSpec, req: ResourceRequirements, partition: str | None, command: PlannedCommand
) -> Check:
    slurm = node.slurm
    if (
        node.id != "lab-hpc"
        or node.kind != NodeKind.SLURM
        or not slurm
        or slurm.gpu1_guard.mode == "off"
        or partition != "gpu"
        or not req.gpu1_guard
        or req.gpus != 1
        or req.allow_shared_gpu
        or not req.time_minutes
        or slurm.gpu_gres_template != "gpu:{n}"
        or "CUDA_VISIBLE_DEVICES" in command.env
        or re.search(r"\bCUDA_VISIBLE_DEVICES\s*=", " ".join(command.preamble + command.argv))
    ):
        return Check(
            name="gpu1_guard",
            status=ProbeStatus.FAIL,
            detail=(
                "Requires enabled lab-hpc guard, partition gpu, one exclusive physical GPU "
                "(gpu:{n}), explicit walltime and Slurm-managed CUDA_VISIBLE_DEVICES."
            ),
        )
    guard = slurm.gpu1_guard
    return Check(
        name="gpu1_guard",
        status=ProbeStatus.OK,
        data=guard.model_dump(mode="json"),
        detail=f"{guard.mode}: gpu1, {2 if guard.mode == 'race' else 1} x gpu:1, "
        f"queue {guard.queue_seconds}s, hold {guard.hold_seconds}s; "
        f"deny {', '.join(guard.denied_uuids) or 'none'}",
    )


def recovery_info(node: NodeSpec, run_id: str) -> dict:
    guard = node.slurm.gpu1_guard
    return {
        "gpu1_guard": {
            "mode": guard.mode,
            "python": guard.python,
            "ssh_alias": node.ssh_alias,
            "name": short_job_name(run_id) + "-",
            "slots": ["a", "b"] if guard.mode == "race" else ["a"],
            "denied": [value.lower() for value in guard.denied_uuids],
            "candidates": {},
            "winner": None,
        }
    }


def submit_guarded(
    executor: SlurmExecutor, spec: JobSpec, run_dir: str, partition: str | None, files: dict[str, str]
) -> SubmissionReceipt:
    check = guard_check(executor.node, spec.resources, partition, spec.command)
    if check.blocking:
        raise SchedulerError(check.detail)
    extra = recovery_info(executor.node, spec.run_id)
    info = extra["gpu1_guard"]
    guard = executor.slurm.gpu1_guard
    diag = run_dir + ".gpu1"
    config = {
        **info,
        "commands": executor.slurm.commands.model_dump(),
        "minutes": spec.time_minutes or spec.resources.time_minutes,
        "submit_seconds": min(30, executor.slurm.submit_timeout),
        "queue_seconds": guard.queue_seconds,
        "hold_seconds": guard.hold_seconds,
    }
    # Preserve the same account, QoS, CPU, memory and time directives. The
    # scheduler opens stdout and chdirs only in the individual diagnostic slot.
    header = files["sbatch.sh"].split("\n\n", 1)[0]
    header = "\n".join(
        line
        for line in header.splitlines()
        if line.startswith(("#!", "#SBATCH")) and not line.startswith("#SBATCH --output")
    )
    batch = f"""{header}
set -eu
cd ..
{shquote(guard.python)} -I guard.py candidate "$1"
test ! -e stop
run={shquote(run_dir)}
mkdir -- "$run"
cp payload/* "$run/"
mkdir -p -- {shquote(spec.result_dir or posixpath.join(run_dir, "outputs"))}
printf '%s\\n' "$SLURM_JOB_ID" > "$run/job_id"
test ! -e stop
cd "$run"
exec bash sbatch.sh
"""
    staged = {
        "config.json": json.dumps(config),
        "guard.py": Path(__file__).with_name("gpu1_remote.py").read_text(encoding="utf8"),
        "candidate.sh": batch,
        **{"payload/" + name: text for name, text in files.items()},
    }
    upload = " && ".join(
        [
            "umask 077",
            f"mkdir -p {shquote(posixpath.dirname(diag))}",
            f"mkdir {shquote(diag)}",
            f"cd {shquote(diag)}",
            "mkdir " + " ".join(info["slots"]),
            *(executor.transport.write_file_command("./" + name, text) for name, text in staged.items()),
        ]
    )
    executor.transport.run_checked(upload, what="stage gpu1 candidates", timeout=executor.submit_timeout)
    result = executor.transport.run(
        f"cd {shquote(diag)} && {shquote(guard.python)} -I guard.py submit",
        timeout=2 * config["submit_seconds"] + 25,
    )
    if result.returncode:
        raise SubmissionUncertain("gpu1 submission interrupted; inspect the persisted journal")
    journal = json.loads(result.stdout)
    info["candidates"] = journal["jobs"]
    info["submission_error"] = journal.get("error")
    handle = JobHandle(
        kind="slurm",
        node_id=executor.node_id,
        workdir=run_dir,
        log_path=posixpath.join(run_dir, "run.log"),
        extra={**extra, "partition": partition, "project_dir": spec.command.workdir},
    )
    return SubmissionReceipt(handle=handle, state=RunState.PENDING, raw=result.stdout.strip())


def _scheduler(data: dict, jid: str, name: str) -> tuple[RunState, int | None, str]:
    rows = [line.split("|") for line in data.get("squeue", "").splitlines() if line.startswith(jid + "|")]
    if rows:
        if len(rows) != 1 or len(rows[0]) < 3 or rows[0][2] != name:
            return RunState.UNKNOWN, None, "queue_identity_mismatch"
        state = map_slurm_state(rows[0][1])
        # Even COMPLETING can still be draining. Require accounting for exits.
        return (RunState.UNKNOWN if state.terminal else state), None, rows[0][1]
    accounting = data.get("sacct", "")
    rows = [line.split("|") for line in accounting.splitlines() if line.startswith(jid + "|")]
    if len(rows) != 1 or len(rows[0]) != 4 or rows[0][3].strip() != name:
        return RunState.UNKNOWN, None, "missing_or_ambiguous_accounting"
    job = parsers.parse_sacct(accounting, job_id=jid)
    state = map_slurm_state(job.state)
    code = parsers.parse_slurm_exit_code(job.exit_code)
    if state == RunState.CANCELLED:
        code = parsers.parse_sacct_step_exit(accounting, job_id=jid)
    if state == RunState.SUCCEEDED:
        if code is None or not re.fullmatch(r"\d+:\d+", job.exit_code or ""):
            return RunState.UNKNOWN, None, "invalid_accounting_exit"
        if code:
            state = RunState.FAILED
    return state, code if state.terminal else None, job.state


def _status(state: RunState, detail: str, code: int | None = None) -> JobStatus:
    return JobStatus(state=state, detail=detail, exit_code=code, observed_at=now_utc())


def reconcile(handle: JobHandle, data: dict) -> JobStatus:
    info = handle.extra["gpu1_guard"]
    journal = data["journal"]
    decision = data["decision"]
    winner = decision.get("winner")
    jobs = journal["jobs"]
    previous = info["candidates"]
    if (
        not set(jobs).issubset(info["slots"])
        or type(journal["armed"]) is not bool
        or (journal["armed"] and journal.get("error"))
        or (info["winner"] and info["winner"] != winner)
        or any(
            item.get("id") and jobs.get(slot, {}).get("id") != item["id"] for slot, item in previous.items()
        )
    ):
        return _status(RunState.UNKNOWN, "gpu1 journal identity changed")
    info.update(submission_error=journal.get("error"), decision=decision, parent_cancel=data["stop"])
    candidates = {}
    states = {}
    for slot in info["slots"]:
        item = jobs.get(slot, {})
        jid = item.get("id")
        evidence = data["slots"][slot]
        probe = evidence["probe"] or {}
        if not jid:
            reason = "rejected" if item.get("rejected") else "not_submitted"
            if slot in jobs and not item.get("rejected"):
                reason = "submission_uncertain"
            candidates[slot] = {"reason": reason, "cancel": evidence["cancel"]}
            continue
        if not re.fullmatch("[1-9][0-9]*", jid) or jid in states or (probe and probe["id"] != jid):
            return _status(RunState.UNKNOWN, "gpu1 candidate identity mismatch")
        state, code, raw = _scheduler(data, jid, info["name"] + slot)
        states[jid] = state
        reason = probe.get("reason", "no_probe: " + raw)
        if reason == "probing" and state.terminal:
            reason = "probe_interrupted: " + raw
        candidates[slot] = {
            "id": jid,
            "uuid": probe.get("uuid"),
            "scheduler": raw,
            "exit_code": code,
            "reason": reason,
            "cancel": evidence["cancel"],
        }
    info["candidates"] = candidates
    summary = ", ".join(
        f"{c.get('id', slot)} {c['reason']} {c.get('scheduler', '')}" for slot, c in candidates.items()
    )
    if winner:
        chosen = next((c for c in candidates.values() if c.get("id") == winner), None)
        if (
            not chosen
            or chosen["reason"] != "verified"
            or not re.fullmatch(r"GPU-[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", chosen["uuid"] or "")
            or chosen["uuid"] != decision.get("uuid")
            or chosen["uuid"].lower() in info["denied"]
            or not journal["armed"]
            or len(states) != len(info["slots"])
        ):
            return _status(RunState.UNKNOWN, "gpu1 winner lacks matching verified evidence")
        handle.job_id = info["winner"] = winner
    if (
        not journal["armed"]
        and not journal.get("error")
        or RunState.UNKNOWN in states.values()
        or any(c["reason"] == "submission_uncertain" for c in candidates.values())
        or journal["armed"]
        and len(states) != len(info["slots"])
    ):
        return _status(RunState.UNKNOWN, "gpu1 incomplete evidence: " + summary)
    if any(state == RunState.SUCCEEDED and jid != winner for jid, state in states.items()):
        return _status(RunState.UNKNOWN, "gpu1 non-winner reported a successful exit")
    if any(not state.terminal for state in states.values()):
        active = RunState.RUNNING if winner and states[winner] == RunState.RUNNING else RunState.PENDING
        return _status(active, summary)
    if winner:
        return _status(states[winner], summary, chosen["exit_code"])
    state = RunState.CANCELLED if decision.get("reason") == "parent_cancel" else RunState.FAILED
    return _status(state, str(journal.get("error") or decision.get("reason") or summary))


def observe_guarded(executor: SlurmExecutor, handle: JobHandle, action: str) -> JobStatus:
    info = handle.extra["gpu1_guard"]
    if executor.node_id != "lab-hpc" or not handle.workdir or executor.transport.alias != info["ssh_alias"]:
        return _status(RunState.UNKNOWN, "gpu1 recovery target missing")
    diag = shquote(handle.workdir + ".gpu1")
    cmd = f"cd {diag} && {shquote(info['python'])} -I guard.py {action} {shquote(info['name'])}"
    if action == "cancel":
        known = {slot: c.get("id") for slot, c in info["candidates"].items()}
        cmd += " " + shquote(json.dumps(known))
    result = executor.transport.run(cmd, timeout=executor.query_timeout)
    if result.returncode:
        return _status(RunState.UNKNOWN, "gpu1 diagnostic query failed: " + result.first_error_line())
    try:
        return reconcile(handle, json.loads(result.stdout))
    except (KeyError, TypeError, ValueError, AttributeError):
        return _status(RunState.UNKNOWN, "invalid gpu1 diagnostic record")
