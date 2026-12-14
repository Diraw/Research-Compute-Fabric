"""Standalone Python 3.6+ helper uploaded to a fresh shared diagnostic directory.

Only the login process submits. Candidates never invoke a project command here.
The batch shell accepts exit 0 exclusively from the process that won link(2).
"""

# Python 3.6 lacks subprocess.run(text=..., capture_output=...).
# ruff: noqa: UP021, UP022
import ctypes
import json
import os
import re
import shlex
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path


def read(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf8"))
    except FileNotFoundError:
        return default


def write(path, data):
    tmp = Path(str(path) + "." + uuid.uuid4().hex)
    tmp.write_text(json.dumps(data), encoding="utf8")
    os.replace(str(tmp), str(path))


def decide(**data):
    # The link publishes a fully written, immutable winner OR abort record.
    # Never recover ownership by comparing IDs: re-entry must lose even for
    # the same job ID. The shared filesystem must support atomic hard links.
    source = "decision-" + uuid.uuid4().hex
    write(source, data)
    try:
        os.link(source, "decision")
        return True
    except FileExistsError:
        return False
    finally:
        os.unlink(source)


def cuda_uuid():
    driver = ctypes.CDLL("libcuda.so.1")

    def call(name, *args):
        rc = getattr(driver, name)(*args)
        if rc:
            raise RuntimeError(f"{name} failed ({rc})")

    call("cuInit", 0)
    count = ctypes.c_int()
    call("cuDeviceGetCount", ctypes.byref(count))
    if count.value != 1:
        raise ValueError(f"visible CUDA devices: {count.value}")
    device = ctypes.c_int()
    call("cuDeviceGet", ctypes.byref(device), 0)
    raw = ctypes.create_string_buffer(16)
    call("cuDeviceGetUuid", raw, device)
    physical = uuid.UUID(bytes=raw.raw)
    if hasattr(driver, "cuDeviceGetUuid_v2"):
        call("cuDeviceGetUuid_v2", raw, device)
        if uuid.UUID(bytes=raw.raw) != physical:
            raise ValueError("MIG instance is not a full GPU")
    if not physical.int or os.environ.get("CUDA_VISIBLE_DEVICES", "").startswith("MIG-"):
        raise ValueError("invalid physical device")
    return "GPU-" + str(physical)


def command(cfg, tool, *args, timeout=8):
    return subprocess.run(
        shlex.split(cfg["commands"][tool]) + list(args), timeout=timeout,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
        stdin=subprocess.DEVNULL,
    )


def cancel(cfg, jobs, reason, exclude=None):
    for slot, job in jobs.items():
        if slot == exclude or job.get("rejected"):
            continue
        jid = job.get("id")
        if jid and not re.fullmatch("[1-9][0-9]*", jid):
            raise ValueError("invalid job id")
        # The per-run, per-slot name also fences stale numeric IDs and
        # addresses an accepted job whose sbatch reply never arrived.
        args = ["--name=" + cfg["name"] + slot]
        if jid:
            args.append(jid)
        path = slot + "/cancel"
        write(path, {"reason": reason, "result": "requested"})
        try:
            result = command(cfg, "scancel", *args)
            outcome = result.returncode if not result.returncode else result.stderr[:160] or result.returncode
        except (OSError, subprocess.SubprocessError) as exc:
            outcome = str(exc)[:160]
        write(path, {"reason": reason, "result": outcome})


def submit(cfg):
    # Slurm bounds *queued* jobs even if both the controller and SSH die.
    cutoff = int(time.time()) + cfg["queue_seconds"]
    deadline = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(cutoff + cfg["minutes"] * 60))
    jobs = {}
    journal = {"jobs": jobs, "cutoff": cutoff, "armed": False}
    for slot in cfg["slots"]:
        if Path("stop").exists():
            journal["error"] = "parent_cancel"
            break
        jobs[slot] = {}
        write("journal", journal)
        try:
            result = command(
                cfg, "sbatch", "--parsable", "--no-requeue", "--nodes=1", "--nodelist=gpu1",
                "--partition=gpu", "--gres=gpu:1", "--deadline=" + deadline,
                "--time=" + str(cfg["minutes"]),
                "--job-name=" + cfg["name"] + slot, "--chdir=" + os.path.abspath(slot),
                "--output=" + os.path.abspath(slot + "/slurm-%j.out"), os.path.abspath("candidate.sh"), slot,
                timeout=cfg["submit_seconds"],
            )
            match = re.fullmatch(r"([1-9][0-9]*)(?:;[\w.-]+)?", result.stdout.strip())
            if result.returncode or not match:
                if result.returncode > 0 and not result.stdout.strip() and result.returncode not in (124, 255):
                    jobs[slot]["rejected"] = True
                raise ValueError(f"sbatch {result.returncode}: {result.stderr[:200] or 'untrusted ID'}")
            jid = match.group(1)
            if any(j.get("id") == jid for j in jobs.values()):
                raise ValueError("duplicate job id")
            jobs[slot]["id"] = jid
            write("journal", journal)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            journal["error"] = str(exc)[:300]
            break
    if journal.get("error") or Path("stop").exists() or time.time() >= cutoff:
        journal.setdefault("error", "parent_cancel" if Path("stop").exists() else "queue_timeout")
        decide(reason=journal["error"])
        cancel(cfg, jobs, journal["error"])
    else:
        journal["armed"] = True
    write("journal", journal)
    return journal


