"""Guard: the MCP server's `mcp` dependency must stay below 2.0.

⚠⚠ THE INCIDENT THIS EXISTS TO PREVENT, 2026-08-18. `api/Dockerfile.mcp` ran a
bare `pip install mcp`. The package released 2.0.0, which REMOVED
`mcp.server.fastmcp` — imported twice by mcp_server.py — and the next full
rebuild picked it up. `databook-mcp` crash-looped **961 times** from 00:53Z and
`api.databook.nyc/mcp`, a published product surface with 40 tools, served **502
for ~16.5 hours**.

⚠ NOTHING ALERTED, for two compounding reasons worth remembering:
  * the container has `restart: unless-stopped`, so it is perpetually "Restarting"
    rather than "Exited" — a crash loop reads as liveness to anything watching
    container state;
  * `MCP Tool Audit (prod)`, the CI job written to call all 40 tools and fail on
    any exception, is gated `if: github.event_name == 'workflow_dispatch'`. The
    guard for exactly this defect had never run on its own.

An unpinned dependency in a Dockerfile that rebuilds from PyPI is a scheduled
outage with no date on it.
"""
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
DOCKERFILE = os.path.join(ROOT, 'api/Dockerfile.mcp')
PINS = os.path.join(ROOT, 'api/mcp-dependencies')
MCP_SERVER = os.path.join(ROOT, 'api/mcp_server.py')
PIN = re.compile(r'^[A-Za-z0-9._-]+(\[[A-Za-z0-9,._-]+\])?==[A-Za-z0-9.+!_-]+$')

# ⚠ 2026-09-30: the six version RANGES that followed the incident still drifted (a
# fresh build resolved 17 packages newer than prod's MCP container), so every
# package is now pinned exactly in `mcp-dependencies`, from prod's `pip freeze`.
# These guards read that file; the Dockerfile must install from it and nothing else.


def _read(path):
    with io.open(path, encoding='utf-8') as fh:
        return fh.read()


def _pins():
    """`name==version` lines of mcp-dependencies, comments stripped (the header
    names `mcp` and `2.0`; prose is not a pin)."""
    return [l.strip() for l in _read(PINS).splitlines()
            if l.strip() and not l.lstrip().startswith('#')]


def _code(path):
    return '\n'.join(l for l in _read(path).splitlines() if not l.lstrip().startswith('#'))


def test_the_mcp_package_is_pinned_below_2():
    """2.x removed `mcp.server.fastmcp`; the code imports it."""
    mcp = [l for l in _pins() if re.split(r'[\[=]', l, maxsplit=1)[0].lower() == 'mcp']
    assert mcp, "the mcp requirement vanished from mcp-dependencies"
    assert PIN.match(mcp[0]), (
        "`mcp` is not pinned exactly again. It released 2.0.0, which removed "
        "mcp.server.fastmcp, and the next rebuild took the MCP server down for "
        "16.5 hours.")
    assert int(mcp[0].split('==')[1].split('.')[0]) < 2, (
        f"`mcp` is pinned as '{mcp[0]}' — 2.x does not provide mcp.server.fastmcp")


def test_every_mcp_package_is_pinned_exactly():
    pins = _pins()
    loose = [l for l in pins if not PIN.match(l)]
    assert not loose, f'unpinned or range-pinned MCP dependencies: {loose}'
    names = [re.split(r'[\[=]', l, maxsplit=1)[0].lower().replace('_', '-') for l in pins]
    assert len(names) == len(set(names)), 'a package is listed twice'


def test_the_image_installs_only_from_the_pin_file():
    code = _code(DOCKERFILE)
    assert 'COPY mcp-dependencies ./mcp-dependencies' in code
    installs = [l.strip() for l in code.splitlines() if 'pip install' in l]
    assert installs == ['RUN uv pip install --system --no-cache --compile-bytecode -r mcp-dependencies'], installs


def test_the_imports_that_2x_removed_are_still_the_ones_we_depend_on():
    """Pins WHY the bound exists. If mcp_server.py ever stops importing
    fastmcp, this guard's reason is gone and someone should re-decide the bound
    rather than cargo-culting it."""
    src = _read(MCP_SERVER)
    assert 'from mcp.server.fastmcp import FastMCP' in src, (
        "mcp_server.py no longer imports FastMCP — the <2 bound may no longer be "
        "needed; re-decide it rather than leaving it unexplained")
    assert 'from mcp.server.fastmcp.server import' in src, \
        "mcp_server.py no longer imports from mcp.server.fastmcp.server"


def test_the_guard_can_see_the_real_pins():
    """⚠ ASSERT THE SCANNER WORKS. A reader that finds nothing passes every other
    test here vacuously: the full freeze is dozens of packages and names the
    server's own direct dependencies."""
    names = {re.split(r'[\[=]', l, maxsplit=1)[0].lower() for l in _pins()}
    assert len(names) > 30, f"only {len(names)} pins read: {sorted(names)}"
    assert {'mcp', 'asyncpg', 'starlette', 'uvicorn', 'aiohttp', 'cachetools'} <= names
