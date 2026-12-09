"""Groups as the one map (docs/ASK-TOOL-ROUTING-PLAN.md step 2) and every tool on by default (#1617,
owner 2026-12-05): the chat's areas are the MCP server's tool groups (TOOL_GROUPS, read from
resource://databook/tool-groups); the full chat offers EVERY group's tools, less the floor
(NEVER_IN_CHAT and the server's flags) and what an admin switched off (the api's chat_tool_off).

BEFORE: what each area's hand-written list offered on main 1f1d1e4e (snapshotted from
scope.AREA_TOOLS then): a confident route still offers its area's set, now with the two tools
that waited for eval rows (get_mwbe_spending, get_opportunities). The full chat offered 40 tools
then (36 of Databook's MCP, govoss.cat's 4); now every group's: 72 of Databook's and govoss's 4
(search_city_news joined the organizations group 2026-12-08)."""
import asyncio

import pytest

import chat
import scope
import server_map

GOVOSS = {"search_entries", "get_entry", "list_sources", "get_stats"}
BEFORE = {
    "digital_services": {
        "about_databook", "get_agency_digital_profile", "get_call_center_lens", "get_contract_details",
        "get_data_purchases", "get_digital_services_overview", "get_master_agreements", "get_open_solicitations",
        "get_open_source_alternatives", "get_organization_notices", "get_product_families", "get_product_family",
        "get_renewal_queue", "get_technology_vendors", "get_vendor_profile", "get_web_estate_host",
        "search_notices", "search_organizations", "search_solicitations", "search_technology_contracts"} | GOVOSS,
    "procurement": {
        "about_databook", "get_agency_procurement", "get_contract_details", "get_contract_stats",
        "get_master_agreements", "get_notice_stats", "get_open_solicitations", "get_organization_notices",
        "get_solicitation_details", "get_spending", "get_vendor_profile", "search_contracts", "search_notices",
        "search_organizations", "search_solicitations", "search_vendors"},
    "civil_service": {
        "about_databook", "find_titles", "get_agency_workforce", "get_exams", "get_job_details",
        "get_provisionals", "get_salary_stats", "get_title_profile", "search_civil_titles", "search_jobs",
        "search_organizations"},
}
# The two tools that waited for eval rows (CHAT_EXTRA_TOOLS, retired) now come with their areas.
FORMERLY_HELD = {"procurement": {"get_mwbe_spending"}, "digital_services": {"get_opportunities"}}
PROD = scope.ALL_AREAS
SERVER = server_map.payload()
FLOOR = {"file_answer", "submit_contract_review", "get_review_questions",
         "search_people", "get_top_salaries", "get_title_positions"}


def test_a_confident_route_offers_its_areas_tools_as_before_plus_the_formerly_held_ones():
    for area, tools in BEFORE.items():
        assert scope.area_tools(area) == tools | FORMERLY_HELD.get(area, set()), area
    assert scope.chat_tools(scope.EVAL_ARMS["ds"]) == BEFORE["digital_services"] | {"get_opportunities"}


def test_the_full_chat_offers_every_groups_tools_less_the_floor():
    every = scope.chat_tools(PROD)
    on_server = set().union(*SERVER["groups"].values())
    assert every == (on_server - FLOOR) | GOVOSS
    assert len(every) == 76 and len(every - GOVOSS) == 72
    assert frozenset().union(*BEFORE.values()) < every and not every & FLOOR
    for tool in ("get_building", "get_owner", "search_capital_projects", "get_agency_budget",
                 "search_legislation", "get_agency_leadership", "get_organization_profile", "search_city_news"):
        assert tool in every, tool
    # The front-end chat too, and the factory the service builds.
    assert scope.public_tools(PROD) == every - scope.PUBLIC_EXCLUDED
    make = chat.scoped_agent_factory("deepseek/deepseek-v4-flash", client=object(), provider="openrouter",
                                     enabled=PROD)
    assert make().allow == every


def test_the_old_areas_are_the_servers_groups_one_to_one():
    assert scope.AREA_GROUP == {"digital_services": "technology", "procurement": "procurement",
                                "civil_service": "jobs"}
    assert set(scope.AREA_GROUP.values()) <= set(SERVER["groups"])
    # No setting picks groups any more: ASK_SCOPE, CHAT_GROUPS and CHAT_EXTRA_TOOLS are retired.
    assert scope.ENABLED_AREAS == scope.ALL_AREAS == ("digital_services", "procurement", "civil_service")
    for gone in ("CHAT_GROUPS", "chat_groups", "SCOPES", "enabled_areas", "AWAITING_EVAL", "EXTRA_TOOLS",
                 "chat_extra_tools"):
        assert not hasattr(scope, gone), gone
    assert 'os.environ.get("ASK_SCOPE"' not in open(scope.__file__).read()


