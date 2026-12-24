"""The metocean MCP server binds to loopback only.

NGINX terminates TLS and proxies the public path to http://127.0.0.1:8765 on the same host, so
nothing needs the MCP port on any other interface. These tests pin the bind in the two places
it is decided: the `--host` default in `main()` and the explicit launcher arguments.
"""

import importlib.util
import re
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "mcp" / "metocean_mcp_server.py"
ECOSYSTEM = ROOT / "mcp" / "ecosystem.config.js"
SIMU = ROOT / "conf" / "simu.sh"
LOOPBACK = "127.0.0.1"


def _install_fastmcp_stub(monkeypatch):
    """Provide the three fastmcp names the module imports, when fastmcp is not installed.

    Only `main()`'s argument handling is under test; the stub records nothing else.
    """
    pkg = types.ModuleType("fastmcp")
    exceptions = types.ModuleType("fastmcp.exceptions")
    server = types.ModuleType("fastmcp.server")
    tools = types.ModuleType("fastmcp.tools")

    class ToolError(Exception):
        pass

    class NotFoundError(Exception):
        pass

    class FastMCP:
        def __init__(self, *args, **kwargs):
            self.tools = []

        def add_tool(self, tool):
            self.tools.append(tool)

        def run(self, **kwargs):  # replaced per test
            raise AssertionError("run() must be patched in tests")

    class Tool:
        @classmethod
        def from_function(cls, fn, **kwargs):
            return (fn, kwargs)

    exceptions.ToolError = ToolError
    exceptions.NotFoundError = NotFoundError
    server.FastMCP = FastMCP
    tools.Tool = Tool
    for name, mod in {
        "fastmcp": pkg,
        "fastmcp.exceptions": exceptions,
        "fastmcp.server": server,
        "fastmcp.tools": tools,
    }.items():
        monkeypatch.setitem(sys.modules, name, mod)


@pytest.fixture
def server_module(monkeypatch):
    if importlib.util.find_spec("fastmcp") is None:
        _install_fastmcp_stub(monkeypatch)
    spec = importlib.util.spec_from_file_location("metocean_mcp_server_under_test", SERVER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    yield module
    module.http_client.close()


@pytest.fixture
def recorded_run(server_module, monkeypatch):
    calls = []
    monkeypatch.setattr(server_module.app, "run", lambda **kwargs: calls.append(kwargs))
    return calls


def test_default_http_bind_is_loopback(server_module, recorded_run):
    server_module.main([])
    assert recorded_run == [
        {"transport": "http", "host": LOOPBACK, "port": 8765, "path": "/mcp/metocean"}
    ]


def test_explicit_host_is_still_passed_through(server_module, recorded_run):
    server_module.main(["--host", "::1"])
    assert recorded_run[0]["host"] == "::1"


def test_stdio_transport_takes_no_bind(server_module, recorded_run):
    server_module.main(["--transport", "stdio"])
    assert recorded_run == [{"transport": "stdio"}]


def _host_arg(command: str) -> str:
    match = re.search(r"--host\s+(\S+)", command)
    assert match, f"no --host in: {command}"
    return match.group(1)


def test_pm2_ecosystem_binds_loopback():
    text = ECOSYSTEM.read_text()
    args = re.search(r'^\s*args:\s*"([^"]*)"', text, re.M)
    assert args, "ecosystem.config.js has no active args line"
    assert _host_arg(args.group(1)) == LOOPBACK
    assert "0.0.0.0" not in text


def test_simu_launch_binds_loopback():
    text = SIMU.read_text()
    launches = [line for line in text.splitlines() if "metocean_mcp_server.py" in line]
    assert launches, "simu.sh has no MCP launch line"
    assert all(_host_arg(line) == LOOPBACK for line in launches)
    assert "0.0.0.0" not in text
