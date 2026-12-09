"""CI runs every MCP test: the api job installs the MCP server's pins and sets REQUIRE_MCP=1.

WHY IT EXISTS. The api job had no `mcp` package, so each MCP test file skipped there
(an `importorskip` of `mcp`), and the agent step re-ran them from a HAND-WRITTEN
file list with REQUIRE_MCP=1. Nothing checked the list. Measured on main 055f6e4d
(2026-10-19): CI collected 3,777 api tests against 3,966 locally, and 118 tests in
8 files ran nowhere: test_mcp_legislation_tools (49), test_mcp_council_events (21),
test_mcp_notices_tools (10) and test_mcp_hearing_tools (8) skipped whole, and
test_mcp_org_tools (14), test_mcp_capital (8), test_mcp_capital_ties_and_plan (4)
and test_mcp_org_search (4) skipped the tests that call the server. All 118 pass.

So there is no list to forget: the api job runs all of `tests/` with the `mcp`
package present, and REQUIRE_MCP makes a missing package a failure, never a skip.
"""
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
CI = os.path.join(ROOT, '.github', 'workflows', 'ci.yml')
TEST_DIRS = [os.path.join(ROOT, 'api', 'tests'), os.path.join(ROOT, 'agent', 'tests')]

GATE = re.compile(r"""if os\.environ\.get\(['"]REQUIRE_MCP['"]\) != ['"]1['"]:""")
SKIP = re.compile(r"""pytest\.importorskip\(['"]mcp['"]""")


def _ci():
    with open(CI, encoding='utf-8') as fh:
        return fh.read()


def _api_job():
    src = _ci()
    start = src.index('\n  api-tests:')
    end = src.index('\n  integration-smoke:', start)
    return src[start:end]


def test_the_api_job_installs_the_mcp_servers_pins():
    job = _api_job()
    assert re.search(r'pip install [^\n]*-r mcp-dependencies', job), (
        "the api job must install mcp-dependencies, or every MCP test skips there")


def test_the_api_job_runs_all_of_tests_with_require_mcp():
    job = _api_job()
    assert re.search(r'run: REQUIRE_MCP=1 python -m pytest tests/ ', job), (
        "the api job's pytest must run all of tests/ with REQUIRE_MCP=1, so a missing "
        "`mcp` fails instead of skipping")


def test_no_step_runs_mcp_tests_from_a_hand_written_list():
    # A list of files is what left 118 tests unrun: whoever added a file forgot the list.
    listed = [f for line in _ci().splitlines() if 'pytest' in line and not line.lstrip().startswith('#')
              for f in re.findall(r'api/tests/test_\w+\.py', line)]
    assert not listed, f"ci.yml names individual api test files again: {listed}"


def test_every_mcp_skip_is_gated_on_require_mcp():
    # REQUIRE_MCP only forces a failure if every importorskip('mcp') sits under the gate.
    ungated = []
    for d in TEST_DIRS:
        for name in sorted(os.listdir(d)):
            if not name.endswith('.py'):
                continue
            with open(os.path.join(d, name), encoding='utf-8') as fh:
                lines = fh.read().splitlines()
            for i, line in enumerate(lines):
                if SKIP.search(line) and not (i and GATE.search(lines[i - 1])):
                    ungated.append(f'{name}:{i + 1}')
    assert not ungated, (
        "write `if os.environ.get('REQUIRE_MCP') != '1':` on the line before each "
        f"pytest.importorskip('mcp'): {ungated}")


def test_the_gate_check_finds_the_skips_it_guards():
    # A scan that matches nothing passes for the wrong reason: prove it sees them.
    found = 0
    for d in TEST_DIRS:
        for name in os.listdir(d):
            if name.endswith('.py'):
                with open(os.path.join(d, name), encoding='utf-8') as fh:
                    found += len(SKIP.findall(fh.read()))
    assert found >= 18, f"expected at least the 18 importorskip('mcp') calls of 2026-10-19, found {found}"
