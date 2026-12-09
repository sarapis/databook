"""The procurement guide for AI agents (owner, 2026-10-18).

One text, api/seed/agent-guide-procurement.md, offered two ways: by the MCP server as
resource://databook/procurement-guide, and by the app at /procurement/data-sources.md from a
byte-identical copy. It names tools and endpoints, so it is checked against the code: a renamed
tool or a removed route fails here rather than leaving agents a guide that no longer works.
"""
import ast
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
GUIDE = os.path.join(ROOT, 'api', 'seed', 'agent-guide-procurement.md')
APP_COPY = os.path.join(ROOT, 'app', 'resources', 'data', 'agent-guide-procurement.md')


def _read(*p):
    return io.open(os.path.join(ROOT, *p), encoding='utf-8').read()


def _guide():
    return io.open(GUIDE, encoding='utf-8').read()


def _mcp_tools():
    tree = ast.parse(_read('api', 'mcp_server.py'))
    return {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            and any(ast.unparse(d).startswith('mcp.tool') for d in n.decorator_list)}


def test_the_app_serves_the_same_bytes_the_mcp_server_does():
    with open(GUIDE, 'rb') as a, open(APP_COPY, 'rb') as b:
        assert a.read() == b.read(), 'copy api/seed/agent-guide-procurement.md to app/resources/data/'


def test_every_tool_the_guide_names_exists():
    named = set(re.findall(r'`([a-z_]+)\(', _guide()))
    assert len(named) >= 20, named
    missing = named - _mcp_tools()
    assert not missing, f'the guide names tools the MCP server does not have: {sorted(missing)}'


def test_every_endpoint_the_guide_names_is_a_route():
    # Every router's own prefix, so an endpoint is found in whichever router serves it
    # (oce.py, licenses.py, review_priority.py ...), the longest prefix first.
    import glob
    routers = []
    for f in glob.glob(os.path.join(ROOT, 'api', 'routers', '*.py')):
        src = open(f, encoding='utf-8').read()
        m = re.search(r'APIRouter\(\s*prefix="([^"]*)"', src)
        if m:
            routes = [re.sub(r'\{[^}]+\}', '{', r) for r in re.findall(r'@router\.get\("([^"]*)"', src)]
            routers.append((m.group(1), routes))
    routers.sort(key=lambda r: -len(r[0]))
    for path in sorted(set(re.findall(r'`GET (/oce/[^`?\s]+)', _guide()))):
        pattern = re.sub(r'\{[^}]+\}', '{', path)
        found = any(pattern.startswith(prefix) and (pattern[len(prefix):] in routes)
                    for prefix, routes in routers if prefix)
        assert found, f'{path} is not a route'


def test_the_rules_that_prevent_wrong_answers_are_stated():
    g = ' '.join(_guide().split())          # line wrapping is not content
    for must in ('Never compute a figure yourself', 'never added, never renamed', 'registered amount',
                 '"Not tracked" is unknown, never zero', 'July 1 to June 30', 'technology** master agreements only',
                 'never part of paid', 'a name is shared, say so and ask which supplier is meant'):
        assert must in g, must
    assert 'authorized limit' not in g.lower(), 'the former name is not used'


def test_the_mcp_server_offers_it_and_points_agents_to_it():
    src = _read('api', 'mcp_server.py')
    assert '@mcp.resource("resource://databook/procurement-guide", mime_type="text/markdown")' in src
    assert 'os.path.join(os.path.dirname(os.path.abspath(__file__)), "seed", "agent-guide-procurement.md")' in src
    # The server's instructions (MCP_INSTRUCTIONS, sent at initialize) route money questions to it.
    start = src.index('MCP_INSTRUCTIONS = """')
    assert 'read resource://databook/procurement-guide first' in src[start:src.index('"""', start + 30)]
    assert 'instructions=MCP_INSTRUCTIONS' in src[src.index('mcp = FastMCP('):][:300]
    assert 'COPY seed/ ./seed/' in _read('api', 'Dockerfile.mcp'), 'the MCP image must carry the guide'


def test_the_app_serves_it_and_the_human_page_and_llms_txt_point_to_it():
    web = _read('app', 'routes', 'web.php')
    assert "Route::get('/procurement/data-sources.md', [ProcurementController::class, 'dataSourcesForAgents'])" in web
    ctl = _read('app', 'app', 'Http', 'Controllers', 'ProcurementController.php')
    assert "file_get_contents(resource_path('data/agent-guide-procurement.md'))" in ctl
    assert "'text/markdown; charset=utf-8'" in ctl
    page = _read('app', 'resources', 'views', 'procurement', 'data_sources.blade.php')
    assert '<link rel="alternate" type="text/markdown" href="{{ route(\'procurement.datasources.agents\') }}"' in page
    llms = _read('app', 'public', 'llms.txt')
    endpoint = re.search(r"ENDPOINT = '([^']+)'", _read('app', 'app', 'Http', 'Controllers', 'AiTools.php')).group(1)
    assert endpoint in llms and endpoint in _guide(), 'the MCP address is the one the app gives people'
    assert 'https://databook.nyc/procurement/data-sources.md' in llms


def test_every_tool_and_title_tab_llms_txt_names_exists():
    """llms.txt's civil-service section (SEO review 2026-12-01: Jobs is 55% of readers' time and
    llms.txt named none of it) names MCP tools and the title page's tabs: each must exist."""
    llms = _read('app', 'public', 'llms.txt').split('## Civil-service jobs')[1].split('\n## ')[0]
    assert 'https://databook.nyc/t/{title code}/overview' in llms
    named = set(re.findall(r'`([a-z_]+)`', llms))
    assert {'find_titles', 'get_title_profile', 'get_exams', 'search_jobs'} <= named, named
    missing = named - _mcp_tools()
    assert not missing, f'llms.txt names tools the MCP server does not have: {sorted(missing)}'
    menu = re.search(r'public \$menu = \[(.*?)\];', _read('app', 'app', 'Custom', 'TitlesDatasets.php'), re.S).group(1)
    tabs = set(re.findall(r"'([a-z]+)'", menu))
    section = re.search(r'Its tabs, plain HTML:(.*?)\. Every title', llms, re.S).group(1)
    for tab in re.findall(r'/([a-z]+)', section):
        assert tab in tabs, f'/t/{{code}}/{tab} is not a title tab (TitlesDatasets::$menu)'
