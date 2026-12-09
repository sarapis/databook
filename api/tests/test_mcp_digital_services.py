"""The Digital Services MCP tools read the website's analysis; they compute none of it.

Before these tools existed, the MCP server answered 1 of 61 questions in the
civic-AI test set (2026-10-02 baseline): its tools saw only the raw City tables,
never the analysis the Digital Services pages publish. Each tool here reads the
SAME api endpoint its page reads, so the two cannot disagree and no rule (which
contracts are technology, review flags, limits vs spend, payments) is written
twice. These tests pin that, and the in-approval rule the same audit found.
"""

import os
import re

HERE = os.path.dirname(__file__)
API = os.path.realpath(os.path.join(HERE, '..'))
MCP = open(os.path.join(API, 'mcp_server.py'), encoding='utf-8').read()
OCE = open(os.path.join(API, 'routers', 'oce.py'), encoding='utf-8').read()

DS_TOOLS = (
    'get_digital_services_overview', 'get_renewal_queue', 'search_technology_contracts',
    'get_agency_digital_profile', 'get_product_families', 'get_product_family', 'get_open_source_alternatives',
    'get_master_agreements', 'get_data_purchases', 'get_technology_vendors',
    'get_web_estate_host', 'get_call_center_lens', 'get_opportunities',
)


def _tool(name):
    m = re.search(r'@mcp\.tool\([^)]*\)\s*\n@log_tool_call\s*\nasync def ' + name + r'\(', MCP)
    assert m, f'{name} is not a registered tool'
    nxt = MCP.find('\n@mcp.tool(', m.end())
    return MCP[m.start():nxt if nxt > 0 else len(MCP)]


def test_every_digital_services_tool_reads_an_api_endpoint():
    for name in DS_TOOLS:
        src = _tool(name)
        paths = re.findall(r'_ds_get\(\s*f?"(/oce/[^"]+)"', src) + re.findall(r'_ds_resolve_org\(', src)
        assert paths, f'{name} reads no Digital Services endpoint'


def test_no_digital_services_tool_queries_the_contract_tables():
    """The analysis is the api's; a tool that SELECTs contracts would be a second
    owner of the technology scope. Only the org register may be read (names)."""
    for name in DS_TOOLS:
        for sql in re.findall(r'(?is)\bSELECT\b.*?\bFROM\s+(\w+)', _tool(name)):
            assert sql == 'wegov_orgs', f'{name} queries {sql} directly'


def test_the_api_is_reached_over_the_internal_network():
    m = re.search(r'DS_API_BASE = os\.getenv\("DATABOOK_API_BASE", "([^"]+)"\)', MCP)
    assert m and m.group(1) == 'http://api:8000', 'never through the public, edge-cached hostname'


def test_the_flag_vocabulary_is_the_queues_own():
    keys = set(re.findall(r"'(\w+)': sum\(1 for e in filtered if '\1' in e\['flag_keys'\]\)", OCE))
    m = re.search(r'DS_FLAGS = \{(.*?)\n\}', MCP, re.S)
    assert keys and m, 'non-vacuity'
    assert set(re.findall(r'"(\w+)":', m.group(1))) == keys


def test_limits_and_committed_money_are_printed_apart_and_never_added():
    for name in ('get_digital_services_overview', 'get_renewal_queue', 'get_agency_digital_profile'):
        src = _tool(name)
        assert re.search(r'not added|never added|never add', src), name
        assert not re.search(r"committed\w*'\)\)?\s*\+\s*\w*\(?[^)]*ceiling", src), f'{name} sums a limit into money'


def test_the_web_estate_host_tool_publishes_no_security_field():
    src = _tool('get_web_estate_host')
    for f in ('has_csp', 'has_hsts', 'has_xfo', "'server'", 'powered_by', "'version'"):
        assert f not in src, f
    assert '"link-only"' in src, 'link-only evidence is excluded, never shown'


def test_rows_still_in_approval_are_never_committed_money():
    """PASSPort assigns contract_id at registration; a row without one is a vehicle
    in approval (2,546 rows, $14.5B), out of every website total. SHI's $1.2B
    citywide IT vehicle read as "$1.2B committed" until 2026-10-02."""
    stats = _tool('get_contract_stats')
    assert 'sum(v) FILTER (WHERE NOT m AND NOT u) AS committed' in stats
    assert 'sum(v) FILTER (WHERE m AND NOT u) AS limits' in stats
    # get_vendor_profile reads the page's endpoint, which splits them (amount_kind):
    # test_mcp_vendor_identity.py::test_the_profile_reads_its_pages_endpoint_and_states_each_kind_apart
    vendor = _tool('get_vendor_profile')
    assert 'c.get("amount_kind") == "committed"' in vendor and '/oce/vendor/' in vendor
    # get_hearing_briefing left 2026-10-12: it reads the agency Procurement tab's endpoint
    # (amount_kind); test_mcp_hearing_tools.py pins that.
    for name in ('search_contracts', 'get_solicitation_details'):
        assert 'contractgrain.REGISTERED' in _tool(name), f'{name} does not tell an approved contract from one in approval'


