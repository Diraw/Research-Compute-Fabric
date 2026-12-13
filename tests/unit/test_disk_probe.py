"""POSIX disk diagnostics through the offline SSH transport."""

from __future__ import annotations

import pytest
from conftest import make_home, ssh_node

from rcf.core.config import Config
from rcf.core.models import DiskInfo, ProbeStatus
from rcf.core.nodeops import NodeOps
from rcf.core.runner import ScriptedRunner, ok
from rcf.resources import selftest
from rcf.resources.inspector import ResourceInspector

HEADER = "文件系统 1024的块 已用 可用 容量 挂载点\n"
ROOT = "/dev/sda1 1966788624 42968084 1823839384 3% /\n"
FULL = "/dev/sdb1 9000000 9000000 0 100% /scratch\n"


@pytest.mark.parametrize(
    "rows,status,detail,capacity",
    [
        (HEADER + ROOT, ProbeStatus.OK, "1739.3 GiB", "1739.3 GiB free"),
        (HEADER, ProbeStatus.WARN, "no usable output", "free space unknown"),
        ("", ProbeStatus.WARN, "no usable output", "free space unknown"),
        (HEADER + ROOT + FULL, ProbeStatus.WARN, "0.0 GiB", "0.0 GiB free"),
    ],
)
def test_disk_probe_and_capacity(tmp_path, rows, status, detail, capacity):
    node = ssh_node()
    runner = ScriptedRunner().expect(ok(f"@@df\n{rows}@@end\n"))
    inspector = ResourceInspector(Config.load(make_home(tmp_path)), runner)
    snapshot = inspector.inspect(node, refresh=True)
    assert 'LC_ALL=C df -Pk "$HOME" /tmp' in runner.inputs[0]
    disk = next(check for check in snapshot.checks if check.name == "disk")
    assert disk.status == status
    assert detail in disk.detail

    # Earlier snapshots may still contain rows with missing availability.
    snapshot.disks.append(DiskInfo(path="/unknown"))
    checks = inspector.resource_checks(
        node, snapshot, cpus=None, memory_gb=None, gpus=0, gpu_memory_gb=None, disk_kb=1024**2
    )
    check = next(c for c in checks if c.name == "disk_capacity")
    assert check.status == status
    assert check.detail == f"{capacity}, 1.0 GiB requested"


def test_path_probes_use_c_locale():
    runner = ScriptedRunner().expect(ok(FULL))
    assert NodeOps(runner).disk_avail_kb(ssh_node(), "/scratch") == 0
    assert "LC_ALL=C df -Pk" in runner.inputs[0]
    script = selftest.build_script(work_root="/scratch", token="fixture", has_scheduler=False)
    assert 'LC_ALL=C df -Pk "$dir"' in script
