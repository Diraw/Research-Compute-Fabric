"""Mock scheduler with deterministic dispatch controlled by the test process."""

import json
import os
import sys
from pathlib import Path

tool, *args = sys.argv[1:]
if tool == "sbatch":
    slot = args[-1]
    assert Path(args[-2]) == Path("candidate.sh").resolve()
    assert all(flag in args for flag in ("--no-requeue", "--nodes=1", "--gres=gpu:1", "--nodelist=gpu1"))
    deadline = next(a.split("=")[1] for a in args if a.startswith("--deadline="))
    assert "--time=1" in args
    (Path(slot) / "deadline").write_text(deadline)
    assert "SBATCH --gres=gpu:1" in Path("candidate.sh").read_text()
    if slot == "b" and os.getenv("FAIL_SECOND"):
        sys.exit("second rejected")
    jid = {"a": "101", "b": "102"}[slot]
    name = next(a.split("=")[1] for a in args if a.startswith("--job-name="))
    path = Path(slot)
    assert "--chdir=" + str(path.resolve()) in args
    with (path / "allocation").open("x") as stream:
        json.dump([jid, name], stream)
    print("unreadable" if slot == "b" and os.getenv("LOST_ID") else jid)
elif tool in ("sacct", "squeue", "scancel"):
    for file in Path().glob("*/allocation"):
        jid, name = json.loads(file.read_text())
        directory = file.parent
        cancelled = directory / "cancelled"
        exitfile = directory / "returncode"
        if tool == "scancel":
            if "--name=" + name in args:
                assert jid in args or (os.getenv("LOST_ID") and jid == "102")
                if not exitfile.exists() and not os.getenv("IGNORE_CANCEL"):
                    cancelled.touch()
        elif os.getenv("EXPIRED_QUEUE"):
            if tool == "sacct":
                print(f"{jid}|DEADLINE|0:0|{name}")
        elif cancelled.exists() or exitfile.exists():
            if tool == "sacct" and not os.getenv("HIDE_ACCOUNTING"):
                code = int(exitfile.read_text()) if exitfile.exists() else 0
                state = "CANCELLED" if cancelled.exists() else "FAILED" if code else "COMPLETED"
                print(f"{jid}|{state}|{code}:0|{name}")
        elif tool == "squeue":
            state = "RUNNING" if (directory / "started").exists() else "PENDING"
            print(f"{jid}|{state}|{name}|Resources")