def test_search_contracts_cites_the_citys_contract_number():
    assert "ident = r.get('contract_id') or f\"EPIN" in _tool('search_contracts')


def test_the_queue_breakdowns_have_one_owner_and_reconcile_by_construction():
    """by_agency / by_vendor are computed in the api over the SAME filtered rows the
    queue summary counts (so they sum to it), merged on org id, limits apart; the
    MCP tool only prints them."""
    helper = open(os.path.join(API, 'modules', 'queuebreakdown.py'), encoding='utf-8').read()
    assert 'contractkind.is_master(' in helper and 'agencyalias.group_by_org(' in helper
    assert 'g["ceiling"] += v' in helper and 'g["committed"] += v' in helper
    assert 'summary.update(await queuebreakdown.breakdowns(filtered, PostgresModelAsync, logger))' in OCE
    q = _tool('get_renewal_queue')
    assert 'q.get("by_agency" if group_by == "agency" else "by_vendor")' in q
    assert not re.search(r'\bfor e in rows\b', q), 'the tool must not re-group rows itself'


def _helpers():
    """The pure formatting helpers, run from their own source (the module is heavy)."""
    import ast
    tree = ast.parse(MCP)
    src = [ast.get_source_segment(MCP, n) for n in tree.body
           if isinstance(n, ast.FunctionDef) and n.name in ('_ds_m', '_ds_paid_split', '_ds_data_split')]
    ns = {}
    exec('\n\n'.join(src), ns)
    return ns


def test_the_tools_print_the_remainder_and_the_share_so_the_chat_never_computes_them():
    """Ask Databook Phase 0 (P08, D03): the expected answers needed a remainder and a
    share no tool printed. A model that computes one has its sentence removed by
    the grounding check, so the TOOL prints them."""
    h = _helpers()
    line = h['_ds_paid_split']({'paid': 3_125_100_000, 'paid_via_masters': 2_173_900_000})
    assert line == ('all years $3,125.1M ($2,173.9M of it through master agreements, '
                    '$951.2M through ordinary contracts)')
    assert h['_ds_paid_split']({'paid': 5e6}) == 'all years $5.0M'
    row = h['_ds_data_split']({'label': 'Geospatial / GIS', 'value': 20.2e6, 'content_value': 4.6e6,
                               'tool_value': 15.7e6})
    assert row == '- Geospatial / GIS: $20.2M in all; purchased data $4.6M, tools $15.7M (23% purchased data)'
    assert '%' not in h['_ds_data_split']({'label': 'x', 'value': 0, 'content_value': 0, 'tool_value': 0})
    assert "_ds_paid_split(money)" in _tool('get_digital_services_overview')
    assert "_ds_data_split(r)" in _tool('get_data_purchases')


def test_no_tool_shows_the_model_the_word_ceiling():
    """The site says REGISTERED AMOUNT, never "ceiling" (test_no_view_shows_a_reader_the_word_ceiling).
    The tools' text is what the chat quotes: one "ceiling" there became "authorized
    ceilings" in the owner's first chat (2026-10-06). Data KEYS may keep the word."""
    import ast
    # ⚠ The ONE exception: the Ask Databook prompt (2026-10-06) carries the chat's own
    # rule FORBIDDING the word (agent/scope.py, verbatim). It may say it there, in that
    # phrase only; nowhere else.
    rule = 'never a "ceiling" or a "cap"'
    rules = re.search(r'ASK_DATABOOK_RULES = """(.*?)"""', MCP, re.S).group(1)
    assert len(re.findall(r'\bceilings?\b', rules.replace(rule, ''), re.I)) == 0, 'the prompt uses the word'
    shown = [n.value for n in ast.walk(ast.parse(MCP))
             if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value != rules
             and re.search(r'\bceilings?\b', n.value, re.I) and not re.fullmatch(r'[a-z_]+', n.value)]
    assert shown == [], shown


