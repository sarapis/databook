"""The MCP tools follow the same data rules as the website (audit, 2026-10-02).

An agent quotes what a tool returns as fact, so a tool that counts amendments as
contracts, adds a master agreement's registered amount to committed money, or sums
twelve years of the Civil List as "positions" produces confident wrong answers.
Measured before the fix on the local stack: ACCENTURE LLP "21 contracts,
$170.4M awarded" is 14 contracts, $67.5M committed plus $122.8M of master limits;
OTI "1,381 contracts, $6.78B" is 1,015 contracts, $4.35B committed plus $3.04B
of limits; `get_contract_stats(fiscal_year=2025)` returned every year. On prod,
"Total Positions" for police officers read 284,886 where the 2025 list has 23,234.
"""

import importlib.util
import os
import re

HERE = os.path.dirname(__file__)
API = os.path.realpath(os.path.join(HERE, '..'))


def _load(name):
    spec = importlib.util.spec_from_file_location(f'_mcp_rules_{name}', os.path.join(API, 'modules', f'{name}.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


MCP = open(os.path.join(API, 'mcp_server.py'), encoding='utf-8').read()
OCE = open(os.path.join(API, 'routers', 'oce.py'), encoding='utf-8').read()
GRAIN = _load('contractgrain')


def _tools():
    """{tool name: its source}, every @mcp.tool function in the server."""
    out = {}
    for m in re.finditer(r'@mcp\.tool\([^)]*\)\s*\n@log_tool_call\s*\nasync def (\w+)\(', MCP):
        nxt = MCP.find('\n@mcp.tool(', m.end())
        out[m.group(1)] = MCP[m.start():nxt if nxt > 0 else len(MCP)]
    return out


TOOLS = _tools()


def test_the_tool_list_is_the_one_the_rest_of_the_suite_pins():
    assert len(TOOLS) == 78, sorted(TOOLS)   # +search_city_news (City newsrooms, 2026-12-08); +get_agency_leadership, +list_project_sites, +read_project_site (2026-12-02); +get_district_profile, +get_district_data, +get_city_revenue, +get_mwbe_spending (2026-12-02); +find_building, +get_building, +get_owner, +get_flood_resilience_projects, +get_public_safety, +get_housing_development (buildings, owners & maps, 2026-12-02); +about_databook (Help, 2026-11-24); +get_exams (2026-10-28); +get_title_profile, +find_titles (2026-10-21); +get_opportunities (2026-10-21); +file_answer (2026-10-07); +get_review_questions, +submit_contract_review (review route, PR 7); +get_spending, +get_agency_procurement (P2.1/P2.2); +get_agency_workforce, +get_provisionals (2026-10-19)


def test_the_contract_key_is_the_websites_key():
    m = re.search(r'^_CONTRACT_KEY = "([^"]+)"', OCE, re.M)
    assert m, 'oce.py no longer names its contract key'
    assert GRAIN.KEY == m.group(1), 'MCP and the website must dedupe amendments on one key'
    assert 'ctid' in GRAIN.KEY and 'coalesce(contract_id' in GRAIN.KEY, 'contract_id alone collapses NULL-id rows'


def test_the_value_is_the_derived_money_rule_computed_exactly():
    ds = _load('digitalscope')
    # real -> numeric rounds each value to 6 significant digits; real -> float8 is exact
    assert GRAIN.VALUE.endswith('::float8::numeric'), 'a float32 `real` must widen to float8 before numeric'
    assert GRAIN.VALUE[:-len('::float8::numeric')] == ds.value_sql('derived', 'x').replace('x.', '')


def test_the_survivor_is_the_contracts_current_row():
    sql = GRAIN.current_sql()
    assert f'DISTINCT ON ({GRAIN.KEY})' in sql
    assert re.search(r'ORDER BY .*current_amount DESC NULLS LAST, award_amount DESC NULLS LAST', sql)


def test_no_tool_reads_contracts_except_through_the_grain():
    """Every read of `contracts` goes through contractgrain.current_sql, except the
    overview's distinct counts (ROWS on purpose) and the agency resolver's list of
    published names. get_contract_details reads its page's endpoint since P1.1."""
    # The agency resolver reads the published agency STRINGS only (no count, no money),
    # to match a term against them (P1.1, 2026-10-08).
    allowed = {"SELECT DISTINCT agency FROM contracts WHERE agency IS NOT NULL AND trim(agency) <> ''"}
    overview = TOOLS['get_database_overview']
    hits = [ln for ln in MCP.splitlines() if re.search(r'\bFROM\s+contracts\b', ln)]
    # the overview's distinct counts (registered / in approval) count ROWS on purpose
    bad = [h for h in hits if not any(a in h for a in allowed) and h not in overview]
    assert hits, 'non-vacuity: the allowed reads exist'
    assert not bad, f'a raw read of contracts: {bad}'


def test_no_tool_aggregates_or_ranks_on_award_amount():
    # display only: a contract's own award, or the api's served "awarded" figure
    # on a technology contract (the Contracts page's column)
    sql_uses = [ln.strip() for ln in MCP.splitlines()
                if 'award_amount' in ln and not ln.strip().startswith('#')
                and "contract.get('award_amount')" not in ln
                and "_ds_m(r.get('award_amount'))" not in ln]
    assert not sql_uses, f'award_amount used outside display: {sql_uses}'


def test_every_tool_on_the_grain_labels_master_agreements():
    # get_vendor_profile and get_contract_details left this list 2026-10-08 (P1.1): they read
    # their pages' own endpoints; test_mcp_vendor_identity.py and test_mcp_procurement_pages.py
    # run them.
    users = {n: src for n, src in TOOLS.items() if 'contractgrain.current_sql' in src}
    assert {'search_contracts',
            'get_contract_stats', 'get_solicitation_details'} <= set(users)
    # get_hearing_briefing left 2026-10-12 the same way (/oce/agency/procurement).
    assert 'get_hearing_briefing' not in users
    for name, src in users.items():
        assert 'contractkind.' in src, f'{name} reads contract values but never tells a limit from spend'


def test_committed_money_and_limits_are_never_summed_together():
    assert 'is not in the committed value' in TOOLS['get_contract_stats'].lower()
    # get_vendor_profile: test_the_profile_reads_its_pages_endpoint_and_states_each_kind_apart
    stats = TOOLS['get_contract_stats']
    assert 'sum(v) FILTER (WHERE NOT m AND NOT u) AS committed' in stats
    assert 'sum(v) FILTER (WHERE m AND NOT u) AS limits' in stats


def test_the_fiscal_year_argument_is_applied():
    src = TOOLS['get_contract_stats']
    assert re.search(r'if fiscal_year:\s*\n\s*start = contractterm\.sql_date\("c\.start_date"\)', src)
    assert 'make_date(' in src


def test_agencies_are_merged_before_they_are_ranked():
    assert 'agencyalias.group_by_org(' in TOOLS['get_contract_stats']


def test_a_shared_vendor_name_is_disclosed():
    # Run, not read: test_mcp_vendor_identity.py (a shared name returns its suppliers,
    # never a profile; a profile under a shared name warns). Here: the tools use the helper.
    for name in ('get_vendor_profile', 'search_vendors', 'search_contracts'):
        assert '_vendor_name_ids(' in TOOLS[name], f'{name} does not check whether a name is shared'


def test_the_overview_labels_row_grains_not_headcounts():
    src = TOOLS['get_database_overview']
    assert '"Civil service employees"' not in src and '"Procurement contracts"' not in src
    assert 'one per amendment' in src and 'not a headcount' in src
    assert 'count(DISTINCT {contractgrain.KEY})' in src


def test_every_civil_list_query_says_or_scopes_its_calendar_year():
    """Per QUERY, not per tool: one unscoped query beside a scoped one is the bug."""
    queries = [q for q in re.findall(r'"""(.*?)"""', MCP, re.S) if re.search(r'\bFROM\s+civillist\b', q)]
    # 2 since 2026-10-21: get_title_positions' year and count queries moved to title_summary
    # (build_title_rollups, which scopes the Civil List by CALENDAR YEAR: test_title_rollups.py).
    assert len(queries) >= 2, f'non-vacuity: {len(queries)} Civil List queries found'
    for q in queries:
        assert '"CALENDAR YEAR"' in q, f'a Civil List query blends all twelve years: {q.strip()[:120]}'
