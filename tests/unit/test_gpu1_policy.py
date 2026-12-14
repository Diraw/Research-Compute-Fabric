"""Guard policy, CUDA driver checks and ambiguous receipts."""

import ctypes
import uuid

import pytest

from rcf.core.models import (
    Gpu1Guard,
    JobHandle,
    NodeSpec,
    PlannedCommand,
    ResourceRequirements,
    RunState,
)
from rcf.executors import gpu1_remote
from rcf.executors.gpu1 import guard_check, reconcile, recovery_info

BAD = "GPU-bd17870f-8f01-9f88-1b77-98947b9ae960"
GOOD = "GPU-12345678-1234-1234-1234-123456789abc"


def node():
    return NodeSpec(
        id="lab-hpc",
        kind="slurm",
        ssh_alias="mock",
        slurm={"gpu1_guard": {"mode": "race", "denied_uuids": [BAD]}},
    )


def test_default_off_and_scope():
    assert Gpu1Guard().mode == "off"
    assert not ResourceRequirements().gpu1_guard
    with pytest.raises(ValueError):
        Gpu1Guard(mode="race")
    with pytest.raises(ValueError):
        Gpu1Guard(mode="race", denied_uuids=["GPU-bd"])
    target = node()
    req = ResourceRequirements(gpus=1, gpu1_guard=True, time_minutes=2)
    cmd = PlannedCommand(argv=["test"], workdir="/tmp")
    assert not guard_check(target, req, "gpu", cmd).blocking
    assert guard_check(target, req, "gpu2", cmd).blocking
    assert guard_check(target.model_copy(update={"id": "other"}), req, "gpu", cmd).blocking
    for update in ({"gpus": 0}, {"gpus": 2}, {"allow_shared_gpu": True}, {"time_minutes": None}):
        assert guard_check(target, req.model_copy(update=update), "gpu", cmd).blocking
    cmd.env["CUDA_VISIBLE_DEVICES"] = "0"
    assert guard_check(target, req, "gpu", cmd).blocking
    cmd.env.clear()
    target.slurm.gpu1_guard.mode = "off"
    assert guard_check(target, req, "gpu", cmd).blocking


@pytest.mark.parametrize("count,rc", [(0, 0), (2, 0), (1, 3), (1, 0)])
def test_actual_driver_ordinal_is_resolved_to_uuid(monkeypatch, count, rc):
    class Driver:
        def cuInit(self, flags):
            return 0

        def cuDeviceGetCount(self, ref):
            ref._obj.value = count
            return 0

        def cuDeviceGet(self, ref, ordinal):
            assert ordinal == 0
            ref._obj.value = 7
            return 0

        def cuDeviceGetUuid(self, raw, device):
            assert device.value == 7
            raw.raw = uuid.UUID(BAD[4:]).bytes
            return rc

    monkeypatch.setattr(ctypes, "CDLL", lambda lib: Driver())
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "0")
    if count != 1 or rc:
        with pytest.raises((ValueError, RuntimeError)):
            gpu1_remote.cuda_uuid()
    else:
        assert gpu1_remote.cuda_uuid() == BAD
        monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "MIG-...")
        with pytest.raises(ValueError):
            gpu1_remote.cuda_uuid()


def test_no_reentry_even_for_same_id(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert gpu1_remote.decide(winner="101")
    assert not gpu1_remote.decide(winner="101")
    assert not gpu1_remote.decide(reason="timeout")
    assert gpu1_remote.read("decision") == {"winner": "101"}


@pytest.mark.parametrize("raw", ["", "COMPLETED|bad", "COMPLETED|0:0", "CANCELLED|0:0"])
def test_no_success_before_both_allocations_exit(raw):
    handle = JobHandle(kind="slurm", node_id="lab-hpc", extra=recovery_info(node(), "test"))
    data = {
        "journal": {"jobs": {"a": {"id": "101"}, "b": {"id": "102"}}, "armed": True},
        "decision": {"winner": "101", "uuid": GOOD},
        "stop": False,
        "slots": {
            "a": {"probe": {"id": "101", "reason": "verified", "uuid": GOOD}, "cancel": None},
            "b": {"probe": {"id": "102", "reason": "probing"}, "cancel": {"result": 0}},
        },
        "sacct": f"101|COMPLETED|0:0|test-a\n102|{raw}|test-b",
        "squeue": "102|COMPLETING|test-b|gpu1",
    }
    assert not reconcile(handle, data).state.terminal
    data["squeue"] = ""
    status = reconcile(handle, data)
    if raw == "CANCELLED|0:0":
        assert status.state == RunState.SUCCEEDED
        assert handle.extra["gpu1_guard"]["candidates"]["b"]["reason"] == "probe_interrupted: CANCELLED"
    else:
        assert status.state == RunState.UNKNOWN
    data["journal"]["jobs"]["a"]["id"] = "555"
    assert reconcile(handle, data).state == RunState.UNKNOWN