# ── nothing that writes or names an employee ──

def _flagged(payload=SERVER):
    return set(payload["writes"]) | set(payload["names_employees"])


def test_no_group_the_chat_can_enable_carries_a_writer_or_an_employee_namer_missing_from_never_in_chat():
    """Writes = the tool's annotations do not say readOnlyHint True (api/mcp_server.py); names an
    employee = the server's NAMES_EMPLOYEES. Every group: the full chat offers them all."""
    reach = set().union(*SERVER["groups"].values())
    missing = (reach & _flagged()) - scope.NEVER_IN_CHAT
    assert not missing, f"add {sorted(missing)} to scope.NEVER_IN_CHAT"


def test_the_detection_sees_the_three_writers_and_the_three_employee_namers():
    assert {"file_answer", "submit_contract_review", "get_review_questions"} <= set(SERVER["writes"])
    assert set(SERVER["names_employees"]) == {"search_people", "get_top_salaries", "get_title_positions"}
    assert _flagged() == FLOOR <= scope.NEVER_IN_CHAT


def test_the_guard_fails_when_an_enabled_group_gains_a_writer(monkeypatch):
    """Reintroduce the bug: a new writing tool in `jobs`, absent from NEVER_IN_CHAT."""
    payload = {**SERVER, "groups": {**SERVER["groups"], "jobs": SERVER["groups"]["jobs"] + ["save_title_note"]},
               "writes": SERVER["writes"] + ["save_title_note"]}
    monkeypatch.setattr(scope, "_map", None)
    scope.load_groups(payload)
    reach = scope.candidates("civil_service")
    assert (reach & _flagged(payload)) - scope.NEVER_IN_CHAT == {"save_title_note"}
    # ...and the chat still never offers it: the server's flag alone keeps it out.
    assert "save_title_note" not in scope.area_tools("civil_service")
    assert "save_title_note" not in scope.chat_tools(PROD)


def test_a_new_read_only_tool_reaches_the_chat_the_day_it_lands_in_any_group(monkeypatch):
    payload = {**SERVER, "groups": {**SERVER["groups"], "jobs": SERVER["groups"]["jobs"] + ["get_title_history"],
                                    "places": SERVER["groups"]["places"] + ["get_street_trees"]}}
    monkeypatch.setattr(scope, "_map", None)
    scope.load_groups(payload)
    assert "get_title_history" in scope.area_tools("civil_service")
    assert {"get_title_history", "get_street_trees"} <= scope.chat_tools(PROD)


# ── the admin's switches (routers/ask_tools.py) ──

def test_a_switched_off_tool_is_offered_nowhere(monkeypatch):
    monkeypatch.setattr(scope, "_map", None)
    scope.load_groups({**SERVER, "off": ["get_public_safety", "get_spending"]})
    assert not {"get_public_safety", "get_spending"} & scope.chat_tools(PROD)
    assert "get_spending" not in scope.area_tools("procurement")
    assert "get_spending" not in scope.tools_for("procurement", 0.99, PROD, earlier_tools=["get_spending"])
    assert "get_spending" not in scope.public_tools(PROD)


def test_the_off_list_is_read_with_the_map_and_a_failed_read_keeps_the_last(monkeypatch):
    monkeypatch.setattr(scope, "_map", None)

    async def up():
        return SERVER

    async def off():
        return frozenset({"get_owner"})
    asyncio.run(scope.ensure_groups(fetch=up, clock=lambda: 0.0, fetch_off_list=off))
    assert "get_owner" not in scope.chat_tools(PROD)

    async def api_down():
        raise ConnectionError("api down")
    asyncio.run(scope.ensure_groups(fetch=up, clock=lambda: scope.GROUPS_TTL_S + 1, fetch_off_list=api_down))
    assert "get_owner" not in scope.chat_tools(PROD), "a failed read keeps the last list"


def test_with_no_list_ever_read_nothing_is_off_but_the_floor(monkeypatch):
    monkeypatch.setattr(scope, "_map", None)

    async def up():
        return SERVER

    async def api_down():
        raise ConnectionError("api down")
    asyncio.run(scope.ensure_groups(fetch=up, clock=lambda: 0.0, fetch_off_list=api_down))
    assert "get_owner" in scope.chat_tools(PROD) and not scope.chat_tools(PROD) & FLOOR


