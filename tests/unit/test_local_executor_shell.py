"""Real supervisor regression: shell operators must reach the shell unquoted."""
from __future__ import annotations

import time

from rcf.core.models import JobSpec, NodeSpec, PlannedCommand, ResourceRequirements
from rcf.core.runner import SubprocessRunner
from rcf.executors.local_exec import LocalExecutor


def test_formal_local_shell_executes_both_commands(tmp_path):
    executor = LocalExecutor(NodeSpec(id="local", kind="local"), tmp_path, SubprocessRunner())
    run_dir = tmp_path / "shell-run"
    receipt = executor.submit(JobSpec(
        run_id="shell-run", run_dir=str(run_dir), log_path=str(run_dir / "run.log"),
        command=PlannedCommand(argv=["echo FIRST && echo SECOND"], shell=True,
                               workdir=str(tmp_path)),
        resources=ResourceRequirements(),
    ))
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        status = executor.status(receipt.handle)
        if status.state.terminal:
            break
        time.sleep(0.05)
    assert status.state.value == "succeeded", executor.logs(receipt.handle)
    assert status.exit_code == 0
    lines = (run_dir / "run.log").read_text(encoding="utf-8").splitlines()
    assert "FIRST" in [line.strip() for line in lines]
    assert "SECOND" in [line.strip() for line in lines]


def test_cancel_never_signals_from_a_stale_pid(tmp_path, monkeypatch):
    import os
    from unittest.mock import Mock

    from rcf.core.models import JobHandle

    runner = Mock()
    executor = LocalExecutor(NodeSpec(id="local", kind="local"), tmp_path, runner)
    handle = JobHandle(kind="local", node_id="local", workdir=str(tmp_path), job_id="987654")
    (tmp_path / "pid").write_text("987654")
    (tmp_path / "exit_code").write_text("0")
    monkeypatch.setattr(executor, "_alive", Mock(side_effect=[True, False, False, False]))
    kill_group = Mock()
    monkeypatch.setattr(os, "killpg", kill_group, raising=False)
    monkeypatch.setattr(os, "getpgid", lambda pid: pid, raising=False)
    assert executor.cancel(handle).state.value == "succeeded"
    runner.run.assert_not_called()
    kill_group.assert_not_called()
    (tmp_path / "exit_code").unlink()
    assert executor.cancel(handle).state.value == "unknown"
    runner.run.assert_not_called()
    kill_group.assert_not_called()


def test_cancel_after_restart_stops_owned_descendant(tmp_path):
    import sys
    from pathlib import Path

    from rcf.core.models import JobHandle

    node = NodeSpec(id="local", kind="local")
    executor = LocalExecutor(node, tmp_path, SubprocessRunner())
    run_dir = tmp_path / "tree"
    child = tmp_path / "child.py"
    child.write_text(
        "import os,time,pathlib\n"
        "pathlib.Path('child.pid').write_text(str(os.getpid()))\n"
        "for i in range(200):\n"
        "    pathlib.Path('heartbeat.tmp').write_text(str(i))\n"
        "    os.replace('heartbeat.tmp', 'heartbeat')\n"
        "    time.sleep(0.1)\n", encoding="utf-8")
    parent = "import subprocess,sys,time; subprocess.Popen([sys.executable,'child.py']); time.sleep(20)"
    receipt = executor.submit(JobSpec(
        run_id="tree", run_dir=str(run_dir), log_path=str(run_dir / "run.log"),
        command=PlannedCommand(argv=[sys.executable, "-c", parent], workdir=str(tmp_path)),
        resources=ResourceRequirements(),
    ))
    handle = JobHandle.model_validate_json(receipt.handle.model_dump_json())
    restarted = LocalExecutor(node, tmp_path, SubprocessRunner())
    deadline = time.monotonic() + 8
    try:
        while not (tmp_path / "heartbeat").exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert (tmp_path / "heartbeat").exists()
        (run_dir / ("cancel." + "0" * 32)).touch()
        time.sleep(0.2)
        assert restarted.status(handle).state.value == "running"
    finally:
        result = restarted.cancel(handle)
    assert result.state.value == "cancelled"
    assert restarted.status(handle).state.value == "cancelled"
    heartbeat = (tmp_path / "heartbeat").read_bytes()
    assert heartbeat.isdigit()
    time.sleep(0.3)
    assert (tmp_path / "heartbeat").read_bytes() == heartbeat
    pid = int((tmp_path / "child.pid").read_text())
    stat = Path(f"/proc/{pid}/stat")
    assert not restarted._alive(pid) or (stat.exists() and stat.read_text().split()[2] == "Z")
