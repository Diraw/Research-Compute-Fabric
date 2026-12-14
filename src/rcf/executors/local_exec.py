"""Local executor: runs a job on the machine hosting RCF.

The job must survive the CLI process, so the command is not a child of the CLI
invocation: a small supervisor script is spawned in its own session and writes
the same on-disk state file set as the remote executor (``pid``, ``started_at``,
``exit_code``, ``run.log``).  That uniformity is what lets the Run Manager
restore state for every backend after a restart.
"""

from __future__ import annotations

import json
import os
import secrets
import time
from pathlib import Path

from ..core.errors import ExecutorError
from ..core.ids import iso, now_utc, parse_iso
from ..core.models import (
    JobHandle,
    JobSpec,
    JobStatus,
    NodeSpec,
    RunState,
    SubmissionReceipt,
)
from ..core.runner import Runner, spawn_detached
from ..progress.pilot import PILOT_SCRIPT, local_bash, pilot_timeout
from ..storage.output_probe import local_output_manifest
from .base import BaseExecutor

# Local commands and pilots share the same standalone tree owner. It
# outlives the CLI and is the only process allowed to terminate its children.
SUPERVISOR = PILOT_SCRIPT


def _stamp(value: str | None):
    """Parse a UTC stamp from the run directory; never raise."""

    if not value:
        return None
    try:
        return parse_iso(value)
    except ValueError:
        return None