def test_a_failed_off_list_read_is_retried_soon_not_cached_for_the_ttl(monkeypatch):
    # Central's review of #1636: at agent start the api may not answer yet (every deploy). The
    # failure must not hold for GROUPS_TTL_S, or switched-off tools come back for five minutes.
    monkeypatch.setattr(scope, "_map", None)
    reads = []

    async def up():
        return SERVER

    async def api_down():
        reads.append("down")
        raise ConnectionError("api not up yet")

    async def api_up():
        reads.append("up")
        return frozenset({"get_owner"})
    asyncio.run(scope.ensure_groups(fetch=up, clock=lambda: 0.0, fetch_off_list=api_down))
    assert "get_owner" in scope.chat_tools(PROD)
    # inside the backoff: no re-read
    asyncio.run(scope.ensure_groups(fetch=up, clock=lambda: scope.OFF_RETRY_S - 1, fetch_off_list=api_up))
    assert reads == ["down"]
    # after it, well before the TTL: read again, and the switch holds
    assert scope.OFF_RETRY_S + 1 < scope.GROUPS_TTL_S
    asyncio.run(scope.ensure_groups(fetch=up, clock=lambda: scope.OFF_RETRY_S + 1, fetch_off_list=api_up))
    assert reads == ["down", "up"] and "get_owner" not in scope.chat_tools(PROD)
    # a good read is then kept for the full TTL
    asyncio.run(scope.ensure_groups(fetch=up, clock=lambda: scope.OFF_RETRY_S + 2, fetch_off_list=api_down))
    assert reads == ["down", "up"]


def test_the_off_list_comes_from_the_api_as_the_chat_service(monkeypatch):
    monkeypatch.delenv("ASK_API_URL", raising=False)
    assert asyncio.run(scope.fetch_off()) == frozenset(), "no api configured: nothing is off"


# ── the group guide (api/modules/toolguide.py) ──

def test_the_prompt_ends_with_the_servers_group_guide(monkeypatch):
    monkeypatch.setattr(scope, "_map", None)
    scope.load_groups(SERVER)
    system = scope.system_for(PROD)
    assert system.startswith(scope.SYSTEM_ALL)
    for g, line in SERVER["summaries"].items():
        assert f"- {g}: {line}" in system, g
    assert scope.PROCUREMENT_RULES in system and scope.CIVIL_SERVICE_RULES in system
    # A narrower eval arm keeps its earlier prompt.
    assert scope.system_for(scope.EVAL_ARMS["ds"]) == scope.SYSTEM_DS


def test_every_tool_an_area_borrows_or_awaits_is_one_the_server_has():
    on_server = set().union(*SERVER["groups"].values())
    for area, borrowed in scope.AREA_BORROWS.items():
        assert borrowed <= on_server, sorted(borrowed - on_server)


# ── reading the map from the server ──

def test_the_map_is_read_when_missing_and_a_failure_with_no_map_fails(monkeypatch):
    monkeypatch.setattr(scope, "_map", None)

    async def down():
        raise ConnectionError("mcp down")
    with pytest.raises(ConnectionError):
        asyncio.run(scope.ensure_groups(fetch=down))

    async def up():
        return SERVER
    asyncio.run(scope.ensure_groups(fetch=up, clock=lambda: 100.0))
    assert scope.area_tools("procurement") == BEFORE["procurement"] | FORMERLY_HELD["procurement"]


def test_the_map_is_read_again_after_its_ttl_and_a_failed_re_read_keeps_the_old_one(monkeypatch):
    monkeypatch.setattr(scope, "_map", None)
    reads = []

    async def up():
        reads.append(1)
        return SERVER
    asyncio.run(scope.ensure_groups(fetch=up, clock=lambda: 0.0))
    asyncio.run(scope.ensure_groups(fetch=up, clock=lambda: scope.GROUPS_TTL_S - 1))
    assert len(reads) == 1
    asyncio.run(scope.ensure_groups(fetch=up, clock=lambda: scope.GROUPS_TTL_S + 1))
    assert len(reads) == 2

    async def down():
        raise ConnectionError("mcp down")
    asyncio.run(scope.ensure_groups(fetch=down, clock=lambda: 3 * scope.GROUPS_TTL_S))
    assert scope.area_tools("procurement") == BEFORE["procurement"] | FORMERLY_HELD["procurement"]


def test_a_map_without_the_chats_groups_is_refused():
    with pytest.raises(ValueError):
        scope.load_groups({"groups": {"about": ["about_databook"]}})
    with pytest.raises(ValueError):
        scope.load_groups({"groups": ["technology"]})


def test_a_turn_with_no_map_and_the_server_down_fails_plainly_and_makes_no_agent(monkeypatch):
    monkeypatch.setattr(scope, "_map", None)

    async def down():
        raise ConnectionError("mcp down")
    monkeypatch.setattr(scope, "fetch_groups", down)
    made = []
    eng = chat.ChatEngine(lambda **k: made.append(k), model="gemini-3.8-flash", enabled=PROD)
    final = asyncio.run(eng.turn("How much did DSS commit?"))
    assert final["type"] == "error" and final["code"] == "failed" and not made