def candidate(cfg, slot):
    jid = os.environ["SLURM_JOB_ID"]
    here = Path(slot)
    # A restarted step must not overwrite the first candidate's evidence.
    (here / "started").mkdir()
    event = {"id": jid}

    def report(reason):
        event["reason"] = reason
        write(here / "probe", event)

    report("probing")
    if os.environ.get("SLURM_JOB_NAME") != cfg["name"] + slot:
        report("wrong_job")
        return 80
    host = os.environ.get("SLURMD_NODENAME") or socket.gethostname().split(".")[0]
    if host != "gpu1" or os.environ.get("SLURM_JOB_NODELIST") != "gpu1":
        report("wrong_node")
        return 80
    if time.time() >= read("journal")["cutoff"]:
        report("queue_timeout")
        return 81
    try:
        result = subprocess.run(
            [sys.executable, "-I", "../guard.py", "probe"], cwd=slot,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=15,
        )
        value = result.stdout.strip()
        if result.returncode or not re.fullmatch("GPU-[a-f0-9-]{36}", value):
            raise ValueError(result.stderr.strip()[-200:] or "missing CUDA UUID")
        event["uuid"] = value
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        report("probe_failed: " + str(exc)[:240])
        return 82
    bad = value.lower() in cfg["denied"]
    report("blacklisted" if bad else "verified")
    until = time.monotonic() + (cfg["hold_seconds"] if bad else 2 * cfg["submit_seconds"] + 5)
    while True:
        if Path("stop").exists() or Path("decision").exists():
            return 83
        journal = read("journal")
        jobs = journal["jobs"]
        if journal["armed"]:
            if jobs[slot]["id"] != jid or sorted(jobs) != cfg["slots"]:
                report("identity_mismatch")
                return 84
            if not bad:
                if not decide(winner=jid, uuid=value):
                    return 83
                cancel(cfg, jobs, "lost_race", exclude=slot)
                return 83 if Path("stop").exists() else 0
            if len(jobs) == 1:
                return 85
        if time.monotonic() >= until or time.time() >= journal["cutoff"]:
            reason = "hold_timeout" if bad else "submission_timeout"
            report(reason)
            if decide(reason=reason):
                cancel(cfg, jobs, reason, exclude=slot)
            return 86
        time.sleep(0.2)


def snapshot(cfg, known=None):
    stopping = known is not None
    if stopping:
        Path("stop").touch()
        decide(reason="parent_cancel")
    journal = read("journal", {"jobs": {}, "armed": False})
    jobs = journal["jobs"]
    if not set(jobs).issubset(cfg["slots"]):
        raise ValueError("unexpected slot in gpu1 journal")
    if stopping:
        if any(jid and jobs.get(slot, {}).get("id") != jid for slot, jid in known.items()):
            raise ValueError("gpu1 job identity changed")
        cancel(cfg, jobs, "parent_cancel")
    data = {"journal": journal, "slots": {}, "stop": Path("stop").exists()}
    ids = ",".join(job["id"] for job in jobs.values() if job.get("id"))
    if ids:
        for tool, args in (
            ("squeue", ["-h", "-j", ids, "-o", "%i|%T|%j|%R"]),
            ("sacct", ["-j", ids, "-P", "-n", "-o", "JobID,State,ExitCode,JobName%80"]),
        ):
            try:
                result = command(cfg, tool, *args)
                if not result.returncode:
                    data[tool] = result.stdout
            except (OSError, subprocess.SubprocessError):
                pass
    # Read probe evidence after accounting so an exit cannot outrun its UUID.
    data["decision"] = read("decision", {})
    for slot in cfg["slots"]:
        data["slots"][slot] = {key: read(slot + "/" + key) for key in ("probe", "cancel")}
    return data


if __name__ == "__main__":
    action = sys.argv[1]
    if action == "probe":
        print(cuda_uuid())
    else:
        config = read("config.json")
        if action == "candidate":
            sys.exit(candidate(config, sys.argv[2]))
        if action == "submit":
            print(json.dumps(submit(config)))
        elif action in ("status", "cancel"):
            if config["name"] != sys.argv[2]:
                raise ValueError("wrong gpu1 diagnostic directory")
            print(json.dumps(snapshot(config, json.loads(sys.argv[3]) if action == "cancel" else None)))
