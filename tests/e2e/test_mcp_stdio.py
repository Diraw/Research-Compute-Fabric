"""Real MCP handshake over stdio: spawn ``rcf mcp serve`` and talk to it.

This is the only test that proves the *shipped* server works as an MCP server
(initialize → list_tools → call_tool), rather than just the handler functions
in-process.
"""

from __future__ import annotations

import json
import os
import sys

import pytest
from conftest import make_home, toml_path

mcp = pytest.importorskip("mcp")

from mcp import StdioServerParameters  # noqa: E402
from mcp.client.session import ClientSession  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402

pytestmark = pytest.mark.e2e

PROJECT = """\
[projects.demo]
entrypoint = "{{python}} {{script}} --seed {{seed}}"
output_contract = "env"
script = "compute.py"
paths = {{ "laptop" = "{path}" }}
"""


@pytest.fixture
def home(tmp_path):
    project = tmp_path / "proj"
    project.mkdir()
    (project / "compute.py").write_text("print('ok')\n", encoding="utf-8")
    return make_home(
        tmp_path,
        nodes='[nodes.laptop]\nkind = "local"\n',
        projects=PROJECT.format(path=toml_path(project)),
    )


def test_stdio_server_speaks_mcp(home):
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "rcf.cli.main", "--home", str(home), "mcp", "serve"],
        env={**os.environ, "RCF_HOME": str(home)},
    )

    async def scenario() -> tuple[set[str], dict]:
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                names = {tool.name for tool in tools.tools}
                result = await session.call_tool("compute_list_nodes", {})
                nodes = json.loads(result.content[0].text)
                planned = await session.call_tool(
                    "compute_plan_run", {"project_id": "demo", "params": {"seed": 5}}
                )
                plan = json.loads(planned.content[0].text)
                return names, nodes, plan

    import anyio

    names, nodes, plan = anyio.run(scenario)
    assert "compute_plan_run" in names
    assert "compute_submit_run" in names
    assert nodes["ok"] is True
    assert nodes["data"][0]["id"] == "laptop"
    # The params schema (a str|int|float|bool|None union) must survive the wire.
    assert plan["ok"] is True, plan
    assert plan["data"]["command"]["argv"][-2:] == ["--seed", "5"]


def test_two_stdio_clients_and_cli_share_one_dispatch(home):
    import asyncio
    import time

    from rcf.core.runner import SubprocessRunner
    from rcf.service import RcfService

    project = home.parent / "proj"
    (project / "compute.py").write_text(
        "import pathlib,os\n"
        "with open('dispatches', 'a') as out: out.write('once\\n')\n"
        "pathlib.Path(os.environ['RCF_OUTPUT_DIR']).mkdir(parents=True, exist_ok=True)\n"
        "(pathlib.Path(os.environ['RCF_OUTPUT_DIR']) / 'ok').write_text('yes')\n", encoding="utf-8")
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "rcf.cli.main", "--home", str(home), "mcp", "serve"],
        env={**os.environ, "RCF_HOME": str(home)},
    )

    async def scenario():
        async with stdio_client(params) as one, stdio_client(params) as two:
            async with ClientSession(*one) as first, ClientSession(*two) as second:
                await asyncio.gather(first.initialize(), second.initialize())
                reply = await first.call_tool("compute_plan_run", {"project_id": "demo", "params": {"seed": 1}})
                plan = json.loads(reply.content[0].text)["data"]
                assert not [c for c in plan["checks"] if c["status"] == "fail"]
                args = {"plan_id": plan["plan_id"], "confirm": True}
                # Synchronize after CLI imports, so interpreter startup time
                # does not serialize all three submissions.
                cli = """
import sys,time,pathlib
from rcf.cli.main import app
root = pathlib.Path(sys.argv[2])
(root / 'ready').touch()
for _ in range(500):
    if (root / 'go').is_file():
        app()
        break
    time.sleep(0.02)
"""
                proc = asyncio.create_task(asyncio.to_thread(
                    SubprocessRunner().run, [sys.executable, "-c", cli, "--home", str(home), "--json",
                                             "run", "submit", plan["plan_id"], "--yes"], timeout=30))
                deadline = time.monotonic() + 15
                while not (home / "ready").exists() and time.monotonic() < deadline and not proc.done():
                    await asyncio.sleep(0.02)
                (home / "go").touch()
                a, b, result = await asyncio.gather(
                    first.call_tool("compute_submit_run", args), second.call_tool("compute_submit_run", args), proc)
                assert result.ok, result.stdout + result.stderr
                assert json.loads(result.stdout)["run_id"] == plan["run_id"]
                for reply in (a, b):
                    payload = json.loads(reply.content[0].text)
                    assert payload["ok"] and payload["data"]["run_id"] == plan["run_id"], payload
                return plan["run_id"]

    run_id = asyncio.run(scenario())
    service = RcfService(home=home)
    try:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not service.runs.refresh(run_id).state.terminal:
            time.sleep(0.05)
        assert service.runs.get(run_id).state.value == "succeeded", service.get_logs(run_id)
        assert (project / "dispatches").read_text().splitlines() == ["once"]
        assert len(service.list_runs()) == 1
        assert not service.store.active_leases()
    finally:
        service.close()