def _fmt_helpers():
    import ast
    import urllib.parse
    tree = ast.parse(MCP)
    want = ('_ds_m', '_awarded', '_ds_contract_url', '_ds_vendor_url', '_ds_amount', '_ds_status',
            '_ds_match_totals', '_ds_agency_paid', '_ds_tab_url', 'slugify', '_ds_paid_split')
    src = [ast.get_source_segment(MCP, n) for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in want]
    ns = {'urllib': urllib, 're': re, 'SITE': 'https://databook.nyc'}
    exec('\n\n'.join(src), ns)
    return ns


def test_a_search_states_its_matches_total_with_limits_apart_and_ended_said():
    """Ask Databook's first chat: "how much is Sanitation spending on Microsoft?" got a list."""
    h = _fmt_helpers()
    line = h['_ds_match_totals']({'committed_count': 3, 'committed_ended_count': 3, 'committed_total': 483340.0,
                                   'committed_running_total': 0.0, 'master_count': 1, 'ceiling_total': 9e8})
    assert line.startswith('Total for these matches: $483,340 committed on 3 contracts (3 of them ended')
    assert 'plus $900.0M registered amount on 1 master agreements, not added' in line
    assert h['_ds_amount']({'amount_kind': 'ceiling', 'award_amount': 5e7}) == \
        'registered amount $50.0M (master agreement; not spending)'
    assert h['_ds_amount']({'amount_kind': 'committed', 'award_amount': 100000}) == 'awarded $100,000'
    assert h['_ds_status']({'ended': True}) == 'ended' and h['_ds_status']({}) == ''


def test_rows_link_their_own_contract_and_vendor_pages():
    h = _fmt_helpers()
    assert h['_ds_contract_url']({'contract_id': 'CT1-827-20218801269'}) == \
        'https://databook.nyc/procurement/contract/CT1-827-20218801269'
    assert h['_ds_contract_url']({'ctr_id': '12345'}) == 'https://databook.nyc/procurement/contract/12345'
    assert h['_ds_vendor_url'](1878150) == 'https://databook.nyc/procurement/vendor/1878150'
    assert h['_ds_vendor_url'](None) == ''      # a name that maps to more than one supplier
    for tool in ('search_technology_contracts', 'get_renewal_queue', 'get_agency_digital_profile',
                 'get_master_agreements'):
        assert '_ds_contract_url(r)' in _tool(tool), tool
    assert "_ds_vendor_url(r.get('vendor_id'))" in _tool('get_technology_vendors')


def test_an_agencys_payments_for_a_product_state_the_master_agreement_route():
    """The figure the first chat could not reach: Sanitation's Microsoft spending runs
    through orders under citywide masters (live 2026-10-06: $299,132 in FY2026, all of it)."""
    h = _fmt_helpers()
    line = h['_ds_agency_paid']({'agency': 'DEPARTMENT OF SANITATION', 'org_id': 170010827, 'paid': 1791433.51,
                                  'paid_orders': 1484783.69, 'paid_own': 306649.82, 'paid_last_fy': 299132.4,
                                  'paid_last_fy_orders': 299132.4, 'contracts': 2, 'orders': 11}, 2026)
    assert line == ('- DEPARTMENT OF SANITATION: paid $1.8M all years ($1.5M through orders under master '
                    'agreements, $306,650 on its own contracts); FY2026: $299,132 ($299,132 through master '
                    'agreements); 2 contracts, 11 orders | '
                    'https://databook.nyc/o/170010827-department-of-sanitation/digital')
    assert '/oce/licenses/family/' in _tool('get_product_family')


def test_no_tool_calls_the_technology_masters_citywide():
    """The masters these tools read are the technology universe (the Agreements page), not
    every City master. get_master_agreements said "citywide" until #723; the overview kept
    "Master agreements, citywide" after it, and in the 2026-10-11 chat eval six of seven
    models told readers the 1,165 technology masters were all of the City's (O06)."""
    for name in ('get_digital_services_overview', 'get_master_agreements'):
        src = _tool(name)
        printed = ' '.join(re.findall(r'f?"([^"\n]*)"', src))
        assert not re.search(r'(?i)master agreements,? citywide|citywide master', printed), name
        assert 'Technology master agreements' in src, f'{name} must name the technology universe'