class LocalExecutor(BaseExecutor):
    kind = "local"

    def __init__(self, node: NodeSpec, runs_root: Path, runner: Runner) -> None:
        super().__init__(node.id)
        self.node = node
        self.runs_root = runs_root
        self.runner = runner

    def run_dir(self, run_id: str) -> Path:
        return self.runs_root / run_id

    def submit(self, spec: JobSpec) -> SubmissionReceipt:
        run_dir = Path(spec.run_dir) if spec.run_dir else self.run_dir(spec.run_id)
        run_dir.mkdir(parents=True, exist_ok=True)
        timeout = pilot_timeout(spec.metadata)
        token = spec.metadata.get("supervisor_token") or secrets.token_hex(16)
        supervisor = run_dir / "supervisor.py"
        supervisor.write_text(SUPERVISOR, encoding="utf-8")
        payload = {
            "run_id": spec.run_id,
            "supervisor_token": token,
            "timeout_seconds": timeout,
            "calibration_pilot": timeout is not None and spec.metadata.get("pilot_requested", True),
            "preamble": spec.command.preamble if timeout is not None else [],
            "bash": local_bash() if timeout is not None else None,
            "argv": spec.command.argv,
            "shell": spec.command.shell,
            "workdir": spec.command.workdir,
            "env": spec.command.env,
            "started_at": iso(now_utc()) or "",
            "metadata": spec.metadata,
        }
        (run_dir / "run.json").write_text(
            json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True), encoding="utf-8"
        )
        (run_dir / "params.json").write_text(
            json.dumps(spec.metadata.get("params", {}), indent=2, ensure_ascii=False, sort_keys=True),
            encoding="utf-8",
        )
        try:
            pid = spawn_detached(
                [os.sys.executable, str(supervisor), str(run_dir / "run.json"), token],
                cwd=str(run_dir),
                stdout_path=str(run_dir / "bootstrap.log"),
                stderr_path=str(run_dir / "bootstrap.log"),
            )
        except OSError as exc:  # pragma: no cover - platform specific
            raise ExecutorError(f"failed to spawn local job: {exc}") from exc
        handle = JobHandle(
            kind=self.kind,
            node_id=self.node_id,
            job_id=str(pid),
            workdir=str(run_dir),
            log_path=str(run_dir / "run.log"),
            extra={
                "supervisor_pid": pid,
                "supervisor_token": token,
                "run_dir": str(run_dir),
                "project_dir": spec.command.workdir,
            },
        )
        return SubmissionReceipt(
            handle=handle,
            state=RunState.PENDING,
            raw=f"spawned supervisor pid={pid}",
        )

    # -- observation -------------------------------------------------------- #
    def _read(self, path: Path) -> str | None:
        try:
            return path.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            return None

    def _pid(self, handle: JobHandle) -> int | None:
        run_dir = Path(handle.workdir or "")
        raw = self._read(run_dir / "pid")
        if raw and raw.isdigit():
            return int(raw)
        return None

    @staticmethod
    def _alive(pid: int) -> bool:
        """True when the process still exists.

        Windows needs ``OpenProcess``: ``os.kill(pid, 0)`` raises ``SystemError``
        for processes owned by another session (and for the detached children we
        start ourselves).
        """

        if pid <= 0:
            return False
        if os.name == "nt":  # pragma: no cover - exercised on Windows CI only
            import ctypes

            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            STILL_ACTIVE = 259
            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
            if not handle:
                return False
            try:
                code = ctypes.c_ulong()
                if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return False
                return code.value == STILL_ACTIVE
            finally:
                kernel32.CloseHandle(handle)
        # A killed child that the controller has not reaped is a zombie:
        # kill(pid, 0) still succeeds, so cancel would wait ten seconds and
        # then report an uncancellable run. Reap it non-blockingly first.
        try:
            reaped, _ = os.waitpid(pid, os.WNOHANG)
            if reaped == pid:
                return False
            if reaped == 0:
                return True
        except ChildProcessError:
            pass
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:  # pragma: no cover - process owned by another user
            return True
        except OSError:  # pragma: no cover
            return False
        return True

    def status(self, handle: JobHandle) -> JobStatus:
        run_dir = Path(handle.workdir or "")
        exit_raw = self._read(run_dir / "exit_code")
        if exit_raw is not None:
            code = self._exit_code(exit_raw)
            if code is None:
                return self._status_from_exit(None, detail="invalid exit_code file")
            token = handle.extra.get("supervisor_token")
            state = RunState.SUCCEEDED if code == 0 else RunState.FAILED
            if code == 143 and token and self._read(run_dir / "cancelled") == token:
                state = RunState.CANCELLED
            return JobStatus(
                state=state,
                exit_code=code,
                detail="exit_code file",
                observed_at=now_utc(),
                finished_at=_stamp(self._read(run_dir / "finished_at")),
            )
        pid = self._pid(handle)
        if pid is None:
            return JobStatus(
                state=RunState.PENDING,
                detail="supervisor has not written its pid yet",
                observed_at=now_utc(),
            )
        if self._alive(pid):
            return JobStatus(state=RunState.RUNNING, detail=f"pid {pid} alive", observed_at=now_utc())
        return JobStatus(
            state=RunState.UNKNOWN,
            detail="process is gone but no exit code was written (killed or host restarted)",
            observed_at=now_utc(),
        )

    def logs(self, handle: JobHandle, *, tail: int = 200) -> str:
        run_dir = Path(handle.workdir or "")
        log_path = Path(handle.log_path or (run_dir / "run.log"))
        if not log_path.is_file():
            if not run_dir.is_dir():
                return (
                    f"RCF: the run directory {run_dir} no longer exists; "
                    "its log and artifacts were removed outside RCF"
                )
            return "RCF: run.log not found"
        text = log_path.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        return "\n".join(lines[-max(1, int(tail)) :])

    def cancel(self, handle: JobHandle) -> JobStatus:
        status = self.status(handle)
        if status.state.terminal or status.state is RunState.UNKNOWN:
            return status
        token = handle.extra.get("supervisor_token")
        if not (handle.workdir and isinstance(token, str) and len(token) == 32
                and all(ch in "0123456789abcdef" for ch in token)):
            return self._status_from_exit(None, detail="no bound supervisor, cannot cancel by PID")
        # A stale PID can never target another process. Only this launch's
        # supervisor polls this nonce and it confirms exit in its own files.
        try:
            (Path(handle.workdir) / ("cancel." + token)).touch(exist_ok=False)
        except FileExistsError:
            pass
        except OSError as exc:
            raise ExecutorError(f"cannot request local cancellation: {exc}") from exc
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            status = self.status(handle)
            if status.state.terminal:
                return status
            time.sleep(0.05)
        return self._status_from_exit(None, detail="supervisor has not confirmed cancellation")

    def workdir_changes(
        self, handle: JobHandle, *, limit: int = 50, root: str | None = None
    ) -> list[dict[str, object]]:
        project_root = root or str((handle.extra or {}).get("project_dir") or "")
        if not project_root:
            return []
        return local_output_manifest(
            Path(project_root), limit=limit, reference=Path(handle.workdir or "") / "started_at"
        )

    def result_manifest(
        self, handle: JobHandle, *, limit: int = 200, root: str | None = None,
        hashes: bool = False,
    ) -> list[dict[str, object]]:
        """List complete regular-file outputs, or fail explicitly on overflow."""
        return local_output_manifest(
            Path(root) if root else Path(handle.workdir or "") / "outputs",
            limit=limit, hashes=hashes,
        )