def test_the_tools_state_the_figure_each_question_asks_for():
    """Three misses by DeepSeek V4 Flash in the 2026-10-11 eval, each a tool that left the
    right figure for the model to find elsewhere:
    P01 families paired with every technology vendor (1,011), not the licence vendors (632);
    P03 the queue's 428 licences for "how many licence contracts expire before 2030" (537:
    the queue lists only 9 of the 118 licence masters);
    X05 SurveyMonkey's all-time $738,974 for what is up for renewal ($519,055)."""
    fams = _tool('get_product_families')
    assert "licence vendors" in fams and "ls.get('vendors'" in fams, 'P01'
    assert '_ds_licences_expiring(ls)' in fams, 'P03: the families list states every expiring licence'
    q = _tool('get_renewal_queue')
    assert '_ds_licences_expiring(ls)' in q, 'P03: the queue names the Products-page count'
    assert re.search(r'if not \(agency or flag or expires_year or category\):', q), \
        'a citywide figure is never printed under an agency/flag/year/category slice'
    fam = _tool('get_product_family')
    assert re.search(r'f"- Up for renewal \(expiring before 2030\).*\n.*expiring_committed', fam), 'X05'
    assert "conc.get('top10')" in fams, 'P06: the published top-10 share, never a sum of shares'
    assert 'use get_product_family' in _tool('search_technology_contracts'), \
        'X05: a title search misses contracts; product totals come from the family'
    helper = MCP[MCP.index('def _ds_licences_expiring'):MCP.index('def _queue_tiles')]
    assert "expiring_committed" in helper and "expiring_ceiling" in helper and 'never added' in helper


def test_a_solicitation_with_no_resulting_contract_says_so():
    """Silence read as "unknown": asked whether DHS had hired anyone for its snow-removal
    RFI (07126Y0416, no resulting contract), DeepSeek named the PREVIOUS snow-removal
    contract as the hire (2026-10-11 eval, B27)."""
    m = re.search(r'async def get_solicitation_details\(.*?\n    return details\.strip\(\)', MCP, re.S)
    assert m, 'non-vacuity'
    src = m.group(0)
    assert re.search(r'if not contracts:\s*\n(?:\s*#.*\n)*\s*details \+= \("\\n\*\*Resulting contract:\*\* none on record', src)
    assert 'is not this solicitation' in src, 'an earlier contract for similar work is not its result'


def test_contract_tools_say_whether_a_term_has_ended_by_the_one_rule():
    """B27 (2026-10-11 eval): search_contracts and get_contract_details printed "Status:
    Registered" and the dates, and DeepSeek read Registered as running, naming a contract
    whose term ended 04/30/2026 as DHS's current snow-removal hire."""
    helper = MCP[MCP.index('def _term_state'):MCP.index('def _contract_term_lines')]
    assert 'licensewindow.is_ended(' in helper and 'America/New_York' in helper, 'one rule, New York today'
    assert 'ENDED' in helper and 'not known to have ended' in helper
    sc = MCP[MCP.index('async def search_contracts('):MCP.index('async def get_contract_details(')]
    assert "_term_state(r.get('end_date'))" in sc and 'PASSPort status:' in sc, 'search_contracts'
    terms = MCP[MCP.index('def _contract_term_lines'):]
    terms = terms[:terms.index('\ndef ', 10)]
    assert "_term_state(contract.get('end_date')" in terms, 'get_contract_details'


def test_about_to_award_points_to_the_public_comment_notices():
    """B30 (2026-10-11 eval): asked whether agencies are about to award security-guard
    contracts, DeepSeek listed solicitations with "Responses Received" (not an award stage)
    instead of the City Record's Public Comment on Contract Awards notices."""
    src = open(os.path.join(API, '..', 'agent', 'scope.py'), encoding='utf-8').read()
    rules = ' '.join(src[src.index('PROCUREMENT_RULES = """'):].split('"""')[1].replace('\\\n', ' ').split())
    assert 'Public Comment on Contract Awards' in rules and 'is not an award' in rules
    assert 'Public Comment on Contract Awards' in MCP[MCP.index('_PROCUREMENT_RULES = """'):][:6000], 'MCP prompt too'
    for name in ('search_solicitations', 'search_notices'):
        n = MCP.index(f'async def {name}(')
        assert 'Public Comment on' in MCP[n:n + 1500], name


def test_a_shared_vendor_name_leads_and_labels_every_total_as_the_names():
    """B15 (2026-10-12): with the shared-name warning LAST, DeepSeek repeated it and still
    gave "$5.1M" as one supplier's total (0 of 3 with every tool offered)."""
    n = MCP.index('async def get_vendor_profile(')
    src = MCP[n:MCP.index('\n@mcp.tool(', n)]
    warn = src.index("belongs to {n_ids} registered vendors")
    assert warn < src.index('out.append(f"- Committed'), 'the warning comes before any total'
    assert 'f"- Committed{whose}:' in src and 'f"- Paid (Checkbook, to date){whose}, ON ITS REGISTERED CONTRACTS' in src
    assert "for the NAME" in src and "never give it as one organization's" in src
