#!/usr/bin/env python3
"""
Databook MCP Server - NYC Government Data for LLM clients.

Exposes NYC government data (organizations, titles, notices, capital projects)
via the Model Context Protocol (MCP) for use with Claude Desktop and other
MCP-compatible clients.

Usage:
    # Run with MCP inspector
    mcp dev mcp_server.py
    
    # Run directly  
    python mcp_server.py
"""
import asyncio
import inspect
import os
import re
import sys
import logging
import json
import time
import uuid
import urllib.parse
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from typing import Optional
from functools import wraps

import asyncpg
import aiohttp
from cachetools import TTLCache
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.server import TransportSecuritySettings
from mcp.types import CallToolResult, Icon, TextContent
from modules.errfmt import exc_str
from modules import grounding

# Credential resolution lives in one place — see modules/dbcreds.py.
try:
    import dbcreds
except ImportError:  # when imported as part of the modules package
    from modules import dbcreds


# Configure logging for detailed MCP request tracking
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [MCP] %(levelname)s: %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger("databook-mcp")

from modules import agencyalias
from modules import orgname  # an org's shown name: one owner
from modules import titleanalysis
from modules.toolguide import GROUP_SUMMARIES, USE_WHEN  # how a model picks a tool (#1617)
from modules import titlenames
from modules import examschedule, examnotices, examlookup
from modules import hearingcalendar
from modules import datetext  # every date a reader sees: "March 31, 2030" (owner, 2026-12-04)
from modules import councilmembers
from modules import councilbills
from modules import contractgrain, contractkind, contractterm, licensewindow
from modules import capitalmoney
from modules import solicitationlink
from modules import solicitationscope
from modules import vendorids
from modules import crolnotice
from modules import schoolfigures, schoolregister
from modules import personid
from modules import citynews  # the City newsrooms' items (feed_item): search_city_news

# Session tracking - captures transport session ID from MCP
#
# ⚠ `client` exists so USAGE ANALYTICS CAN EXCLUDE OUR OWN MONITORING. Sessions
# are opaque ids, so before this the daily MCP tool audit (40 calls/day, every
# day) was indistinguishable in the log from a real user session — i.e. the
# health check would have been read as user demand. See scripts/usage-rollup.sh,
# which excludes on this value.
#
# ⚠ It is derived from the User-Agent header, NOT from `initialize`'s
# `params.clientInfo.name`. clientInfo would be more precise, but reading it
# means buffering and replaying the ASGI `receive` stream, and this transport is
# streaming — a subtly broken replay would degrade every MCP session to fix an
# analytics label. The header is already in `scope` and costs nothing.
_current_session = {"id": None, "start_time": None, "request_count": 0,
                    "client": None}

# Structured log storage for export
_tool_logs = []
MAX_LOGS = 1000  # Keep last 1000 logs in memory


# Bound the label so a hostile User-Agent cannot bloat a log line, and strip the
# delimiters the log format and the rollup parser rely on so it cannot inject a
# fake field.
#
# ⚠⚠ 60 WAS TOO SHORT AND SILENTLY DEFEATED THE WHOLE POINT. The audit identifies
# itself by APPENDING `databook-mcp-audit/1` to a browser-shaped UA (134 chars),
# so a 60-char cap cut the token off — the label read
# "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/" and the rollup
# classified our own daily health check as `browser`, i.e. as a real user. That is
# the exact defect this field exists to prevent, reintroduced by its own length
# limit, and it was invisible until the rendered log line was read.
# 200 comfortably fits a real UA plus a suffix. Cardinality is not a concern here:
# the ROLLUP maps this to a closed vocabulary, so the table cannot grow with it.
_CLIENT_MAX = 200


def _client_label(ua: str) -> str:
    """A short, delimiter-free client label from a User-Agent."""
    ua = (ua or "").strip()
    if not ua:
        return "unknown"
    ua = ua.replace("|", "/").replace("\n", " ").replace("\r", " ")
    return ua[:_CLIENT_MAX]


def set_session_id(session_id: str, client: str = ""):
    """Set the current session ID from MCP transport.

    `client` is the caller's User-Agent, logged so usage analytics can tell a
    real session from our own daily audit. Optional and defaulted so an older
    caller keeps working.
    """
    _current_session["id"] = session_id
    _current_session["start_time"] = datetime.now().isoformat()
    _current_session["request_count"] = 0
    _current_session["client"] = _client_label(client)
    logger.info(f"SESSION SET: {session_id} | CLIENT: {_current_session['client']}")


def get_logs():
    """Return all stored logs for export."""
    return _tool_logs


def clear_logs():
    """Clear all stored logs."""
    global _tool_logs
    _tool_logs = []


# ============================================================================
# What each session's tools returned (file_answer's evidence)
# ============================================================================
#
# file_answer (an answer written by the user's OWN model) checks the answer's figures
# against what Databook's tools actually returned in that MCP session, never against
# anything the client says it saw. So every tool result is kept here, per session,
# for a while.
#
# ⚠ Keyed on the request's OWN `mcp-session-id` header (FastMCP's per-request
# context), never on `_current_session`: that is one global every request
# overwrites, so under two concurrent sessions it can name the wrong one, and one
# person's evidence would back another's figures.
#
# Bounded (the container has 256M): a session keeps its newest SESSION_CHARS of
# results, the buffer its BUFFER_CHARS across sessions (least recently used goes
# first), and a session is forgotten SESSION_TTL_S after its last call. A result
# that was dropped can no longer back a figure: the check errs towards removing.
SESSION_CHARS = 400_000
BUFFER_CHARS = 20_000_000
SESSION_TTL_S = 6 * 3600
_session_results: "dict[str, dict]" = {}      # insertion order = least recently used first
NOT_EVIDENCE = {"file_answer"}                # its own result backs nothing


def _request():
    """The HTTP request that carried the current MCP message, or None outside one."""
    try:
        return mcp.get_context().request_context.request
    except Exception:  # noqa: BLE001 - no request context (a test, the stdio transport)
        return None


def _request_session_id() -> Optional[str]:
    req = _request()
    sid = req.headers.get("mcp-session-id") if req is not None else None
    return sid or None


def _buffer_chars() -> int:
    return sum(s["chars"] for s in _session_results.values())


def remember_result(tool_name: str, text: str, session_id: Optional[str] = None) -> None:
    """Keep one tool result as evidence for its session's file_answer."""
    sid = session_id or _request_session_id()
    if not sid or tool_name in NOT_EVIDENCE or not text:
        return
    now = time.monotonic()
    for k in [k for k, v in _session_results.items() if now - v["touched"] > SESSION_TTL_S]:
        del _session_results[k]
    s = _session_results.pop(sid, None) or {"tools": [], "texts": [], "chars": 0, "dropped": 0}
    s["tools"].append(tool_name)
    s["texts"].append(text)
    s["chars"] += len(text)
    while s["chars"] > SESSION_CHARS and len(s["texts"]) > 1:
        s["chars"] -= len(s["texts"].pop(0))
        s["dropped"] += 1
    s["touched"] = now
    _session_results[sid] = s                   # most recently used last
    while _buffer_chars() > BUFFER_CHARS and len(_session_results) > 1:
        del _session_results[next(iter(_session_results))]


def without_echoes(text: str, args=(), kwargs=None) -> str:
    """A tool reply minus the caller's own arguments quoted back ("No vendors found matching
    '987654321'"). ⚠ Every number in stored evidence backs a filed figure (agent/grounding.py),
    so an echoed argument let a caller plant the number file_answer then "checked" (review
    2026-11-14 M14). Only QUOTED echoes of an argument holding a digit are removed: data rows
    print values unquoted, so a real figure the tool read stays evidence. A reply that OPENS with
    "No " (the tools' convention for found-nothing) holds no data at all and is not stored: some
    echo an argument unquoted ("No notices found for organization ID 123"). Nor is a one-line
    "... not found" reply, which echoes its argument unquoted too ("Organization with ID 123 not
    found", "Job posting 123 not found ..."; review 2026-11-20 L31). An unquoted echo inside a
    reply that also holds data is NOT removed: it cannot be told from a figure the tool read."""
    if text.lstrip().startswith("No "):
        return ""
    if "\n" not in text.strip() and re.search(r"\bnot found\b", text, re.I):
        return ""
    vals = [v for v in list(args) + list((kwargs or {}).values())
            if isinstance(v, (str, int, float)) and not isinstance(v, bool)]
    for v in vals:
        v = str(v).strip()
        if v and any(ch.isdigit() for ch in v):
            for q in ("'", '"', "\u2018", "\u201c"):
                close = {"\u2018": "\u2019", "\u201c": "\u201d"}.get(q, q)
                text = text.replace(f"{q}{v}{close}", f"{q}{close}")
    return text


def session_evidence(session_id: Optional[str]) -> Optional[dict]:
    s = _session_results.get(session_id) if session_id else None
    if s is None or time.monotonic() - s["touched"] > SESSION_TTL_S:
        return None
    return s


def dates_shown(result):
    """A tool's TEXT with every date in the site's one format, "March 31, 2030" (owner, 2026-12-04): the City's
    "11/10/2026 10:00 AM" and an ISO day alike, however the tool built its line. Applied once, here, to every tool
    (log_tool_call), so a new tool needs nothing. A URL, a link target and `code` keep their dates as written
    (a model copies them); a table's structuredContent is data for a machine and keeps ISO."""
    if isinstance(result, str):
        return datetext.sentence(result)
    if isinstance(result, CallToolResult):
        for c in result.content or []:
            if getattr(c, "type", None) == "text" and isinstance(getattr(c, "text", None), str):
                c.text = datetext.sentence(c.text)
    return result


def log_tool_call(func):
    """Decorator to log all MCP tool calls with full details and structured output. Every tool's text leaves
    through dates_shown, so the evidence kept for grounding is what the model was shown."""
    @wraps(func)
    async def wrapper(*args, **kwargs):
        tool_name = func.__name__
        session_id = _current_session.get("id") or "unknown"
        client = _current_session.get("client") or "unknown"
        _current_session["request_count"] = _current_session.get("request_count", 0) + 1
        request_num = _current_session["request_count"]
        timestamp = datetime.now().isoformat()
        
        # Log the call with all arguments
        logger.info(f"{'='*60}")
        logger.info(f"TOOL CALL: {tool_name}")
        logger.info(f"SESSION: {session_id} | CLIENT: {client} | REQUEST #{request_num}")
        logger.info(f"ARGS: {args}")
        logger.info(f"KWARGS: {json.dumps(kwargs, default=str)}")
        
        start_time = time.time()
        error_msg = None
        result_preview = None
        row_count = None
        
        try:
            result = dates_shown(await func(*args, **kwargs))
            elapsed = (time.time() - start_time) * 1000
            
            # Log result summary (a tool with a data table returns a CallToolResult: log its text)
            result_str = (_result_text(result) if isinstance(result, CallToolResult) else str(result))
            result_preview = result_str[:500] if len(result_str) > 500 else result_str
            remember_result(tool_name, without_echoes(result_str, args, kwargs))
            
            # Try to extract row count from result
            if "rows returned" in result_str.lower():
                try:
                    row_count = int(result_str.split("rows returned")[0].split()[-1])
                except:
                    pass
            elif result_str.startswith(("**Found", "**Showing")):
                try:
                    row_count = int(result_str.split()[1])
                except:
                    pass
            
            logger.info(f"RESULT: {result_preview[:200]}...")
            logger.info(f"ELAPSED: {elapsed:.2f}ms")
            logger.info(f"{'='*60}")
            
        except Exception as e:
            elapsed = (time.time() - start_time) * 1000
            error_msg = f"{type(e).__name__}: {str(e)}"
            logger.error(f"ERROR: {error_msg}")
            logger.info(f"ELAPSED: {elapsed:.2f}ms")
            logger.info(f"{'='*60}")
            
            # Store log entry even on error
            log_entry = {
                "timestamp": timestamp,
                "session_id": session_id,
                "client": client,
                "request_num": request_num,
                "tool_name": tool_name,
                "args": json.dumps(kwargs, default=str),
                "elapsed_ms": round(elapsed, 2),
                "row_count": None,
                "error": error_msg,
                "result_preview": None
            }
            _tool_logs.append(log_entry)
            if len(_tool_logs) > MAX_LOGS:
                _tool_logs.pop(0)
            
            raise
        
        # Store structured log entry for export
        log_entry = {
            "timestamp": timestamp,
            "session_id": session_id,
            "client": client,
            "request_num": request_num,
            "tool_name": tool_name,
            "args": json.dumps(kwargs, default=str),
            "elapsed_ms": round(elapsed, 2),
            "row_count": row_count,
            "error": error_msg,
            "result_preview": result_preview[:200] if result_preview else None
        }
        _tool_logs.append(log_entry)
        if len(_tool_logs) > MAX_LOGS:
            _tool_logs.pop(0)
        
        # Also log as structured JSON for easy parsing
        logger.info(f"LOG_JSON: {json.dumps(log_entry)}")
        
        return result
    return wrapper


# ============================================================================
# The server as a client and a registry see it (docs/MCP-OVERVIEW.md, 2026-12-02)
# ============================================================================
# ⚠ FastMCP reports the MCP SDK's own version as the server's unless one is set: before
# this, every client and registry read "DatabookNYC 1.29.0", the SDK's pin. Bump
# MCP_SERVER_VERSION when tools are added, removed or renamed (a registry entry's version
# is this one; test_mcp_listing.py).
MCP_SERVER_VERSION = "2.0.0"
MCP_WEBSITE = "https://databook.nyc/mcp"

MCP_INSTRUCTIONS = """Databook (databook.nyc) joins New York City government's own published data: \
NYC Open Data, PASSPort, Checkbook NYC, the City Record, OMB, DCAS, DCP and the Council's Legistar. \
It is run by Sarapis, a nonprofit, and is not affiliated with NYC government. Every tool reads; \
none needs a key except file_answer, get_review_questions and submit_contract_review, which need \
a free personal key (https://databook.nyc/my/ai-tools).

Where to start, by question:
- An agency, board or office: search_organizations, then get_organization_profile; who leads it: \
get_agency_leadership.
- Contracts, vendors, payments, solicitations: read resource://databook/procurement-guide first; \
then search_contracts, get_vendor_profile, get_agency_procurement, get_spending.
- How the City buys and runs technology: get_digital_services_overview, get_renewal_queue, get_opportunities.
- Jobs, exams, civil service titles, workforce and pay: search_jobs, get_exams, find_titles, \
get_title_profile, get_agency_workforce, get_salary_stats.
- Budgets: get_agency_budget, compare_agency_budgets; revenue: get_city_revenue; M/WBE payments: \
get_mwbe_spending. Capital projects: search_capital_projects, \
get_agency_projects, get_capital_district.
- Council bills, local laws and hearings: search_legislation, get_upcoming_hearings, get_council_member.
- City Record notices and public hearings: search_notices, get_recent_events.
- A community board, council district, precinct or other district: get_district_profile, then \
get_district_data.
- Schools and City facilities: search_schools, get_school_stats, search_facilities.
- A building, lot or owner: find_building, then get_building or get_owner. Flood projects, crime \
by precinct, housing built: get_flood_resilience_projects, get_public_safety, get_housing_development.
- Databook itself (who runs it, contact, access): about_databook.
- Databook's research projects and their documents: list_project_sites, read_project_site. Terms \
Databook uses: resource://databook/glossary.

Rules that keep answers right:
- Quote figures as the tools print them; never add, subtract or average figures the tools did not total.
- Money comes in kinds that are never added together: committed (a registered contract's value), \
paid (Checkbook) and a master agreement's registered amount (not spending). A budget's adopted, \
modified and spent figures are separate measures too.
- A figure a tool says is not tracked or unavailable is unknown, never $0.
- NYC's fiscal year runs July 1 to June 30 (FY2026 = July 1, 2025 to June 30, 2026).
- Give the Databook link a tool prints for each record, and the source and date it states.
- Values marked AI-assisted or calculated are Databook's analysis, not official City data: say so.

The prompt databook_rules carries these rules in full; ask_databook is the narrower scope of \
Databook's own chat (procurement and technology). Fair use: 60 requests a minute per address, \
300 with a personal key."""

mcp = FastMCP(
    "DatabookNYC",
    instructions=MCP_INSTRUCTIONS,
    website_url=MCP_WEBSITE,
    icons=[Icon(src="https://databook.nyc/favicon.svg", mimeType="image/svg+xml", sizes=["any"]),
           Icon(src="https://databook.nyc/apple-touch-icon.png", mimeType="image/png", sizes=["180x180"])],
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=False  # Allow any host for production reverse proxy
    )
)
mcp._mcp_server.version = MCP_SERVER_VERSION

# Each tool's human-readable title, as directories and clients show it (the name is the
# model's handle; the title is the person's). Every tool must have one: test_mcp_listing.py.
TOOL_TITLES = {
    "get_agency_leadership": "Agency leadership (Green Book)",
    "list_project_sites": "Databook project sites",
    "read_project_site": "Read a project site's documents",
    "get_district_profile": "District profile (census and data tabs)",
    "get_district_data": "One district data tab's records",
    "get_city_revenue": "City revenue (adopted, modified, recognized)",
    "get_mwbe_spending": "M/WBE payments (Checkbook)",
    "find_building": "Find a building by address",
    "get_building": "Building profile (BIN)",
    "get_owner": "Owner or management portfolio (BBL)",
    "get_flood_resilience_projects": "Flood resilience capital projects",
    "get_public_safety": "Crime complaints by precinct",
    "get_housing_development": "Housing built and demolished (HDB, DOB)",
    "about_databook": "About Databook (Help)",
    "compare_agency_budgets": "Compare agency budgets",
    "file_answer": "File your answer with its sources (key)",
    "find_titles": "Find civil service titles by how agencies use them",
    "get_agency_budget": "Agency expense budget",
    "get_agency_digital_profile": "Agency technology profile",
    "get_agency_procurement": "Agency procurement profile",
    "get_agency_projects": "Agency capital program",
    "get_agency_workforce": "Agency workforce",
    "get_call_center_lens": "Phone services: where technology ends",
    "get_capital_district": "Capital projects in a district",
    "get_contract_details": "Contract details",
    "get_contract_stats": "Contract statistics",
    "get_council_member": "Council member",
    "get_data_purchases": "Data the City buys",
    "get_database_overview": "What Databook holds",
    "get_digital_services_overview": "City technology spending overview",
    "get_exams": "Civil service exams",
    "get_facility_types": "City facility types",
    "get_hearing_briefing": "Council hearing data brief",
    "get_hearing_detail": "Council hearing details",
    "get_job_details": "Job posting details",
    "get_legislation_detail": "Council bill details",
    "get_local_laws": "Local laws enacted",
    "get_master_agreements": "Technology master agreements",
    "get_notice_stats": "City Record notice counts",
    "get_open_solicitations": "Open and upcoming solicitations",
    "get_open_source_alternatives": "Reviewed open-source alternatives",
    "get_opportunities": "Technology renewal and solicitation opportunities",
    "get_organization_notices": "An organization's City Record notices",
    "get_organization_profile": "Organization profile",
    "get_product_families": "Licensed software by publisher",
    "get_product_family": "One software publisher",
    "get_project_details": "Capital project details",
    "get_provisionals": "Provisional employees",
    "get_recent_events": "Upcoming City Record hearings and meetings",
    "get_recent_legislation": "Newest Council bills",
    "get_renewal_queue": "Technology contracts up for renewal",
    "get_review_questions": "Contract review: questions and evidence (key)",
    "get_salary_stats": "Payroll statistics",
    "get_school_stats": "School district statistics",
    "get_solicitation_details": "Solicitation details",
    "get_spending": "City payments (Checkbook)",
    "get_technology_vendors": "Technology vendors",
    "get_title_positions": "People and positions in a title",
    "get_title_profile": "Civil service title profile",
    "get_top_salaries": "Highest paid by regular pay",
    "get_upcoming_hearings": "Upcoming Council hearings",
    "get_vendor_profile": "Vendor profile",
    "get_web_estate_host": "A City website's technology",
    "search_capital_projects": "Search capital projects",
    "search_city_news": "Search City newsrooms' news",
    "search_civil_titles": "Search civil service titles",
    "search_contracts": "Search contracts",
    "search_facilities": "Search City facilities",
    "search_jobs": "Search City job postings",
    "search_legislation": "Search Council bills",
    "search_notices": "Search City Record notices",
    "search_organizations": "Search organizations",
    "search_people": "Search the Civil List",
    "search_schools": "Search schools",
    "search_solicitations": "Search solicitations",
    "search_technology_contracts": "Search technology contracts",
    "search_vendors": "Search vendors",
    "submit_contract_review": "Submit a contract review (key)",
}

# Tool groups: a client that wants one area connects to `/mcp?tools=jobs,budget` and lists
# only those tools (64 tools are ~85 KB of listing before a question is asked, and some
# clients cap how many tools they load). `about` is always listed. An unknown group name is
# ignored; none known lists every tool. A call to an unlisted tool still works: groups trim
# the LISTING, they are not access control. Every tool is in a group: test_mcp_listing.py.
TOOL_GROUPS = {
    "about": ["about_databook", "get_database_overview", "list_project_sites", "read_project_site"],
    "organizations": ["search_organizations", "get_organization_profile", "get_organization_notices",
                      "search_people", "get_agency_leadership", "search_city_news"],
    "procurement": ["search_contracts", "get_contract_details", "get_contract_stats", "get_agency_procurement",
                    "get_spending", "search_vendors", "get_vendor_profile", "search_solicitations",
                    "get_solicitation_details", "get_open_solicitations", "get_master_agreements", "get_mwbe_spending",
                    "file_answer"],
    "technology": ["get_digital_services_overview", "get_renewal_queue", "get_opportunities",
                   "search_technology_contracts", "get_agency_digital_profile", "get_product_families",
                   "get_product_family", "get_open_source_alternatives", "get_master_agreements",
                   "get_data_purchases", "get_technology_vendors", "get_web_estate_host", "get_call_center_lens",
                   "get_contract_details", "get_review_questions", "submit_contract_review", "file_answer"],
    "jobs": ["search_civil_titles", "get_title_positions", "get_title_profile", "get_exams", "find_titles",
             "search_jobs", "get_job_details", "get_salary_stats", "get_agency_workforce", "get_provisionals",
             "get_top_salaries", "search_people"],
    "budget": ["get_agency_budget", "compare_agency_budgets", "get_spending", "get_city_revenue"],
    "capital": ["search_capital_projects", "get_project_details", "get_agency_projects", "get_capital_district",
                "get_flood_resilience_projects"],
    "council": ["search_legislation", "get_legislation_detail", "get_council_member", "get_recent_legislation",
                "get_local_laws", "get_upcoming_hearings", "get_hearing_detail", "get_hearing_briefing"],
    "notices": ["search_notices", "get_notice_stats", "get_recent_events", "get_organization_notices"],
    "places": ["search_facilities", "get_facility_types", "search_schools", "get_school_stats",
               "get_capital_district", "find_building", "get_building", "get_owner",
               "get_flood_resilience_projects", "get_public_safety", "get_housing_development",
               "get_district_profile", "get_district_data"],
}

# Tools that name individual City employees (a person beside their pay or title, from the Civil List
# or the payroll). No chat offers them (agent/scope.py NEVER_IN_CHAT); the server publishes this list
# with TOOL_GROUPS (resource://databook/tool-groups) so the chat can tell. Writing tools need no list:
# their annotations say so (readOnlyHint not True). ⚠ A new tool that names an employee goes here: the
# chat's test (agent/tests/test_chat_groups.py) fails while a group the chat can enable carries one
# that is not on NEVER_IN_CHAT. Public officials (get_agency_leadership's Green Book heads, Council
# members) are not on it: public information, not "employees" for this rule (owner, 2026-12-04).
NAMES_EMPLOYEES = ["search_people", "get_top_salaries", "get_title_positions"]


def tools_in_groups(param) -> set | None:
    """The tool names `?tools=` asks for (always with `about`), or None for every tool."""
    asked = {g.strip().lower() for g in (param or "").split(",") if g.strip()}
    known = asked & set(TOOL_GROUPS)
    if not known:
        return None
    return {t for g in known | {"about"} for t in TOOL_GROUPS[g]}


def _groups_param() -> str | None:
    """`tools` from the HTTP request carrying this MCP message (None off HTTP or in tests)."""
    try:
        req = mcp._mcp_server.request_context.request
    except LookupError:
        return None
    params = getattr(req, "query_params", None)
    return params.get("tools") if params is not None else None


_fastmcp_tool = mcp.tool


def _tool(*args, **kwargs):
    """mcp.tool, with each tool's title and plain-text output.

    ⚠ structured_output=False: FastMCP otherwise wraps a `-> str` tool's text in an
    output schema `{"result": string}` and sends the text twice (content AND
    structuredContent), and every tool advertised the same useless schema. A tool that
    returns a CallToolResult (the tables the chat draws, `_with_artifacts`) keeps its
    structuredContent: FastMCP passes a CallToolResult through untouched."""
    kwargs.setdefault("structured_output", False)

    def decorate(fn):
        kw = dict(kwargs)
        if "title" not in kw and fn.__name__ in TOOL_TITLES:
            kw["title"] = TOOL_TITLES[fn.__name__]
        if "description" not in kw:
            kw["description"] = described(fn.__name__, fn.__doc__)
        return _fastmcp_tool(*args, **kw)(fn)
    return decorate


def described(name: str, doc: str | None) -> str:
    """A tool's description: its "Use when..." line (modules/toolguide.USE_WHEN) FIRST, then its own
    docstring, so a model (any client's, Ask Databook's router) reads when to call it before what it
    returns (#1617). A tool with no line keeps its docstring; test_tool_guide.py fails for it."""
    body = inspect.cleandoc(doc or "")
    line = USE_WHEN.get(name)
    return f"{line}\n\n{body}" if line else body


mcp.tool = _tool


@mcp._mcp_server.list_tools()
async def _list_tools_in_groups():
    """FastMCP's own tools/list, trimmed to the groups the URL asks for (TOOL_GROUPS)."""
    tools = await mcp.list_tools()
    keep = tools_in_groups(_groups_param())
    return tools if keep is None else [t for t in tools if t.name in keep]

# Annotation preset for read-only search tools
READ_ONLY_ANNOTATIONS = {"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False}

# ============================================================================
# Database Configuration
# ============================================================================

# Database connection pool (initialized on first use)
_pool: asyncpg.Pool = None


def get_db_config():
    """
    Get database configuration from environment or defaults.
    
    Environment variables:
        POSTGRES_HOST: Database host (default: localhost)
        POSTGRES_PORT: Database port (default: 5432)
        POSTGRES_DB: Database name (default: databook)
        POSTGRES_USER: Database user (default: postgres)
        POSTGRES_PASSWORD: Database password (required)
    """
    return {
        "host": os.getenv("POSTGRES_HOST", "localhost"),
        "port": int(os.getenv("POSTGRES_PORT", "5432")),
        "database": os.getenv("POSTGRES_DB", "databook"),
        "user": os.getenv("POSTGRES_USER", "postgres"),
        "password": dbcreds.password(),
    }


async def get_pool() -> asyncpg.Pool:
    """Get or create the database connection pool."""
    global _pool
    if _pool is None:
        config = get_db_config()
        _pool = await asyncpg.create_pool(
            min_size=1,
            max_size=10,
            **config
        )
    return _pool


async def _live_orgs(prefix: str = "AND", alias: str = "") -> str:
    """`AND retired_at IS NULL` for org queries — see modules/orgfilter.py.

    Retirement is additive (the row stays), so an unfiltered org query returns
    merged-away duplicates. Measured 2026-07-30: search_organizations returned
    both the live and the retired `Public Design Commission`.
    """
    try:
        from modules import orgfilter
    except ImportError:
        import orgfilter
    return await orgfilter.live_clause(query, prefix, alias)


async def _parent_join(child: str = "o", parent: str = "par") -> str:
    """The LEFT JOIN that resolves an org's parent — see modules/orgfilter.py.

    ⚠ THE BUG THIS FIXES. Both org tools used to select `parent_name` straight
    off `wegov_orgs`, where it is a **0%-populated dead column** shadowed by a
    computed alias of the same name in main.py's profile query. So the website
    showed a parent and these tools reported none — for as long as they have
    existed. Measured 2026-07-31: `get_organization_profile(170100340)` returned
    no parent for `Office of Community Hiring`, whose parent is
    `Office of Workforce Development`.
    """
    try:
        from modules import orgfilter
    except ImportError:
        import orgfilter
    return await orgfilter.parent_join(query, child, parent)


async def query(sql: str, *args):
    """Execute a query and return results as list of dicts."""
    logger.info(f"QUERY: {sql[:100]}... | ARGS: {args}")
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(sql, *args)
        result = [dict(r) for r in rows]
        logger.info(f"RESULT: {len(result)} rows returned")
        return result


async def query_one(sql: str, *args):
    """Execute a query and return a single result as dict."""
    logger.info(f"QUERY_ONE: {sql[:100]}... | ARGS: {args}")
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(sql, *args)
        result = dict(row) if row else None
        logger.info(f"RESULT: {result}")
        return result


def format_currency(amount) -> str:
    """Format a number as currency."""
    if amount is None:
        return "N/A"
    try:
        return f"${float(amount):,.2f}"
    except (ValueError, TypeError):
        return "N/A"


def _num(col: str) -> str:
    """SQL expression that parses a *text* numeric column into numeric.

    Many Databook tables are imported straight from CSV, so numeric fields
    (salaries, budgets, headcounts, lat/long) are stored as text. Aggregating
    or comparing them (SUM/AVG/>) requires stripping any non-numeric characters
    and casting first. `col` must be an already-quoted identifier, e.g. '"Base Salary"'.

    Cleaned values are cast only when they form a well-formed number; anything
    else (empty, or placeholders like '-' or '.') becomes NULL rather than
    raising 'invalid input syntax for type numeric'. The column is cast to text
    first so this is safe whether the column is text, char, or already numeric
    (mixed types occur across Databook tables, e.g. capital-project budgets).
    """
    cleaned = f"regexp_replace(COALESCE({col}::text, ''), '[^0-9.-]', '', 'g')"
    return (f"(CASE WHEN {cleaned} ~ '^-?[0-9]+([.][0-9]+)?$' "
            f"THEN {cleaned}::numeric ELSE NULL END)")


def slugify(text: str) -> str:
    """Convert text to URL-safe slug."""
    import re
    if not text:
        return ""
    # Lowercase, replace spaces with hyphens, remove special chars
    slug = text.lower().strip()
    slug = re.sub(r'[^a-z0-9\s-]', '', slug)
    slug = re.sub(r'[\s_]+', '-', slug)
    slug = re.sub(r'-+', '-', slug)
    return slug[:50]  # Limit length


# ============================================================================
# Database Overview Tool
# ============================================================================

async def _org_mapped_agency_condition(agency, param_idx, column):
    """Agency filter for tables the normalizer already mapped (`wegov-org-id`).

    ⚠⚠ A DIFFERENT MECHANISM FROM `_passport_agency_condition`, ON PURPOSE.
    `contracts`/`solicitations` carry no org id, so those need the curated seed.
    `nycjobs` and `payrolldata` DO carry one, stamped at ingest and measured
    complete and valid (59/59 and 170/170 agencies resolve to a live org, 0
    dangling) — so a seed here would duplicate a mapping that already exists and
    would drift from it. Resolve the term to org ids and filter on the column.

    ⚠ THE GAP IT CLOSES, measured 2026-09-02 against each agency's own canonical
    org name: 36 of 59 job agencies (2,075 of 2,923 postings) and 136 of 170
    payroll agencies (4,929,787 of 6,775,830 rows, 73%) were unreachable.
    `DEPT OF ED PEDAGOGICAL` alone is 1,315,181 rows.

    ⚠ IT UNIFIES, and that is intended rather than incidental: the Department of
    Education is FIVE payroll strings and CUNY several more, so an org-id filter
    gathers them and totals GROW. A caller wanting one sub-agency still gets it,
    because the raw ILIKE is kept and OR-ed — this can only ADD rows.
    """
    ids = await agencyalias.org_ids_for_term(
        lambda sql, params: query(sql, *params), agency, logger)
    raw_sql, raw = _raw_agency_match(agency, param_idx, column)
    if ids:
        return (f'({raw_sql} OR "wegov-org-id" = ANY(${param_idx + 1}))', [raw, ids], param_idx + 2)
    return (raw_sql, [raw], param_idx + 1)


def _raw_agency_match(agency, param_idx, column):
    """The raw string half of an agency filter. ⚠ A term under 4 characters matches a WORD,
    never a substring: "%DEP%" is inside every "DEPARTMENT"/"DEPT OF", so agency="DEP" read
    near-citywide payroll and jobs as "DEP" (review 2026-11-14 M11; contracts measured 56,851
    of 62,932 rows, 2026-10-11). One rule for every agency filter here."""
    t = " ".join((agency or "").split())
    if len(t) < 4:
        return f"{column} ~* ${param_idx}", r"\m" + re.escape(t) + r"\M"
    return f"{column} ILIKE ${param_idx}", f"%{agency}%"


async def _passport_agency_condition(agency, param_idx, column="agency", table="contracts", stored_col="agency"):
    """Build a PASSPort agency filter, expanded through the curated alias map.

    ⚠⚠ A BARE ILIKE HERE RETURNED A REASSURING ZERO FOR AGENCIES HOLDING BILLIONS.
    `contracts.agency` stores legacy names, orthographic variants and City budget
    codes, so a search by an agency's CURRENT canonical name matched nothing:
    agency="Technology and Innovation" -> 0 contracts, while
    agency="INFORMATION TECHNOLOGY" -> 1,381 contracts / $6,778,323,968. Same
    agency. A zero reads as "this agency has no contracts", not "your string did
    not match ours" -- the reassuring direction, and the dangerous one. Measured
    2026-09-01: 11 of 46 distinct agency strings resolved to no org at all,
    covering 3,838 contracts and $23,171.9M.

    ⚠ The raw ILIKE is KEPT and OR-ed, never replaced, so every agency that
    already matched still matches: this can only ADD rows.

    ⚠⚠ FOR THE PASSPORT VOCABULARY ONLY -- `contracts.agency` and
    `solicitations."Agency"`. That those two share a vocabulary is MEASURED, not
    assumed: the unresolved set is the SAME ELEVEN STRINGS in both tables, so the
    map applies to solicitations by evidence rather than by resemblance.

    ⚠ It must NOT be reused for the jobs or payroll tools. Measured the same day,
    `nycjobs."Agency"` is a THIRD vocabulary -- heavily abbreviated
    ("DEPT OF CITYWIDE ADMIN SVCS", "TECHNOLOGY & INNOVATION") -- and only 6 rows
    match any of the eleven. Applying this map there would be the suffix-list
    defect: a map that looks applicable and silently answers a different question.
    Those tools have their own gap (jobs stores the CURRENT name where contracts
    store the legacy one) and need their own curated map.

    ⚠ AND THE ORGS THE TERM NAMES. The seed lists only the strings that did not
    resolve, so an agency PASSPort already files under its own name has no `aka`
    there: agency="DSNY" with a fiscal_year read 0 contracts while "Department of
    Sanitation" read 132 (eval drafting, 2026-10-11), and get_agency_procurement,
    which goes through the org, resolved it. Every stored string whose org
    (modules/agencyalias.resolve_many) the term names (org_ids_for_term: exact
    acronym, 4+ character name, capped and failing safe to none) is added too.
    `table`/`stored_col` name where the published strings live, unaliased.

    Returns (condition_sql, params_to_append, next_param_idx).
    """
    hits = set(agencyalias.agency_strings_for_term(agency, logger) or [])
    oids = {int(i) for i in await agencyalias.org_ids_for_term(
        lambda sql, prm: query(sql, *prm), agency, logger) or []}
    if oids:
        stored = [r["a"] for r in await query(
            f'SELECT DISTINCT {stored_col} AS a FROM {table} '
            f"WHERE {stored_col} IS NOT NULL AND trim({stored_col}) <> ''")]
        omap = await agencyalias.resolve_many(_PgAdapter(), stored, logger)
        hits |= {x for x in stored if omap.get(x.strip()) in oids}
    hits = sorted(hits)
    # ⚠ A term under 4 characters matches a WORD, never a substring: "%DEP%" is inside
    # every "DEPARTMENT" and returned 56,851 of 62,932 contract rows (prod, 2026-10-11);
    # measured, no stored agency string carries a short acronym as a word, so the
    # boundary loses nothing (8 acronyms had reached 62 strings by substring).
    raw_sql, raw = _raw_agency_match(agency, param_idx, column)
    if hits:
        return (f"({raw_sql} OR {column} = ANY(${param_idx + 1}))", [raw, hits], param_idx + 2)
    return (raw_sql, [raw], param_idx + 1)


def _found(n: int, limit: int, what: str) -> str:
    """"Found N" only when N is the whole match (fewer rows than the limit); at the limit
    the true count is not known, so it says "Showing" (review 2026-11-14 L18)."""
    if n < limit:
        return f"Found {n} {what}"
    return f"Showing {n} {what} (the first {limit}; more may match)"


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_database_overview() -> str:
    """
    Get a summary of all available data in the Databook database.
    
    Returns counts for organizations, titles, notices, capital projects, and more.
    Use this to understand what data is available before diving into specifics.
    """
    tables = [
        ("wegov_orgs", "Organizations (agencies, boards, offices)"),
        # ⚠ Row grains, not headcounts (2026-10-02): the Civil List publishes one
        # row per employee per CALENDAR YEAR (2014-2025 on prod), and `contracts`
        # one row per AMENDMENT. Both labels once read as counts of people and of
        # contracts, and an agent quoted them as such.
        ("civillist", "Civil List rows (one per employee per calendar year, not a headcount)"),
        ("nyccivilservicetitles", "Civil service job titles"),
        ("crol", "City Record notices (CROL)"),
        ("contracts", "Procurement contract rows (one per amendment)"),
        ("vendors", "Registered vendors"),
        # ⚠ Every row PASSPort publishes, of every status (Planned, Released, Responses
        # Received, Selections Made, Closed), an EPIN often repeated. It was labelled
        # "Active solicitations: 12,684" (MCP audit 2026-12-02); the open count is
        # printed beneath it, by the one definition (modules/solicitationscope).
        ("solicitations", "Solicitation rows (every status, past and present; an EPIN can repeat)"),
    ]
    
    results = ["**Databook Database Overview**\n"]
    
    # Use pg_class estimated counts — instant instead of COUNT(*) full scans
    table_names = [t[0] for t in tables]
    try:
        rows = await query(
            """
            SELECT relname, reltuples::bigint AS c
            FROM pg_class
            WHERE relname = ANY($1)
              AND relkind = 'r'
            """,
            table_names
        )
        count_map = {r["relname"]: r["c"] for r in rows}
    except Exception as e:
        logger.error(f"[overview] table counts unavailable: {exc_str(e)}")
        count_map = {}

    for table, description in tables:
        # ⚠ A count that could not be read is "not available", never "0 records"
        # (review 2026-11-14 M13): the query failing, or a table it did not find.
        count = count_map.get(table)
        if count is None:
            results.append(f"- **{description}**: count not available right now")
        elif count >= 0:
            results.append(f"- **{description}**: {count:,} records")
        else:
            results.append(f"- **{description}**: (stats pending)")
        if table == "contracts":
            # The figure to quote: each contract once (modules/contractgrain).
            # An exact count, ~0.1s over ~56k rows, where the rest are estimates.
            try:
                n = await query_one(
                    f"SELECT count(DISTINCT {contractgrain.KEY}) FILTER (WHERE {contractgrain.REGISTERED}) AS reg, "
                    f"count(DISTINCT {contractgrain.KEY}) FILTER (WHERE NOT ({contractgrain.REGISTERED})) AS pend "
                    f"FROM contracts")
                results.append(f"- **Registered procurement contracts (amendments merged)**: {int(n['reg']):,}")
                results.append(f"- **Contract rows still in approval (no contract id yet; not committed)**: {int(n['pend']):,}")
            except Exception as e:
                logger.warning(f"[overview] distinct contract count failed: {exc_str(e)}")
        if table == "solicitations":
            # The figures to quote: one solicitation per EPIN, and the open ones by the
            # definition get_open_solicitations and the Workspace use.
            try:
                today = datetime.now(ZoneInfo("America/New_York")).date()
                n = await query_one(
                    f"SELECT (SELECT count(DISTINCT \"EPIN\") FROM solicitations "
                    f"        WHERE coalesce(trim(\"EPIN\"), '') <> '') AS epins, "
                    f"       count(*) FILTER (WHERE x.status = 'Released') AS released, "
                    f"       count(*) FILTER (WHERE x.status = 'Planned') AS planned "
                    f"FROM ({solicitationscope.UPCOMING_SQL}) x", today)
                results.append(f"- **Solicitations (one per EPIN)**: {int(n['epins']):,}")
                results.append(f"- **Open or upcoming solicitations**: {int(n['released']):,} released with a "
                               f"due date ahead, and {int(n['planned']):,} planned and released in the last "
                               f"{solicitationscope.PLANNED_RECENT_DAYS} days (get_open_solicitations lists them)")
            except Exception as e:
                logger.warning(f"[overview] open solicitation count failed: {exc_str(e)}")
                results.append("- **Open or upcoming solicitations**: count not available right now")

    # ⚠ Capital projects are counted from the site's spine (/get/capital/overview),
    # one row per project. This line read "Capital projects: 72,437 records" until
    # 2026-10-12: every row of every vintage of the series NYC retired in 2023.
    ov = await _ds_get("/get/capital/overview")
    if ov:
        results.append(f"- **Capital projects**: {ov.get('projects', 0):,} projects, "
                       f"{ov.get('in_current_plan', 0):,} of them in the current Capital Commitment Plan "
                       f"({_cap_sources(ov.get('sources'))})")
    else:
        results.append("- **Capital projects**: count not available right now")

    return "\n".join(results)


# ============================================================================
# Organization Tools
# ============================================================================

# NYCHA's org id (as routers/search.py and NychaController). NYCHA's own finances
# (its contracts and payments) are on its org profile and are kept out of the chat's
# procurement tools by owner decision (2026-10-07).
NYCHA_ORG_ID = 170020034


def _split_list(v) -> list:
    """NYC's registry ships several values in one field, `;`-separated."""
    return [p.strip() for p in str(v or "").split(";") if p.strip()]


async def _registry_facts(org_ids) -> dict:
    """{org_id: {"acronym", "former", "reports_to"}} from NYC's organization registry
    (OTI t3jq-9nkf) as adopt_nyc_orgs.py stores it in `nyc_org_enrichment`.

    ⚠⚠ WHY THE ORG TOOLS READ IT (defects 4 and 42, measured on prod 2026-10-12):
      * `wegov_orgs.parent_org_id` holds ONE parent: adopt_nyc_orgs.first_parent takes
        the first of OTI's `;`-separated list, so the Office of the Special Narcotics
        Prosecutor, which reports to all five District Attorneys, read "Part of:
        District Attorney - Bronx". The registry's full list is printed instead.
      * `wegov_orgs.alternate_name` for OTI is still the legacy "DOITT"; the registry's
        acronym is "OTI", with "DoITT" as its former one.
    An org the registry does not cover (or a database without the table) gets {}:
    the tools then print the register's own values, as before.
    """
    ids = sorted({int(i) for i in org_ids or [] if str(i).isdigit()})
    if not ids:
        return {}
    try:
        rows = await query(
            "SELECT DISTINCT ON (org_id) org_id, acronym, alternate_or_former_acronyms AS former, "
            "reports_to FROM nyc_org_enrichment WHERE org_id = ANY($1::int[]) "
            "ORDER BY org_id, nyc_record_id", ids)
    except Exception as e:
        logger.warning(f"[orgs] registry facts unavailable, printing the register's own: {exc_str(e)}")
        return {}
    return {int(r["org_id"]): {"acronym": (r.get("acronym") or "").strip(),
                               "former": _split_list(r.get("former")),
                               "reports_to": _split_list(r.get("reports_to"))} for r in rows}


def _org_acronym(on_file, reg: dict) -> tuple:
    """(current acronym, [former or other acronyms]) for one org.

    NYC's registry acronym wins when it has one (OTI, not the legacy DOITT on file);
    the acronym on our record is then listed as a former/other one unless it is the
    same. Without a registry acronym, the one on file stands."""
    ours = (on_file or "").strip()
    cur = (reg or {}).get("acronym") or ""
    if not cur:
        return ours, []
    others = []
    for a in list((reg or {}).get("former") or []) + ([ours] if ours else []):
        if a.upper() != cur.upper() and a.upper() not in {o.upper() for o in others}:
            others.append(a)
    return cur, others


def _acronym_text(on_file, reg: dict) -> str:
    cur, others = _org_acronym(on_file, reg)
    if not cur:
        return ""
    return cur + (f" (former: {', '.join(others)})" if others else "")


def _org_parent_text(parent_name, reg: dict) -> str:
    """The org's parent as a reader should read it. NYC's registry lists SEVERAL for
    five records (the Special Narcotics Prosecutor reports to all five District
    Attorneys; FISA, OPA and the PPB to the Mayor and the Comptroller): print them all,
    never the one the register's single parent link happens to hold."""
    several = (reg or {}).get("reports_to") or []
    if len(several) > 1:
        return f"jointly, {'; '.join(several)} (per NYC's organization registry)"
    return parent_name or ""


async def _nycha_note(term: str):
    """NYCHA's own finances are out of the procurement tools by owner decision: when the
    term names NYCHA, say so and link its profile, never "no agency matches"."""
    t = " ".join((term or "").split())
    if not t:
        return None
    if t.isdigit():
        hit = int(t) == NYCHA_ORG_ID
    else:
        try:
            ids = await agencyalias.org_ids_for_term(lambda sql, prm: query(sql, *prm), t, logger) or []
        except Exception as e:
            logger.warning(f"[nycha] org lookup failed for {t!r}: {exc_str(e)}")
            ids = []
        hit = str(NYCHA_ORG_ID) in {str(i) for i in ids}
    if not hit:
        return None
    return (f"'{t}' is the New York City Housing Authority (NYCHA). NYCHA's own finances (its contracts "
            f"and its payments) are not in this tool: Databook keeps them out of the chat by owner decision "
            f"(2026-10-07), so this is not a finding that NYCHA has none. They are on NYCHA's Databook "
            f"profile, under Finances & Procurement: {SITE}/o/{NYCHA_ORG_ID}-nyc-housing-authority")


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def search_organizations(query_text: str, limit: int = 20) -> str:
    """
    Find NYC organizations in Databook's register by name, acronym or former name.

    Resolves acronyms (current and legacy: "OTI" and "DOITT" both find the Office
    of Technology and Innovation), the other names Databook knows an agency by, and
    a record that was retired and merged into another (its name finds the record it
    was merged into). A 3-letter term matches only a whole word. City government
    bodies rank first; every row states its kind, and the register also holds
    unions, political clubs, political consultants, BIDs and publications, which
    are labelled "not a City body". Each row links its Databook page.

    Args:
        query_text: An organization's name (or part of it, 4+ characters), acronym or former name
        limit: Maximum number of results (default 20, max 50)
    """
    limit = max(1, min(limit, 50))
    term = " ".join((query_text or "").split())
    if not term:
        return "Give an organization's name, acronym or former name to search for."
    found, unresolved = await agencyalias.search_orgs(_PgAdapter(), term, logger)
    gone = [f"\"{u['name']}\" (ID {u['id']}) is a retired record with no live successor on file."
            for u in unresolved]
    if not found:
        return "\n".join([f"No organization in Databook's register matches '{term}' (searched names, "
                          f"acronyms, other known names and records merged into others)."] + gone)

    shown = found[:limit]
    parents = {r["id"]: r["parent_name"] for r in await query(
        "SELECT o.id, par.name AS parent_name FROM wegov_orgs o{pjoin} WHERE o.id = ANY($1::int[])".format(
            pjoin=await _parent_join()), [r["id"] for r in shown])}
    registry = await _registry_facts([r["id"] for r in shown])
    head =(f"**{len(found)} organization(s) match '{term}'**"
            + (f" (showing the first {len(shown)})" if len(found) > len(shown) else "")
            + ". City government is listed first; every row states its kind.\n")
    results, trows = [head], []
    for i, r in enumerate(shown, 1):
        url = f"{SITE}/o/{r['id']}-{slugify(r['name'])}"
        reg = registry.get(int(r["id"])) or {}
        cur, former = _org_acronym(r.get("alternate_name"), reg)
        names = ([cur] if cur else []) + former
        akas = [a for a in agencyalias.akas_for(r["id"], logger)
                if a.upper() not in {n.upper() for n in names + [r["label"]]}]
        ident = (f" (acronym: {_acronym_text(r.get('alternate_name'), reg)})" if cur else "") + \
                (f" (also known as: {', '.join(akas)})" if akas else "")
        kind = f"{r['type']} (City government)" if r["rank"] == 0 else f"{r['type'] or 'Type not recorded'} ({r['group'].split(': ', 1)[-1]})"
        parent = _org_parent_text(parents.get(r["id"]), reg)
        results.append(
            f"{i}. **{r['label']}**{ident} [ID: {r['id']}]\n"
            f"   Kind: {kind}" + (f" · Part of: {parent}" if parent else "") + "\n"
            + (f"   Matched: {r['via']}\n" if r.get("via") else "")
            + f"   Page: {url}")
        trows.append({"name": r["label"], "url": url, "id": str(r["id"]), "type": r["type"] or "",
                      "kind": "City government" if r["rank"] == 0 else r["group"].split(": ", 1)[-1],
                      "parent": parent or "", "matched": r.get("via") or ""})
    results += gone
    table = _art_table(
        "organizations", f"Organizations matching '{term}'",
        [("name", "Organization", "link", "url"), ("id", "ID", "text"), ("type", "Type", "text"),
         ("kind", "Kind", "text"), ("parent", "Part of", "text"), ("matched", "Matched", "text")],
        trows, total=len(found), source_url=f"{SITE}/organizations/all",
        note="City government first. The register also holds unions, political clubs, consultants, BIDs "
             "and publications; each is labelled not a City body.")
    return _with_artifacts("\n".join(results), table)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_organization_profile(org_id: int) -> str:
    """
    Get detailed profile for a specific NYC organization.
    
    Args:
        org_id: The organization ID (from search_organizations)
    
    Returns:
        Complete organization profile with stats
    """
    # ⚠ Deliberately NOT filtered by retired_at: a lookup by id is a permalink,
    # and answering "not found" for an org that plainly exists is worse than
    # answering with a redirect. The retirement is surfaced below instead.
    # `merged_into` is selected only when the column exists (see _live_orgs).
    _retire_cols = (", o.retired_at, o.merged_into" if await _live_orgs() else
                    ", NULL::timestamptz AS retired_at, NULL::int AS merged_into")
    org = await query_one(
        f"""
        SELECT o.id, o.name, o.type, o.alternate_name AS acronym,
               par.name AS parent_name,
               o.url AS website, o.main_address AS address,
               o.main_phone AS phone, o.description, o.last_updated,
               o.display_name{_retire_cols}
        FROM wegov_orgs o{await _parent_join()}
        WHERE o.id = $1
        """,
        org_id
    )

    if not org:
        return f"Organization with ID {org_id} not found"

    if org.get("retired_at"):
        successor = await query_one(
            "SELECT id, name FROM wegov_orgs WHERE id = $1", org["merged_into"]
        ) if org.get("merged_into") else None
        note = (f" It was merged into **{successor['name']}** "
                f"(ID: {successor['id']}), which is the record to use."
                if successor else "")
        return (f"⚠ **{org['name']}** (ID: {org_id}) is a RETIRED duplicate "
                f"record and is no longer served.{note}")
    
    # ⚠⚠ Each figure is read at THIS organization's own latest fiscal year, and the year
    # is printed with it (defect 6). Until 2026-10-12 both were read at the latest year
    # ANY agency reports and printed with no year: OTI has no FY2025 headcount row, so
    # its headcount read "N/A" while the site shows 1,526 for FY2024.
    headcount, spending = await _org_latest_fy(org_id, "headcountactualsfunding", '"HEADCOUNT"', 1), \
        await _org_latest_fy(org_id, "expenseactualsfunding", '"AMOUNT"', 1000)

    # ⚠ No capital count here: until 2026-10-12 this was a count of the series NYC
    # retired in 2023 (Parks read 1,363 against its capital tab's 2,798). The tab and
    # get_agency_projects carry the current figures.

    reg = (await _registry_facts([org["id"]])).get(int(org["id"])) or {}
    acronym = _acronym_text(org.get("acronym"), reg)
    parent = _org_parent_text(org.get("parent_name"), reg)
    # ⚠ NYC's Headcount Actuals and Expense Actuals (by funding) cover only some large agencies
    # (26 measured 2026-12-03), so most bodies with a budget (LPC, TLC, CCRB, DCWP...) have no
    # row. A bare "not reported" read as "this agency reports no staff or spending": point to
    # the sources that do carry them (Citywide Payroll; Checkbook's expense budget).
    hc = (f"{int(headcount['total']):,} in FY{headcount['fy']}{headcount['note']}" if headcount
          else "not in NYC's Headcount Actuals, which covers only some large agencies. The people "
               "it pays each year are in get_agency_workforce (Citywide Payroll)")
    sp = (f"{format_currency(spending['total'])} in FY{spending['fy']}{spending['note']}" if spending
          else "not in NYC's Expense Actuals, which covers only some large agencies. Its adopted, "
               "modified and spent expense budget is in get_agency_budget (Checkbook NYC)")
    # The register's display name is the name in use today (NYC Public Schools, not the
    # Department of Education it is filed under); the name on file is noted beneath it.
    # A name differing only by the City's "#" (a community board) is not repeated (orgname.filed_as).
    title = orgname.shown(org)
    filed = (f"(recorded in Databook's register as {orgname.filed_as(org)})\n"
             if orgname.filed_as(org) else "")

    profile = f"""
**{title}**
{filed}{f"({acronym})" if acronym else ""}

**Basic Info:**
- Type: {org['type']}
- ID: {org['id']}
{f"- Part of: {parent}" if parent else "- Part of: N/A"}
- Website: {org.get('website') or 'N/A'}
- Phone: {org.get('phone') or 'N/A'}

**Statistics** (each at this organization's latest fiscal year with a figure; NYC's fiscal year FY2025 = July 2024 to June 2025):
- Headcount (actual): {hc}
- Spending (actual): {sp}
- Capital projects: see get_agency_projects, or the capital tab https://databook.nyc/o/{org['id']}-{slugify(org['name'])}/projects
"""

    if org.get('description'):
        # ⚠ Defect 7: this text is Databook's own, mostly written in 2021-22, and it
        # read as current fact ("DoITT provides…", NYCHA's "326 developments"). Say whose
        # it is and when its record was last edited, and that its figures are not current.
        edited = str(org.get("last_updated") or "").strip()[:7]
        desc = org['description']
        profile += (f"\n**Databook's description** (written by Databook, not NYC"
                    + (f"; its record was last edited {edited}" if edited else "; undated")
                    + "; names and figures in it may be out of date, so do not quote them as current):\n"
                    + (desc[:500] + "..." if len(desc) > 500 else desc))

    profile += await _org_recent_news(org["id"])
    return profile.strip()


async def _org_latest_fy(org_id, table: str, col: str, scale: int):
    """{"fy", "total", "note"} for this org's own latest fiscal year in `table`, or None
    when the org has no row with a figure. `note` says when that year is older than the
    dataset's latest year, so an old figure never reads as this year's."""
    row = await query_one(
        f"""
        SELECT "FISCAL YEAR" AS fy, SUM({_num(col)} * {int(scale)}) AS total,
               (SELECT MAX("FISCAL YEAR") FROM {table}) AS latest
        FROM {table}
        WHERE "wegov-org-id" = $1
        GROUP BY "FISCAL YEAR"
        HAVING SUM({_num(col)}) IS NOT NULL
        ORDER BY "FISCAL YEAR" DESC
        LIMIT 1
        """,
        str(org_id)
    )
    if not row or row.get("total") is None:
        return None
    fy, latest = str(row["fy"]).strip(), str(row.get("latest") or "").strip()
    note = (f" (its latest year in the dataset; the dataset runs to FY{latest})"
            if latest and latest != fy else "")
    return {"fy": fy, "total": row["total"], "note": note}


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_organization_notices(org_id: int, limit: int = 10) -> str:
    """
    Get recent City Record notices for an organization.
    
    Args:
        org_id: The organization ID
        limit: Maximum notices to return (default 10, max 50)
    
    Returns:
        List of recent notices for the organization, newest PUBLISHED first. Each
        notice gives its publication date and, for a hearing or meeting, the date it
        is HELD and where (a hearing is not held on the day it is announced).
    """
    limit = max(1, min(int(limit or 1), 50))  # limit=0 read as "none found" (review 2026-11-14 L18)
    
    rows = await query(
        f"""
        SELECT "StartDate", "SectionName", "ShortTitle", "RequestID",
               "TypeOfNoticeDescription", "wegov-org-id", {crolnotice.EVENT_COLUMNS}
        FROM crol
        WHERE "wegov-org-id" = $1
        ORDER BY start_date_parsed DESC
        LIMIT $2
        """,
        str(org_id), limit
    )
    
    if not rows:
        return f"No notices found for organization ID {org_id}"
    
    results = [f"**Recent City Record Notices ({len(rows)} shown, newest publication date first):**\n"]
    if crolnotice.is_us_supreme_court(org_id):
        results.append(f"Filed by the {crolnotice.NYS_SUPREME_COURT}: {crolnotice.NYS_SUPREME_COURT_NOTE}.\n")
    for r in rows:
        results.append(_notice_entry(r, agency=False))
    
    return "\n".join(results)


# ============================================================================
# City news: what the City's own newsrooms published (modules/citynews, feed_item)
# ============================================================================
#
# build_city_news.py reads each newsroom in api/seed/feed_sources.json (the Mayor, agencies, the
# Council, the Comptroller, Borough Presidents, District Attorneys, community boards) every 3 to 12
# hours into feed_item. Each source names the organization that publishes it, so an org's news is
# its sources' items: no matching on words. The item's text is the publisher's own (headline, date,
# its own summary), never rewritten. One release posted by several newsrooms is one item
# (citynews.city_merge, the News page's own dedupe). Same reads as the site: /news, the org News tab.

NEWS_MAX = 50
NEWS_PROFILE_SHOW = 5        # releases get_organization_profile lists
NEWS_TZ = ZoneInfo("America/New_York")
NEWS_FETCH = 2000            # rows read before the dedupe; a window holding more says "at least"
NEWS_KINDS = {"news": ("news",), "meetings": ("meeting",), "documents": ("document",),
              "all": ("news", "meeting", "document")}
NEWS_HEADS = {"news": "City news", "meetings": "Board meetings", "documents": "Board notices and agendas",
              "all": "City news, board meetings and notices"}
NEWS_PLACES = {"news": "City newsrooms", "meetings": "community board calendars",
               "documents": "community boards' notice pages", "all": "City newsrooms and board pages"}
NEWS_KIND_WORDS = {"news": "news release", "meeting": "meeting", "document": "notice or agenda"}
_NEWS_WORD = re.compile(r"[\w’']+", re.U)

# Items of the sources asked for, dated in [since, until] (an undated item by the day Databook first
# saw it), each of the query's words at the start of a word in the headline or the publisher's summary.
NEWS_ITEMS_SQL = """
SELECT id, source, url, title, published_on::text AS published_on, summary, first_seen FROM feed_item
WHERE source = ANY($1::text[])
  AND coalesce(published_on, (first_seen AT TIME ZONE 'America/New_York')::date) BETWEEN $2::date AND $3::date
  AND NOT EXISTS (SELECT 1 FROM unnest($4::text[]) w
                  WHERE (title || ' ' || coalesce(summary, '')) !~* w)
ORDER BY coalesce(published_on, (first_seen AT TIME ZONE 'America/New_York')::date) DESC, id DESC
LIMIT $5
"""


def _news_words(text: str) -> list:
    """Each word of a search as a Postgres pattern matching it at the START of a word ("exam" finds
    "exams"), never inside one: a bare substring on a short token is not a search (CLAUDE.md)."""
    out = []
    for w in _NEWS_WORD.findall(text or ""):
        w = w.strip("'’")
        if len(w) >= 2:
            out.append(r"\m" + "".join(c if c.isalnum() else "[’']" if c in "'’" else "\\" + c for c in w))
    return out


def _news_day(value, default):
    """A date argument ("2026-11-01" or "November 1, 2026") as a date, the default when empty, or
    False when it is not a date."""
    if not str(value or "").strip():
        return default
    iso = datetext.order(value)
    return datetime.fromisoformat(iso).date() if iso else False


def _news_org_url(org_id, name: str) -> str:
    return f"https://databook.nyc/o/{org_id}-{slugify(name)}/news"


def _news_line(i: dict, show_kind: bool) -> str:
    also = f"; also posted by {', '.join(i['also'])}" if i.get("also") else ""
    kind = f" ({NEWS_KIND_WORDS.get(i.get('kind'), 'news')})" if show_kind else ""
    head = f"- **{i['title']}**{kind}: {i['publisher']}, {datetext.date(i['date'])}{also}"
    summ = (i.get("summary") or "").strip()
    return head + (f"\n  {summ}" if summ else "") + f"\n  {i['url']}"


async def _news_read(source_ids: list, since, until, words: list, cap: int):
    """The rows, or None when the store does not exist here yet (the fetcher has never run)."""
    ok = await query_one(f"{citynews.EXISTS_SQL} AS ok")
    if not (ok or {}).get("ok"):
        return None
    rows = await query(NEWS_ITEMS_SQL, source_ids, since, until, words, cap)
    return rows


async def _news_orgs(sources: dict) -> dict:
    """Each publishing organization's register row {id, type, name, shown}, by id (text), retired ones out."""
    return {r["id"]: r for r in await query(citynews.ORGS_SQL, citynews.org_ids(sources))}


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def search_city_news(query_text: str = "", org: str = "", since: str = "", until: str = "",
                           kind: str = "news", limit: int = 20) -> str:
    """
    Search what the City's own newsrooms published: press releases and statements of the Mayor,
    agencies, the City Council, the Comptroller, the Public Advocate, Borough Presidents and District
    Attorneys, and community boards' meetings and notices. Databook reads each newsroom's latest page
    every 3 to 12 hours; each item is the publisher's own headline, date and summary, never rewritten,
    with the link to the publisher's own page. One release posted by several newsrooms is one item.

    Args:
        query_text: words that must ALL appear in the headline or the publisher's summary, each at the
            start of a word ("exam" finds "exams"). Empty: everything in the window.
        org: an organization's id (from search_organizations) or its name or acronym ("DCAS",
            "Comptroller"). Empty: every newsroom Databook reads.
        since: earliest date, "2026-11-01" or "November 1, 2026" (default: 90 days ago; for meetings, today).
        until: latest date (default: today; for meetings, a month ahead).
        kind: "news" (releases and statements, the default), "meetings" (community boards' meetings),
            "documents" (boards' posted notices and agendas) or "all".
        limit: items to list (default 20, max 50), newest first.

    Returns:
        Items newest first, each with its headline, publisher, date, the publisher's summary and the
        City's own URL; how many matched; and where to read more on Databook.
    """
    limit = max(1, min(int(limit or 1), NEWS_MAX))
    kind = (kind or "news").strip().lower()
    kinds = NEWS_KINDS.get(kind)
    if not kinds:
        return f'Unknown kind "{kind}": use one of {", ".join(NEWS_KINDS)}.'
    today = datetime.now(NEWS_TZ).date()
    ahead = "meeting" in kinds
    since_d = _news_day(since, today if kind == "meetings" else today - timedelta(days=citynews.DAYS))
    until_d = _news_day(until, today + timedelta(days=citynews.ORG_AHEAD_DAYS) if ahead else today)
    if since_d is False or until_d is False:
        return 'A date must read like "2026-11-01" or "November 1, 2026".'
    if since_d > until_d:
        return f"The window is empty: {datetext.date(since_d)} is after {datetext.date(until_d)}."

    sources = citynews.load_sources()
    try:
        orgs = await _news_orgs(sources)
    except (asyncpg.PostgresError, OSError, asyncio.TimeoutError) as e:
        logger.error("[search_city_news] orgs: %s", exc_str(e))
        return "City news could not be read just now (the error was logged). Try again shortly."
    publishing = set(citynews.org_ids(sources))
    wanted, org_label = None, ""
    term = (org or "").strip()
    if term:
        if term.isdigit():
            ids = {int(term)}
        else:
            ids = {int(i) for i in await agencyalias.org_ids_for_term(
                lambda sql, prm: query(sql, *prm), term, logger) or []}
        if not ids:
            return (f'No organization matches "{term}". Find its id with search_organizations, or search '
                    f"every newsroom by leaving org empty.")
        wanted = ids & publishing
        if not wanted:
            names = await query(f"SELECT id, {orgname.sql()} AS shown FROM wegov_orgs WHERE id = ANY($1::int[]) "
                                "ORDER BY id LIMIT 5", sorted(ids))
            who = ", ".join(f"{r['shown']} (ID {r['id']})" for r in names) or f'"{term}"'
            return (f"Databook reads no newsroom of {who}: its news is not in Databook. Databook reads the "
                    f"newsrooms of {len(publishing)} organizations; search them all by leaving org empty "
                    f"(a release that names it may still be there), or see https://databook.nyc/news.")
        org_label = ", ".join(orgs[str(i)]["shown"] for i in sorted(wanted) if str(i) in orgs)
    srcs = [s for s in sources.values()
            if citynews.kind(s["reader"]) in kinds
            and (wanted is None or (str(s.get("org_id") or "").isdigit() and int(s["org_id"]) in wanted))]
    if not srcs:
        return (f"{org_label or 'Databook'} has no {kind} source Databook reads"
                + (": try kind=\"all\"." if kind != "all" else "."))
    words = _news_words(query_text)
    try:
        rows = await _news_read([s["id"] for s in srcs], since_d, until_d, words, NEWS_FETCH)
    except (asyncpg.PostgresError, OSError, asyncio.TimeoutError) as e:
        logger.error("[search_city_news] items: %s", exc_str(e))
        return "City news could not be read just now (the error was logged). Try again shortly."
    if rows is None:
        return "Databook has not read the City newsrooms on this server yet."
    by_id = {s["id"]: s for s in srcs}
    merged = citynews.city_merge(srcs, orgs, rows, until_d)
    for i in merged:
        i["kind"] = citynews.kind(by_id[i["source"]]["reader"])
    if ahead:                                       # meetings soonest first from today, then the past newest first
        up = sorted((i for i in merged if i["date"] >= today.isoformat()), key=lambda i: (i["date"], i["url"]))
        merged = up + [i for i in merged if i["date"] < today.isoformat()]
    n = len(merged)
    window = f"{datetext.date(since_d)} to {datetext.date(until_d)}"
    what = (f'matching "{query_text.strip()}" ' if words else "")
    n_pub = len({str(s.get("org_id")) for s in srcs})
    scope = f"by {org_label}" if org_label else f"in the {n_pub} {NEWS_PLACES[kind]} Databook reads"
    if not n:
        out = [f"No {kind} item {what}{scope}, {window}."]
        if since_d >= today - timedelta(days=citynews.DAYS):
            out.append("Try fewer or other words, a wider window (since=), or kind=\"all\".")
    else:
        more = "at least " if len(rows) >= NEWS_FETCH else ""
        out = [f"**{NEWS_HEADS[kind]} {scope}** ({window}): {more}{n} item{'s' if n != 1 else ''} {what}".rstrip()
               + (f", newest {min(n, limit)} shown" if n > limit else "") + ":\n"]
        out += [_news_line(i, kind == "all" or ahead) for i in merged[:limit]]
    out.append("\nSource: each organization's own newsroom, read by Databook every 3 to 12 hours (headline, "
               "date and the publisher's own summary, not rewritten). A release states its publisher's own "
               "claims. Databook reads each newsroom's latest page, so releases older than about "
               f"{citynews.DAYS} days may be missing.")
    if wanted and len(wanted) == 1:
        (oid,) = wanted
        out.append(f"On Databook: {_news_org_url(oid, orgs.get(str(oid), {}).get('name') or org_label)}")
    else:
        out.append("On Databook: https://databook.nyc/news")
    return "\n".join(out)


async def _org_recent_news(org_id) -> str:
    """The profile's "Recent news" block: the organization's own newsroom, newest NEWS_PROFILE_SHOW
    releases of the last citynews.DAYS; "" when Databook reads no newsroom of it."""
    sources = citynews.load_sources()
    srcs = [s for s in citynews.org_sources(sources, org_id) if citynews.kind(s["reader"]) == "news"]
    if not srcs:
        return ""
    today = datetime.now(NEWS_TZ).date()
    try:
        orgs = await _news_orgs(sources)
        rows = await _news_read([s["id"] for s in srcs], today - timedelta(days=citynews.DAYS), today, [],
                                NEWS_PROFILE_SHOW * 4)
    except (asyncpg.PostgresError, OSError, asyncio.TimeoutError) as e:
        logger.error("[get_organization_profile] news %s: %s", org_id, exc_str(e))
        return "\n**Recent news from its own newsroom:** could not be read just now (search_city_news may work)."
    if rows is None:
        return ""
    items = citynews.city_merge(srcs, orgs, rows, today)[:NEWS_PROFILE_SHOW]
    head = (f"\n**Recent news from its own newsroom** (its own headlines, last {citynews.DAYS} days; "
            f"more with search_city_news(org=\"{org_id}\")):")
    if not items:
        return head + f"\n- No release in the last {citynews.DAYS} days."
    return head + "\n" + "\n".join(f"- {datetext.date(i['date'])}: {i['title']} {i['url']}" for i in items)



# ============================================================================
# Civil Service Title Tools
# ============================================================================

# ⚠⚠ PAY RATES IN THESE SOURCES CARRY NO UNIT. The title list's "Minimum/Maximum Salary
# Rate" and the Civil List's "SALARY RATE" are rates in whatever unit the title is paid
# in: per year, per day or per hour, and neither source says which (the Civil List's
# PAY CLASS codes have no published dictionary). Printed bare, "$15.30" read as a salary
# and "$17.50 - $21.90" as a yearly band (measured 2026-10-12). So every rate is printed
# with the unit INFERRED from its size, and says it is inferred; a 0 or missing rate is
# "no rate published", never "$0.00".
_RATE_UNIT_NOTE = ("the unit is inferred from the size of the rate, because the source does not "
                   "state it (under $100: per hour; $100 to $999: per hour or per day; $1,000 or "
                   "more: per year, annual or prorated annual)")


def _rate_value(v):
    """A positive float from a rate column (text like '$ 69,339.00' or numeric), else None."""
    if v is None:
        return None
    try:
        f = float(str(v).replace('$', '').replace(',', '').strip())
    except (TypeError, ValueError):
        return None
    return f if f > 0 else None


def _rate_unit(v: float) -> str:
    if v < 100:
        return "per hour"
    if v < 1000:
        return "per hour or per day"
    return "per year"


def _rate_label(v) -> str:
    """One rate with its inferred unit, or 'no rate recorded'."""
    f = _rate_value(v)
    if f is None:
        return "no rate recorded"
    return f"{format_currency(f)} {_rate_unit(f)}, unit inferred"


def _band_label(lo, hi) -> str:
    """A title's published band with its inferred unit; never '$0.00 - $0.00'."""
    lo_f, hi_f = _rate_value(lo), _rate_value(hi)
    if lo_f is None and hi_f is None:
        return "no salary rate published"
    if lo_f is None:
        return f"up to {format_currency(hi_f)} {_rate_unit(hi_f)} (inferred)"
    if hi_f is None:
        return f"from {format_currency(lo_f)} {_rate_unit(lo_f)} (inferred)"
    if _rate_unit(lo_f) != _rate_unit(hi_f):
        return (f"{format_currency(lo_f)} - {format_currency(hi_f)} (unit unclear: the band "
                f"spans rates of different sizes and the source does not state the unit)")
    if lo_f == hi_f:
        return f"{format_currency(hi_f)} {_rate_unit(hi_f)} (inferred; one rate, no range)"
    return f"{format_currency(lo_f)} - {format_currency(hi_f)} {_rate_unit(hi_f)} (inferred)"


def _pubdate(v):
    """The Position Schedule's YYYYMMDD publication date as YYYY-MM-DD."""
    s = str(v or '').strip()
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:]}"
    return s or None


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def search_civil_titles(query_text: str, limit: int = 20) -> str:
    """
    Search NYC civil service job titles (the City's title list, NYC Open Data nzjr-3966).

    Each title is listed once, with one salary band per ASSIGNMENT LEVEL (a title can
    have several), the union and the standard weekly hours. A band is the title list's
    incumbent minimum and maximum rate, not anyone's pay; its unit (per year / day /
    hour) is not stated by the source and is inferred from its size.

    Args:
        query_text: Title name or code to search (partial match)
        limit: Maximum titles (default 20, max 50)
    """
    limit = max(1, min(limit, 50))

    # The limit counts TITLES; every assignment level of each title is then listed.
    rows = await query(
        """
        WITH hit AS (
            SELECT trim("Title Code") AS code, min("Title Description") AS title
            FROM nyccivilservicetitles
            WHERE "Title Description" ILIKE $1 OR "Title Code" ILIKE $1
            GROUP BY trim("Title Code")
            ORDER BY min("Title Description"), trim("Title Code")
            LIMIT $2
        )
        SELECT h.code, h.title, t."Assignment Level" AS level,
               t."Minimum Salary Rate" AS min_salary, t."Maximum Salary Rate" AS max_salary,
               t."Standard Hours" AS std_hours, t."Union Description" AS union_name
        FROM hit h
        JOIN nyccivilservicetitles t ON trim(t."Title Code") = h.code
        ORDER BY h.title, h.code, t."Assignment Level"
        """,
        f"%{query_text}%", limit
    )

    if not rows:
        return f"No civil service titles found matching '{query_text}'"

    titles = {}
    for r in rows:
        titles.setdefault(r['code'], []).append(r)

    results = [f"**{_found(len(titles), limit, 'title(s) matching ' + repr(str(query_text)))}** "
               f"(NYC civil service title list, NYC Open Data nzjr-3966).",
               "A band is the title's published minimum to maximum rate, not anyone's pay; "
               f"{_RATE_UNIT_NOTE}.", ""]
    full = await titlenames.full_names(query)          # names the dataset cut at 30 characters
    for code, levels in titles.items():
        name = full.get(titlenames.pad(code)) or levels[0]['title'] or ''
        results.append(f"- **{name}** (Code: {code}) {SITE}/t/{code}")
        for r in levels:
            extra = []
            if r.get('union_name'):
                extra.append(f"union: {r['union_name']}")
            hrs = _rate_value(r.get('std_hours'))
            if hrs:
                extra.append(f"{hrs:g} hours/week")
            level = (r.get('level') or '').strip() or 'not stated'
            results.append(f"  Assignment level {level}: {_band_label(r.get('min_salary'), r.get('max_salary'))}"
                           + (f" · {' · '.join(extra)}" if extra else ""))
    if any(len((r.get(k) or '').strip()) >= 30 for r in rows for k in ('title', 'union_name')):
        results.append("\nTitle and union names are cut at 30 characters in the City's source.")

    return "\n".join(results)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_title_positions(job_code: str, limit: int = 20) -> str:
    """
    How many people held a civil service title on the latest Civil List, the title's
    budgeted positions (Position Schedule), and a sample of Civil List employees.

    "People on the Civil List" counts everyone who held the title at any point in that
    CALENDAR YEAR; it is not the number of positions. Budgeted positions come from the
    Position Schedule (NYC Open Data f4wx-5ve6), its latest publication.

    Args:
        job_code: The job code (e.g., "10026" from search_civil_titles)
        limit: Maximum sample employees (default 20, max 50)
    """
    limit = max(1, min(int(limit or 1), 50))  # limit=0 read as "none found" (review 2026-11-14 L18)
    # The City's tables store title codes padded to 5 ("4905" is 04905; CLAUDE.md
    # "Title codes"), so pad the INPUT once and every query below matches.
    job_code = (job_code or '').strip().upper().rjust(5, '0')

    # Get title info
    title = await query_one(
        """
        SELECT "Title Code" as code, "Title Description" as title
        FROM nyccivilservicetitles
        WHERE TRIM("Title Code") = $1
        """,
        job_code
    )

    if not title:
        return f"Title with code '{job_code}' not found"
    title["title"] = (await titlenames.full_names(query)).get(titlenames.pad(title.get("code"))) or title.get("title")

    # ⚠ ONE OWNER: the counts come from title_summary (build_title_rollups), the same
    # row the title page's Overview and /titles print, so the three never disagree
    # (site_consistency checks the pages). The Civil List is one row per person per
    # CALENDAR YEAR, so the count is one year's, the newest the Civil List has; the
    # positions are the newest Position Schedule publication's.
    summ = await query_one(
        """
        SELECT people, positions, cl_year, ps_publication FROM title_summary WHERE title_code = $1
        """,
        job_code
    ) or {}
    year = summ.get('cl_year')
    people = int(summ['people']) if summ.get('people') is not None else 0

    employees = await query(
        f"""
        SELECT "EMPLOYEE NAME" as name,
               "wegov-org-name" as agency, {_num('"SALARY RATE"')} as salary
        FROM civillist
        WHERE "wegov-service-title-id" = $1 AND "CALENDAR YEAR" = $3
        ORDER BY salary DESC NULLS LAST
        LIMIT $2
        """,
        job_code, limit, str(year)
    ) if year and people else []

    result = f"**{title['title']}** (Code: {title['code']}) {SITE}/t/{str(title['code']).strip()}\n"
    if year and people:
        result += (f"People on the Civil List in calendar year {year} (January 1 to December 31) "
                   f"holding this title: {people:,} (anyone who held it at any point in the year; "
                   f"not a count of positions).\n")
    elif year:
        result += f"No one holds this title on the {year} Civil List, the newest year Databook has.\n"
    else:
        result += "Databook's title figures are not built yet (title_summary is empty).\n"
    pub = str(summ['ps_publication'])[:10] if summ.get('ps_publication') else None
    budget = {'positions': summ.get('positions')}
    if budget and budget.get('positions') is not None:
        result += (f"Budgeted positions: {int(budget['positions']):,} (Position Schedule, NYC Open Data "
                   f"f4wx-5ve6, published {pub}).\n")
    else:
        result += ("Budgeted positions: this title is not in the Position Schedule"
                   + (f" published {pub}" if pub else "") + ".\n")

    if employees:
        result += (f"\n**Sample of Civil List employees, {year} ({len(employees)} shown, highest rate first):**\n"
                   f"Each figure is the Civil List's SALARY RATE, not pay received; {_RATE_UNIT_NOTE}.\n")
        for e in employees:
            result += f"- {e['name']} - {e['agency']} ({_rate_label(e.get('salary'))})\n"

    return result.strip()


def _title_periods(s: dict) -> str:
    """Each figure's period, from the rollup row itself (never typed)."""
    return (f"People: Civil List calendar year {s.get('cl_year')}. Budgeted positions: Position Schedule "
            f"published {str(s.get('ps_publication') or '')[:10]}. Provisionals: DCAS report of "
            f"{str(s.get('prov_date') or '')[:10]}. Open postings: NYC Jobs as published {str(s.get('jobs_as_of') or '')[:10]}.")


def _tn(v):
    """A title count: '—' when the source has no row, never 0 read as 'nobody'."""
    return "—" if v is None else f"{int(v):,}"


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_title_profile(title_code: str, limit: int = 25) -> str:
    """
    One civil service title across the City: how many people hold it, its budgeted
    positions, provisionals, open job postings, active eligible lists, time from exam
    to list, the next exam window, and the same figures for each agency that uses it.
    The figures the title page's Overview shows (no names).

    Args:
        title_code: The title code, e.g. "10251" (from search_civil_titles or find_titles)
        limit: Maximum agencies listed (default 25, max 100)
    """
    code = (title_code or '').strip().upper().rjust(5, '0')
    limit = max(1, min(int(limit or 25), 100))
    s = await query_one("SELECT * FROM title_summary WHERE title_code = $1", code)
    if not s:
        return f"No title with code '{code}' is in Databook's title figures."
    rows = await query(
        "SELECT agency, org_id, people, positions, provisionals, open_postings FROM title_agency "
        "WHERE title_code = $1 ORDER BY people DESC NULLS LAST, positions DESC NULLS LAST, agency LIMIT $2",
        code, limit)
    out = [f"**{s.get('title') or code}** (Code: {code}) {SITE}/t/{code}/overview"]
    if not s.get('in_titles_dataset'):
        out.append("This code is not in the City's civil service titles dataset (its DOE, CUNY and Transit "
                   "codes are left out of it), so no union or salary band is published for it.")
    elif s.get('union_description'):
        out.append(f"Union: {s['union_description']}.")
    out.append(f"- People on the Civil List: {_tn(s.get('people'))} in {s.get('people_agencies') or 0} agencies "
               "(anyone who held the title at any point in the year; not positions)")
    out.append(f"- Budgeted positions: {_tn(s.get('positions'))} in {s.get('positions_agencies') or 0} agencies")
    out.append(f"- Provisional employees: {_tn(s.get('provisionals'))}")
    out.append(f"- Open job postings: {_tn(s.get('open_postings'))}")
    if s.get('lists'):
        out.append(f"- Active eligible lists: {s['lists']} ({_tn(s.get('list_eligibles'))} names), newest established "
                   f"{str(s.get('list_newest_established') or '')[:10]}")
    else:
        out.append("- Active eligible lists: none on record")
    if s.get('ttl_median_days') is not None:
        out.append(f"- Application close to an established list: median {_tn(s['ttl_median_days'])} days over "
                   f"{s.get('ttl_windows')} of {s.get('ttl_closed_windows')} closed windows (calculated by Databook)")
    # One window per (opened, closed): a promotion exam and its open-competitive twin are one.
    promo = s.get('promo_windows_5y')
    out.append(f"- Exam windows in the last five years: {_tn(s.get('exam_windows_5y'))}"
               + (f", of which {_tn(promo)} with a promotion exam" if promo else "")
               + " (a promotion exam given with its open-competitive twin counts once)")
    if s.get('list_life_days') is not None:
        out.append(f"- How long a list lasts: median {_tn(s['list_life_days'])} days over {s.get('lists_terminated')} ended lists")
    if s.get('eligibles_per_vacancy') is not None:
        out.append(f"- People who passed (names on active lists) per vacancy: {s['eligibles_per_vacancy']} "
                   f"({_tn(s.get('list_eligibles'))} for {_tn(s.get('cert_vacancies_5y'))} vacancies; a vacancy is one an agency "
                   "named when it asked DCAS for names in the last five years, not a posting and not a hire)")
    if s.get('names_per_vacancy') is not None:
        out.append(f"- Names certified per vacancy, five years: {s['names_per_vacancy']} ({_tn(s.get('cert_names_5y'))} names "
                   f"for {_tn(s.get('cert_vacancies_5y'))} vacancies; names, not hires)")
    if s.get('next_exam_close'):
        out.append(f"- Next exam window: applications close {str(s['next_exam_close'])[:10]}")
    elif s.get('last_exam_close'):
        out.append(f"- No exam window open or scheduled; the last closed {str(s['last_exam_close'])[:10]}")
    out.append(_title_periods(s))
    # The title's DCAS specification and the promotion lines read from it (build_title_specs).
    try:
        spec = await query_one(titleanalysis.SPEC_SQL, code)
        ups = await query(titleanalysis.PROMOTES_TO_SQL, code)
        downs = await query(titleanalysis.PROMOTES_FROM_SQL, code)
    except Exception:                                   # noqa: BLE001 - the tables come with build_title_specs
        spec, ups, downs = None, [], []
    if spec:
        eff = f", effective {str(spec['effective_date'])[:10]}" if spec.get('effective_date') else ""
        ocr = " (read by machine off a scanned PDF, so a word can be misread)" if spec.get('read_by') else ""
        out.append(f"\n**The DCAS specification{eff}{ocr}:**")
        for label, key in (("Duties", "duties"), ("Qualification requirements", "qualifications")):
            t = spec.get(key) or ""
            if t:
                out.append(f"- {label}: {t[:500]}{'…' if len(t) > 500 else ''}")
    if ups or downs:
        out.append("Lines of promotion (as Databook reads the spec; unambiguous lines only):")
        if downs:
            out.append("- Promotes from: " + ", ".join(f"{d['title']} ({d['title_code']})" for d in downs))
        if ups:
            out.append("- Promotes to: " + ", ".join(
                f"{u['title']} ({u['title_code']}{', ' + str(u['open_postings']) + ' open postings' if u.get('open_postings') else ''})"
                for u in ups))
    if rows:
        out.append(f"\n**By agency** ({len(rows)} shown; people · budgeted positions · provisionals · open postings):")
        for r in rows:
            out.append(f"- {r.get('agency')}: {_tn(r.get('people'))} · {_tn(r.get('positions'))} · "
                       f"{_tn(r.get('provisionals'))} · {_tn(r.get('open_postings'))}")
    return "\n".join(out)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_exams(query_text: str = "", exam_number: str = "", limit: int = 10) -> str:
    """
    Civil service exams on DCAS's exam schedule: when applications open and close, and,
    where an AI model has read the exam's notice, its fee, test and requirements (marked
    AI-read; the official notice is linked). Exams accepting applications now come first,
    then those opening later (soonest first), then closed ones (newest first).

    Use it for "when is the next ... exam", "is the ... exam open", "how much is the fee".
    For a title's lists and time to list, use get_title_profile.

    Args:
        query_text: Words of the exam's title ("police officer", "sanitation") or a title code
        exam_number: The exam number, e.g. "7315"
        limit: Maximum exams listed (default 10, max 25)
    """
    import datetime as _dt
    rows = await query(examschedule.SQL)
    windows = examschedule.windows(rows)
    try:
        notices = await query(examnotices.READ_SQL)
    except asyncpg.exceptions.UndefinedTableError:
        notices = []
    # Each notice's check against its own text, as /get/exams reads it: without it a value
    # the notice does not carry (held by the check) reached the chat (2026-12-03).
    try:
        checks = await query(examnotices.CHECKS_SQL)
    except asyncpg.exceptions.UndefinedTableError:
        checks = []
    windows = examnotices.attach(windows, notices, checks)
    return examlookup.text(windows, examschedule.latest_as_of(rows), _dt.date.today(),
                           query_text=query_text, exam_number=exam_number, limit=limit)


# find_titles with an agency: the figures title_agency holds per (title, org), and the
# sorts that read them (ag = that agency's row). Every other sort is a title-wide figure.
_FIND_TITLES_AGENCY_COLS = ("people", "positions", "positions_mean", "salaried_mean_pay",
                            "provisionals", "open_postings")
_FIND_TITLES_AGENCY_SORTS = {
    "people": "ag.people", "positions": "ag.positions", "pay": "ag.positions_mean",
    "salary": "ag.salaried_mean_pay", "provisionals": "ag.provisionals", "open_postings": "ag.open_postings",
}


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def find_titles(
    query_text: Optional[str] = None,
    duties_text: Optional[str] = None,
    agency: Optional[str] = None,
    not_at_agency: bool = False,
    union: Optional[str] = None,
    min_people: Optional[int] = None,
    min_pay: Optional[int] = None,
    max_pay: Optional[int] = None,
    min_salary: Optional[int] = None,
    max_salary: Optional[int] = None,
    min_agencies: Optional[int] = None,
    single_agency: bool = False,
    include_outside_list: bool = False,
    has_open_postings: bool = False,
    has_active_list: bool = False,
    exam_within_days: Optional[int] = None,
    min_provisional_share: Optional[float] = None,
    sort: str = "people",
    limit: int = 25,
) -> str:
    """
    Find civil service titles by how the City uses them: by words in the title, the
    agencies that use it, union, size, pay, how many agencies share it, open postings,
    active lists, upcoming exams or provisional share. The same filters as databook.nyc/titles.
    Aggregates only (no names).

    Args:
        query_text: Words in the title, or a title code (optional)
        duties_text: Text in the title's DCAS specification, matched exactly as written (one word works best: "children" matches, "children outdoors" does not): its duties, typical tasks or
            qualification requirements (optional; titles with no released spec cannot match)
        agency: Only titles this agency uses (name, acronym or org id; optional)
        not_at_agency: With agency: titles the agency does NOT use, among titles other agencies use
        union: Words in the union name (optional)
        min_people: Only titles held by at least this many people on the newest Civil List
        min_pay / max_pay: Budgeted mean pay of the title's full-time positions (Position
            Schedule), at least / under this many dollars a year. Not pay received; a title
            with no budgeted positions has no pay and is left out by either filter.
        min_salary / max_salary: Mean annual salary of the title's salaried staff on the newest
            Civil List (everyone on a yearly rate, part-time annual staff included), at least /
            under this many dollars a year. Pay at the Civil List's rate, beside the budgeted
            figure; a title with no salaried staff is left out.
        min_agencies: Only titles used by at least this many agencies (optional)
        single_agency: Only titles used by exactly one agency
        include_outside_list: By default only codes in the City's titles list are searched;
            True adds the Transit Authority's, CUNY's and DOE's own codes the list omits
        has_open_postings: Only titles with a job posting open now
        has_active_list: Only titles with an active eligible list
        exam_within_days: Only titles whose next exam window closes within this many days
        min_provisional_share: Only titles where provisionals are at least this share of
            people on the Civil List (0-1, e.g. 0.1; the two counts are from different dates)
        sort: people (default), positions, agencies, pay, provisionals, open_postings, time_to_list
        limit: Maximum titles (default 25, max 100)
    """
    # ONE query with /titles and the reform site's Page (modules/titleanalysis).
    who = ""
    org_id = None
    if agency:
        org, _others = await _workforce_org(agency)
        if not org:
            return f"No organization matches {agency!r}."
        org_id = int(org["id"])
        who = f" {'not ' if not_at_agency else ''}used by {org['name']}"
    try:
        f = titleanalysis.parse({
            "q": query_text, "duties": duties_text, "agency": org_id, "not_at_agency": not_at_agency, "union": union,
            "min_people": min_people, "min_pay": min_pay, "max_pay": max_pay, "min_salary": min_salary,
            "max_salary": max_salary, "min_agencies": min_agencies, "listed": "0" if include_outside_list else "1",
            "single_agency": single_agency, "has_postings": has_open_postings, "has_list": has_active_list,
            # Everyone on the Civil List, as this tool's "people" has always said.
            "staff": "all", "sort": sort, "limit": max(1, min(int(limit or 25), 100))})
    except titleanalysis.FilterError as e:
        return str(e) + "."
    cond, params = titleanalysis.where(f)
    extra = []
    if exam_within_days is not None:
        params.append(int(exam_within_days))
        extra.append(f"s.next_exam_close BETWEEN CURRENT_DATE AND CURRENT_DATE + ${len(params)}::int")
    if min_provisional_share is not None:
        params.append(float(min_provisional_share))
        extra.append(f"s.people > 0 AND coalesce(s.provisionals, 0)::numeric / s.people >= ${len(params)}")
    cond = " AND ".join([cond] + extra)
    # With an agency (titles it USES), the per-agency figures are that agency's own row of
    # title_agency, and a sort on one of them ranks by the agency's figure, never the
    # title's City-wide one (2026-12-02: DSS ranked by City-wide provisionals).
    here = org_id is not None and not not_at_agency
    join, order = "", titleanalysis.order_by(f)
    if here:
        params.append(org_id)
        join = (" LEFT JOIN title_agency ag ON ag.title_code = s.title_code AND ag.org_id = "
                f"${len(params)}::bigint")
        if f["sort"] in _FIND_TITLES_AGENCY_SORTS:
            order = f"{_FIND_TITLES_AGENCY_SORTS[f['sort']]} {f['dir']} NULLS LAST, s.title_code"
    params.append(f["limit"])
    cols = ("s.*, " + ", ".join(f"ag.{c} AS here_{c}" for c in _FIND_TITLES_AGENCY_COLS) + ", ") if here else "s.*, "
    rows = await query(
        f"SELECT {cols}count(*) OVER () AS matched FROM title_summary s{join} WHERE {cond} "
        f"ORDER BY {order} LIMIT ${len(params)}", *params)
    if not rows:
        return f"No titles match{who}."
    k = int(rows[0]['matched'])

    def _usd0(v):
        return f"${float(v):,.0f}" if v is not None else "—"

    if here:
        whose = org["name"]
        by = (f"{f['sort']} at {whose}" if f["sort"] in _FIND_TITLES_AGENCY_SORTS
              else f"{f['sort']}, a City-wide figure")
        head = (f"**{k:,} {'title matches' if k == 1 else 'titles match'}{who}** ({len(rows)} shown, by {by}). "
                f"Columns, {whose}'s own: people · budgeted positions · budgeted mean pay · salaried mean salary "
                "(Civil List) · provisionals · open postings; then City-wide: people · provisionals · agencies · "
                "active lists · median days from application close to a list. Filters (people, pay, salary, "
                "provisional share) read the City-wide figures.")
    else:
        head = (f"**{k:,} {'title matches' if k == 1 else 'titles match'}{who}** ({len(rows)} shown, by {f['sort']}). "
                "Columns: people · budgeted positions · agencies · budgeted mean pay · salaried mean salary (Civil List) · "
                "provisionals · open postings · active lists · median days from application close to a list.")
    out = [head + ("" if include_outside_list else " Only codes in the City's titles list (include_outside_list adds the rest).")]
    for r in rows:
        name = r.get('title') or (f"Unnamed in City data, held at {r['held_at']}" if r.get('held_at') else r['title_code'])
        if here:
            out.append(f"- {name} ({r['title_code']}) {SITE}/t/{r['title_code']}/overview: "
                       f"{_tn(r.get('here_people'))} · {_tn(r.get('here_positions'))} · "
                       f"{_usd0(r.get('here_positions_mean'))} · {_usd0(r.get('here_salaried_mean_pay'))} · "
                       f"{_tn(r.get('here_provisionals'))} · {_tn(r.get('here_open_postings'))}; City-wide: "
                       f"{_tn(r.get('people'))} · {_tn(r.get('provisionals'))} · {r.get('agencies') or 0} · "
                       f"{_tn(r.get('lists'))} · {_tn(r.get('ttl_median_days'))}")
            continue
        out.append(f"- {name} ({r['title_code']}) {SITE}/t/{r['title_code']}/overview: "
                   f"{_tn(r.get('people'))} · {_tn(r.get('positions'))} · {r.get('agencies') or 0} · "
                   f"{_usd0(r.get('positions_mean'))} · {_usd0(r.get('salaried_mean_pay'))} · "
                   f"{_tn(r.get('provisionals'))} · {_tn(r.get('open_postings'))} · {_tn(r.get('lists'))} · "
                   f"{_tn(r.get('ttl_median_days'))}")
    out.append("Budgeted mean pay is the Position Schedule's for full-time positions, not pay received. "
               "Salaried mean salary is the Civil List's mean annual rate of everyone on a yearly rate "
               "within the title's published pay band (part-time annual staff included; rates outside the band "
               "are left out).")
    out.append(_title_periods(rows[0]))
    return "\n".join(out)


# ============================================================================
# Notices (CROL) Tools
# ============================================================================

def _notice_entry(r: dict, agency: bool = True) -> str:
    """One City Record notice for search_notices / get_organization_notices: every date
    labelled with what it is (publication vs the day a hearing is held, and where),
    the filing body never the US Supreme Court (modules/crolnotice), "..." only on a
    title that was cut. Keeps every field these tools printed before."""
    lines = [f"- **{crolnotice.published(r)}** [{r.get('SectionName')}]",
             f"  {crolnotice.title(r)}"]
    held = crolnotice.event_line(r)
    if held:
        lines.append(f"  {held}")
    who = f"Agency: {crolnotice.agency_name(r)} | " if agency else ""
    lines.append(f"  {who}Type: {r.get('TypeOfNoticeDescription') or 'N/A'} | ID: {r['RequestID']}")
    lines.append(f"  📄 City Record: https://a856-cityrecord.nyc.gov/RequestDetail/{r['RequestID']}")
    return "\n".join(lines)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def search_notices(
    query_text: Optional[str] = None,
    section: Optional[str] = None,
    limit: int = 20
) -> str:
    """
    Search City Record Online (CROL) notices.

    The section "Public Comment on Contract Awards" lists contracts an agency intends
    to award (the step before an award): use it for "is any agency about to award ...?".
    
    Args:
        query_text: Words to find in the notice TITLE (optional; the description is not searched)
        section: Filter by section (e.g., "Contract Awards", "Public Hearings")
        limit: Maximum results (default 20, max 50)
    
    Returns:
        Matching notices, newest PUBLISHED first: publication date, and for a hearing
        or meeting the date it is HELD and where
    """
    limit = max(1, min(int(limit or 1), 50))  # limit=0 read as "none found" (review 2026-11-14 L18)
    
    conditions = []
    params = []
    param_idx = 1
    
    if query_text:
        conditions.append(f'"ShortTitle" ILIKE ${param_idx}')
        params.append(f"%{query_text}%")
        param_idx += 1
    
    if section:
        conditions.append(f'"SectionName" ILIKE ${param_idx}')
        params.append(f"%{section}%")
        param_idx += 1
    
    where_clause = "WHERE " + " AND ".join(conditions) if conditions else ""
    params.append(limit)
    
    rows = await query(
        f"""
        SELECT "StartDate", "SectionName", "ShortTitle", "RequestID",
               "wegov-org-name", "wegov-org-id", "TypeOfNoticeDescription",
               {crolnotice.EVENT_COLUMNS}
        FROM crol
        {where_clause}
        ORDER BY start_date_parsed DESC
        LIMIT ${param_idx}
        """,
        *params
    )
    
    if not rows:
        return "No notices found matching the criteria"
    
    results = [f"**{_found(len(rows), limit, 'notice(s)')}, newest publication date first:**\n"]
    for r in rows:
        results.append(_notice_entry(r))
    
    return "\n".join(results)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_notice_stats() -> str:
    """
    Get City Record notice statistics for the last 30 days, counted by PUBLICATION
    date (the day the City Record printed each notice, not the day a hearing is held).

    Returns summary by section type to understand recent government activity.
    """
    rows = await query(
        """
        SELECT "SectionName", COUNT(*) as count
        FROM crol
        WHERE start_date_parsed >= current_date - INTERVAL '30 days'
        GROUP BY "SectionName"
        ORDER BY count DESC
        """
    )
    
    if not rows:
        return "No recent notices found"
    
    total = sum(r['count'] for r in rows)
    
    results = [f"**City Record Notices (Last 30 Days, by publication date)**\n"]
    results.append(f"Total: {total:,} notices published in the City Record in the last 30 days, all sections\n")
    results.append("Counted by the day each notice was published, not the day a hearing or meeting is held.\n")
    results.append("**By Section:**")
    
    for r in rows:
        pct = (r['count'] / total * 100) if total > 0 else 0
        results.append(f"- {r['SectionName']}: {r['count']:,} ({pct:.1f}%)")
    
    return "\n".join(results)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_recent_events(limit: int = 10, offset: int = 0) -> str:
    """
    Upcoming public hearings and meetings that City agencies publish in the City
    Record (agency hearings, board meetings, rule hearings), from today in New York,
    soonest first. NOT City Council hearings: use get_upcoming_hearings for those.
    The output states how many upcoming events there are in all and how many it shows.

    Args:
        limit: Events to print (default 10, max 30)
        offset: Skip this many events first, to page through the rest (default 0)

    Returns:
        Upcoming events with date and time (New York), section, agency and link
    """
    limit = max(1, min(limit, 30))
    offset = max(0, offset)
    today = hearingcalendar.now_ny().date()

    # ⚠ Ordered by the day AND the time: the time lives only in the text "EventDate"
    # ('10/14/2026 01:00:00 PM'); ordered by the day alone a 7:30 PM meeting printed
    # before a 1:00 PM one. "Upcoming" is from today in New York, not the db's clock.
    rows = await query(
        """
        SELECT "EventDate", "SectionName", "ShortTitle", "RequestID",
               "wegov-org-name", "TypeOfNoticeDescription",
               count(*) OVER () AS total
        FROM crol
        WHERE event_date_parsed IS NOT NULL
          AND event_date_parsed >= $1
        ORDER BY event_date_parsed,
                 CASE WHEN "EventDate" ~ ' (0[1-9]|1[0-2]):[0-5][0-9]:[0-5][0-9] [AP]M$'
                      THEN to_timestamp(right("EventDate", 11), 'HH12:MI:SS AM')::time END NULLS FIRST,
                 "RequestID"
        LIMIT $2 OFFSET $3
        """,
        today, limit, offset
    )
    if rows:
        total = int(rows[0].get("total") or len(rows))
    else:
        cnt = await query(
            "SELECT count(*) AS total FROM crol WHERE event_date_parsed IS NOT NULL AND event_date_parsed >= $1",
            today)
        total = int((cnt[0] if cnt else {}).get("total") or 0)
    if not total:
        return (f"No upcoming City Record events are on file from {today.isoformat()} (New York). "
                "For City Council hearings use get_upcoming_hearings.")
    if not rows:
        return (f"There are {total} upcoming City Record events from {today.isoformat()}; offset {offset} "
                f"is past the last of them. Call again with an offset below {total}.")

    first, last = offset + 1, offset + len(rows)
    results = [f"**Upcoming City Record events from {datetext.date(today)} "
               f"(New York time): {total} in all; showing "
               + (f"all {total}" if len(rows) == total else (f"number {first}" if first == last else f"{first}-{last}")) + ", soonest first.**",
               "Agency hearings and meetings published in the City Record; City Council hearings are "
               "not here (get_upcoming_hearings).", ""]
    for r in rows:
        # One rule for every notices tool (modules/crolnotice, defect 37): "..." only
        # when the title was cut, never on a complete one.
        title = crolnotice.title(r)
        # A notice whose type is not a hearing or meeting (an LPC report, a comment-period
        # extension) also carries a date: say so, never let it read as an event held then.
        kind = ("" if crolnotice.is_meeting(r) else
                f"  Not a hearing or meeting (type: {r.get('TypeOfNoticeDescription') or 'not given'}): "
                "the date is one the notice gives\n")
        results.append(
            f"- **{_city_record_when(r.get('EventDate'))}** [{r.get('SectionName')}]\n"
            f"  {title}\n{kind}"
            f"  Agency: {r.get('wegov-org-name') or 'not stated'} | ID: {r['RequestID']}\n"
            f"  📄 City Record: https://a856-cityrecord.nyc.gov/RequestDetail/{r['RequestID']}"
        )
    if last < total:
        results.append(f"\n{total - last} more upcoming event{'s' if total - last != 1 else ''} {'are' if total - last != 1 else 'is'} not shown: call again with offset={last}.")
    return "\n".join(results)


def _city_record_when(text) -> str:
    """'10/14/2026 01:00:00 PM' -> 'October 14, 2026, 1:00 pm ET' (datetext). A notice whose event
    date carries no time is stored at midnight ('12:00:00 AM'); that is a placeholder,
    never printed as a time (measured 2026-10-12: the DOT/FCRC hearing of 10-13 read
    "12:00:00 AM" while its notice text says 2:30pm)."""
    s = str(text or "").strip()
    try:
        dt = datetime.strptime(s, "%m/%d/%Y %I:%M:%S %p")
    except ValueError:
        try:
            dt = datetime.strptime(s[:10], "%m/%d/%Y")
        except ValueError:
            return s or "date not stated"
        dt = dt.replace(hour=0, minute=0, second=0)
    if dt.hour == 0 and dt.minute == 0 and dt.second == 0:
        return f"{datetext.date(dt)} (no time in the notice's event date; the notice text may give it)"
    return f"{datetext.date_time(dt)} ET"


# ============================================================================
# Capital Projects Tools
# ============================================================================
# ⚠⚠ EVERY CAPITAL TOOL READS THE SITE'S OWN /get/capital/* ENDPOINTS, the spine
# the /projects pages read, so a tool and its page agree by construction. Until
# 2026-10-12 all four read `capitalprojectsdollarscomp`, the OMB series NYC retired
# on 2023-10-26, and printed its THOUSANDS as dollars: the Croton Filtration Plant's
# "Current Budget: $2,865,791.00" was $2.87B (as of 2023); "DOT" found nothing;
# projects created after October 2023 did not exist; milestones always returned
# nothing. The retired series may appear only as history, labelled with its date
# (`test_mcp_capital.py`).

# The project money is SIX separate measures (modules/capitalmoney, owner decision
# F): never summed, never subtracted, each named. The api serves their labels,
# definitions, populations and the not-a-funnel note; a tool prints them as served.

# ⚠ "Looks like a programme line" is DATABOOK'S rule over the published description
# and phase, not a City classification (assessment Q6): the largest "project" of an
# agency is often a lump-sum or programme budget line ("Capital Fund
# Reconstitution", "IN-HOUSE RESURFACING ... OTPS"). 426 of 17,024 projects match it.
_CAP_PROGRAMME_RE = re.compile(
    r"\b(LUMP SUM|FUND RECONSTITUTION|AGENCY PROPOSED PROJECTS|PROGRAM|IN-HOUSE)\b", re.I)
_CAP_PROGRAMME_RULE = ("flagged by Databook's own rule (the description names a lump sum, "
                       "a fund reconstitution, agency proposed projects, a program or in-house "
                       "work, or the Dashboard phase is \"(Lump Sum)\"); it is not a City classification")
_CAP_DIST_TYPES = {"cc": "City Council district", "cd": "community district",
                   "sd": "school district", "nta": "neighborhood tabulation area"}


def _cap_m(v) -> str:
    """Money as the capital pages print it: $3.26B, $251.1M, $636,116."""
    v = float(v)
    if abs(v) >= 1e9:
        return f"${v / 1e9:,.2f}B"
    return f"${v / 1e6:,.1f}M" if abs(v) >= 1e6 else f"${v:,.0f}"


def _cap_money_lines(money: dict, populations: bool, scoped: bool = False) -> list:
    """The six measures as served, each by its own label; a measure the City does
    not publish says so, never "$0" or "N/A".

    ⚠ `scoped` (an agency's or a district's measures): the served note carries the
    CITYWIDE comparison ("adopted is more than twice planned"), which read as the
    slice's own (Parks: 1.6 times; MCP audit 2026-12-02). The note is rebuilt by
    `capitalmoney.scoped_note` from the measures printed above it."""
    out = []
    for m in (money or {}).get("measures") or []:
        v, pop = m.get("value"), m.get("population")
        if v is None:
            text = "not published"
        else:
            text = _cap_m(v)
            if populations and pop is not None:
                text += f" across {pop:,} projects"
        out.append(f"- {m.get('label')}: {text}")
    if (money or {}).get("note"):
        note = money["note"]
        if scoped:
            note = capitalmoney.scoped_note({m.get("key"): m.get("value")
                                             for m in (money or {}).get("measures") or []})
        out.append(f"({note})")
    return out


def _cap_sources(sources) -> str:
    """Which plan edition and Dashboard period the figures are from, in words.

    ⚠ Defect 44: this printed "edition `fisa_2026`", CPDB's internal code, as the
    plan's name. The api serves the plan in words (`version_label`: the plan, who
    compiled it and the date DCP published it, built from the data); the code is
    only ever printed inside that sentence, never as the name."""
    parts = []
    for s in sources or []:
        if s.get("version_label"):
            parts.append(s["version_label"])
        elif s.get("version"):
            parts.append("the City's Capital Commitment Plan as compiled in the Department of "
                         "City Planning's Capital Projects Database (publication date not "
                         f"available; DCP's version code {s['version']})")
        elif s.get("period"):
            parts.append(f"{s.get('source')}, {_cap_period(s['period'])} reporting period")
    return "; ".join(parts)


def _cap_agency_project_line(i: dict) -> str:
    """One Dashboard agency project: its PID, name, phase and forecast."""
    phase = i.get("phase") or "no phase published"
    if i.get("phase") and not i.get("phase_is_standard"):
        phase += " (a status the Dashboard publishes in parentheses, not a schedule phase)"
    fc = i.get("forecast_completion_label")
    if fc:
        if i.get("forecast_before_period"):
            fc += " (already past when the City published it)"
        elif i.get("forecast_passed"):
            fc += " (has since passed)"
    name = f" \"{i['name']}\"" if i.get("name") else ""
    return (f"  - Agency project {i.get('pid') or '(no PID published)'}{name}: phase {phase}; "
            f"forecast completion {fc or 'not published'}")


def _cap_agency_projects(block, sp=None) -> list:
    """Defect 29: when the Dashboard lists several agency projects under one capital
    project id in a period, EVERY one with its own phase and forecast, and a line
    saying so. [] when there is one (or none), so the caller prints the single one."""
    block, sp = block or {}, sp or {}
    rows = block.get("rows") or []
    if not block.get("several") or len(rows) < 2:
        return []
    out = [f"- The Capital Projects Dashboard lists {len(rows)} agency projects under this capital "
           f"project id in its {block.get('period_label')} reporting period, each with its own phase "
           f"and forecast completion. All are listed; no one of them is the project's phase:"]
    out += [_cap_agency_project_line(i) for i in rows]
    if sp.get("republished_in_latest") is False and sp.get("latest_period_label"):
        out.append(f"- The Dashboard has not republished this project since; its newest period is "
                   f"{sp['latest_period_label']}.")
    return out


def _cap_period(p) -> str:
    """`202605` -> `May 2026`; any other shape as published."""
    raw = str(p or "").strip()
    if raw.isdigit() and len(raw) == 6 and 1 <= int(raw[4:]) <= 12:
        return datetext.month(f"{raw[:4]}-{raw[4:]}")
    return raw


def _cap_url(r: dict) -> str:
    """A project's page: /p/{maprojid}, else the agency-code-qualified id (a bare
    FMS id can belong to two agencies), else the bare id."""
    if r.get("maprojid"):
        key = r["maprojid"]
    elif str(r.get("agency_key") or "").isdigit():
        key = f"{r['agency_key']}{r.get('fms_id') or ''}"
    else:
        key = r.get("fms_id") or ""
    return f"{SITE}/p/{urllib.parse.quote(str(key), safe='')}" if key else ""


def _cap_is_programme(r: dict) -> bool:
    phase = str(r.get("current_phase") or "").strip().lower()
    return bool(_CAP_PROGRAMME_RE.search(r.get("description") or "")) or phase == "(lump sum)"


def _cap_row_name(r: dict) -> str:
    """A list row's name. 4,095 projects outside the current plan come back with no
    description: that is said, not left blank."""
    name = (r.get("description") or "").strip()
    if not name:
        return f"{r.get('fms_id')} (no name published; not in the current plan)"
    return name + (" [programme line?]" if _cap_is_programme(r) else "")


def _cap_list_rows(rows: list) -> list:
    """Table rows for _art_table, with "not published" for a measure the City does
    not publish for a project rather than a blank cell."""
    out = []
    for r in rows:
        row = {"name": _cap_row_name(r), "url": _cap_url(r), "agency": r.get("agency_acro") or r.get("agency_key"),
               "planned": r.get("planned_total_usd"), "adopted": r.get("adopt_total_usd"),
               "spent": r.get("spent_total_usd"), "phase": _cap_phase_cell(r)}
        for k in ("planned", "adopted", "spent"):
            if row[k] is None:
                row[k + "__text"] = "not published"
        out.append(row)
    return out


_CAP_COLUMNS = [("name", "Project", "link", "url"), ("agency", "Agency", "text"),
                ("planned", "Planned commitments", "money"), ("adopted", "Adopted", "money"),
                ("spent", "Spent", "money"), ("phase", "Dashboard phase", "text")]


_CAP_LIST_MEASURES = (("planned_total_usd", "planned commitments"), ("adopt_total_usd", "adopted"),
                      ("spent_total_usd", "spent"))


def _cap_list_line(r: dict) -> str:
    """One project as a line. Only the measures the endpoint returned are printed
    (the by-district list serves planned and spent, not adopted): a measure the row
    does not carry is left out, one the City does not publish says so."""
    money = ", ".join(f"{label} {_cap_m(r[k]) if r[k] is not None else 'not published'}"
                      for k, label in _CAP_LIST_MEASURES if k in r)
    plan = "" if r.get("in_current_plan") else "; not in the current plan"
    line = (f"- **{_cap_row_name(r)}** ({r.get('agency_acro') or 'agency ' + str(r.get('agency_key'))}, id "
            f"{r.get('maprojid') or r.get('fms_id')}): {money}{plan}. {_cap_url(r)}")
    several = _cap_agency_projects(r.get("agency_projects"))
    if several:
        line += "\n" + "\n".join("  " + s for s in several)
    return line


def _cap_phase_cell(r: dict) -> str:
    """The table's phase cell: every agency project's phase when the Dashboard lists
    several under the id (defect 29), never one of them as the project's."""
    ap = r.get("agency_projects") or {}
    rows = ap.get("rows") or []
    if ap.get("several") and len(rows) > 1:
        return f"{len(rows)} agency projects: " + "; ".join(
            f"{i.get('pid') or '?'} {i.get('phase') or 'no phase'}" for i in rows)
    return r.get("current_phase") or "no schedule published"


_CAP_UNAVAILABLE = ("Databook's capital project data is not available right now, so this agency's "
                    "projects cannot be told. Try again shortly.")


async def _cap_resolve_agency(term: str):
    """An agency name, acronym or org id -> one group per agency among the agencies
    the capital list offers: [{"org_id", "label", "acros", "n"}]. Resolved through
    modules/agencyalias (_group_agency_strings), so "DOT" and "Education" find their
    agencies; several groups are a question for the reader, never a sum."""
    filters = await _ds_get("/get/capital/projects/filters")
    if filters is None:
        return None  # unreadable, never "no agency matches" (review 2026-11-14 M13)
    agencies = filters.get("agencies") or []
    by_string = {}
    for a in agencies:
        for s in (a.get("label"), a.get("value")):
            if s:
                by_string.setdefault(s, set()).add(a.get("value"))
    groups = await _group_agency_strings(term, sorted(by_string))
    n_by = {a.get("value"): a.get("n") or 0 for a in agencies}
    label_by = {a.get("value"): a.get("label") for a in agencies}
    out = []
    for g in groups:
        acros = sorted({v for s in g["spellings"] for v in by_string.get(s, ())})
        if not acros:
            continue
        out.append({"org_id": g.get("org_id"), "label": label_by.get(acros[0]) or g["label"],
                    "acros": acros, "n": sum(n_by.get(a, 0) for a in acros)})
    return sorted(out, key=lambda g: -g["n"])


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def search_capital_projects(query_text: str = "", agency: str = "", phase: str = "",
                                  borough: str = "", in_current_plan: Optional[bool] = None,
                                  limit: int = 20) -> str:
    """
    Search NYC capital projects (the City's Capital Commitment Plan and Capital
    Projects Dashboard, as on databook.nyc/projects) by name, agency, phase or borough.

    Args:
        query_text: Words in the project's name (e.g. "Croton", "jail"), or a project id
        agency: Managing agency code as the list publishes it (e.g. "DOT", "DPR", "DEP")
        phase: Dashboard phase (e.g. "Construction", "Design", "(Completed)")
        borough: e.g. "Brooklyn", "Citywide"
        in_current_plan: True for projects in the current plan only, False for those dropped from it
        limit: Maximum rows (default 20, max 50)

    Returns:
        The true number of matches, the first rows by planned commitments with
        planned and adopted money labelled, and a link to each project's page.
    """
    limit = max(1, min(int(limit or 20), 50))
    term = (query_text or "").strip()
    lines = []
    # A query shaped like an id (no spaces, a digit in it) is also looked up as one.
    if term and " " not in term and any(ch.isdigit() for ch in term):
        one = await _ds_get(f"/get/capital/project/{urllib.parse.quote(term, safe='')}")
        if one and one.get("found"):
            h, ids = one.get("header") or {}, one.get("id") or {}
            lines.append(f"**Project with id {term}:** {h.get('description') or ids.get('fms_id')} "
                         f"({h.get('agency_name') or h.get('agency_acro')}): use get_project_details "
                         f"for its money and schedule. {_cap_url(ids)}\n")
        elif one and one.get("ambiguous"):
            lines.append(f"**Id {term} is used by more than one agency:** " + "; ".join(
                f"{c.get('agency_name') or c.get('agency_key')} ({c.get('maprojid') or str(c.get('agency_key')) + str(c.get('fms_id'))})"
                for c in one.get("choices") or []) + ".\n")
    params = {"q": term or None, "agency": (agency or "").strip() or None,
              "phase": (phase or "").strip() or None, "borough": (borough or "").strip() or None,
              "in_plan": None if in_current_plan is None else str(bool(in_current_plan)).lower(),
              "sort": "planned", "direction": "desc", "per_page": limit}
    data = await _ds_get("/get/capital/projects", **params)
    if data is None:
        return "The capital project list is not available right now. Try again shortly."
    rows, total = data.get("rows") or [], data.get("total") or 0
    filt = ", ".join(f"{k}={v}" for k, v in params.items()
                     if k in ("q", "agency", "phase", "borough", "in_plan") and v)
    if not rows:
        if not lines:   # an id hit above already answered
            lines.append(f"No capital project matches ({filt or 'no filters'}). The name search reads "
                         "project descriptions; 4,095 projects outside the current plan carry no name.")
        return "\n".join(lines)
    lines.append(f"**{total:,} capital project(s) match ({filt or 'all'}); the {len(rows)} with the "
                 f"largest planned commitments:**\n")
    lines += [_cap_list_line(r) for r in rows]
    if any(_cap_is_programme(r) for r in rows):
        lines.append(f"\n\"[programme line?]\": {_CAP_PROGRAMME_RULE}.")
    lines.append("\nPlanned commitments and adopted funding are two of six separate measures the City "
                 "publishes; they are never added or subtracted. Schedules and the other measures: "
                 "get_project_details.")
    qs = urllib.parse.urlencode({k: v for k, v in params.items()
                                 if k in ("q", "agency", "phase", "borough") and v})
    src = f"{SITE}/projects" + (f"?{qs}" if qs else "")
    art = _art_table("capital-search", "Capital projects", _CAP_COLUMNS, _cap_list_rows(rows),
                     source_url=src, total=total,
                     note="Ranked by planned commitments. Six measures, never summed.")
    return _with_artifacts("\n".join(lines), art)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_project_details(project_id: str, agency: str = "") -> str:
    """
    One NYC capital project as its databook.nyc page shows it: the six money
    measures (each labelled), the plan edition, the Capital Projects Dashboard
    phase and forecast completion WITH the reporting period they are from, how the
    forecast has moved and the City's stated reason, where it is, and its
    planned commitment lines (also the minor-projects page's).

    Args:
        project_id: The project id, bare ("HED-545") or agency-qualified ("826HED-545")
        agency: Agency code (e.g. "856") when an id is used by more than one agency

    Returns:
        The project's measures and schedule, or the agencies to choose from when
        the id belongs to more than one.
    """
    ident = (project_id or "").strip()
    if not ident:
        return "Give a capital project id (e.g. 826HED-545)."
    d = await _ds_get(f"/get/capital/project/{urllib.parse.quote(ident, safe='')}",
                      agency=(agency or "").strip() or None)
    if d is None:
        return "The capital project page is not available right now. Try again shortly."
    if d.get("ambiguous"):
        choices = d.get("choices") or []
        lines = [f"Project id {ident} is used by more than one agency, so it does not identify one "
                 f"project. Ask again with the agency, or use the agency-qualified id:"]
        for c in choices:
            plan = "in the current plan" if c.get("in_current_plan") else "not in the current plan"
            lines.append(f"- {c.get('agency_name') or 'agency ' + str(c.get('agency_key'))}: "
                         f"{c.get('description') or '(no name published)'}, {plan}; "
                         f"agency=\"{c.get('agency_key')}\" (id {c.get('maprojid') or str(c.get('agency_key')) + str(c.get('fms_id'))}). "
                         f"{_cap_url(c)}")
        return "\n".join(lines)
    if not d.get("found"):
        tried = ", ".join(d.get("tried") or [ident])
        return (f"No capital project carries the id {ident} (tried {tried}). Search by name with "
                f"search_capital_projects.")

    h, ids, pres = d.get("header") or {}, d.get("id") or {}, d.get("presence") or {}
    url = _cap_url(ids)
    lines = [f"**{h.get('description') or ids.get('fms_id')}**",
             f"- Managing agency: {h.get('agency_name') or h.get('agency_acro') or ids.get('agency_key')}"
             + (f" ({h['agency_acro']})" if h.get("agency_acro") and h.get("agency_name") else ""),
             f"- Project id: {ids.get('maprojid') or ids.get('fms_id')} (agency {ids.get('agency_key')}, FMS id {ids.get('fms_id')})"]
    if h.get("borough") or h.get("community_board"):
        lines.append(f"- Borough / community board as published: {h.get('borough') or 'not published'}"
                     f" / {h.get('community_board') or 'not published'}")
    if h.get("budget_lines"):
        lines.append(f"- Budget line(s): {', '.join(h['budget_lines'])}")
    lines.append(f"- In the current Capital Commitment Plan: {'yes' if pres.get('in_current_plan') else 'no'}; "
                 f"in the Capital Projects Dashboard: {'yes' if pres.get('in_dashboard') else 'no'}")
    if not pres.get("in_current_plan"):
        lines.append(f"  ({pres.get('note')})")
    lines.append(f"- Sources: {_cap_sources(d.get('sources'))}")

    lines.append("\n**Money (CPDB, current plan; six separate measures):**")
    lines += _cap_money_lines(d.get("money"), populations=False)
    hist = (d.get("history") or {}).get("rows") or []
    dash = [r for r in hist if r.get("source") == "dashboard" and r.get("budget_usd") is not None]
    if dash:
        last = dash[-1]
        spend = (f"; spend to date {_cap_m(last['spend_usd'])}" if last.get("spend_usd") is not None else "")
        lines.append(f"- The Capital Projects Dashboard publishes its own figures ({last.get('period_label')}): "
                     f"total budget {_cap_m(last['budget_usd'])}{spend}. A seventh measure, not CPDB's adopted.")

    sched = d.get("schedule") or {}
    # ⚠ With several agency projects under the id, the schedule history (forecast
    # moves, stated reason) follows the one agency project the spine kept: said.
    ap = sched.get("agency_projects") or {}
    only = (f" (agency project {ap['spine_pid']} only)"
            if ap.get("several") and ap.get("spine_pid") else "")
    lines.append("\n**Schedule (Capital Projects Dashboard):**")
    if not sched.get("available"):
        lines.append(f"- {sched.get('reason') or 'The City publishes no Dashboard schedule for this project.'}")
    else:
        sp = sched.get("schedule_period") or {}
        several = _cap_agency_projects(sched.get("agency_projects"), sp)
        if several:
            # ⚠⚠ Defect 29: the spine's one phase and forecast were printed as THE
            # project's, chosen arbitrarily among several agency projects. Listed
            # all instead, each with its own phase and forecast; no single one.
            lines += several
        else:
            phase = sched.get("current_phase")
            nonstd = "" if sched.get("phase_is_standard") else (
                " (a status the Dashboard publishes in parentheses, not a schedule phase)")
            lines.append(f"- Phase: {phase}{nonstd}")
            fc = sched.get("forecast_completion_label")
            lines.append(f"- Forecast completion: {fc or 'not published'}")
            if sp.get("available"):
                lines.append(f"- {sp.get('note')}")
            else:
                lines.append("- The reporting period of this schedule is not stated by the page's api; "
                             "do not present the date as current.")
        if sched.get("delay_reason"):
            when = f" ({sp['reason_period_label']})" if sp.get("reason_period_label") else ""
            lines.append(f"- The City's latest stated reason for a change{when}{only}: "
                         f"{sched['delay_reason']}")
    slip = d.get("slippage") or {}
    if slip.get("available"):
        lines.append(f"- The forecast completion{only} moved {abs(slip.get('total_months') or 0)} months "
                     f"{slip.get('direction')} across {slip.get('publications')} reporting periods: from "
                     f"{(slip.get('first') or {}).get('forecast_completion_label')} "
                     f"({(slip.get('first') or {}).get('period_label')}) to "
                     f"{(slip.get('latest') or {}).get('forecast_completion_label')} "
                     f"({(slip.get('latest') or {}).get('period_label')}). {slip.get('note') or ''}".rstrip())

    groups = (d.get("districts") or {}).get("groups") or []
    placed = [f"{_CAP_DIST_TYPES.get(g['dist_type'], g['dist_type'])} {', '.join(g['dists'])}"
              for g in groups if g.get("dists")]
    lines.append("\n**Where:** " + ("; ".join(placed) if placed else
                                    (d.get("districts") or {}).get("reason")
                                    or "The City publishes no location for this project."))
    if h.get("scope_2023"):
        lines.append(f"\nScope text (2023 project detail series, which NYC retired on 26 Oct 2023; history, "
                     f"not a current description): {h['scope_2023'][:400]}")
    lines += _cap_commitment_lines(d, url)
    lines.append(f"\nProject page: {url}")
    return "\n".join(lines)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_agency_projects(agency: str = "", limit: int = 10) -> str:
    """
    An agency's NYC capital programme as its databook.nyc capital tab shows it:
    how many projects (in the current plan, and how many more carry its agency code
    in earlier publications), the six money measures with how many projects each
    covers, schedule counts, and its largest projects by planned commitments.
    With no agency, the citywide programme.

    Args:
        agency: Agency name, acronym or org id (e.g. "DOT", "Parks", "Education"); empty for citywide
        limit: Largest projects to list (default 10, max 50)

    Returns:
        Counts, labelled measures with their populations, and the largest projects
        (programme lines flagged), with links.
    """
    limit = max(1, min(int(limit or 10), 50))
    term = (agency or "").strip()
    if not term:
        ov = await _ds_get("/get/capital/overview")
        if ov is None:
            return "The capital programme overview is not available right now. Try again shortly."
        cov = ov.get("coverage") or {}
        lines = ["**NYC capital programme, citywide**",
                 f"- {ov.get('projects', 0):,} projects across the sources Databook reads; "
                 f"{ov.get('in_current_plan', 0):,} in the current Capital Commitment Plan",
                 f"- Sources: {_cap_sources(ov.get('sources'))}",
                 "\n**Money (six separate measures, each over the projects it is published for):**"]
        lines += _cap_money_lines(ov.get("money"), populations=True)
        lines.append(f"\n- {cov.get('with_published_schedule', 0):,} projects have a published Dashboard "
                     f"schedule and {cov.get('with_published_location', 0):,} a published location. "
                     f"{cov.get('note') or ''}".rstrip())
        lines.append(f"\nWhat the City actually paid on capital contracts in a fiscal year: get_spending. "
                     f"Overview page: {SITE}/projects/about")
        return "\n".join(lines)

    groups = await _cap_resolve_agency(term)
    if groups is None:
        return _CAP_UNAVAILABLE
    if not groups:
        return (f"No agency in the capital project list matches '{term}'. Try its acronym "
                f"(e.g. DOT, DPR, DEP, DDC) or full name.")
    if len(groups) > 1:
        return (f"'{term}' matches {len(groups)} agencies in the capital list; ask about one of them:\n"
                + "\n".join(f"- {g['label']} ({', '.join(g['acros'])}): {g['n']:,} projects carry its code"
                            for g in groups))
    g = groups[0]
    acro = g["acros"][0]
    rows_d = await _ds_get("/get/capital/projects", agency=acro, in_plan="true", sort="planned",
                           direction="desc", per_page=limit)
    if rows_d is None:
        return _CAP_UNAVAILABLE
    rows = rows_d.get("rows") or []
    # ⚠ The org the SPINE attributes these projects to (what the capital tab reads),
    # falling back to the alias register's.
    org_id = next((r.get("wegov_org_id") for r in rows if r.get("wegov_org_id")), None) or g.get("org_id")
    stats = await _ds_get(f"/get/capital/stats/org/{org_id}") if org_id else None
    dropped = await _ds_get("/get/capital/projects", agency=acro, in_plan="false", per_page=1)
    # ⚠ None is an unreadable call (api down, timeout), not "none attributed" or "none
    # dropped": either would print a count as fact (review 2026-11-14 M13).
    if (org_id and stats is None) or dropped is None:
        return _CAP_UNAVAILABLE
    if stats is not None and not stats.get("found"):
        stats = None
    n_dropped = dropped.get("total")
    if not stats and not rows:
        # ⚠ An agency code with nothing in the current plan (EDC: 594 Dashboard-only
        # projects) still has projects: list them rather than answer "none".
        rows_d = await _ds_get("/get/capital/projects", agency=acro, sort="planned",
                               direction="desc", per_page=limit)
        if rows_d is None:
            return _CAP_UNAVAILABLE
        rows = rows_d.get("rows") or []

    name = g["label"]
    lines = [f"**{name} ({', '.join(g['acros'])}): capital projects**"]
    if stats:
        lines.append(f"- {stats.get('projects', 0):,} projects in the current Capital Commitment Plan are "
                     f"attributed to this agency (its capital tab)")
        tab = f"{SITE}/o/{org_id}-{slugify(name)}/projects"
    else:
        lines.append(f"- {g['n'] - (n_dropped or 0):,} projects in the current Capital Commitment Plan carry "
                     f"this agency code. Databook attributes none of its projects to an organisation, so "
                     f"it publishes no per-agency measures for it.")
        tab = f"{SITE}/projects?agency={urllib.parse.quote(acro)}"
    if n_dropped:
        lines.append(f"- {g['n']:,} projects carry its agency code across every publication Databook reads; "
                     f"{n_dropped:,} of them are not in the current Capital Commitment Plan (they appear only "
                     f"in the Capital Projects Dashboard or in earlier publications, and those from earlier "
                     f"publications mostly have no published name). Not added to the count above.")
    if stats:
        lines.append(f"- Sources: {_cap_sources(stats.get('sources'))}")
        lines.append("\n**Money (six separate measures, each over the projects it is published for):**")
        lines += _cap_money_lines(stats.get("money"), populations=True, scoped=True)
        s = stats.get("schedule") or {}
        if s.get("with_published_schedule"):
            lines.append(f"\n**Schedule (Capital Projects Dashboard):** {s['with_published_schedule']:,} "
                         f"projects have a published schedule; {s.get('in_construction', 0):,} are in phase "
                         f"Construction; {s.get('completed', 0):,} are listed \"(Completed)\"; "
                         f"{s.get('late_forecast', 0):,} have had their completion forecast moved later at "
                         f"least once.")
        else:
            lines.append("\n**Schedule:** the Capital Projects Dashboard publishes no schedule for this "
                         "agency's projects.")
    if rows:
        lines.append(f"\n**Largest by planned commitments ({len(rows)} of "
                     f"{(rows_d or {}).get('total', len(rows)):,}):**")
        lines += [_cap_list_line(r) for r in rows]
        if any(_cap_is_programme(r) for r in rows):
            lines.append(f"\n\"[programme line?]\": {_CAP_PROGRAMME_RULE}.")
    lines.append(f"\nCapital tab: {tab}")
    art = _art_table("capital-agency", f"{name}: largest capital projects", _CAP_COLUMNS,
                     _cap_list_rows(rows), source_url=tab, total=(rows_d or {}).get("total"),
                     note="Ranked by planned commitments. Six measures, never summed.")
    return _with_artifacts("\n".join(lines), art)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_capital_district(dist_type: str, dist_id: str, limit: int = 10) -> str:
    """
    The NYC capital projects located in one district, as its databook.nyc district
    page shows them, with what is NOT counted (citywide projects and projects with
    no published location).

    Args:
        dist_type: "cc" (City Council district), "cd" (community district, e.g. "302"),
                   "sd" (school district) or "nta" (neighborhood, by name)
        dist_id: The district number or name (e.g. "33", "302", "Brooklyn Heights")
        limit: Largest projects to list (default 10, max 50)

    Returns:
        The located projects' count and six measures with populations, the groups not
        counted, and the largest projects.
    """
    limit = max(1, min(int(limit or 10), 50))
    t = (dist_type or "").strip().lower()
    did = (dist_id or "").strip()
    if t not in _CAP_DIST_TYPES or not did:
        return ("Give dist_type as one of cc, cd, sd, nta and a district id "
                "(e.g. cc 33, cd 302, nta Brooklyn Heights).")
    q = urllib.parse.quote(did, safe="")
    stats = await _ds_get(f"/get/capital/stats/{t}/{q}")
    if stats is None:
        return "The capital district figures are not available right now. Try again shortly."
    if not stats.get("found"):
        return f"No capital project has a published location in {_CAP_DIST_TYPES[t]} {did}."
    lines = [f"**Capital projects located in {_CAP_DIST_TYPES[t]} {did}**",
             f"- {stats.get('projects', 0):,} projects with a published location in this district "
             f"({stats.get('in_current_plan', 0):,} in the current plan). Only projects the City "
             f"publishes a location for can be placed in a district.",
             f"- Sources: {_cap_sources(stats.get('sources'))}",
             "\n**Money (six separate measures, each over the projects it is published for):**"]
    lines += _cap_money_lines(stats.get("money"), populations=True, scoped=True)
    nid = stats.get("not_in_this_district") or {}
    if nid.get("groups"):
        lines.append("\n**Not counted above (never added to it):**")
        for grp in nid["groups"]:
            lines.append(f"- {grp.get('label')}: {grp.get('count', 0):,}. {grp.get('note') or ''}".rstrip())
        if nid.get("note"):
            lines.append(f"({nid['note']})")
    listing = await _ds_get(f"/get/capital/projects/by-district/{t}/{q}")
    rows = sorted((listing or {}).get("rows") or [],
                  key=lambda r: -(r.get("planned_total_usd") or 0))[:limit]
    if rows:
        lines.append(f"\n**Largest by planned commitments ({len(rows)} of {(listing or {}).get('count', len(rows)):,}):**")
        lines += [_cap_list_line(r) for r in rows]
        if any(_cap_is_programme(r) for r in rows):
            lines.append(f"\n\"[programme line?]\": {_CAP_PROGRAMME_RULE}.")
    lines.append(f"\nDistrict pages: {SITE}/districts/{t}")
    return "\n".join(lines)


# ============================================================================
# Buildings, owners and maps (/building/{bin}, /owner/{bbl}, /maps/*)
# ============================================================================
#
# Each tool states what its page states, from the endpoint the page reads (routers/buildings.py,
# routers/mapdata.py), and prints no figure the endpoint did not return. A building or lot is named
# by its MAIN address, BIN · BBL beneath (App\Custom\PlaceLabel, modules/mainaddress). The maps are
# signed-in pages; their figures come from the public api the pages read.

_BLD_BOROUGHS = {"MN": "Manhattan", "BX": "Bronx", "BK": "Brooklyn", "QN": "Queens", "SI": "Staten Island"}
_GEOSEARCH = "https://geosearch.planninglabs.nyc/v2/search"
# The district types with a Databook page (App\Custom\DistrictName::PAGES); a fire COMPANY has none.
_BLD_DISTRICT_PAGES = ("bb", "cd", "cc", "nta", "sd", "pp", "fb", "dsny", "hc", "sa", "ss", "nycongress",
                       "ed", "bid", "zipcode", "ct")


def _bld_bin(v) -> str | None:
    """A BIN as its 7 digits, or None: B000000 is a lot without a building (PlaceLabel::bin)."""
    s = re.sub(r"\.0+$", "", str(v or "").strip())
    return s if re.fullmatch(r"[1-5](?!000000)\d{6}", s) else None


def _bld_bbl(v) -> str | None:
    s = re.sub(r"\.0+$", "", str(v or "").strip())
    return s if re.fullmatch(r"[1-5]\d{9}", s) else None


def _bld_label(address, bin_=None, bbl=None) -> str:
    """The lead: the main address, else "BIN n", else "Lot BBL" (PlaceLabel::label)."""
    a = str(address or "").strip()
    if a:
        return a
    if _bld_bin(bin_):
        return f"BIN {_bld_bin(bin_)}"
    return f"Lot {_bld_bbl(bbl)}" if _bld_bbl(bbl) else ""


def _bld_ids(bin_=None, bbl=None) -> str:
    """The line beneath: "BIN n · BBL m" (PlaceLabel::ids)."""
    return " · ".join(x for x in ((f"BIN {_bld_bin(bin_)}" if _bld_bin(bin_) else None),
                                  (f"BBL {_bld_bbl(bbl)}" if _bld_bbl(bbl) else None)) if x)


def _bld_place(address, bin_=None, bbl=None, link: bool = True) -> str:
    """A building or lot as one list line: main address, BIN · BBL beneath, its page."""
    out = f"**{_bld_label(address, bin_, bbl) or 'Unnamed lot'}** ({_bld_ids(bin_, bbl) or 'no BIN or BBL'})"
    if link and _bld_bin(bin_):
        out += f" {SITE}/building/{_bld_bin(bin_)}"
    return out


def _bld_district_url(t: str, did, label: str | None = None) -> str:
    """A district's page (App\\Custom\\DistrictName::href): /d/{type}-{id}_{slug}."""
    t, did = str(t or "").lower(), str(did or "").strip()
    if not did or t not in _BLD_DISTRICT_PAGES:
        return ""
    slug = re.sub(r"[^a-z0-9]+", "-", f"{label or t} {did}".lower()).strip("-")
    return f"{SITE}/d/{t}-{urllib.parse.quote(did, safe='')}_{slug}"


def _bld_num(v, unit: str = "") -> str:
    if v is None or v == "":
        return "—"
    f = float(v)
    return (f"{f:,.0f}" if f == int(f) else f"{f:,.2f}") + unit


def _bld_cell(v, fmt) -> str:
    if v is None or v == "":
        return "—"
    if fmt == "money":
        try:
            return f"${float(v):,.0f}"
        except (TypeError, ValueError):
            return str(v)
    if fmt == "number":
        try:
            return _bld_num(v)
        except (TypeError, ValueError):
            return str(v)
    return str(v)


def _bld_row(columns: list, row: list) -> str:
    return "; ".join(f"{c.get('label')}: {_bld_cell(v, c.get('format'))}"
                     for c, v in zip(columns or [], row or []) if v not in (None, ""))


# ⚠⚠ A PORTFOLIO IS BUILDINGS LINKED THROUGH SHARED HPD REGISTRATION CONTACTS, NOT BUILDINGS AN OWNER HOLDS
# (MCP defect list 2026-12-02), and WHO OWNS is not WHO MANAGES (owner, 2026-12-04). api2 (`sarapis/nycdb-api`,
# build_phase2.py) builds two groupings from each lot's current registration, by union over shared contacts, no cap:
# - the OWNER portfolio: owner-side contacts only (corporate owner, individual owner, head officer; name and business
#   address, or a head officer's name alone). A head officer who is evidently a manager links nothing: an agent of
#   more buildings it does not own than it heads, or the head officer of a condominium / co-op board (whose head
#   officer is its managing agent's staff: the board of 305 East 108th Street, Magnolia Mansion Condominium, BBL
#   1016807501, was printed a 200-building "portfolio" before the split);
# - the MANAGEMENT portfolio: the registrations' managing agent (Agent / Site Manager contacts, name and address).
_BLD_PORTFOLIO_MEANING = ("linked to this one because their HPD registrations share an owner-side contact (corporate "
                          "owner, individual owner or head officer, by name and business address); a managing agent "
                          "links none of them (its buildings are the separate management portfolio), and this is a "
                          "grouping of registrations, not a list of buildings the owner holds")
_BLD_MGMT_MEANING = ("linked to this one because their HPD registrations name the same managing agent (agent or site "
                     "manager, by name and business address); their owners differ, so this says who manages them, "
                     "not who owns them")
_BLD_CONDO_RE = re.compile(r"\b(condo(minium)?s?|co-?op(erative)?|owners?\s+corp(oration)?|board\s+of\s+managers)\b", re.I)
# PLUTO building classes of condominiums (R*) and co-ops (C6, C8, D0, D4)
_BLD_COOP_CLASSES = ("C6", "C8", "D0", "D4")


def _bld_portfolio_caveat(corp, building_class=None) -> str:
    """The note when the registered owner is a condominium or co-op board: its head officer is usually its managing
    agent's staff, so it links no owners; the agent's buildings are the management portfolio."""
    cls = str(building_class or "").upper()
    if _BLD_CONDO_RE.search(str(corp or "")) or cls.startswith("R") or cls[:2] in _BLD_COOP_CLASSES:
        return (" The registered owner is a condominium or co-op board, whose head officer is usually its managing "
                "agent's staff: that officer links no owners here; the buildings the agent manages are its "
                "management portfolio.")
    return ""


def _bld_manager_line(mg: dict, bbl) -> list:
    """The building's managing agent and its management portfolio, labelled apart: never the owner portfolio."""
    n = int(mg.get("building_count") or 0)
    who = "; ".join(x for x in (
        f"agent {mg['agent_corp']}" if mg.get("agent_corp") else "",
        f"agent contact {mg['agent_person']}" if mg.get("agent_person") else "",
        f"site manager {mg['site_manager']}" if mg.get("site_manager") else "",
        f"business address {mg['business_address']}" if mg.get("business_address") else "") if x)
    out = [f"- Managed by: {mg.get('name') or '—'} (HPD registration's managing agent{': ' + who if who else ''})",
           f"- Management portfolio: {n:,} building{'s' if n != 1 else ''}, {_BLD_MGMT_MEANING}."]
    if bbl:
        out.append(f"  All managed buildings: {SITE}/manager/{bbl} (get_owner(bbl=\"{bbl}\", portfolio=\"management\"))")
    return out


def _bld_registrations(n) -> str:
    """api2's `registrations`: HPD registrations on file for THIS lot (over time), never a count of buildings."""
    n = int(n or 0)
    return f"{n:,} HPD registration{'s' if n != 1 else ''} on file for this lot"


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def find_building(address: str, limit: int = 5) -> str:
    """
    Find an NYC building by street address: its BIN and BBL and its databook.nyc
    building page, to pass to get_building or get_owner.

    Args:
        address: A street address, e.g. "305 East 108 Street, Manhattan"
        limit: Matches to list (default 5, max 10)

    Source: NYC Planning's address search (GeoSearch), as the site's own address search.
    """
    limit = max(1, min(int(limit or 5), 10))
    text = re.sub(r"\s+", " ", address or "").strip()
    if len(text) < 3:
        return "Give a street address, e.g. \"305 East 108 Street, Manhattan\"."
    data = await _fetch_json(f"{_GEOSEARCH}?{urllib.parse.urlencode({'text': text, 'size': limit})}")
    if not isinstance(data, dict):
        return "NYC Planning's address search is not available right now, so no building can be found. Try again shortly."
    lines, lots = [], []
    for f in (data.get("features") or [])[:limit]:
        p = (f or {}).get("properties") or {}
        pad = (p.get("addendum") or {}).get("pad") or {}
        if not p.get("housenumber"):
            continue                                   # a street or a place, not an address
        bin_, bbl = _bld_bin(pad.get("bin")), _bld_bbl(pad.get("bbl"))
        where = ", ".join(x for x in (p.get("name") or p.get("label"), p.get("borough")) if x)
        if bin_:
            lines.append(f"- {where}: {_bld_ids(bin_, bbl)}. Building page: {SITE}/building/{bin_}")
        elif bbl:
            lots.append(f"- {where}: a tax lot with no building on record ({_bld_ids(None, bbl)}).")
    if not lines and not lots:
        return f"NYC Planning's address search found no street address matching \"{text}\"."
    out = [f"**Addresses matching \"{text}\"** (the address as searched; each building page names the "
           "building by its main address, the City's lot record's)"] + lines + lots
    out.append("\nSource: NYC Planning's GeoSearch. get_building(bin) reads a building's page; "
               "get_owner(bbl) its owner portfolio, get_owner(bbl, portfolio=\"management\") its management portfolio.")
    return "\n".join(out)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_building(bin: str, dataset: str = "", limit: int = 10) -> str:
    """
    One NYC building as its databook.nyc page shows it: lot, zoning, assessment, units,
    districts, zoned schools, registered owner and owner portfolio, managing agent and
    management portfolio, HPD violations, evictions and its housing records.

    Args:
        bin: The 7-digit Building Identification Number (find_building gives it)
        dataset: Optional housing dataset key (e.g. "hpd_violations") to list its rows
        limit: Rows of that dataset to list (default 10, max 50)

    Sources: PLUTO and building footprints (Databook's copies), NYCDB (HPD, DOB, DOF), NY DOS.
    """
    limit = max(1, min(int(limit or 10), 50))
    b_id = re.sub(r"\D", "", str(bin or ""))
    if not re.fullmatch(r"\d{7}", b_id):
        return "Give a building's 7-digit BIN (find_building finds it from an address)."
    d = await _ds_get(f"/get/building/{b_id}")
    if d is None:
        return "The building profile is not available right now (the City's lot data could not be read). Try again shortly."
    if not d.get("found"):
        return f"No building with BIN {b_id} is in the City's building footprints."
    page = f"{SITE}/building/{b_id}"
    h = d.get("housing") or {}
    h_ok = bool(h.get("available"))
    lines = [f"**{_bld_label(d.get('address'), b_id, d.get('bbl'))}**", _bld_ids(b_id, d.get("bbl"))]
    if _BLD_BOROUGHS.get(d.get("borough") or ""):
        lines.append(_BLD_BOROUGHS[d["borough"]])
    badges = []
    if h_ok and h.get("rent_stabilized"):
        progs = h.get("rent_stabilized_programs") or []
        badges.append("Likely rent stabilized" + (f" ({', '.join(progs)})" if progs else ""))
    if h_ok and h.get("is_nycha"):
        badges.append("NYCHA public housing")
    if badges:
        lines.append(" · ".join(badges))
    lines.append(f"Page: {page}")
    m = h.get("metrics") or {}
    bld, units = d.get("building") or {}, d.get("units") or {}
    if h_ok:
        ov = m.get("open_violations")
        lines.append(f"\n- Open HPD violations: {_bld_num(ov) if ov is not None else 'not read'} "
                     f"({_bld_num(m.get('total_violations') or 0)} recorded in total)")
        lines.append(f"- Evictions executed by City marshals: {_bld_num(m.get('evictions') or 0)}")
    else:
        lines.append(f"\n- Housing records (violations, evictions) are not available right now"
                     f"{': ' + h['reason'] if h.get('reason') else ''}.")
    lines.append(f"- Residential units: {_bld_num(units.get('residential'))} ({_bld_num(units.get('total'))} units in total)")
    lines.append(f"- Year built: {bld.get('year_built') or '—'}; floors {_bld_num(bld.get('floors'))}")
    if not d.get("pluto_available"):
        lines.append("\nThe City's lot record (PLUTO) has no entry for this building, so lot, zoning and ownership details are missing.")
    lot, asm, far = d.get("lot") or {}, d.get("assessment") or {}, d.get("far") or {}
    lines += [
        "\n**Building:** "
        f"height {_bld_num(round(bld['height_ft']) if bld.get('height_ft') else None, ' ft')}; ground elevation "
        f"{_bld_num(round(bld['ground_elevation_ft']) if bld.get('ground_elevation_ft') else None, ' ft')}; "
        f"building class {bld.get('building_class') or '—'}; building area {_bld_num(bld.get('building_area'), ' sq ft')}",
        f"**Lot and zoning:** lot area {_bld_num(lot.get('lot_area'), ' sq ft')}; zoning "
        f"{' / '.join(lot.get('zoning') or []) or '—'}; overlay {lot.get('overlay') or '—'}; land use "
        f"{lot.get('land_use') or '—'}; special district {lot.get('special_district') or '—'}",
        f"**Ownership and assessment:** owner (tax lot) {asm.get('owner') or '—'}; owner type "
        f"{asm.get('owner_type') or '—'}; assessed total {_bld_cell(asm.get('assessed_total'), 'money')}; assessed land "
        f"{_bld_cell(asm.get('assessed_land'), 'money')}; exempt total {_bld_cell(asm.get('exempt_total'), 'money')}",
        f"**Units and area:** residential area {_bld_num(units.get('residential_area'), ' sq ft')}; commercial "
        f"{_bld_num(units.get('commercial_area'), ' sq ft')}; office {_bld_num(units.get('office_area'), ' sq ft')}; "
        f"retail {_bld_num(units.get('retail_area'), ' sq ft')}",
        f"**Floor area ratio:** built {_bld_num(far.get('built'))}; residential allowed {_bld_num(far.get('residential'))}; "
        f"commercial allowed {_bld_num(far.get('commercial'))}; facility allowed {_bld_num(far.get('facility'))}; "
        f"buildings on the lot {_bld_num(far.get('buildings_on_lot'))}",
    ]
    if d.get("boundaries"):
        lines.append("\n**Districts:**")
        for x in d["boundaries"]:
            url = _bld_district_url(x.get("type"), x.get("id"), x.get("label"))
            name = (x.get("type") == "cd" and _cd_name(str(x.get("id") or ""), _district_seed("district_types.json").get("types") or {})) \
                or f"{x.get('label')} {x.get('id')}"
            lines.append(f"- {name}" + (f": {url}" if url else ""))
    if d.get("schools"):
        lines.append("\n**Zoned schools** (NYC DOE school zones, NYC Open Data):")
        for s in d["schools"]:
            url = (f" {SITE}/s/{s['school_code']}-{s.get('school_slug') or s['school_code'].lower()}/enrollment"
                   if s.get("school_code") else "")
            lines.append(f"- {s.get('name')}: {s.get('link_label') or '—'}{url}")
    own = d.get("owner") or {}
    if own.get("landlord") or own.get("corporate") or own.get("portfolio") or own.get("manager"):
        lines.append("\n**Who owns and who manages it:**")
        ll = own.get("landlord")
        if ll:
            lines.append(f"- Registered owner (HPD registration contacts): {ll.get('corp') or ll.get('head_officer') or '—'}; "
                         f"head officer {ll.get('head_officer') or '—'}; business address {ll.get('business_address') or '—'}; "
                         f"{_bld_registrations(ll.get('registrations'))}")
        if own.get("vendor"):
            lines.append(f"- Also a City vendor: {SITE}/procurement/vendor/{own['vendor'].get('vendor_id')}")
        c = own.get("corporate")
        if c:
            lines.append(f"- Corporate record (NY Department of State, active corporations): {c.get('entity_name') or '—'}; "
                         f"type {c.get('entity_type') or '—'}; filed {c.get('filing_date') or '—'}; DOS ID {c.get('dos_id') or '—'}")
        pf = own.get("portfolio")
        if pf:
            n = pf.get("building_count") or 0
            corp = (own.get("landlord") or {}).get("corp")
            lines.append(f"- Owner portfolio: {n:,} building{'s' if n != 1 else ''}"
                         + (f", {pf['units_total']:,} units" if pf.get("units_total") else "")
                         + f", {_BLD_PORTFOLIO_MEANING}.{_bld_portfolio_caveat(corp, bld.get('building_class'))}"
                         + " Largest by open violations:")
            for pb in pf.get("buildings") or []:
                extra = (f"{pb['units']:,} units · " if pb.get("units") is not None else "") + f"{pb.get('open_violations') or 0:,} open"
                lines.append(f"  - {_bld_place(pb.get('address'), pb.get('bin'), pb.get('bbl'))}: {extra}")
            if pf.get("more"):
                lines.append(f"  - and {pf['more']:,} more")
            if d.get("bbl"):
                lines.append(f"  All buildings in the owner portfolio: {SITE}/owner/{d['bbl']} (get_owner(bbl=\"{d['bbl']}\"))")
        if own.get("manager"):
            lines += _bld_manager_line(own["manager"], d.get("bbl"))
    if h_ok:
        tables = h.get("tables") or []
        lines.append("\n**Housing records** (NYCDB):" if tables else "\nNo housing records are on file for this lot.")
        for t in tables:
            lines.append(f"- {t.get('name')} ({t.get('agency')}), key `{t.get('key')}`: {t.get('count', 0):,} records. "
                         f"Source https://data.cityofnewyork.us/d/{t.get('dataset')}")
        if h.get("empty"):
            lines.append("No records in: " + ", ".join(f"{e.get('agency')}: {e.get('name')}" for e in h["empty"]) + ".")
    if d.get("unread"):
        lines.append(f"\nNot read this time (try again shortly): {', '.join(d['unread'])}.")
    key = (dataset or "").strip().lower()
    if key:
        known = {t.get("key"): t for t in h.get("tables") or []}
        known_empty = {e.get("key") for e in h.get("empty") or []}
        if h_ok and key in known_empty:
            lines.append(f"\n**{key}**: no records on file for this lot.")
        elif h_ok and key not in known:
            lines.append(f"\n**{key}** is not one of this building's housing datasets; the keys with records are: "
                         f"{', '.join(known) or 'none'}.")
        else:
            rec = await _ds_get(f"/get/building/{b_id}/records/{urllib.parse.quote(key, safe='')}")
            if rec is None:
                lines.append(f"\nThe {key} records are not available right now. Try again shortly.")
            else:
                rows = rec.get("rows") or []
                total = rec.get("count")
                of = (f"{total:,}" if isinstance(total, int)
                      else f"the first {len(rows):,} read (more exist; their count was not read)")
                lines.append(f"\n**{rec.get('name') or key}** ({rec.get('agency') or '—'}): "
                             f"showing {min(limit, len(rows)):,} of {of}. "
                             f"Source https://data.cityofnewyork.us/d/{rec.get('dataset')}")
                lines += [f"- {_bld_row(rec.get('columns'), r)}" for r in rows[:limit]]
    lines.append(f"\nSources: building footprints and PLUTO {d.get('pluto_version') or ''} (Databook's monthly copies, "
                 "NYC Open Data); housing records and registered owners from NYCDB; corporate records from NY DOS.")
    return "\n".join(lines)


async def _get_management(lot: str, limit: int) -> str:
    """get_owner(portfolio="management"): the management page's payload as text."""
    o = await _ds_get(f"/get/management/{lot}")
    if o is None:
        return "The management portfolio is not available right now (NYCDB did not answer). Try again shortly."
    if not o.get("found"):
        return (f"No management portfolio includes the lot BBL {lot}: its HPD registration names no managing agent, "
                f"or management portfolios are not loaded. Its owner portfolio: get_owner(bbl=\"{lot}\").")
    mg, t = o.get("manager") or {}, o.get("totals") or {}
    known, nb = t.get("units_known") or 0, t.get("buildings") or 0
    units_note = f"known for {known:,} of {nb:,} buildings" if known < nb else "residential units, PLUTO"
    lines = [f"**{mg.get('name') or 'Managing agent'}** (management portfolio)",
             f"Buildings {_BLD_MGMT_MEANING}.", f"Page: {SITE}/manager/{lot}",
             f"\n- Buildings with the same managing agent: {nb:,} (every linked building, no cap)",
             f"- Units: {_bld_num(t.get('units'))} ({units_note})",
             f"- Open HPD violations: {_bld_num(t.get('open_violations'))} ({_bld_num(t.get('total_violations'))} recorded in total)",
             f"- Evictions executed by City marshals: {_bld_num(t.get('evictions'))}",
             f"\n**This lot's managing agent** (HPD registration contacts): agent {mg.get('agent_corp') or '—'}; "
             f"agent contact {mg.get('agent_person') or '—'}; site manager {mg.get('site_manager') or '—'}; "
             f"business address {mg.get('business_address') or '—'}",
             f"Who owns this lot is a separate grouping: get_owner(bbl=\"{lot}\"), {SITE}/owner/{lot}"]
    if o.get("vendor"):
        lines.append(f"Also a City vendor: {SITE}/procurement/vendor/{o['vendor'].get('vendor_id')}")
    rows = o.get("buildings") or []
    if rows:
        lines.append(f"\n**Buildings, most open violations first ({min(limit, len(rows)):,} of {len(rows):,}):**")
        for r in rows[:limit]:
            u = f"{r['units']:,} units · " if r.get("units") is not None else ""
            lines.append(f"- {_bld_place(r.get('address'), r.get('bin'), r.get('bbl'))}: {u}{r.get('open_violations') or 0:,} open violations")
    if not o.get("lots_available"):
        lines.append("Units and locations are not available right now.")
    if o.get("unread"):
        lines.append(f"\nNot read this time (try again shortly): {', '.join(o['unread'])}.")
    lines.append("\nSources: HPD registration contacts (agent and site manager, NYCDB); units and locations from PLUTO.")
    return "\n".join(lines)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_owner(bbl: str = "", name: str = "", limit: int = 10, portfolio: str = "owner") -> str:
    """
    A building's OWNER portfolio (buildings linked through their owners' HPD registration
    contacts) or MANAGEMENT portfolio (buildings linked by the same managing agent), as the
    databook.nyc owner and manager pages show them (units, open violations, evictions), by
    the BBL of any of its buildings; or owner names in the City's lot records matching a name.

    Args:
        bbl: The 10-digit BBL of any building in the portfolio
        name: Or an owner name to search the lot records (PLUTO) for
        limit: Buildings or names to list (default 10, max 50)
        portfolio: "owner" (default: who owns) or "management" (who manages)

    Sources: HPD registrations (NYCDB), PLUTO, NY DOS.
    """
    limit = max(1, min(int(limit or 10), 50))
    lot = re.sub(r"\D", "", str(bbl or ""))
    kind = str(portfolio or "owner").strip().lower() or "owner"
    if kind not in ("owner", "management"):
        # Never a silent owner portfolio for a value we did not understand.
        return f'portfolio must be "owner" or "management" (got "{portfolio}").'
    if lot:
        if not re.fullmatch(r"\d{10}", lot):
            return "Give a 10-digit BBL (borough, block, lot), e.g. \"1016807501\"."
        if kind == "management":
            return await _get_management(lot, limit)
        o = await _ds_get(f"/get/owner/{lot}")
        if o is None:
            return "The owner portfolio is not available right now (NYCDB did not answer). Try again shortly."
        if not o.get("found"):
            return f"No HPD-registered portfolio includes the lot BBL {lot}."
        ll, t = o.get("landlord") or {}, o.get("totals") or {}
        who = ll.get("corp") or ll.get("head_officer") or "Owner portfolio"
        known, nb = t.get("units_known") or 0, t.get("buildings") or 0
        units_note = f"known for {known:,} of {nb:,} buildings" if known < nb else "residential units, PLUTO"
        lines = [f"**{who}** (owner portfolio)", f"Buildings {_BLD_PORTFOLIO_MEANING}.{_bld_portfolio_caveat(ll.get('corp'))}",
                 f"Page: {SITE}/owner/{lot}",
                 f"\n- Buildings linked through shared owner-side registration contacts: {nb:,} (every linked building, no cap)",
                 f"- Units: {_bld_num(t.get('units'))} ({units_note})",
                 f"- Open HPD violations: {_bld_num(t.get('open_violations'))} ({_bld_num(t.get('total_violations'))} recorded in total)",
                 f"- Evictions executed by City marshals: {_bld_num(t.get('evictions'))}",
                 f"\n**This lot's registered contacts** (HPD; each linked building shares an owner-side contact "
                 f"with this lot or with another linked building): corporate owner {ll.get('corp') or '—'}; "
                 f"head officer {ll.get('head_officer') or '—'}; business address {ll.get('business_address') or '—'}"
                 + (f"; {_bld_registrations(ll['registrations'])}" if ll.get("registrations") is not None else "")]
        if o.get("vendor"):
            lines.append(f"Also a City vendor: {SITE}/procurement/vendor/{o['vendor'].get('vendor_id')}")
        c = o.get("corporate")
        if c:
            lines.append(f"**Corporate record** (NY Department of State, active corporations): {c.get('entity_name') or '—'}; "
                         f"type {c.get('entity_type') or '—'}; filed {c.get('filing_date') or '—'}; DOS ID {c.get('dos_id') or '—'}")
        if o.get("manager"):
            lines.append("\n**Who manages this lot** (a separate grouping, not the owner portfolio):")
            lines += _bld_manager_line(o["manager"], lot)
        rows = o.get("buildings") or []
        if rows:
            lines.append(f"\n**Buildings, most open violations first ({min(limit, len(rows)):,} of {len(rows):,}):**")
            for r in rows[:limit]:
                u = f"{r['units']:,} units · " if r.get("units") is not None else ""
                lines.append(f"- {_bld_place(r.get('address'), r.get('bin'), r.get('bbl'))}: {u}{r.get('open_violations') or 0:,} open violations")
        if not o.get("lots_available"):
            lines.append("Units and locations are not available right now.")
        if o.get("unread"):
            lines.append(f"\nNot read this time (try again shortly): {', '.join(o['unread'])}.")
        lines.append("\nThe page also charts the portfolio's HPD violations, complaints and evictions by month. "
                     "Sources: HPD registration contacts (NYCDB); units and locations from PLUTO; NY DOS.")
        return "\n".join(lines)
    q = re.sub(r"\s+", " ", name or "").strip()
    if len(q) < 3:
        return "Give a BBL of one of the owner's buildings, or an owner name of 3 or more characters."
    f = await _ds_get("/get/map/owners/find", q=q)
    if f is None:
        return "The City's lot records (PLUTO) are not available right now. Try again shortly."
    res = (f.get("results") or [])[:limit]
    if not res:
        return f"No owner name in the City's lot records (PLUTO) contains \"{q}\"."
    lines = [f"**Owner names in the City's lot records containing \"{q}\"** (most lots first; at most 8 are searched)",
             "A name is the tax records' spelling, not an owner: two owners can share one, and one owner can spell "
             "itself many ways. A landlord's portfolio is HPD's, reached through any of its lots:"]
    for r in res:
        b = _bld_bbl(r.get("bbl"))
        lines.append(f"- **{r.get('name')}**: {r.get('lots', 0):,} lots, {r.get('units', 0):,} residential units."
                     + (f" Lot with the most homes: BBL {b}; its portfolio: get_owner(bbl=\"{b}\"), {SITE}/owner/{b}" if b else ""))
    lines.append(f"\nSource: {f.get('source') or 'PLUTO (Databook copy)'}.")
    return "\n".join(lines)


_FLOOD_RATING_MEANING = {
    "Aligned": "OMB rates the whole project as serving flood resilience",
    "Aligned Component": "Part of the project serves flood resilience; the amount is the whole project's",
    "Special Projects": "OMB's own grouping of large programmes, rated apart",
}


def _flood_usd(thousands) -> str:
    """OMB publishes thousands of dollars; printed in dollars, as the map prints them."""
    return _cap_m(float(thousands) * 1000) if thousands is not None else "not published"


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_flood_resilience_projects(query_text: str = "", agency: str = "", rating: str = "",
                                        limit: int = 10) -> str:
    """
    City capital projects OMB rates for flood resilience (Aligned, Aligned Component,
    Special Projects), as the Flood & resilience map lists them: totals per rating,
    and projects with their planned amounts by fiscal year.

    Args:
        query_text: Words in the project's name or id
        agency: Agency acronym (e.g. "DEP") or code
        rating: One rating to keep
        limit: Projects to list (default 10, max 50)

    Source: OMB Climate Budgeting Report (c99a-c5ux), newest edition.
    """
    limit = max(1, min(int(limit or 10), 50))
    d = await _ds_get("/get/map/flood/projects")
    if d is None:
        return "The flood-resilience projects are not available right now. Try again shortly."
    lines = [f"**City flood-resilience projects** (OMB's {d.get('financial_plan') or 'newest edition'}, "
             f"published {d.get('edition') or '—'})", f"Map: {SITE}/maps/flood (signed in)",
             "\n**Per rating** (never added together: an Aligned Component amount is the whole project's):"]
    for b in d.get("by_rating") or []:
        lines.append(f"- {b.get('rating')}: {b.get('projects', 0):,} projects ({b.get('located', 0):,} with a location), "
                     f"{_flood_usd(b.get('planned_thousands'))} planned across the plan's years. "
                     f"{_FLOOD_RATING_MEANING.get(b.get('rating'), '')}".rstrip())
    q, a = (query_text or "").strip().lower(), (agency or "").strip().lower()
    want = next((r for r in _FLOOD_RATING_MEANING if r.lower() == (rating or "").strip().lower()), None)
    if (rating or "").strip() and not want:
        return "\n".join(lines + [f"\n\"{rating}\" is not a rating shown; use one of {', '.join(_FLOOD_RATING_MEANING)}."])
    rows = [p for p in d.get("projects") or []
            if (not q or q in f"{p.get('description') or ''} {p.get('id') or ''}".lower())
            and (not a or a in (str(p.get("agency") or "").lower(), str(p.get("agency_key") or "").lower()))
            and (not want or want in (p.get("ratings") or []))]
    rows.sort(key=lambda p: -max([v or 0 for v in (p.get("by_rating") or {}).values()] or [0]))
    filt = ", ".join(x for x in ((f'"{query_text}"' if q else ""), (f"agency {agency}" if a else ""),
                                 (f"rating {want}" if want else "")) if x)
    if not rows:
        lines.append(f"\nNo rated project matches {filt or 'the filter'}.")
    else:
        lines.append(f"\n**Projects{' matching ' + filt if filt else ''}, largest single-rating amount first "
                     f"({min(limit, len(rows)):,} of {len(rows):,}):**")
        for p in rows[:limit]:
            per = "; ".join(f"{r}: {_flood_usd(v)}" for r, v in (p.get("by_rating") or {}).items())
            yrs = ", ".join(f"FY{y} {_flood_usd(v)}" for y, v in (p.get("years") or {}).items() if v)
            url = _cap_url({"agency_key": p.get("agency_key"), "fms_id": p.get("fms_id")}) if p.get("in_spine") else ""
            cats = f"; categories {', '.join(p['categories'])}" if p.get("categories") else ""
            lines.append(f"- **{p.get('description') or p.get('id')}** ({p.get('agency') or 'agency ' + str(p.get('agency_key'))}, "
                         f"id {p.get('id')}): planned {per}{cats}; "
                         f"{'located' if p.get('lat') is not None else 'no published location'}."
                         + (f" By fiscal year: {yrs}." if yrs else "") + (f" {url}" if url else ""))
    lines.append(f"\nAmounts are OMB's, published in thousands of dollars and shown here in dollars. "
                 f"Source: {d.get('source') or 'OMB Climate Budgeting Report'}. "
                 f"CSV: https://api.databook.nyc/get/map/flood/projects?format=csv")
    return "\n".join(lines)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_public_safety(precinct: str = "", limit: int = 10) -> str:
    """
    NYPD complaints so far this year by police precinct (felonies, misdemeanors,
    violations) and hate crimes for the same year, as the Public safety map shows
    them, for one precinct or citywide with the precincts that have the most.

    Args:
        precinct: A precinct number (e.g. "79"); empty for citywide
        limit: Precincts to list citywide (default 10, max 80)

    Sources: NYPD Complaint Data Current (5uac-w243), NYPD Hate Crimes (bqiq-cu78).
    """
    limit = max(1, min(int(limit or 10), 80))
    d = await _ds_get("/get/map/safety/precincts")
    if d is None:
        return "NYPD's complaint data is not available right now. Try again shortly."
    per = d.get("period") or {}
    period = f"{per.get('from') or '—'} to {per.get('to') or '—'}"
    ps = d.get("precincts") or {}
    tail = [f"\nNYPD's complaint file is year to date (emptied each January) and published quarterly; the period is "
            f"the file's own. Hate crimes to {d.get('hate_to') or '—'}. Map: {SITE}/maps/public-safety (signed in). "
            f"Source: {d.get('source') or 'NYPD'}."]

    def counts(p):
        return (f"{p.get('n', 0):,} complaints: {p.get('fel', 0):,} felonies, {p.get('mis', 0):,} misdemeanors, "
                f"{p.get('vio', 0):,} violations; {p.get('hate', 0):,} hate crimes")

    if (precinct or "").strip():
        m = re.search(r"\d+", precinct)
        pid = str(int(m.group(0))) if m else ""
        if not pid:
            return "Give a precinct number, e.g. \"79\"."
        url = _bld_district_url("pp", pid, "Police Precinct")
        if pid not in ps:
            return "\n".join([f"No complaint in NYPD's file from {period} names precinct {pid}."] + tail)
        return "\n".join([f"**Police Precinct {pid}**, {period}", f"- {counts(ps[pid])}", f"Precinct page: {url}"] + tail)
    lines = [f"**NYPD complaints citywide, {period}**", f"- {counts(d.get('totals') or {})}"]
    if d.get("no_precinct"):
        lines.append(f"- {d['no_precinct']:,} complaints name no precinct.")
    top = sorted(ps.items(), key=lambda kv: -(kv[1].get("n") or 0))[:limit]
    lines.append(f"\n**Precincts with the most complaints ({len(top)} of {len(ps)}):**")
    lines += [f"- Police Precinct {k}: {counts(v)}. {_bld_district_url('pp', k, 'Police Precinct')}" for k, v in top]
    return "\n".join(lines + tail)


# kind -> (Housing Database job type, DOB permit kind), as the Housing & Development map names them
_HOUSING_KINDS = {"new building": ("New Building", "nb"), "alteration": ("Alteration", "alt"),
                  "demolition": ("Demolition", "dm")}
_HOUSING_STATUS = {"filed": "1. Filed Application", "approved": "2. Approved Application",
                   "permitted": "3. Permitted for Construction", "partly completed": "4. Partially Completed Construction",
                   "completed": "5. Completed Construction", "withdrawn": "9. Withdrawn"}


def _housing_kinds(kinds: str) -> list | None:
    """The kinds named ('new buildings, demolitions', 'nb,dm'), every kind when empty, None when one is unknown."""
    words = [w.strip().lower().rstrip("s") for w in re.split(r"[,;/]| and ", kinds or "") if w.strip()]
    if not words:
        return list(_HOUSING_KINDS)
    out = []
    for w in words:
        k = next((k for k, (_, code) in _HOUSING_KINDS.items() if w in (k, code, k.split()[0])), None)
        if not k:
            return None
        out.append(k)
    return list(dict.fromkeys(out))


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_housing_development(kinds: str = "", status: str = "", min_homes: int = 0,
                                  removes_homes: bool = False, completed_since: int = 0,
                                  homes_only: bool = False) -> str:
    """
    Citywide totals from the Housing & Development map: City Planning's Housing Database
    projects and the homes they add and remove, and DOB NOW jobs first permitted in the
    last twelve months.

    Args:
        kinds: "new buildings", "alterations", "demolitions" (comma-separated; empty is all)
        status: Housing Database status: filed, approved, permitted, partly completed, completed, withdrawn
        min_homes / removes_homes / completed_since: Housing Database filters
        homes_only: Only DOB jobs that change the number of homes

    Sources: Housing Database (br6q-ssj3), DOB NOW filings (w9ak-ipjd).
    """
    picked = _housing_kinds(kinds)
    if picked is None:
        return "Give kinds as new buildings, alterations or demolitions (comma-separated), or leave it empty for all."
    st = None
    if (status or "").strip():
        st = _HOUSING_STATUS.get(status.strip().lower()) or next(
            (v for v in _HOUSING_STATUS.values() if v.lower() == status.strip().lower()), None)
        if not st:
            return f"\"{status}\" is not a Housing Database status; use one of {', '.join(_HOUSING_STATUS)}."
    units = "-1" if removes_homes else (str(int(min_homes)) if min_homes and int(min_homes) > 0 else "")
    hp = await _ds_get("/get/map/housing/stats", types=",".join(_HOUSING_KINDS[k][0] for k in picked), status=st,
                       units=units, since=int(completed_since) if completed_since else None)
    pp = await _ds_get("/get/map/permits/stats", kinds=",".join(_HOUSING_KINDS[k][1] for k in picked),
                       homes=1 if homes_only else None)
    named = ", ".join(_HOUSING_KINDS[k][0].lower() + "s" for k in picked)
    # ⚠ Every figure below is over the kinds asked for, and each line says so (MCP defect list 2026-12-02: with
    # kinds="demolitions" the DOB line read "New buildings and demolitions among them", a citywide-sounding figure).
    every_kind = len(picked) == len(_HOUSING_KINDS)
    kinds_note = "" if every_kind else f"{named} only"
    lines = [f"**Housing & Development, citywide** ({named})", f"Map: {SITE}/maps/housing-development (signed in)"]
    filt = ", ".join(x for x in (kinds_note, (f"status {st}" if st else ""),
                                 ("removing homes" if removes_homes else (f"adding at least {units} homes" if units else "")),
                                 (f"completed in or after {int(completed_since)}" if completed_since else "")) if x)
    lines.append(f"\n**City Planning's Housing Database** (projects{', ' + filt if filt else ''}):")
    if hp is None:
        lines.append("- The Housing Database totals are not available right now. Try again shortly.")
    else:
        lines.append(f"- {hp.get('projects', 0):,} projects: {hp.get('added', 0):,} homes added"
                     + (f", {hp['removed']:,} removed" if hp.get("removed") else "")
                     + f". {hp.get('placed', 0):,} of them have a location and are on the map.")
        lines.append(f"- Source: {hp.get('source') or 'City Planning Housing Database'}; the cleaned measure of homes.")
    lines.append(f"\n**DOB permits** (one row per JOB{', ' + kinds_note if kinds_note else ''}"
                 f"{', only jobs that change the number of homes' if homes_only else ''}):")
    if pp is None:
        lines.append("- The DOB permit totals are not available right now. Try again shortly.")
    else:
        homes = ""
        summed = [_HOUSING_KINDS[k][0].lower() + "s" for k in picked if _HOUSING_KINDS[k][1] in ("nb", "dm")]
        if summed:
            homes = (f" {' and '.join(summed).capitalize()} among them: {pp.get('added', 0):,} homes added"
                     + (f", {pp['removed']:,} removed" if pp.get("removed") else "") + ".")
        lines.append(f"- {pp.get('jobs', 0):,} jobs first permitted after {pp.get('since') or '—'}, up to {pp.get('to') or '—'}."
                     f"{homes} {pp.get('placed', 0):,} have a location and are on the map.")
        lines.append(("- An alteration's homes are DOB's form entries, often wrong, so no total adds them. "
                      if "alteration" in picked else "- ") + f"Source: {pp.get('source') or 'DOB NOW job filings'}.")
    lines.append(f"\nThese are citywide totals{' for ' + named + ' only' if not every_kind else ''}; "
                 "the map shows each project and job where it is.")
    return "\n".join(lines)


# ============================================================================
# People Search Tools
# ============================================================================

_NAME_SUFFIXES = {'JR', 'SR', 'II', 'III', 'IV', 'V'}
_CIVILLIST_SUFFIX_SQL = r"""regexp_replace(upper(trim("EMPLOYEE NAME")), '\s+(JR|SR|II|III|IV|V)\.?$', '')"""


def _civillist_name_query(text: str):
    """(first initial or None, SURNAME) for a Civil List search.

    The Civil List records a first initial, a middle initial and a last name ("J M ADORNO"),
    so a full name is searched as its surname plus first initial: "Gregory Anderson",
    "Anderson, Gregory" and "G Anderson" all become ("G", "ANDERSON"); "Anderson" is
    (None, "ANDERSON"). A three-part name with a single-letter middle drops the middle.
    """
    s = re.sub(r"[^A-Za-z' ,-]", " ", (text or "").replace(".", " ")).upper()
    if "," in s:
        last, first = s.split(",", 1)
        last_t = [t for t in last.split() if t not in _NAME_SUFFIXES]
        first_t = first.split()
        return (first_t[0][0] if first_t else None), " ".join(last_t)
    toks = [t for t in s.replace(",", " ").split() if t not in _NAME_SUFFIXES]
    if not toks:
        return None, ""
    if len(toks) == 1:
        return None, toks[0]
    rest = toks[1:]
    if len(rest) > 1 and len(rest[0]) == 1:      # "John Q Public": Q is a middle initial
        rest = rest[1:]
    return toks[0][0], " ".join(rest)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def search_people(query_text: str, limit: int = 20) -> str:
    """
    Search the City's Civil List (NYC Open Data ye3c-m4ga) by LAST NAME and FIRST INITIAL.

    The Civil List records each employee as first initial, middle initial and last name,
    one row per person per calendar year, so a full name ("Gregory Anderson") is searched
    as surname ANDERSON with first initial G. It searches the Civil List only, no other
    source. The surname must match a whole word of the name (a hyphenated name counts);
    exact surnames are listed first. Each figure is a SALARY RATE (per year, day or hour,
    inferred), not pay received.

    Args:
        query_text: A last name, or a first name (or initial) and last name
        limit: Maximum records (default 20, max 50)
    """
    limit = max(1, min(limit, 50))
    initial, surname = _civillist_name_query(query_text)
    if not surname:
        return ("Give a last name (optionally with a first name or initial). This tool searches "
                "the Civil List, which records employees by last name and first initial only.")

    # ⚠⚠ `ILIKE '%SMITH%'` matched any part of a name and sorted alphabetically, so
    # "SMITH" listed longer surnames containing it first, and a full name found nothing
    # because the Civil List has no first names (2026-10-12). The ILIKE stays as the
    # trigram-indexed prefilter; the regex keeps whole words only.
    word = r"\s+".join(surname.split())
    rows = await query(
        f"""
        SELECT "EMPLOYEE NAME" as name,
               "wegov-service-title-desc" as title,
               "wegov-org-name" as agency,
               {_num('"SALARY RATE"')} as salary,
               "CALENDAR YEAR" as year,
               CASE WHEN {_CIVILLIST_SUFFIX_SQL} ~* $4 THEN 0 ELSE 1 END AS closeness
        FROM civillist
        WHERE "EMPLOYEE NAME" ILIKE $1
          AND "EMPLOYEE NAME" ~* $2
          AND ($3::text IS NULL OR "EMPLOYEE NAME" ~* ('^\\s*' || $3 || '\\s'))
        ORDER BY closeness, "CALENDAR YEAR" DESC, "EMPLOYEE NAME"
        LIMIT $5
        """,
        "%" + "%".join(surname.split()) + "%",
        r"\m" + word + r"\M",
        initial,
        r"(^|\s)" + word + "$",
        limit,
    )

    searched = f"surname {surname}" + (f" with first initial {initial}" if initial else "")
    scope = ("This tool searches only the Civil List (NYC Open Data ye3c-m4ga), by last name and "
             "first initial: the Civil List records no first names, and no other source is searched.")
    if not rows:
        return f"No Civil List record matches {searched} (from '{query_text}'). {scope}"

    # ⚠ One row per employee per CALENDAR YEAR: the same person can appear once a
    # year, so each line says which year it is (2026-10-02).
    results = [f"**{len(rows)} Civil List record(s) for {searched}** (from '{query_text}'; "
               f"one per person per calendar year; exact surnames first, then names containing it "
               f"as a separate word, newest year first).",
               scope,
               f"Each figure is the Civil List's SALARY RATE, not pay received; {_RATE_UNIT_NOTE}.", ""]
    for r in rows:
        results.append(
            f"- **{r['name']}** (calendar year {r.get('year') or 'unknown'})\n"
            f"  {r.get('title') or 'N/A'} at {r.get('agency') or 'N/A'} - {_rate_label(r.get('salary'))}"
        )

    return "\n".join(results)


# ============================================================================
# Procurement - Vendor Tools
# ============================================================================

# ⚠ A vendor NAME is not an identifier (CLAUDE.md; modules/vendorids): 48 names belong
# to more than one PASSPort supplier id, and `contracts` carries only the name. So the
# vendor tools resolve to a SUPPLIER ID, say when a name is shared, and never present
# one company's contracts as another's (procurement plan P1.2).

async def _vendor_name_ids(names) -> dict:
    """{lower(trim(name)): [supplier ids]} for the names given (every id, not only unique ones)."""
    keys = sorted({vendorids.key(n) for n in names if vendorids.key(n)})
    if not keys:
        return {}
    rows = await query(
        """
        SELECT lower(trim("Vendor Name")) AS nm, array_agg(DISTINCT "PASSPort Supplier-ID") AS ids
        FROM vendors WHERE lower(trim("Vendor Name")) = ANY($1::text[])
        GROUP BY 1
        """, keys)
    return {r["nm"]: sorted(str(i) for i in (r["ids"] or [])) for r in rows}


def _vendor_link_note(name: str, ids_by_name: dict) -> tuple[str, str]:
    """(profile url or '', a note when the name is shared or unregistered) for one name."""
    ids = ids_by_name.get(vendorids.key(name)) or []
    if len(ids) == 1:
        return _ds_vendor_url(ids[0]), ""
    if len(ids) > 1:
        return "", (f"name shared by {len(ids)} registered vendors (supplier ids {', '.join(ids)}): "
                    f"their contracts cannot be told apart")
    return "", "no registered PASSPort vendor by this exact name"


async def _resolve_vendor(term: str) -> list:
    """A supplier id or a vendor name -> [(supplier_id, name)]. An exact name (case and
    spacing folded) gives every supplier holding it; failing that, up to 10 partial
    matches. One result is an answer; several are a question for the reader."""
    term = (term or "").strip()
    if not term:
        return []
    rows = await query(
        """
        SELECT "PASSPort Supplier-ID" AS id, "Vendor Name" AS name FROM vendors
        WHERE "PASSPort Supplier-ID" = $1 OR lower(trim("Vendor Name")) = lower(trim($1))
        ORDER BY 1
        """, term)
    if not rows:
        rows = await query(
            """
            SELECT "PASSPort Supplier-ID" AS id, "Vendor Name" AS name FROM vendors
            WHERE "Vendor Name" ILIKE $1 ORDER BY "Vendor Name" LIMIT 10
            """, f"%{term}%")
    return [(str(r["id"]), r["name"]) for r in rows]


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def search_vendors(query_text: str, limit: int = 20) -> str:
    """
    Search registered NYC vendors (PASSPort) by name.

    Args:
        query_text: Vendor name to search (partial match)
        limit: Maximum results (default 20, max 50)

    Returns:
        Matching vendors, each with its PASSPort supplier id (pass it to
        get_vendor_profile) and its Databook profile page. A name held by more
        than one supplier is marked: contracts carry only the name, so those
        suppliers' contracts cannot be told apart.
    """
    limit = max(1, min(int(limit or 1), 50))  # limit=0 read as "none found" (review 2026-11-14 L18)

    rows = await query(
        """
        SELECT "PASSPort Supplier-ID" AS passport_supplier_id,
               "Vendor Name" AS name,
               "Certification Type" AS certification_type,
               "Ethnicity" AS ethnicity,
               "Business Category" AS business_category
        FROM vendors
        WHERE "Vendor Name" ILIKE $1
        ORDER BY "Vendor Name"
        LIMIT $2
        """,
        f"%{query_text}%", limit
    )

    if not rows:
        return f"No vendors found matching '{query_text}'"

    ids_by_name = await _vendor_name_ids([r["name"] for r in rows])
    results = [f"**{_found(len(rows), limit, 'vendor(s) matching ' + repr(str(query_text)))}:**\n"]
    trows = []
    for r in rows:
        cert = f" [{r['certification_type']}]" if r.get('certification_type') else ""
        url = _ds_vendor_url(r["passport_supplier_id"])
        shared = len(ids_by_name.get(vendorids.key(r["name"])) or []) > 1
        results.append(
            f"- **{r['name']}**{cert}\n"
            f"  Supplier ID: {r['passport_supplier_id']} | Category: {r.get('business_category') or 'N/A'}\n"
            + (f"  ⚠ This name is shared by {len(ids_by_name[vendorids.key(r['name'])])} registered vendors: "
               f"contracts record only the name, so theirs cannot be told apart.\n" if shared else "")
            + f"  Profile: {url}"
        )
        trows.append({"name": r["name"], "profile_url": url, "passport_supplier_id": str(r["passport_supplier_id"]),
                      "certification_type": r.get("certification_type") or "",
                      "business_category": r.get("business_category") or "",
                      "shared": "shared by several vendors" if shared else ""})
    table = _art_table(
        "vendors", f"Vendors matching '{query_text}'",
        [("name", "Vendor", "link", "profile_url"), ("passport_supplier_id", "Supplier ID", "text"),
         ("certification_type", "Certification", "text"), ("business_category", "Category", "text"),
         ("shared", "Name", "text")],
        trows, source_url=f"{SITE}/procurement/vendors")
    return _with_artifacts("\n".join(results), table)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_vendor_profile(vendor_id: str) -> str:
    """
    A vendor's profile, as its Databook page shows it: committed money, what the
    City has PAID it (Checkbook), master-agreement registered amounts and contracts
    still in approval (three kinds, never added together), and its contracts; what
    was paid through the orders placed under its master agreements, where traced;
    and its NYC M/WBE certification (SBS), MOCS performance evaluations, Doing
    Business (Local Law 34) filing and NY State legal entity, each with its source
    and as-of date.

    Args:
        vendor_id: The PASSPort supplier id (from search_vendors). A vendor's exact
            name also works when only one supplier holds it; a name several
            suppliers share, or a partial one, returns the candidates to choose from.
    """
    found = await _resolve_vendor(vendor_id)
    if not found:
        return f"No registered vendor matches '{vendor_id}'. Try search_vendors with part of the name."
    if len(found) > 1:
        exact = len({vendorids.key(n) for _, n in found}) == 1
        head = (f"The name '{found[0][1]}' belongs to {len(found)} registered vendors, and contracts record "
                f"only the name, so their contracts cannot be told apart. Ask which is meant, or use a "
                f"supplier id:" if exact else
                f"'{vendor_id}' matches {len(found)} registered vendors. Ask which is meant, then call "
                f"again with its supplier id:")
        return head + "\n" + "\n".join(f"- {n} (supplier id {i}): {_ds_vendor_url(i)}" for i, n in found)
    sid = found[0][0]

    d = await _ds_get(f"/oce/vendor/{urllib.parse.quote(sid, safe='')}")
    if not d:
        return f"The vendor profile for supplier {sid} is not available right now. Try again shortly."
    v, sp, contracts = d.get("vendor") or {}, d.get("spend") or {}, d.get("contracts") or []
    url = _ds_vendor_url(sid)
    ids_by_name = await _vendor_name_ids([v.get("name") or ""])
    n_ids = len(ids_by_name.get(vendorids.key(v.get("name"))) or []) or 1

    committed = [c for c in contracts if c.get("amount_kind") == "committed"]
    masters = [c for c in contracts if c.get("amount_kind") == "ceiling"]
    out = [f"**{v.get('name')}** (PASSPort supplier id {sid})", f"Profile: {url}", ""]
    # ⚠ A shared name LEADS, and every total below is labelled the NAME's: with the warning
    # last, DeepSeek repeated it and still gave "$5.1M" as one supplier's total (B15, the
    # Association of Black Social Workers, 2026-10-12, 0 of 3 with every tool offered).
    shared = n_ids > 1
    whose = (f" for the NAME '{v.get('name')}', all {n_ids} suppliers holding it together "
             f"(cannot be split between them; never give it as one organization's)" if shared else "")
    if shared:
        out.append(f"⚠ The name '{v.get('name')}' belongs to {n_ids} registered vendors. Contracts record only "
                   f"the name, so no contract or total below can be assigned to this supplier ({sid}) rather "
                   f"than the other {n_ids - 1}. Say so, and ask which organization is meant.")
    cls = [x for x in (v.get("certification_type"), v.get("business_category")) if x]
    if cls:
        out.append("Classification: " + " | ".join(cls))
    out.append(f"- Committed{whose}: {_ds_m(sp.get('awarded'))} across {len(committed)} registered contracts "
               f"(each counted once, amendments merged; current amount, else award)")
    if sp.get("available"):
        pct = f", {sp['pct_used']}% of committed" if sp.get("pct_used") is not None else ""
        out.append(f"- Paid (Checkbook, to date){whose}, ON ITS REGISTERED CONTRACTS (matched by contract id): "
                   f"{_ds_m(sp.get('paid'))} in {int(sp.get('payments') or 0):,} "
                   f"payments{pct}. Paid is money out the door; committed is what the contracts allow.")
        # "How much has the City paid <vendor>?" has a second, larger answer this page does
        # not hold: every Checkbook payment to the payee (purchase orders and other documents
        # too). DeepSeek gave only this one for PMY ($29.3M of $89.4M; 2026-10-12 eval, B13).
        out.append(f"- Every Checkbook payment to this payee, purchase orders and other documents included, "
                   f"is a different and usually larger figure: get_spending(vendor=\"{sid}\") states it. "
                   f"For \"how much has the City paid\" give both, each labelled; never add them.")
    else:
        out.append("- Paid (Checkbook): not available right now (the payments map is still loading); "
                   "never read this as $0.")
    if sp.get("ceiling_count"):
        out.append(f"- Master agreements: {sp['ceiling_count']}, registered amounts {_ds_m(sp.get('ceiling'))}. "
                   f"A registered amount is not money committed or paid (for a requirements contract, an estimate of need, not a cap): never add it.")
    if sp.get("in_approval_count"):
        out.append(f"- In approval (no contract id yet): {sp['in_approval_count']}, carrying "
                   f"{_ds_m(sp.get('in_approval'))}. Not committed, and in no total above.")
    out.append("- Master agreements recorded only in Checkbook (most citywide ones) are not among these; "
               "get_master_agreements lists them.")

    mo_lines, mo_table, traced = await _vendor_master_order_lines(sid, masters)
    kind = {"committed": "committed", "ceiling": "registered amount", "in_approval": "in approval"}
    rows = sorted(contracts, key=lambda c: -float(c.get("value") or 0))
    if rows:
        out.append(f"\n**Largest contracts** ({len(rows)} in all):")
    trows = []
    for c in rows:
        # ⚠ A master's purchases are filed under the ORDERS placed against it, never its own
        # id, so its "paid" here is not $0 but untracked (get_master_agreements traces orders).
        paid = (_ds_m(c.get("spent_to_date")) if c.get("spend_available") and c.get("amount_kind") == "committed"
                else "through its orders, below" if _cid_key(c.get("contract_id")) in traced
                else "not tracked here")
        r = {"contract_id": c.get("contract_id") or f"EPIN {c.get('epin') or 'n/a'}",
             "contract_url": _ds_contract_url(c), "title": c.get("contract_title"), "agency": c.get("agency"),
             "end_date": c.get("end_date"), "value": c.get("value"),
             "kind": kind.get(c.get("amount_kind"), ""), "paid": c.get("spent_to_date") if c.get("amount_kind") == "committed" and c.get("spend_available") else None,
             "paid__text": None if c.get("amount_kind") == "committed" and c.get("spend_available") else paid, "status": c.get("status")}
        trows.append(r)
        if len(trows) <= 10:
            out.append(f"- {r['contract_id']}: {(r['title'] or 'Untitled')[:60]} | {r['agency']} | ends {r['end_date']} | "
                       f"{_ds_m(r['value'])} {r['kind']} | paid {paid} | {r['contract_url'] or 'no page yet'}")
    out += mo_lines
    out += await _vendor_enrichment_lines(d, sid, url, n_ids)
    out.append(f"\nSource: {url}")
    table = _art_table(
        "vendor_contracts", f"{v.get('name')}: contracts",
        [("contract_id", "Contract", "link", "contract_url"), ("title", "Title", "text"), ("agency", "Agency", "text"),
         ("end_date", "Ends", "date"), ("value", "Value", "money"), ("kind", "Value is", "text"),
         ("paid", "Paid to date", "money")],
        trows,
        tiles=[("Committed", sp.get("awarded"), "money"),
               ("Paid to date", sp.get("paid") if sp.get("available") else None, "money"),
               ("Registered amounts (masters)", sp.get("ceiling") if sp.get("ceiling_count") else None, "money")],
        source_url=url, note="Committed, paid and registered amounts are different kinds of figure: never add them.")
    return _with_artifacts("\n".join(out), table, _vendor_eval_table(d, url), mo_table)


# ── Vendor enrichments (procurement plan P2.3) ─────────────────────────────────
# Four sources the vendor page shows beside PASSPort, read from the SAME payload
# (/oce/vendor/{id}: sbs, passport.evaluations, doing_business, dos), never new SQL.
# Each says where it came from and as of when: several are snapshots that do not move
# with the daily vendor list (the PASSPort sub-tables were published 2026-02-03), and
# a reader must not take an old snapshot for today's state. How each is MATCHED is
# stated too: SBS and the PASSPort sub-tables by the vendor's normalized NAME (the
# page's own join; a shared name may carry the other supplier's record), LL34 and
# DOS through a crosswalk keyed on the supplier id.
_EVAL_SHOWN = 5


async def _vendor_enrichment_lines(d: dict, sid: str, url: str, n_ids: int) -> list:
    sbs, pp, db, dos = d.get("sbs"), d.get("passport") or {}, d.get("doing_business"), d.get("dos")
    by_name = (f" ⚠ Matched by name, which {n_ids} registered vendors share: it may be another's record."
               if n_ids > 1 else "")
    out = ["", "**Beyond PASSPort's contracts** (each source named; absent means no match, not \"none\"):"]

    # SBS: the City's M/WBE certification directory.
    if sbs:
        src = (await _ds_get("/provenance/sources", tables="sbscertifiedbiz") or {}).get("sources") or {}
        fetched = str((src.get("sbscertifiedbiz") or {}).get("fetched_at") or "")[:10]
        naics = sbs.get("naics_title") or ""
        if naics and sbs.get("naics_code"):
            naics += f" (NAICS {sbs['naics_code']})"
        bits = [f"certified {sbs.get('certification') or 'n/a'}"]
        if sbs.get("certification_renewal"):
            bits.append(f"renews {sbs['certification_renewal']}")
        if naics:
            bits.append(f"industry {naics}")
        if sbs.get("established"):
            bits.append(f"established {sbs['established']}")
        out.append(f"- NYC certification (Small Business Services' certified-business list): {', '.join(bits)}. "
                   f"Copy of the NYC Open Data file, fetched {fetched or '(date not recorded)'}; matched on the "
                   f"vendor's name, as the vendor page matches it.{by_name}")
        if sbs.get("description"):
            out.append(f"  What the firm says it does: {sbs['description'][:300]}")
    else:
        out.append("- NYC certification (Small Business Services): no certified-business record matched this "
                   "vendor's name. That is not proof it is uncertified: the match is by name only.")

    # PASSPort: MOCS performance evaluations.
    ev = pp.get("evaluations")
    as_of = pp.get("as_of") or "date not recorded"
    if ev:
        tot, nag = int(ev.get("total") or 0), int(ev.get("agencies") or 0)
        mix = ", ".join(f"{r['rating']} {r['count']:,} ({_share(r['count'], tot)})" for r in ev.get("ratings") or [])
        out.append(f"- Performance evaluations (MOCS, published in PASSPort's evaluation export as of {as_of}): "
                   f"{_plural(tot, 'evaluation')} by {nag:,} {'agency' if nag == 1 else 'agencies'}, latest {ev.get('latest') or 'n/a'}: {mix}. "
                   f"Adverse (Poor or Unsatisfactory): {int(ev.get('adverse') or 0):,}.{by_name}")
        for r in (ev.get("recent") or [])[:_EVAL_SHOWN]:
            out.append(f"  - {r.get('date')} | {r.get('agency')} | {r.get('contract_id') or 'no contract id'} | "
                       f"{r.get('rating')} | {_ds_contract_url(r) or 'no page'}")
        if tot > _EVAL_SHOWN:
            shown = min(tot, int(ev.get("showing") or 0))
            out.append(f"  ({f'all {tot:,}' if shown >= tot else f'the {shown:,} most recent of {tot:,}'} in the table; "
                       f"every one on the vendor page: {url}#section-ratings)")
    else:
        out.append(f"- Performance evaluations (MOCS via PASSPort, as of {as_of}): none matched this vendor's name.")

    # Doing Business (Local Law 34): who runs the company, and registered lobbyists.
    if db:
        out.append(_doing_business_line(db))
        out += _doing_business_people(db)
    else:
        out.append("- Doing Business (Local Law 34): no filing linked to this supplier id (links are exact-name "
                   "matches only; near misses wait for review).")

    # NY Department of State: the legal entity.
    if dos:
        age = f" ({dos['age_years']} years ago)" if dos.get("age_years") is not None else ""
        bits = [x for x in (dos.get("entity_type"), f"jurisdiction {dos['jurisdiction']}" if dos.get("jurisdiction") else "",
                            f"registered {dos['registered']}{age}" if dos.get("registered") else "",
                            f"county {dos['county']}" if dos.get("county") else "",
                            f"DOS ID {dos['dos_id']}" if dos.get("dos_id") else "") if x]
        out.append(f"- Legal entity (NY Department of State registry): {dos.get('entity_name')}, {', '.join(bits)}. "
                   f"Matched {('on ' + dos['as_of']) if dos.get('as_of') else 'on an unrecorded date'} by name against Databook's copy of the "
                   f"registry, which holds only ACTIVE entities in the five NYC counties. Look up: {dos.get('lookup_url')}")
    else:
        out.append("- Legal entity (NY Department of State): no match. Databook's copy holds only active entities "
                   "registered in the five NYC counties, matched by name, so a firm incorporated elsewhere or "
                   "dissolved does not appear: not evidence that it is unregistered.")
    return out


def _doing_business_line(db: dict) -> str:
    ent = db.get("entity") or {}
    bits = []
    if ent.get("ownership_structure"):
        bits.append(ent["ownership_structure"])
    if ent.get("doing_business_since"):
        bits.append(f"doing business with the City since {ent['doing_business_since']}")
    lob = int(db.get("lobbyists") or 0)
    return (f"- Doing Business (Local Law 34; MOCS Doing Business Database, as of {db.get('as_of') or 'date not recorded'}): "
            f"filed as {db.get('organization_name')} ({db.get('match') or 'exact'} name match to this supplier id)"
            + (f", {'; '.join(bits)}" if bits else "")
            + f". {_plural(int(db.get('total') or 0), 'filed role')}"
            + (f", {_plural(lob, 'registered lobbyist')}" if lob else "") + ".")


def _doing_business_people(db: dict) -> list:
    """Each person once, with every role filed. A role MOCS publishes no definition for
    prints as its group and the raw code: never a meaning Databook made up."""
    def role(p):
        if p.get("role"):
            return p["role"]
        code = p.get("role_code")
        return f"{p.get('group') or 'Other'} (code {code}: no public definition)" if code else (p.get("group") or "Other")
    people = {}
    for p in db.get("people") or []:
        people.setdefault(p["name"], [])
        r = role(p) + (f" since {p['since']}" if p.get("since") else "") + (f", until {p['until']}" if p.get("until") else "")
        if r not in people[p["name"]]:
            people[p["name"]].append(r)
    out = [f"  - {n}: {'; '.join(rs)}" for n, rs in list(people.items())[:15]]
    if len(people) > 15:
        out.append(f"  ({len(people) - 15:,} more people on the vendor page)")
    orgs = db.get("organizations") or []
    if orgs:
        out.append("  Organizations filed as owners (companies, not people): "
                   + "; ".join(f"{o['name']} ({role(o)})" for o in orgs[:10]))
    if int(db.get("total") or 0) > int(db.get("showing") or 0):
        out.append(f"  (the vendor page lists {int(db.get('showing') or 0):,} of {int(db['total']):,} filed roles)")
    return out


def _vendor_eval_table(d: dict, url: str):
    ev = ((d.get("passport") or {}).get("evaluations")) or {}
    rows = [{**r, "contract_url": _ds_contract_url(r) or f"{url}#section-ratings",
             "contract": r.get("contract_id") or "no contract id",
             "period": " to ".join(x for x in (r.get("period_start"), r.get("period_end")) if x)}
            for r in ev.get("recent") or []]
    if not rows:
        return None
    return _art_table(
        "vendor_evaluations", f"{(d.get('vendor') or {}).get('name')}: performance evaluations",
        [("date", "Evaluated", "date"), ("agency", "Agency", "text"), ("contract", "Contract", "link", "contract_url"),
         ("purpose", "Purpose", "text"), ("period", "Period", "text"), ("rating", "Rating", "text")],
        rows, tiles=[("Evaluations", ev.get("total"), "number"), ("Adverse", ev.get("adverse"), "number")],
        source_url=f"{url}#section-ratings", total=int(ev.get("total") or 0),
        note=f"MOCS ratings published in PASSPort's evaluation export, as of "
             f"{(d.get('passport') or {}).get('as_of') or 'an unrecorded date'}.")


# ── Orders under master agreements (procurement plan P2.4) ─────────────────────
# Agencies buy under a master on their OWN delivery/purchase orders, and Checkbook's
# payment record names only the order. refresh_master_orders.py links each order to
# its master through Checkbook's `parent_contract_id`; /oce/licenses/master-orders
# serves that, per master or per vendor, with the Products page's own verdict
# (_paid_coverage). Only the masters Products shows (technology licences) are traced:
# any other master's orders are "not tracked here", never $0. Paid through orders is
# money out the door; the registered amount is an amount registered (for a requirements contract an estimate of need, not a cap): never summed.
def _cid_key(cid) -> str:
    return "".join(ch for ch in str(cid or "").upper() if ch.isascii() and ch.isalnum())


def _master_paid_words(m: dict, paid_loaded: bool) -> str:
    """One master's paid through its orders, with how complete it is."""
    if not paid_loaded:
        return "payments still loading (not $0)"
    st, paid, cb = m.get("status"), m.get("paid_orders"), m.get("cb_spent")
    n = int(m.get("orders_total") or 0)
    if st == "measured":
        tail = f" ({_share(paid, cb)} of Checkbook's own spent-to-date {_ds_m(cb)})" if cb else ""
        return f"{_ds_m(paid)} paid through {_plural(n, 'traced order')}{tail}"
    if st == "checkbook_total":
        return (f"{_ds_m(paid)}: Checkbook's own spent-to-date for this agreement; its orders are still being "
                f"traced ({_plural(n, 'order')} so far), so there is no by-year split yet")
    if st == "partial":
        gap = max(float(cb or 0) - float(paid or 0), 0.0)
        return (f"{_ds_m(paid)} paid through {_plural(n, 'traced order')}, {_share(paid, cb)} of Checkbook's own "
                f"spent-to-date {_ds_m(cb)}: {_ds_m(gap)} not yet traced, so this is less than was paid")
    return ("not tracked here: Checkbook has no record of this agreement to trace orders against"
            + (f" ({_ds_m(paid)} on {_plural(n, 'order')} found so far)" if n and paid else ""))


def _master_url(m: dict) -> str:
    if m.get("source") == "checkbook":
        return f"{DS_SITE}/products/{m['slug']}" if m.get("slug") else f"{DS_SITE}/agreements"
    return _ds_contract_url(m)


async def _vendor_master_order_lines(sid: str, masters: list):
    """(lines, table, traced master keys) for one supplier's masters: what was paid
    through their orders."""
    mo = await _ds_get("/oce/licenses/master-orders", vendor_id=sid)
    traced = (mo or {}).get("masters") or []
    keys = {m["normalized_contract_id"] for m in traced}
    other = [c for c in masters if _cid_key(c.get("contract_id")) not in keys]
    if not traced and not masters:
        return [], None, keys
    out = ["", "**Orders under its master agreements** (an agency buys under a master on its own orders; "
               "Checkbook links each order to its master through `parent_contract_id`):"]
    if mo is None:
        out.append("- The order trace is not available right now: paid through orders is unknown, never $0.")
        return out, None, keys
    loaded = bool(mo.get("paid_loaded"))
    if traced:
        s = mo.get("summary") or {}
        tot = s.get("paid_via_masters")
        out.append(f"- {_plural(len(traced), 'master agreement')} traced (technology licences, the set the Products "
                   f"page traces): " + (f"{_ds_m(tot)} paid through {_plural(int(s.get('master_orders') or 0), 'order')}. "
                                        if loaded and tot is not None else "payments still loading (not $0). ")
                   + "Paid through orders is not committed money and is not in the paid figure above; an order's "
                   "payee may be a reseller. The registered amount is never added to it.")
        for m in traced[:10]:
            out.append(f"  - {m.get('contract_id')}: registered amount {_ds_m(m.get('authorized_limit'))} | "
                       f"{_master_paid_words(m, loaded)} | {_master_url(m)}")
    if other:
        out.append(f"- {'Its other' if traced else 'Its'} {_plural(len(other), 'master agreement')}: orders not tracked here (only the "
                   f"technology-licence masters are traced), so what was bought under "
                   f"{'it' if len(other) == 1 else 'them'} is unknown here, never $0.")
    return out, _master_orders_table(traced, loaded, f"{SITE}/procurement/vendor/{urllib.parse.quote(sid, safe='')}",
                                     "vendor_master_orders", "Its master agreements: paid through orders"), keys


def _master_orders_table(traced: list, loaded: bool, source_url: str, art_id: str, title: str):
    rows = []
    for m in traced:
        paid_known = loaded and m.get("status") in ("measured", "partial", "checkbook_total")
        rows.append({"contract_id": m.get("contract_id"), "contract_url": _master_url(m),
                     "title": m.get("title"), "agency": m.get("agency"), "end_date": m.get("end_date"),
                     "authorized_limit": m.get("authorized_limit"),
                     "paid_orders": m.get("paid_orders") if paid_known else None,
                     "paid_orders__text": None if paid_known else ("loading" if not loaded else "not tracked here"),
                     "orders": m.get("orders_total"), "cb_spent": m.get("cb_spent"),
                     "status": {"measured": "traced", "partial": "partly traced", "checkbook_total":
                                "Checkbook's total; orders being traced", "untraced": "not tracked here"}.get(m.get("status"), "")})
    if not rows:
        return None
    return _art_table(
        art_id, title,
        [("contract_id", "Agreement", "link", "contract_url"), ("title", "Title", "text"), ("agency", "Agency", "text"),
         ("end_date", "Ends", "date"), ("authorized_limit", "Registered amount", "money"),
         ("paid_orders", "Paid through orders", "money"), ("orders", "Orders traced", "number"),
         ("cb_spent", "Checkbook spent-to-date", "money"), ("status", "Trace", "text")],
        rows, source_url=source_url,
        note="Paid through orders is money paid on the orders placed under each agreement; the registered amount "
             "is the amount registered for an agreement (for a requirements contract, an estimate of need, not a cap). They are never added together.")


# ============================================================================
# Procurement - Contract Tools
# ============================================================================

@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def search_contracts(
    query_text: Optional[str] = None,
    vendor: Optional[str] = None,
    agency: Optional[str] = None,
    status: Optional[str] = None,
    limit: int = 20,
    vendor_id: Optional[str] = None,
) -> str:
    """
    Search NYC procurement contracts with various filters.
    
    Args:
        query_text: Search in contract title (optional)
        vendor: Filter by vendor name (partial match). The reply names every vendor
            name the filter matched, so two companies are never read as one.
        vendor_id: Filter by one PASSPort supplier id (from search_vendors) instead
        agency: Filter by agency name (partial match)
        status: Filter by status (e.g., "Active", "Registered")
        limit: Maximum results (default 20, max 50)
    
    Returns:
        List of matching contracts, one per contract (amendments merged), each
        at its current value; a master agreement's figure is labelled as an
        registered amount, not spend.
    """
    limit = max(1, min(int(limit or 1), 50))  # limit=0 read as "none found" (review 2026-11-14 L18)
    
    conditions = []
    params = []
    param_idx = 1
    
    # ⚠ Filters apply to each contract's CURRENT row (outside the dedup), because
    # an amendment can change the title, status or agency field it is filtered on.
    if query_text:
        conditions.append(f"c.contract_title ILIKE ${param_idx}")
        params.append(f"%{query_text}%")
        param_idx += 1
    
    vendor_note = ""
    if vendor_id:
        v = await query_one('SELECT "Vendor Name" AS name FROM vendors WHERE "PASSPort Supplier-ID" = $1',
                            str(vendor_id).strip())
        if not v:
            return f"No registered vendor has supplier id '{vendor_id}'. search_vendors finds the id."
        # Contracts carry only the name: the id selects by its exact name, and says so if shared.
        conditions.append(f"lower(trim(c.vendor_name)) = lower(trim(${param_idx}))")
        params.append(v["name"])
        param_idx += 1
        _url, note = _vendor_link_note(v["name"], await _vendor_name_ids([v["name"]]))
        vendor_note = f"Vendor: {v['name']} (supplier id {vendor_id})" + (f". ⚠ {note}" if note else "")
    elif vendor:
        conditions.append(f"c.vendor_name ILIKE ${param_idx}")
        params.append(f"%{vendor}%")
        param_idx += 1
        # ⚠ A partial name can match several companies ("IBM" finds more than one): name
        # them, with their contract counts, so their contracts are never read as one's.
        names = await query(
            f"""
            SELECT vendor_name, count(*) AS n FROM ({contractgrain.current_sql()}) c
            WHERE c.vendor_name ILIKE $1 GROUP BY vendor_name ORDER BY n DESC, vendor_name LIMIT 11
            """, f"%{vendor}%")
        if names:
            ids_by_name = await _vendor_name_ids([r["vendor_name"] for r in names])
            parts = []
            for r in names[:10]:
                url, note = _vendor_link_note(r["vendor_name"], ids_by_name)
                parts.append(f"  - {r['vendor_name']}: {r['n']} contracts"
                             + (f" | {url}" if url else "") + (f" | ⚠ {note}" if note else ""))
            more = " (and more: narrow the name)" if len(names) > 10 else ""
            vendor_note = (f"The vendor filter '{vendor}' matched {len(names[:10])} vendor name(s){more}. They are "
                           f"different companies unless the same supplier id is shown; never add their figures "
                           f"as one vendor's:\n" + "\n".join(parts))
    
    if agency:
        _cond, _prm, param_idx = await _passport_agency_condition(agency, param_idx, column="c.agency")
        conditions.append(_cond)
        params.extend(_prm)
    
    if status:
        conditions.append(f"c.status ILIKE ${param_idx}")
        params.append(f"%{status}%")
        param_idx += 1
    
    where_clause = "WHERE " + " AND ".join(conditions) if conditions else ""
    params.append(limit)
    
    rows = await query(
        f"""
        SELECT c.contract_id, c.ctr_id, c.epin, c.normalized_epin, c.agency_id,
               c.contract_title, c.vendor_name, c.agency, c.status, c.start_date, c.end_date,
               {contractgrain.VALUE} AS value,
               {contractkind.sql_is_master('c.contract_id')} AS is_master,
               NOT ({contractgrain.REGISTERED.replace('contract_id', 'c.contract_id')}) AS in_approval
        FROM ({contractgrain.current_sql()}) c
        {where_clause}
        ORDER BY value DESC NULLS LAST
        LIMIT ${param_idx}
        """,
        *params
    )
    
    if not rows:
        hint = ("\nVendor names on contracts are registered legal names (IBM is INTERNATIONAL BUSINESS "
                "MACHINES CORP): search_vendors finds the name and its supplier id; pass that as vendor_id."
                if vendor and not vendor_note else "")
        return "No contracts found matching the criteria" + (f"\n{vendor_note}" if vendor_note else "") + hint
    
    results = [f"**{_found(len(rows), limit, 'contract(s)')}** (each counted once; amendments merged):\n"]
    if vendor_note:
        results.append(vendor_note + "\n")
    ids_by_name = await _vendor_name_ids([r["vendor_name"] for r in rows])
    trows = []
    for r in rows:
        # Build ready-to-use Databook URL using ctr_id (preferred) or contract_id
        ctr_id = r.get('ctr_id') or r.get('contract_id')
        databook_url = f"https://databook.nyc/procurement/contract/{ctr_id}" if ctr_id else "N/A"
        amount = (f"Not yet registered (in approval): {format_currency(r.get('value'))}, not committed"
                  if r['in_approval'] else
                  f"Registered amount: {format_currency(r.get('value'))} (master agreement; not spend)"
                  if r['is_master'] else f"Value: {format_currency(r.get('value'))}")
        # ⚠ The City's own contract number (or the EPIN while in approval), so an
        # answer can cite it; the output carried only the website's link id.
        ident = r.get('contract_id') or f"EPIN {r.get('epin') or 'n/a'}"
        
        vurl, vnote = _vendor_link_note(r["vendor_name"] or "", ids_by_name)
        
        results.append(
            f"- **{(r['contract_title'] or 'Untitled')[:50]}...** ({ident})\n"
            f"  Vendor: {(r['vendor_name'] or '')[:30]}" + (f" ({vurl})" if vurl else "")
            + (" ⚠ name shared by several vendors" if vnote and "shared" in vnote else "") + f" | Agency: {r['agency']}\n"
            f"  {amount} | PASSPort status: {r['status']}\n"
            f"  Start: {r.get('start_date', 'N/A')} | End: {r.get('end_date', 'N/A')} | {_term_state(r.get('end_date'))}\n"
            f"  📊 Databook URL: {databook_url}"
        )
        trows.append({"contract_id": ident, "contract_url": databook_url if ctr_id else "",
                      "title": r["contract_title"], "vendor_name": r["vendor_name"], "vendor_url": vurl,
                      "agency": r["agency"], "end_date": r.get("end_date"), "value": r.get("value"),
                      "kind": "in approval" if r["in_approval"] else "registered amount" if r["is_master"] else "committed",
                      "status": r["status"]})
    
    table = _art_table(
        "contracts", "Contracts",
        [("contract_id", "Contract", "link", "contract_url"), ("title", "Title", "text"),
         ("vendor_name", "Vendor", "link", "vendor_url"), ("agency", "Agency", "text"),
         ("end_date", "Ends", "date"), ("value", "Value", "money"), ("kind", "Value is", "text")],
        trows, source_url=f"{SITE}/procurement/contracts",
        note="Committed money, registered amounts (master agreements) and contracts in approval are never added.")
    return _with_artifacts("\n".join(results), table)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_contract_details(contract_id: str) -> str:
    """
    One contract, as its Databook page shows it: committed value, what the City has
    PAID on it (Checkbook) and, for a master agreement, its registered amount, each
    stated apart and never added; where the figure came from; the term; and every
    amendment PASSPort records.

    Args:
        contract_id: The City's contract id (e.g. "CT1-856-20248801234") or a
            CTR id from a contract link.

    Returns:
        The contract page's figures with their labels, its amendment history, and
        a link to the contract page.
    """
    # ⚠ P1.1 (2026-10-08): reads the contract PAGE's endpoint, so the chat and the page
    # agree by construction (it used to run its own SQL, and had no paid figure).
    d = await _ds_get(f"/oce/contract/{urllib.parse.quote(str(contract_id).strip(), safe='')}")
    contract = (d or {}).get("contract")
    if not contract:
        return (f"No contract '{contract_id}' on Databook (or its page could not be read just now). "
                f"search_contracts finds a contract by title, vendor or agency.")
    out = [_contract_head(contract)]
    out += _contract_money_lines(contract)
    out += _contract_term_lines(contract)
    amendments = d.get("amendments") or []
    out += _contract_amendment_lines(amendments)
    out += await _contract_party_lines(contract, d)
    out.append(f"\nSource: {_ds_contract_url(contract)}")
    table = _art_table(
        "contract_amendments", f"{contract.get('contract_id') or 'Contract'}: rows on record",
        [("ctr_id", "CTR id", "link", "contract_url"), ("what", "Row", "text"),
         ("registration_date", "Registered", "date"), ("status", "Status", "text"),
         ("amount", "Amount on this row", "money")],
        [{"ctr_id": r.get("ctr_id"), "contract_url": _ds_contract_url(contract),
          "what": "the contract (running total)" if r.get("is_contract_row") else
                  ("amendment awaiting registration" if r.get("pending_amount") is not None
                   and r.get("current_amount") is None else "amendment (its change)"),
          "registration_date": r.get("registration_date"), "status": r.get("status"),
          "amount": r.get("current_amount") if r.get("current_amount") is not None else r.get("pending_amount")}
         for r in amendments] if len(amendments) > 1 else [],
        source_url=_ds_contract_url(contract),
        note="The contract's own row states its running total; each amendment row states only its change.")
    return _with_artifacts("\n".join(out), table)


def _contract_kind(contract: dict) -> str:
    """'in_approval' (no contract id: not yet registered), 'master' or 'ordinary'."""
    if not contract.get("contract_id"):
        return "in_approval"
    return "master" if contractkind.is_master(contract.get("contract_id")) else "ordinary"


def _contract_head(contract: dict) -> str:
    ident = contract.get("contract_id") or f"EPIN {contract.get('epin') or 'n/a'} (no contract id yet)"
    kind = {"in_approval": "In approval: not yet registered, so nothing on it is committed",
            "master": "Master agreement: agencies buy under it on their own orders",
            "ordinary": "Registered contract: its value is money committed"}[_contract_kind(contract)]
    return (f"**{ident}**: {contract.get('contract_title') or 'Untitled'}\n"
            f"Page: {_ds_contract_url(contract)}\n{kind}.")


def _contract_money_lines(contract: dict) -> list:
    """The page's figures, each with its label: committed (or a registered amount, or
    an amount in approval), where it came from, and paid. Never summed; the tool
    prints the unpaid remainder so the chat need not compute it."""
    kind = _contract_kind(contract)
    cur = contract.get("current_amount")
    value = cur if cur is not None else contract.get('award_amount')
    vs = contract.get("value_source")
    source = ("Checkbook (PASSPort's file holds only this contract's later changes; value_source=checkbook)"
              if vs == "checkbook" else
              "not recorded in PASSPort, and Checkbook has no record either (value_source=not_in_passport)"
              if vs == "not_in_passport" else "PASSPort (value_source: PASSPort's own figure)")
    out = ["", "**Money** (each kind stated apart; never add them):"]
    if kind == "master":
        out.append(f"- Registered amount: {_ds_m(value)}. The amount registered for this master (for a requirements contract, an estimate of need, not a cap) "
                   f"agreement: not money committed, and not money paid.")
        out.append("- Paid: not tracked here. Orders under a master are filed under their own ids, so "
                   "nothing is paid against this id (never read that as $0); get_master_agreements "
                   "with master=<this id> lists the orders traced to it.")
        out.append(f"- Figure from: {source}")
        return out
    if kind == "in_approval":
        pend = contract.get("pending_amount")
        out.append(f"- In approval: {_ds_m(value if value is not None else pend)} on this vehicle. "
                   f"Not committed until PASSPort registers it, and in no committed total.")
        return out
    if value is None:
        out.append("- Committed: not recorded (no registered value on file); never read this as $0.")
    else:
        out.append(f"- Committed: {_ds_m(value)} (the registered value: the original award as amended)")
        award = contract.get('award_amount')
        if award is not None and cur is not None and abs(float(cur) - float(award)) > 0.5:
            pct = (f", {(float(cur) - float(award)) / float(award) * 100:+.1f}% vs the award"
                   if float(award) > 0 else "")
            out.append(f"- Original award: {_ds_m(contract.get('award_amount'))}{pct}")
    out.append(f"- Figure from: {source}")
    pend = contract.get("pending_amount")
    if pend is not None:
        out.append(f"- An amendment awaiting registration carries {_ds_m(pend)}: not counted until "
                   f"PASSPort registers it." if float(pend) != 0 else
                   "- An amendment is awaiting registration; it changes no amount.")
    if not contract.get("spend_available"):
        out.append("- Paid (Checkbook): not available right now (the payments map is still loading); "
                   "never read this as $0.")
        return out
    paid = float(contract.get("spent_to_date") or 0)
    n = int(contract.get("payment_count") or 0)
    window = ""
    if contract.get("first_payment") or contract.get("last_payment"):
        window = (f", {str(contract.get('first_payment') or '?')[:10]} to "
                  f"{str(contract.get('last_payment') or '?')[:10]}")
    out.append(f"- Paid to date (Checkbook): {_ds_m(paid)} in {n:,} payments{window}. Paid is money out "
               f"the door; committed is what the contract allows.")
    if value is not None and float(value) > 0:
        left = float(value) - paid
        share = paid / float(value) * 100
        out.append(f"- Paid is {share:.1f}% of committed; "
                   + (f"{_ds_m(left)} committed is not yet paid." if left >= 0 else
                      f"paid exceeds committed by {_ds_m(-left)}."))
    return out


def _term_state(end, pending=None) -> str:
    """Whether a contract's registered term has ended, today in New York, by the one
    rule (licensewindow.is_ended: a usable end date already past, and not renewal
    pending; only a usable end date already past is "ended").
    PASSPort's status ("Registered") is a record state, not whether the contract runs:
    read as "still running", it let DeepSeek call a term that ended 04/30/2026 active
    and name it as DHS's snow-removal hire (2026-10-11 eval, B27)."""
    if not end:
        return "no registered end date"
    today = datetime.now(ZoneInfo("America/New_York")).date().isoformat()
    if licensewindow.is_renewal_pending(end, pending, today):
        return (f"registered term ended {end}; RENEWAL PENDING (an amendment awaiting "
                f"registration would run it to {pending})")
    return (f"ENDED {end} (registered term)" if licensewindow.is_ended(end, today, pending)
            else "running (not known to have ended)")


def _contract_term_lines(contract: dict) -> list:
    out = ["", f"**Term:** {contract.get('start_date') or 'n/a'} to "
               f"{contract.get('end_date') or 'no registered term'}"
               + (f": {_term_state(contract.get('end_date'), (contract.get('term_amended') or {}).get('pending_end_date'))}"
                  if contract.get('end_date') else "")]
    ta = contract.get("term_amended") or {}
    if ta.get("original_end_date"):
        out.append(f"- {'Extended' if ta.get('direction') == 'extended' else 'Shortened'} by an amendment "
                   f"registered {ta.get('registration_date') or 'on an unknown date'}; originally ended "
                   f"{ta['original_end_date']}.")
    if ta.get("pending_end_date"):
        out.append(f"- An amendment not yet registered would change the end to {ta['pending_end_date']}.")
    return out


def _contract_amendment_lines(rows: list) -> list:
    """Every row PASSPort holds, oldest registration first. The contract's own row
    states the running total; an amendment row states only its own change, so the
    rows are never added (the endpoint's _contract_amendments)."""
    if not rows:
        return []
    amends = [r for r in rows if not r.get("is_contract_row")]
    out = ["", f"**Amendment history:** {len(amends)} amendment(s) on record"
               + (" (the contract's own row states the running total; each amendment states its change):"
                  if amends else ".")]
    for r in rows[:25]:
        when = f"registered {r['registration_date']}" if r.get("registration_date") else "no registration date"
        end = f"; states end {r['row_end_date']}" if r.get("row_end_date") else ""
        if r.get("is_contract_row"):
            out.append(f"- CTR {r.get('ctr_id')} (the contract), {when}, {r.get('status') or 'n/a'}: "
                       f"award {_ds_m(r.get('award_amount'))}, running total {_ds_m(r.get('current_amount'))}{end}")
        elif r.get("current_amount") is None and r.get("pending_amount") is not None:
            out.append(f"- CTR {r.get('ctr_id')}, {r.get('status') or 'not registered'}: awaiting registration, "
                       f"carries {_ds_m(r.get('pending_amount'))} (not counted){end}")
        else:
            ch = r.get("current_amount")
            out.append(f"- CTR {r.get('ctr_id')}, {when}, {r.get('status') or 'n/a'}: "
                       f"changes the value by {'+' if ch is not None and float(ch) >= 0 else ''}{_ds_m(ch)}{end}")
    if len(rows) > 25:
        out.append(f"- ... and {len(rows) - 25} more rows (the table lists them).")
    return out


async def _contract_party_lines(contract: dict, d: dict) -> list:
    vname = contract.get("vendor_name") or ""
    vurl, vnote = _vendor_link_note(vname, await _vendor_name_ids([vname])) if vname else ("", "")
    out = ["", "**Parties and details:**",
           f"- Agency: {contract.get('agency') or 'n/a'}",
           f"- Vendor: {vname or 'n/a'}" + (f" ({vurl})" if vurl else "") + (f". ⚠ {vnote}" if vnote else ""),
           f"- Status: {contract.get('status') or 'n/a'} | Method: {contract.get('procurement_method') or 'n/a'} | "
           f"Type: {contract.get('contract_type') or 'n/a'} | Industry: {contract.get('industry') or 'n/a'}",
           f"- Ids: contract {contract.get('contract_id') or 'none yet'}, CTR {contract.get('ctr_id') or 'n/a'}, "
           f"EPIN {contract.get('epin') or 'n/a'}"]
    sol = d.get("solicitation") or {}
    if sol.get("EPIN"):
        out.append(f"- Solicitation: {sol.get('Procurement Name') or 'EPIN ' + str(sol['EPIN'])} "
                   f"({SITE}/procurement/solicitation/{urllib.parse.quote(str(sol['EPIN']), safe='')})")
    ev = d.get("evaluations") or []
    if ev:
        out.append(f"- Agency performance evaluations (MOCS): {len(ev)}; latest {ev[0].get('date') or 'n/a'}, "
                   f"rated {ev[0].get('rating') or 'n/a'}")
    pg = d.get("program") or {}
    if pg.get("name"):
        out.append(f"- Part of the program: {pg['name']}")
    return out


class _PgAdapter:
    """`select_safe(sql, params)` over this server's pool, for the shared helpers
    in modules/agencyalias that take a PostgresModelAsync-shaped object."""

    async def select_safe(self, sql, params):
        return await query(sql, *(params or []))


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_contract_stats(
    agency: Optional[str] = None,
    fiscal_year: Optional[int] = None
) -> str:
    """
    Contract statistics for the whole City, or for one agency IN ONE FISCAL YEAR.

    For one agency without a year, call get_agency_procurement instead: this tool
    returns that same profile (so the two always agree), and calling both repeats it.
    
    Args:
        agency: One agency (name, acronym or org id; optional). Without a
            fiscal_year this returns the agency's procurement profile exactly as
            its Databook page shows it: committed money, master-agreement
            registered amounts and contracts in approval apart, top vendors with
            their share, largest contracts, each linked. A name matching several
            agencies returns them to choose from.
        fiscal_year: NYC fiscal year the contract STARTS in (FY2025 = July 1, 2024
            to June 30, 2025) (optional)
    
    Returns:
        Summary statistics. Each contract is counted once (amendments merged) and
        valued at its current amount; master-agreement registered amounts are reported
        separately and never added to committed value.
    """
    # ⚠ P1.1 (2026-10-08): one agency, no year -> the agency PAGE's endpoint, so the chat
    # and the Procurement tab agree by construction. A year (which the page does not
    # slice by) or the whole City stays on the SQL below.
    if agency and not fiscal_year:
        return await _agency_procurement(agency)
    conditions = []
    params = []
    param_idx = 1
    label = None

    if agency:
        # ⚠ With a year too, ONE agency through the resolver the no-year path uses: a substring
        # filter summed DOHMH, H+H and others under "Health" (review 2026-11-14 M12).
        found = await _resolve_procurement_agency(agency)
        if not found:
            nycha = await _nycha_note(agency)
            if nycha:
                return nycha
            return (f"No agency in the City's contracts matches '{agency}'. Agencies are filed under PASSPort's "
                    f"names; search_organizations finds the org.")
        if len(found) > 1:
            return (f"'{agency}' matches {len(found)} agencies. Ask which is meant, then call again with its "
                    f"name:\n" + "\n".join(f"- {g['label']}" for g in found))
        label = found[0]["label"]
        conditions.append(f"c.agency = ANY(${param_idx})")
        params.append(found[0]["spellings"])
        param_idx += 1

    # ⚠ fiscal_year was ACCEPTED AND IGNORED until 2026-10-02: every year's
    # contracts came back under a title implying one year. Term dates are
    # MM/DD/YYYY TEXT, parsed through modules/contractterm.
    if fiscal_year:
        start = contractterm.sql_date("c.start_date")
        conditions.append(f"{start} BETWEEN make_date(${param_idx} - 1, 7, 1) AND make_date(${param_idx}, 6, 30)")
        params.append(int(fiscal_year))
        param_idx += 1
    
    where_clause = "WHERE " + " AND ".join(conditions) if conditions else ""
    base = (f"SELECT c.*, {contractgrain.VALUE} AS v, "
            f"{contractkind.sql_is_master('c.contract_id')} AS m, "
            f"NOT ({contractgrain.REGISTERED.replace('contract_id', 'c.contract_id')}) AS u "
            f"FROM ({contractgrain.current_sql()}) c {where_clause}")
    # ⚠ Three kinds, never summed: committed (registered, ordinary), limits
    # (registered masters), and `u`, vehicles still in approval (no contract_id).
    split = ("count(*) FILTER (WHERE NOT u) AS n, "
             "count(*) FILTER (WHERE NOT m AND NOT u) AS n_committed, "
             "sum(v) FILTER (WHERE NOT m AND NOT u) AS committed, "
             "count(*) FILTER (WHERE m AND NOT u) AS n_master, "
             "sum(v) FILTER (WHERE m AND NOT u) AS limits, "
             "count(*) FILTER (WHERE u) AS n_pending, sum(v) FILTER (WHERE u) AS pending")

    stats = await query_one(
        f"SELECT {split}, avg(v) FILTER (WHERE NOT m AND NOT u) AS avg FROM ({base}) x", *params)
    
    status_rows = await query(
        f"SELECT status, {split} FROM ({base}) x GROUP BY status "
        f"ORDER BY committed DESC NULLS LAST", *params)
    
    title = (label or agency) if agency else "All Agencies"
    if fiscal_year:
        title += f", contracts starting in FY{int(fiscal_year)}"
    
    result = f"""
**Contract Statistics: {title}**

Each contract is counted once (amendments merged) and valued at its current amount.

**Summary:**
- Registered contracts: {stats['n'] if stats else 0:,}
- Committed value: {format_currency(stats.get('committed')) if stats else 'N/A'} across {stats['n_committed'] if stats else 0:,} contracts
- Average contract: {format_currency(stats.get('avg')) if stats else 'N/A'}
"""
    if stats and stats['n_master']:
        result += (f"- Master agreements: {stats['n_master']:,}, registered amounts totalling "
                   f"{format_currency(stats.get('limits'))}. A registered amount is not money "
                   f"committed or spent, so it is NOT in the committed value.\n")
    if stats and stats['n_pending']:
        result += (f"- Not yet registered (in approval): {stats['n_pending']:,} rows carrying "
                   f"{format_currency(stats.get('pending'))}. Unsigned until PASSPort registers "
                   f"them, so NOT committed and not in the figures above.\n")
    result += "\n**By Status:**\n"
    
    # ⚠ Audit B2: the count beside committed money counts the SAME contracts
    # (`n_committed`; `n` included master agreements, whose figure is not in it), and
    # the other kinds are stated apart, never joined to committed with a "+".
    for s in status_rows:
        line = f"- {s['status']}: {s['n_committed']:,} contracts, {format_currency(s.get('committed'))} committed"
        if s['n_master']:
            line += (f"; separately {s['n_master']:,} master agreements with registered amounts of "
                     f"{format_currency(s.get('limits'))}")
        if s['n_pending']:
            line += f"; separately {s['n_pending']:,} in approval, {format_currency(s.get('pending'))}, not committed"
        result += line + "\n"
    
    # Top agencies if no agency filter
    if not agency:
        top = await query(
            f"SELECT agency, {split} FROM ({base}) x GROUP BY agency", *params)
        # ⚠ An agency published under two spellings is ONE agency: merge on org id
        # before ranking (modules/agencyalias, the website's rule).
        merged = await agencyalias.group_by_org(
            _PgAdapter(), [dict(r, committed=float(r['committed'] or 0)) for r in top],
            "agency", ["n", "n_committed", "committed", "n_master", "n_pending"], logger)
        merged.sort(key=lambda r: -float(r.get('committed') or 0))
        result += "\n**Top Agencies by Committed Value:**\n"
        for a in merged[:10]:
            result += (f"- {a['agency']}: {int(a['n_committed']):,} contracts "
                       f"({format_currency(a.get('committed'))} committed)\n")
    
    return result.strip()


async def _resolve_procurement_agency(term: str) -> list:
    """An agency name, acronym or org id -> [{"org_id", "label", "spellings"}], one per
    AGENCY. PASSPort files some agencies under several strings (DCAS, MOCJ) and others
    under a name nobody searches for (OTI is "DEPARTMENT OF INFORMATION TECHNOLOGY AND
    TELECOMMUNICATIONS"): every string resolves through modules/agencyalias, and the
    strings naming one org are one agency. Unresolved strings are never merged.
    One result is an answer; several are a question for the reader."""
    if not " ".join((term or "").split()):
        return []
    # Names only, no figures: the published agency strings to match the term against.
    stored = [r["agency"] for r in await query(
        "SELECT DISTINCT agency FROM contracts WHERE agency IS NOT NULL AND trim(agency) <> ''")]
    return await _group_agency_strings(term, stored)


async def _group_agency_strings(term: str, stored: list) -> list:
    """The resolver's rule over ANY list of published agency strings (PASSPort's, or
    Checkbook's for get_spending): a term -> one group per AGENCY, its strings merged
    on org id through modules/agencyalias; an unresolved string stands alone."""
    t = " ".join((term or "").split())
    if not t:
        return []
    omap = await agencyalias.resolve_many(_PgAdapter(), stored, logger)
    if t.isdigit():
        hits = [s for s in stored if omap.get(s.strip()) == int(t)]
    else:
        aka = {agencyalias.key(a) for a in (agencyalias.agency_strings_for_term(t, logger) or [])}
        # ⚠ And the orgs the term names (acronym, or a 4+ character name; capped, failing
        # safe to none): Checkbook's strings are not the seed's PASSPort ones, so "DCWP"
        # reached no Checkbook string until it went through the org (2026-10-08).
        oids = {int(i) for i in await agencyalias.org_ids_for_term(
            lambda sql, prm: query(sql, *prm), t, logger) or []}
        # ⚠ A substring only for a term of 4+ characters (agencyalias's rule): "OTI" is
        # inside "Office of Prosecution - Special NarcOTIcs" (prod, 2026-10-08).
        hits = [s for s in stored if (len(t) >= 4 and t.lower() in s.lower()) or agencyalias.key(s) in aka
                or omap.get(s.strip()) in oids]
    groups = {}
    for s in hits:
        oid = omap.get(s.strip())
        groups.setdefault(("org", oid) if oid is not None else ("row", s), []).append(s)
    names = await agencyalias.org_names(_PgAdapter(), [k[1] for k in groups if k[0] == "org"], logger)
    out = [{"org_id": k[1] if k[0] == "org" else None,
            "label": (names.get(k[1]) if k[0] == "org" else None) or sorted(v)[0], "spellings": sorted(v)}
           for k, v in groups.items()]
    # A term naming one of them exactly (a published string or the org's name) picks it.
    exact = [g for g in out if agencyalias.key(t) in {agencyalias.key(x) for x in g["spellings"] + [g["label"]]}]
    return exact if len(exact) == 1 else sorted(out, key=lambda g: g["label"])


def _agency_procurement_url(org_id, label: str, name: str) -> str:
    """The agency's procurement page: its org profile's Procurement tab when it maps
    to an org (the standalone page redirects there), else the standalone page."""
    if org_id:
        return f"{SITE}/o/{org_id}-{slugify(label or name)}/procurement-highlights"
    return f"{SITE}/procurement/agency/{urllib.parse.quote(name, safe='')}"


def _plural(n: int, word: str) -> str:
    """'1 contract', '2 contracts': a count the reader quotes should read right."""
    return f"{n:,} {word}" + ("" if n == 1 else "s")


def _share(part, whole) -> str:
    """A share the tool prints so the chat never computes one (DS rule)."""
    try:
        return f"{float(part) / float(whole) * 100:.1f}%" if whole and float(whole) > 0 else "n/a"
    except (TypeError, ValueError):
        return "n/a"


async def _agency_procurement(agency: str) -> str:
    """One agency's procurement, read from its page's endpoint (/oce/agency/procurement):
    the chat and the Procurement tab agree by construction (P1.1)."""
    found = await _resolve_procurement_agency(agency)
    if not found:
        # ⚠ Defect 43: "NYCHA" read as "no agency matches", i.e. as no data.
        nycha = await _nycha_note(agency)
        if nycha:
            return nycha
        return (f"No agency in the City's contracts matches '{agency}'. Agencies are filed under PASSPort's "
                f"names (e.g. OTI's contracts are under DEPARTMENT OF INFORMATION TECHNOLOGY AND "
                f"TELECOMMUNICATIONS); search_organizations finds the org.")
    if len(found) > 1:
        return (f"'{agency}' matches {len(found)} agencies. Ask which is meant, then call again with its "
                f"name:\n" + "\n".join(
                    f"- {g['label']}" + (f" (published as: {'; '.join(g['spellings'])})"
                                         if g['spellings'] != [g['label']] else "")
                    + f": {_agency_procurement_url(g['org_id'], g['label'], g['spellings'][0])}" for g in found))
    g = found[0]
    d = await _ds_get("/oce/agency/procurement", name=g["spellings"][0])
    if not d:
        return f"The procurement profile for {g['label']} is not available right now. Try again shortly."
    a, st = d.get("agency") or {}, d.get("stats") or {}
    label = a.get("org_name") or g["label"]
    url = _agency_procurement_url(a.get("org_id"), label, g["spellings"][0])
    spell = a.get("spellings") or g["spellings"]
    committed = float(st.get("committed") if st.get("committed") is not None else st.get("total_value") or 0)
    out = [f"**{label}: procurement**", f"Profile: {url}"]
    if spell and spell != [label]:
        out.append(f"PASSPort files this agency as: {'; '.join(spell)} (all counted here, once).")
    out += ["", "**Money** (each kind stated apart; never add them):",
            f"- Committed: {_ds_m(committed)} across {int(st.get('committed_count') or 0):,} registered contracts "
            f"(each counted once, amendments merged; current value, else award)"]
    if st.get("ceiling_count"):
        out.append(f"- Master agreements: {int(st['ceiling_count']):,}, registered amounts {_ds_m(st.get('ceiling'))}. "
                   f"A registered amount is not money committed or paid (for a requirements contract, an estimate of need, not a cap): never add it.")
    if st.get("in_approval_count"):
        out.append(f"- In approval (no contract id yet): {int(st['in_approval_count']):,}, carrying "
                   f"{_ds_m(st.get('in_approval'))}. Not committed, and in no total above.")
    out.append("- Paid (Checkbook): not in this summary; get_spending(agency=...) states it, as the agency "
               "page's Checkbook Spending section does: never read committed as paid.")
    # ⚠ `contracts` counts every REGISTERED contract, master agreements included; the
    # committed line above counts only those that commit money. Say how the two relate,
    # or a reader sees "955 registered" then "1,111 registered" and trusts neither.
    n_reg, n_com, n_mas = (int(st.get(k) or 0) for k in ("contracts", "committed_count", "ceiling_count"))
    split = (f" ({n_com:,} committing money + {_plural(n_mas, 'master agreement')})"
             if n_mas and n_com + n_mas == n_reg else "")
    out.append(f"- Registered, in all: {_plural(n_reg, 'contract')}{split} | Vendors holding them: "
               f"{int(st.get('vendors') or 0):,} | Solicitations: {int(st.get('solicitations') or 0):,}")

    vendors = d.get("vendors") or []
    trows = []
    if vendors:
        out.append(f"\n**Top vendors by committed value** (share of the agency's {_ds_m(committed)} committed):")
    for i, v in enumerate(vendors):
        vurl = _ds_vendor_url(v.get("vendor_id"))
        lim = (f"; plus {_ds_m(v.get('ceiling'))} registered amount on "
               f"{_plural(int(v['ceiling_count']), 'master agreement')}, not added" if v.get("ceiling_count") else "")
        trows.append({"name": v.get("name"), "vendor_url": vurl, "committed": v.get("total_value"),
                      "share": _share(v.get("total_value"), committed), "contracts": v.get("contract_count"),
                      "limit": v.get("ceiling") if v.get("ceiling_count") else None})
        if i < 10:
            out.append(f"- {v.get('name')}: {_ds_m(v.get('total_value'))} committed "
                       f"({_share(v.get('total_value'), committed)}), "
                       f"{_plural(int(v.get('contract_count') or 0), 'contract')}{lim}" + (f" | {vurl}" if vurl else " | (no unique supplier id: name shared or unregistered)"))
    if len(vendors) > 10:
        top = sum(float(v.get("total_value") or 0) for v in vendors[:10])
        out.append(f"- The top 10 hold {_ds_m(top)} ({_share(top, committed)}); the other {len(vendors) - 10:,} "
                   f"vendors hold {_ds_m(committed - top)} ({_share(committed - top, committed)}).")

    contracts = [c for c in d.get("contracts") or [] if c.get("amount_kind") == "committed"]
    contracts.sort(key=lambda c: -float(c.get("value") or 0))
    crow = []
    if contracts:
        out.append("\n**Largest committed contracts:**")
    for i, c in enumerate(contracts[:ARTIFACT_MAX_ROWS]):
        curl = _ds_contract_url(c)
        crow.append({"contract_id": c.get("contract_id") or c.get("ctr_id"), "contract_url": curl,
                     "title": c.get("contract_title"), "vendor": c.get("vendor"), "end_date": c.get("end_date"),
                     "value": c.get("value"), "share": _share(c.get("value"), committed)})
        if i < 10:
            out.append(f"- {c.get('contract_id')}: {(c.get('contract_title') or 'Untitled')[:60]} | "
                       f"{c.get('vendor') or 'n/a'} | ends {c.get('end_date') or 'n/a'} | {_ds_m(c.get('value'))} "
                       f"({_share(c.get('value'), committed)} of committed) | {curl}")
    yearly = d.get("yearly_spending") or []
    if yearly:
        out.append("\n**Committed, by the year contracts start:** " + "; ".join(
            f"{y.get('year')}: {_ds_m(y.get('total_value'))} on {int(y.get('contract_count') or 0):,}" for y in yearly))
    out.append(f"\nSource: {url}")
    note = "Committed money, registered amounts (master agreements) and contracts in approval are never added."
    vt = _art_table(
        "agency_vendors", f"{label}: vendors",
        [("name", "Vendor", "link", "vendor_url"), ("committed", "Committed", "money"),
         ("share", "Share of committed", "text"), ("contracts", "Contracts", "number"),
         ("limit", "Registered amounts (masters)", "money")],
        trows, total=len(vendors), source_url=url, note=note, chart=("bar", "name", "committed"),
        tiles=[("Committed", committed, "money"),
               ("Registered amounts (masters)", st.get("ceiling") if st.get("ceiling_count") else None, "money"),
               ("In approval", st.get("in_approval") if st.get("in_approval_count") else None, "money")])
    ct = _art_table(
        "agency_contracts", f"{label}: largest committed contracts",
        [("contract_id", "Contract", "link", "contract_url"), ("title", "Title", "text"),
         ("vendor", "Vendor", "text"), ("end_date", "Ends", "date"), ("value", "Committed", "money"),
         ("share", "Share", "text")],
        crow, total=len(contracts), source_url=url, note=note)
    return _with_artifacts("\n".join(out), vt, ct)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_agency_procurement(agency: str) -> str:
    """
    One agency's procurement profile, exactly as its Databook Procurement tab shows
    it: committed money, master-agreement registered amounts and contracts in
    approval (each stated apart, never added), its top vendors with their share of
    committed and the remainder, and its largest contracts, each linked. An agency
    PASSPort files under several names is counted once, under all of them. For what
    the agency has PAID (Checkbook), use get_spending(agency=...).

    Args:
        agency: Agency name, acronym (e.g. "DCAS", "OTI") or org id. A name
            matching several agencies returns them to choose from.
    """
    # P2.2 (2026-10-08): the SAME code as get_contract_stats(agency=) without a year
    # (P1.1), under a name the chat's router and prompt can offer. No logic of its own.
    return await _agency_procurement(agency)


# ============================================================================
# Procurement - Spending: Checkbook payments, money PAID (plan P2.1)
# ============================================================================
#
# ⚠⚠ get_spending WRITES NO LAKE SQL. It reads the Spending pages' own endpoints
# (/oce/transactions, its /facets and /charts, /oce/spending/top, /oce/spending/subvendors)
# and the vendor and contract pages' (/oce/vendor/{id}, /oce/contract/{id}), so the lake's
# rules (never filter on a computed column; scope a GROUP BY to registered contracts) have
# one owner, the api, and the chat and the pages agree by construction.
# ⚠ Checkbook's spending is EVERY City payment: payroll, pensions and debt service as well
# as contracts (FY2025: $42.4B of $139.0B was Payroll). Its spending category says which,
# and the tool prints that split rather than let "paid" read as "paid to vendors".
# ⚠ The lake carries a payee NAME, never a supplier id, and the endpoints match a name by
# SUBSTRING ("IBM" read "BH & S LEIBMAN", prod 2026-10-08). So a vendor is resolved to one
# supplier id first, read under its exact name, and the tool PROVES the read held no other
# payee (the alphabetically first and last payee of the match are both that name).
# ⚠ An agency is resolved over CHECKBOOK's strings (they differ from PASSPort's), merged on
# org id by the same resolver as get_agency_procurement; its paid figure is the exact
# per-string total the explorer's facets serve, never a substring read.
# ⚠⚠ Paid is CITY payments (api modules/spendgrain, applied by the endpoints). A sub-vendor
# payment is one a PRIME reports making out of its own City payments: the tool states it
# as part of the prime's payments, never inside paid as a separate payee and never on top.

SPENDING_URL = "https://databook.nyc/procurement/transactions"   # SITE is defined below


def _current_fy(today=None) -> int:
    """NYC's fiscal year runs July 1 to June 30 and is named for the year it ends."""
    d = today or datetime.now()
    return d.year + 1 if d.month >= 7 else d.year


def _fy_text(fy: int) -> str:
    return (f"FY{fy} (July 1, {fy - 1} to June 30, {fy}"
            + (", the current year: payments to date)" if fy == _current_fy() else ")"))


def _fy_of_month(label: str):
    """'2024-08' -> 2025: the fiscal year a month's payments fall in."""
    try:
        y, m = int(str(label)[:4]), int(str(label)[5:7])
    except (TypeError, ValueError):
        return None
    return y + 1 if m >= 7 else y


def _spend_explorer_url(fy=None, **filters) -> str:
    """The Spending explorer, filtered: the page listing exactly these payments."""
    q = {k: v for k, v in filters.items() if v}
    if fy:
        q["fiscal_year"] = fy
    return f"{SPENDING_URL}/search" + (f"?{urllib.parse.urlencode(q)}" if q else "")


def _spend_unavailable(what: str) -> str:
    return (f"Checkbook payments for {what} are not available right now (the spending data could not "
            f"be read). Try again shortly; never read this as $0.")


async def _spend_window(fy):
    """(years, words, the by-year chart) for a read: one fiscal year, or the endpoints'
    default window. The default is named from the by-year chart the Spending dashboard
    draws, which reads the same files (get_spending_files with no year)."""
    ch = await _ds_get("/oce/transactions/charts") if not fy else None
    if fy:
        return [int(fy)], _fy_text(int(fy)), None
    by = (ch or {}).get("by_year") or {}
    years = sorted(int(y) for y in by.get("labels") or [] if str(y).isdigit())
    if not years:
        return [], "the Spending pages' default window of recent fiscal years", ch
    cur = _current_fy()
    words = f"FY{years[0]} to FY{years[-1]} (Checkbook's fiscal years, the Spending pages' default window)"
    if cur not in years:
        words += f"; FY{cur}, the current year, is not in it: ask with fiscal_year={cur}"
    return years, words, ch


def _merge_rows(lists, key: str, sum_keys) -> list:
    """Rows from several reads of ONE subject (an agency's spellings), merged on `key`,
    their figures added: the same kind of figure (paid), the same payee or category."""
    out = {}
    for rows in lists:
        for r in rows or []:
            k = r.get(key)
            if k in (None, ""):
                continue
            m = out.setdefault(k, {**r, **{s: 0.0 for s in sum_keys}})
            for s in sum_keys:
                m[s] += float(r.get(s) or 0)
    return sorted(out.values(), key=lambda r: (-float(r.get(sum_keys[0]) or 0), str(r.get(key))))


def _ranked_lines(rows, label_key: str, amount_key: str, whole, limit: int, noun: str, url=None) -> list:
    """Each row with its share of `whole`, then what the rows shown hold and the rest:
    printed here so the chat never computes a share or a remainder (DS rule)."""
    out = []
    for r in rows[:limit]:
        link = url(r) if url else ""
        out.append(f"- {r.get(label_key)}: {_ds_m(r.get(amount_key))} ({_share(r.get(amount_key), whole)})"
                   + (f", {_plural(int(r['count']), 'payment')}" if r.get("count") is not None else "")
                   + (f" | {link}" if link else ""))
    if whole and len(rows) > limit:
        shown = sum(float(r.get(amount_key) or 0) for r in rows[:limit])
        out.append(f"- The {limit} {noun} above: {_ds_m(shown)} ({_share(shown, whole)}); the rest: "
                   f"{_ds_m(float(whole) - shown)} ({_share(float(whole) - shown, whole)}).")
    return out


def _category_lines(cats, whole) -> list:
    """Checkbook's spending categories, each with its share of paid, and the unrecorded rest."""
    cats = [c for c in cats or [] if c.get("value")]
    if not cats or not whole:
        return []
    out = ["", "**By Checkbook's spending category** (Checkbook's spending is every City payment, payroll "
               "included: only Contracts and Capital Contracts are payments on contracts):"]
    for c in cats:
        out.append(f"- {c['value']}: {_ds_m(c.get('amount'))} ({_share(c.get('amount'), whole)}), "
                   f"{_plural(int(c.get('count') or 0), 'payment')}")
    rest = float(whole) - sum(float(c.get("amount") or 0) for c in cats)
    if abs(rest) >= 1:
        out.append(f"- No category recorded: {_ds_m(rest)} ({_share(rest, whole)})")
    return out


def _year_table(art_id: str, title: str, rows: list, source_url: str):
    return _art_table(art_id, title, [("fy", "Fiscal year", "text"), ("paid", "Paid", "money"),
                                      ("payments", "Payments", "number")],
                      rows, source_url=source_url, chart=("column", "fy", "paid"),
                      note="Paid (Checkbook) by fiscal year. Not committed money, and not registered amounts.")


async def _payment_rows(data: list) -> list:
    """The endpoint's payment rows for a table, each linked: the payee's profile when its
    name is ONE registered supplier (never the endpoint's vendor_id, which picks one of a
    shared name's suppliers), the contract's page when it is a registered contract."""
    ids = await _vendor_name_ids([r.get("payee_name") or "" for r in data])
    rows = []
    for r in data:
        vurl, _ = _vendor_link_note(r.get("payee_name") or "", ids)
        cid = r.get("passport_contract_id")
        rows.append({"issue_date": r.get("issue_date"), "payee": r.get("payee_name"), "payee_url": vurl,
                     "agency": r.get("agency"), "amount": float(r.get("check_amount") or 0),
                     "category": r.get("spending_category"), "expense": r.get("expense_category"),
                     "contract": cid or r.get("contract_id") or "",
                     "contract_url": _ds_contract_url({"contract_id": cid}) if cid else "",
                     "sub": "sub-vendor" if r.get("sub_vendor") == "Yes" else ""})
    return rows


# ⚠⚠ What an id WITHOUT a PASSPort match is, in the words the data supports. The
# endpoint (routers/oce.py /transactions) matches Checkbook's un-dashed id to
# `contracts.normalized_contract_id`; no match says only that Databook's PASSPort
# contracts hold no such id. It printed "not a registered contract", false for
# CT185020221411613 (a CT1 contract id, MCP audit 2026-12-02): a contract registered
# before or outside the PASSPort data Databook holds has no match either.
_NO_PASSPORT_MATCH = "Checkbook's id; no contract in Databook's PASSPort data carries it"


def _payment_lines(rows: list, n: int = 10) -> list:
    return [f"- {r['issue_date']}: {_ds_m(r['amount'])} to {r['payee']}"
            + (f" ({r['payee_url']})" if r['payee_url'] else "")
            + f" | {r['agency']} | {r['category'] or 'n/a'} / {r['expense'] or 'n/a'}"
            + (f" | contract {r['contract']} ({r['contract_url']})" if r['contract_url'] else
               (f" | contract or document {r['contract']} ({_NO_PASSPORT_MATCH})" if r['contract'] else ""))
            + (" | reported by the prime as paid on to a sub-vendor: part of the prime's payments, "
               "not a City payment" if r['sub'] else "")
            for r in rows[:n]]


def _payment_table(art_id: str, title: str, rows: list, total, source_url: str):
    return _art_table(
        art_id, title,
        [("issue_date", "Issued", "date"), ("payee", "Payee", "link", "payee_url"), ("agency", "Agency", "text"),
         ("amount", "Paid", "money"), ("category", "Spending category", "text"),
         ("contract", "Contract", "link", "contract_url")],
        rows, total=total, source_url=source_url,
        note="Single Checkbook payments, largest first. Paid money: not committed, not registered amounts.")


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_spending(
    agency: Optional[str] = None,
    vendor: Optional[str] = None,
    contract_id: Optional[str] = None,
    fiscal_year: Optional[int] = None,
    limit: int = 10,
) -> str:
    """
    Checkbook payments: money the City has actually PAID, as Databook's Spending
    pages show it, for one agency, one vendor, one contract, or the whole City
    (pass at most one of agency, vendor, contract_id). Paid is always stated apart
    from committed money and from master-agreement registered amounts, each
    labelled: never add them. Shares and remainders are printed for you.

    Args:
        agency: Agency name, acronym or org id. Checkbook's spellings of it are
            merged; a name matching several agencies returns them to choose from.
        vendor: PASSPort supplier id (from search_vendors), or a vendor name held by
            one supplier; a shared or partial name returns the candidates.
        contract_id: The City's contract id (e.g. "CT1-826-20238805276").
        fiscal_year: NYC fiscal year of the payments (FY2025 = July 1, 2024 to
            June 30, 2025). Without it: the Spending pages' default window of recent
            years, broken down by year.
        limit: Rows per ranked list (default 10, max 25).

    Returns:
        Paid totals with their labels and window, the split by Checkbook's spending
        category (payroll is City spending too), by fiscal year, the largest payees,
        contracts or payments, each linked, and the Spending page to check them on.
    """
    subjects = [x for x in (agency, vendor, contract_id) if x not in (None, "")]
    if len(subjects) > 1:
        return ("Pass ONE of agency, vendor or contract_id: the Spending pages do not cross them. "
                "Ask which the question is about.")
    if fiscal_year is not None:
        try:
            fiscal_year = int(fiscal_year)
        except (TypeError, ValueError):
            return f"fiscal_year must be a year such as {_current_fy() - 1}."
        if not 2010 <= fiscal_year <= _current_fy():
            return (f"Checkbook payments on Databook run FY2010 to FY{_current_fy()} (the current year); "
                    f"FY{fiscal_year} is outside them.")
    limit = max(1, min(int(limit or 10), 25))
    if contract_id:
        return await _spending_contract(str(contract_id).strip(), fiscal_year)
    if vendor:
        return await _spending_vendor(str(vendor).strip(), fiscal_year, limit)
    if agency:
        return await _spending_agency(str(agency).strip(), fiscal_year, limit)
    return await _spending_city(fiscal_year, limit)


async def _spending_city(fy, limit: int):
    (years, window, ch), tx, facets, top = await asyncio.gather(
        _spend_window(fy), _ds_get("/oce/transactions", fiscal_year=fy, limit=1),
        _ds_get("/oce/transactions/facets", fiscal_year=fy),
        _ds_get("/oce/spending/top", fiscal_year=fy, limit=limit))
    if not tx:
        return _spend_unavailable("the City")
    total, n = float(tx.get("total_amount") or 0), int(tx.get("total") or 0)
    out = [f"**Checkbook payments, citywide: {window}**", f"Spending pages: {SPENDING_URL}", "",
           "**Paid** (money out the door, per Checkbook; not committed money and not registered amounts: "
           "never add them):", f"- Paid: {_ds_m(total)} in {n:,} payments."]
    out += _category_lines((facets or {}).get("spending_category"), total)
    arts = []
    by = (ch or {}).get("by_year") or {}
    if not fy and by.get("labels"):
        yrows = [{"fy": f"FY{y}", "paid": float(v or 0)} for y, v in zip(by["labels"], by.get("values") or [])]
        out += ["", "**By fiscal year:** " + "; ".join(f"{r['fy']}: {_ds_m(r['paid'])}" for r in yrows)]
        arts.append(_year_table("city_spending_years", "Checkbook payments by fiscal year", yrows, SPENDING_URL))

    agencies = (facets or {}).get("agency") or []
    if agencies:
        # ⚠ An agency Checkbook files under two strings is ONE agency: merged on org id
        # BEFORE it is ranked (CLAUDE.md; DCWP is two strings in Checkbook).
        merged = await agencyalias.group_by_org(_PgAdapter(), [dict(r) for r in agencies], "value",
                                                ["amount", "count"], logger)
        merged.sort(key=lambda r: (-float(r.get("amount") or 0), str(r.get("value"))))
        onames = await agencyalias.org_names(_PgAdapter(), sorted({r["org_id"] for r in merged if r.get("org_id")}),
                                             logger)
        for r in merged:
            r["url"] = (_agency_procurement_url(r["org_id"], onames.get(r["org_id"]) or r["value"], r["spellings"][0])
                        if r.get("org_id")
                        else _spend_explorer_url(fy or (years[-1] if years else None), agency=r["spellings"][0]))
        out += ["", f"**Agencies by paid** (share of the City's {_ds_m(total)}):"]
        out += _ranked_lines(merged, "value", "amount", total, limit, "agencies", url=lambda r: r["url"])
        arts.append(_art_table(
            "city_spending_agencies", "Checkbook payments by agency",
            [("value", "Agency", "link", "url"), ("amount", "Paid", "money"), ("share", "Share", "text"),
             ("count", "Payments", "number")],
            [{**r, "share": _share(r.get("amount"), total)} for r in merged], source_url=SPENDING_URL,
            chart=("bar", "value", "amount"), note="Paid (Checkbook). An agency filed under several names is one row."))

    payees = (top or {}).get("payees") or []
    if payees:
        ids = await _vendor_name_ids([p.get("value") or "" for p in payees])
        prow = []
        for p in payees:
            vurl, note = _vendor_link_note(p.get("value") or "", ids)
            prow.append({"name": p.get("value"), "url": vurl, "note": note, "amount": p.get("amount"),
                         "count": p.get("count"), "share": _share(p.get("amount"), total)})
        out += ["", f"**Largest payees** (share of the City's {_ds_m(total)}; payees include payroll and "
                    f"pension accounts, not only vendors):"]
        out += [f"- {r['name']}: {_ds_m(r['amount'])} ({r['share']}), {int(r['count'] or 0):,} payments"
                + (f" | {r['url']}" if r['url'] else f" | ({r['note']})") for r in prow[:limit]]
        arts.append(_art_table(
            "city_spending_payees", "Largest Checkbook payees",
            [("name", "Payee", "link", "url"), ("amount", "Paid", "money"), ("share", "Share", "text"),
             ("count", "Payments", "number")], prow, source_url=SPENDING_URL,
            note="Paid (Checkbook). A payee links its vendor profile only when its name is one registered supplier."))

    contracts = (top or {}).get("contracts") or []
    if contracts:
        out += ["", "**Largest contracts and documents paid against** (Checkbook's id; one that matches a "
                    "PASSPort contract links its page. An id with no match may be a contract registered outside "
                    "the PASSPort data Databook holds, a purchase or delivery order, or a payment document: "
                    "the id alone does not say which):"]
        crow = [{"id": c.get("passport_contract_id") or c.get("value"),
                 "url": _ds_contract_url({"contract_id": c["passport_contract_id"]}) if c.get("passport_contract_id") else "",
                 "amount": c.get("amount"), "count": c.get("count"), "share": _share(c.get("amount"), total)}
                for c in contracts]
        out += [f"- {r['id']}: {_ds_m(r['amount'])} ({r['share']}), {int(r['count'] or 0):,} payments"
                + (f" | {r['url']}" if r['url'] else f" | {_NO_PASSPORT_MATCH}") for r in crow[:limit]]
        arts.append(_art_table(
            "city_spending_contracts", "Largest contracts and documents paid against",
            [("id", "Contract or document", "link", "url"), ("amount", "Paid", "money"),
             ("share", "Share", "text"), ("count", "Payments", "number")], crow, source_url=SPENDING_URL))
    out.append(f"\nSource: {SPENDING_URL}")
    return _with_artifacts("\n".join(out), *arts)


async def _spending_agency(term: str, fy, limit: int):
    (years, window, _), facets, tx = await asyncio.gather(
        _spend_window(fy), _ds_get("/oce/transactions/facets", fiscal_year=fy),
        _ds_get("/oce/transactions", fiscal_year=fy, limit=1))
    rows = (facets or {}).get("agency") or []
    if not rows:
        return _spend_unavailable(f"'{term}'")
    found = await _group_agency_strings(term, [r["value"] for r in rows])
    if not found:
        # ⚠ Defect 43: "NYCHA" read as "no agency matches", i.e. as no data.
        nycha = await _nycha_note(term)
        if nycha:
            return nycha
        return (f"No agency in Checkbook's payments matches '{term}'. Checkbook names agencies "
                f"its own way (e.g. OTI is \"Department of Information Technology and Telecommunications\"); "
                f"search_organizations finds the org.")
    if len(found) > 1:
        return (f"'{term}' matches {len(found)} agencies in Checkbook's payments. Ask which is meant, then call "
                f"again with its name:\n" + "\n".join(
                    f"- {g['label']}" + (f" (Checkbook files it as: {'; '.join(g['spellings'])})"
                                         if g['spellings'] != [g['label']] else "") for g in found))
    g = found[0]
    by = {r["value"]: r for r in rows}
    spell = sorted(g["spellings"], key=lambda s: -float((by.get(s) or {}).get("amount") or 0))
    paid = sum(float(by[s].get("amount") or 0) for s in spell)
    n = sum(int(by[s].get("count") or 0) for s in spell)
    city = float((tx or {}).get("total_amount") or 0)
    label = g["label"]
    page = (_agency_procurement_url(g["org_id"], label, spell[0]) if g.get("org_id")
            else _spend_explorer_url(fy or (years[-1] if years else None), agency=spell[0]))
    # ⚠ The breakdown endpoints filter agency by SUBSTRING (ILIKE): a spelling inside another
    # agency's string ("Department of Health" in "Department of Health and Mental Hygiene")
    # would read both. Such a spelling is left out of the breakdowns, and the tool says so.
    over = {s: [r["value"] for r in rows if r["value"] not in spell and s.lower() in r["value"].lower()]
            for s in spell}
    clean = [s for s in spell if not over[s]]
    reads = await asyncio.gather(
        *[_ds_get("/oce/transactions/facets", agency=s, fiscal_year=fy) for s in clean],
        *[_ds_get("/oce/spending/subvendors", agency=s, fiscal_year=fy, limit=limit) for s in clean],
        *[_ds_get("/oce/transactions", agency=s, fiscal_year=fy, limit=limit, sort="amount") for s in clean],
        *([_ds_get("/oce/transactions/facets", fiscal_year=y) for y in years] if not fy else []))
    k = len(clean)
    f_s, sub_s, tx_s, yr_s = reads[:k], reads[k:2 * k], reads[2 * k:3 * k], reads[3 * k:]

    out = [f"**{label}: Checkbook payments, {window}**", f"Agency page: {page}"]
    if spell != [label]:
        out.append(f"Checkbook files this agency as: {'; '.join(spell)} (all counted here, once).")
    out += ["", "**Paid** (money out the door, per Checkbook; never add it to committed money or registered amounts):",
            f"- Paid: {_ds_m(paid)} in {n:,} payments"
            + (f"; {_share(paid, city)} of the {_ds_m(city)} the City paid in the same years." if city else "."),
            "- Committed money, master-agreement registered amounts and contracts in approval are PASSPort "
            "figures: get_agency_procurement states them. Never read paid as committed."]
    left_out = [s for s in spell if over[s]]
    if left_out:
        out.append(f"- ⚠ The breakdowns below leave out payments filed as {'; '.join(left_out)}: the pages' "
                   f"agency filter matches by substring and would also read "
                   f"{'; '.join(sorted({o for s in left_out for o in over[s]}))}.")
    bpaid = sum(float(by[s].get("amount") or 0) for s in clean)
    if clean and all(f_s):
        out += _category_lines(_merge_rows([f.get("spending_category") for f in f_s], "value", ["amount", "count"]), bpaid)
        exp = _merge_rows([f.get("expense_category") for f in f_s], "value", ["amount", "count"])
        if exp:
            out += ["", "**By expense category** (share of paid):"]
            out += _ranked_lines(exp, "value", "amount", bpaid, limit, "categories")
    elif clean:
        out.append("- The spending-category breakdown is not available right now.")
    arts = []
    if yr_s:
        yrows = []
        for y, f in zip(years, yr_s):
            if not f:
                yrows.append({"fy": f"FY{y}", "paid": None, "paid__text": "not available", "payments": None})
                continue
            yb = {r["value"]: r for r in f.get("agency") or []}
            yrows.append({"fy": f"FY{y}", "paid": sum(float((yb.get(s) or {}).get("amount") or 0) for s in spell),
                          "payments": sum(int((yb.get(s) or {}).get("count") or 0) for s in spell)})
        out += ["", "**By fiscal year:** " + "; ".join(
            f"{r['fy']}: {_ds_m(r['paid']) if r['paid'] is not None else 'not available'}" for r in yrows)]
        arts.append(_year_table("agency_spending_years", f"{label}: Checkbook payments by fiscal year", yrows, page))

    subs = [s for s in sub_s if s]
    if subs and sum(float(s.get("total_amount") or 0) for s in subs) > 0:
        st = sum(float(s.get("total_amount") or 0) for s in subs)
        out += ["", f"**Sub-vendors:** prime vendors report paying {_ds_m(st)} on to sub-vendors in "
                    f"{sum(int(s.get('payment_count') or 0) for s in subs):,} payments. That money is part of the "
                    f"primes' payments counted in paid above ({_share(st, bpaid)} of paid): it is not added to paid."]
        top_subs = _merge_rows([s.get("top_subvendors") for s in subs], "payee", ["amount", "payments"])
        ids = await _vendor_name_ids([s.get("payee") or "" for s in top_subs])
        for s in top_subs[:limit]:
            vurl, _ = _vendor_link_note(s.get("payee") or "", ids)
            out.append(f"- {s.get('payee')}: {_ds_m(s.get('amount'))} ({_share(s.get('amount'), st)} of sub-vendor "
                       f"payments), reported by {s.get('prime') or 'a prime not recorded'}" + (f" | {vurl}" if vurl else ""))

    pay = sorted((r for t in tx_s if t for r in t.get("data") or []),
                 key=lambda r: -float(r.get("check_amount") or 0))[:limit]
    prow = await _payment_rows(pay)
    if prow:
        out += ["", "**Largest single payments:**"] + _payment_lines(prow, limit)
        out.append("- Payees ranked by their total paid by this agency are not served by the Spending pages; the "
                   f"explorer lists every payment: {_spend_explorer_url(fy or (years[-1] if years else None), agency=spell[0])}")
        arts.append(_payment_table("agency_spending_payments", f"{label}: largest Checkbook payments", prow,
                                   len(prow), page))
    out.append(f"\nSource: {page}")
    return _with_artifacts("\n".join(out), *arts)


async def _spending_vendor(term: str, fy, limit: int):
    found = await _resolve_vendor(term)
    if not found:
        return f"No registered vendor matches '{term}'. Try search_vendors with part of the name."
    if len(found) > 1:
        exact = len({vendorids.key(nm) for _, nm in found}) == 1
        return ((f"The name '{found[0][1]}' belongs to {len(found)} registered vendors, and Checkbook records "
                 f"only a payee name, so their payments cannot be told apart. Ask which is meant:" if exact else
                 f"'{term}' matches {len(found)} registered vendors. Ask which is meant, then call again with "
                 f"its supplier id:") + "\n" + "\n".join(f"- {nm} (supplier id {i}): {_ds_vendor_url(i)}"
                                                        for i, nm in found))
    sid = found[0][0]
    d = await _ds_get(f"/oce/vendor/{urllib.parse.quote(sid, safe='')}")
    if not d:
        return f"The vendor profile for supplier {sid} is not available right now. Try again shortly."
    v, sp = d.get("vendor") or {}, d.get("spend") or {}
    name, url = v.get("name") or found[0][1], _ds_vendor_url(sid)
    # ⚡ Read by the EXACT payee name first (#1234): `payee_name = ?` reads the lake in
    # ~0.15s where the ILIKE substring scan takes 1.3-5s, and this tool used to run nine
    # of those (14s cold at origin; 105s queued behind the api's warm-up). An exact read
    # that finds rows proves the figure is this name's alone, so the first/last-by-name
    # probes are needed only when it found nothing and the api fell back to the
    # substring match (`vendor_match: contains`). Same totals, measured on 6 vendors.
    (years, window, _), tx, ids, subtx = await asyncio.gather(
        _spend_window(fy), _ds_get("/oce/transactions", vendor_exact=name, fiscal_year=fy, limit=limit, sort="amount"),
        _vendor_name_ids([name]),
        # What primes report paying it as their SUB-vendor: never a City payment to it.
        _ds_get("/oce/transactions", vendor_exact=name, fiscal_year=fy, sub_vendor="Yes", limit=1,
                vendor_fallback="false"))
    # How the payee is read from here on: by the exact name once that found its rows,
    # else (Checkbook's spelling differs, or an api without `vendor_match`) by the
    # substring, as before, with the sub-vendor read redone the same way.
    by_name = ({"vendor_exact": name, "vendor_fallback": "false"} if tx and tx.get("vendor_match") == "exact"
               else {"vendor": name})
    if "vendor_exact" in by_name:
        first = last = {"data": []}
    else:
        first, last, subtx = await asyncio.gather(
            _ds_get("/oce/transactions", vendor=name, fiscal_year=fy, limit=1, sort="vendor", order="asc"),
            _ds_get("/oce/transactions", vendor=name, fiscal_year=fy, limit=1, sort="vendor", order="desc"),
            _ds_get("/oce/transactions", vendor=name, fiscal_year=fy, sub_vendor="Yes", limit=1))
    n_ids = len(ids.get(vendorids.key(name)) or []) or 1

    out = [f"**{name}** (PASSPort supplier id {sid}): payments", f"Profile: {url}", "",
           "**Money** (each kind stated apart; never add them, or subtract one of them):",
           f"- Committed: {_ds_m(sp.get('awarded'))} on its registered contracts (each counted once; "
           f"current amount, else award)."]
    if sp.get("available"):
        committed = float(sp.get("awarded") or 0)
        paid = float(sp.get("paid") or 0)
        rem = (f"; {_ds_m(committed - paid)} committed is not yet paid" if committed - paid >= 0 else
               f"; paid exceeds committed by {_ds_m(paid - committed)}") if committed > 0 else ""
        out.append(f"- Paid on those contracts (Checkbook, all years, matched by contract id): {_ds_m(paid)} in "
                   f"{int(sp.get('payments') or 0):,} payments, {_share(paid, committed)} of committed{rem}.")
    else:
        out.append("- Paid on its contracts (Checkbook): not available right now (the payments map is still "
                   "loading); never read this as $0.")
    if sp.get("ceiling_count"):
        out.append(f"- Master agreements: {int(sp['ceiling_count']):,}, registered amounts {_ds_m(sp.get('ceiling'))}. "
                   f"A registered amount is never money paid (for a requirements contract, an estimate of need, not a cap); purchases under a master are "
                   f"filed under the agencies' orders (get_master_agreements traces them).")

    # ⚠ The name read: proven exact, or every other name it caught is named.
    names = {(r.get("payee_name") or "").strip() for r in ((tx or {}).get("data") or [])
             + ((first or {}).get("data") or []) + ((last or {}).get("data") or []) if r.get("payee_name")}
    exact = bool(tx) and first is not None and last is not None and names <= {name.strip()}
    arts = []
    if not tx or first is None or last is None:
        out.append(f"- All Checkbook payments to the payee '{name}': not available right now; never read this as $0.")
    else:
        t_paid, t_n = float(tx.get("total_amount") or 0), int(tx.get("total") or 0)
        what = (f"- All Checkbook payments to the payee named exactly '{name}': {_ds_m(t_paid)} in "
                f"{t_n:,} payments, {window}." if exact else
                f"- Checkbook payments to payees whose names CONTAIN '{name}': {_ds_m(t_paid)} in "
                f"{t_n:,} payments, {window}. ⚠ Not only this vendor: the read also caught "
                f"{'; '.join(sorted(names - {name.strip()}))}. Do not quote it as this vendor's.")
        out.append(what)
        if exact:
            out.append("- That figure counts every City payment to this payee name (registered contracts, purchase "
                       "and delivery orders, orders under master agreements), over the years named: it measures "
                       "something other than paid-on-contracts above. Checkbook may also file this company "
                       "under another spelling, which is not counted.")
            s_paid, s_n = float((subtx or {}).get("total_amount") or 0), int((subtx or {}).get("total") or 0)
            if subtx and s_n:
                out.append(f"- Separately, prime vendors report paying '{name}' {_ds_m(s_paid)} as their sub-vendor "
                           f"({s_n:,} payments, {window}). That is the primes' money, already counted in their City "
                           f"payments: it is not a City payment to this company and is not in the figures above.")
        if not fy and years and exact:
            yr = await asyncio.gather(*[_ds_get("/oce/transactions", **by_name, fiscal_year=y, limit=1) for y in years])
            yrows = [{"fy": f"FY{y}", "paid": float(t.get("total_amount") or 0) if t else None,
                      "paid__text": None if t else "not available", "payments": int(t.get("total") or 0) if t else None}
                     for y, t in zip(years, yr)]
            out += ["", "**By fiscal year** (payments to the payee name): " + "; ".join(
                f"{r['fy']}: {_ds_m(r['paid']) if r['paid'] is not None else 'not available'}" for r in yrows)]
            arts.append(_year_table("vendor_spending_years", f"{name}: Checkbook payments by fiscal year", yrows, url))
    if n_ids > 1:
        out.append(f"\n⚠ The name '{name}' belongs to {n_ids} registered vendors, and Checkbook records only the "
                   f"name: these figures may include payments to the other {n_ids - 1}.")

    contracts = [c for c in d.get("contracts") or [] if c.get("amount_kind") == "committed"]
    if sp.get("available") and contracts:
        contracts.sort(key=lambda c: (-float(c.get("spent_to_date") or 0), str(c.get("contract_id"))))
        paid = float(sp.get("paid") or 0)
        crow = [{"contract_id": c.get("contract_id"), "contract_url": _ds_contract_url(c),
                 "title": c.get("contract_title"), "agency": c.get("agency"), "paid": float(c.get("spent_to_date") or 0),
                 "share": _share(c.get("spent_to_date"), paid), "committed": c.get("value"),
                 "pct": f"{c['pct_used']}%" if c.get("pct_used") is not None else "n/a"} for c in contracts]
        out += ["", f"**Its contracts by paid** (share of the {_ds_m(paid)} paid on its contracts):"]
        out += [f"- {r['contract_id']}: {(r['title'] or 'Untitled')[:60]} | {r['agency']} | paid {_ds_m(r['paid'])} "
                f"({r['share']}) of {_ds_m(r['committed'])} committed ({r['pct']} paid) | {r['contract_url']}"
                for r in crow[:limit]]
        if len(crow) > limit and paid:
            shown = sum(r["paid"] for r in crow[:limit])
            out.append(f"- The {limit} contracts above: {_ds_m(shown)} ({_share(shown, paid)}); the other "
                       f"{len(crow) - limit:,}: {_ds_m(paid - shown)} ({_share(paid - shown, paid)}).")
        arts.append(_art_table(
            "vendor_spending_contracts", f"{name}: paid by contract",
            [("contract_id", "Contract", "link", "contract_url"), ("title", "Title", "text"),
             ("agency", "Agency", "text"), ("paid", "Paid to date", "money"), ("share", "Share of paid", "text"),
             ("committed", "Committed", "money")], crow, source_url=url,
            note="Paid (Checkbook) and committed (PASSPort) are different kinds of figure: never add them."))
    if exact and (tx or {}).get("data"):
        prow = await _payment_rows(tx["data"])
        out += ["", "**Largest single payments to this payee:**"] + _payment_lines(prow, limit)
        arts.append(_payment_table("vendor_spending_payments", f"{name}: largest Checkbook payments", prow,
                                   int(tx.get("total") or 0), url))
    out.append(f"\nSource: {url}")
    return _with_artifacts("\n".join(out), *arts)


async def _spending_contract(cid: str, fy):
    d = await _ds_get(f"/oce/contract/{urllib.parse.quote(cid, safe='')}")
    contract = (d or {}).get("contract")
    if not contract:
        return (f"No contract '{cid}' on Databook (or its page could not be read just now). Checkbook ids "
                f"such as purchase orders are not registered contracts; get_spending(agency=...) or "
                f"(vendor=...) reads those payments.")
    page = _ds_contract_url(contract)
    out = [_contract_head(contract)]
    out += _contract_money_lines(contract)       # committed, paid, a limit: apart, with the unpaid rest
    arts = []
    tl = d.get("spend_timeline") or {}
    if contract.get("spend_available") and tl.get("labels"):
        fys = {}
        for lab, val in zip(tl["labels"], tl.get("values") or []):
            y = _fy_of_month(lab)
            if y:
                fys[y] = fys.get(y, 0.0) + float(val or 0)
        yrows = [{"fy": f"FY{y}", "paid": fys[y]} for y in sorted(fys)]
        if fy:
            out += ["", f"**Paid in {_fy_text(fy)}:** "
                        + (f"{_ds_m(fys[fy])} ({_share(fys[fy], contract.get('spent_to_date'))} of paid to date)"
                           if fy in fys else "no payment recorded in that year.")]
        out += ["", "**Paid by fiscal year** (by each payment's issue date): "
                + "; ".join(f"{r['fy']}: {_ds_m(r['paid'])}" for r in yrows)]
        arts.append(_year_table("contract_spending_years", f"{contract.get('contract_id')}: paid by fiscal year",
                                yrows, page))
    payees = d.get("spend_vendors") or []
    if contract.get("spend_available") and payees:
        paid = float(contract.get("spent_to_date") or 0)
        ids = await _vendor_name_ids([p.get("payee") or "" for p in payees])
        prow = []
        for p in payees:
            vurl, _ = _vendor_link_note(p.get("payee") or "", ids)
            is_sub = p.get("sub_vendor") == "Yes" or bool(p.get("is_sub_vendor"))
            prime = p.get("prime_vendor") if p.get("prime_vendor") not in (None, "", "N/A") else "the prime"
            prow.append({"payee": p.get("payee"), "url": vurl, "amount": float(p.get("spent") or 0),
                         "share": _share(p.get("spent"), paid), "payments": p.get("payments"), "sub": is_sub,
                         "role": (f"sub-vendor, reported paid by {prime} out of its payments" if is_sub
                                  else "paid by the City")})
        # ⚠⚠ Paid to date is CITY payments. A sub-vendor row is what the prime reports
        # passing on out of those payments (api modules/spendgrain): listed apart, its share
        # read as a part of paid, never added to it.
        city = [r for r in prow if not r["sub"]]
        subrows = [r for r in prow if r["sub"]]
        out += ["", "**Who the City paid** (share of paid to date):"]
        out += [f"- {r['payee']}: {_ds_m(r['amount'])} ({r['share']})" + (f" | {r['url']}" if r['url'] else "")
                for r in city[:10]]
        if subrows:
            # The page serves the top 25 payees: fewer than 25 is the whole list.
            whole = len(payees) < 25
            subs = sum(r["amount"] for r in subrows)
            out += ["", f"**Sub-vendors** (reported by the prime as paid on out of its payments; part of the "
                        f"{_ds_m(paid)} paid to date, never added to it):"]
            out += [f"- {r['payee']} ({r['role']}): {_ds_m(r['amount'])} ({r['share']} of paid to date)"
                    + (f" | {r['url']}" if r['url'] else "") for r in subrows[:10]]
            out.append(f"- {'In all' if whole else 'At least'}, the prime reports passing {_ds_m(subs)} "
                       f"({_share(subs, paid)} of paid to date) on to sub-vendors"
                       + ("." if whole else " (the page lists only the largest payees)."))
        arts.append(_art_table(
            "contract_spending_payees", f"{contract.get('contract_id')}: who was paid",
            [("payee", "Payee", "link", "url"), ("role", "Paid", "text"), ("amount", "Paid to date", "money"),
             ("share", "Share of paid", "text"), ("payments", "Payments", "number")], prow, source_url=page,
            note="Sub-vendor rows are reported by the prime as paid on out of its City payments: part of paid "
                 "to date, never added to it."))
    out.append(f"\nSource: {page}")
    return _with_artifacts("\n".join(out), *arts)


# ============================================================================
# Digital Services (the website's technology analysis)
# ============================================================================
#
# ⚠⚠ THESE TOOLS COMPUTE NOTHING. Each one reads the SAME api endpoint the
# Digital Services page reads (/oce/digital-reform/*, /oce/licenses*), so a tool
# and its page cannot disagree and no data rule is re-implemented here: which
# contracts are technology, review flags, master-agreement limits, payments, the
# public web estate. Before these existed, today's tools answered 1 of 61 test
# questions about the analysis (2026-10-02 baseline): they could only see the raw
# City tables, never the analysis built on them.
#
# ⚠ Over the internal network (`api:8000`), not the public hostname, so a tool call
# never meets the edge cache or the Cloudflare challenge.

DS_API_BASE = os.getenv("DATABOOK_API_BASE", "http://api:8000").rstrip("/")
DS_SITE = "https://databook.nyc/sites/digital-services"
_ds_cache = TTLCache(maxsize=64, ttl=300)

DS_NOTE = ("Analysis, not official City data: technology scope and review flags are "
           "AI-assisted classifications; flags are prompts to investigate, not determinations.")

# The queue's flag keys, as /oce/digital-reform/all names them (and the page labels them).
DS_FLAGS = {
    "build_your_own": "Build-your-own candidate",
    "class_lever": "Different lever (price, tier, content)",
    "underused": "Underused (shelfware)",
    "non_competitive": "Sole source or negotiated",
    "renewal_chain": "Renewal chain",
    "scope_growth": "Scope grew over award",
    "high_value_near_term": "High value, near-term",
    "vendor_lock_in": "Vendor lock-in",
}


# One HTTP session to the api for the life of the process (design study 2026-11-20, step 5):
# each uncached call opened, and tore down, a session and its connection pool of its own.
# Keyed by event loop: a session's connections belong to the loop that opened them (the
# server has one; the tests open many).
_ds_session = None     # (loop, aiohttp.ClientSession)


def _ds_http():
    global _ds_session
    loop = asyncio.get_running_loop()
    if _ds_session is None or _ds_session[0] is not loop or getattr(_ds_session[1], "closed", False):
        _ds_session = (loop, aiohttp.ClientSession())
    return _ds_session[1]


async def _ds_get(path: str, **params):
    """GET an api endpoint as JSON, cached 5 minutes; None when unavailable."""
    from urllib.parse import urlencode
    qs = urlencode({k: v for k, v in params.items() if v not in (None, "")})
    url = f"{DS_API_BASE}{path}" + (f"?{qs}" if qs else "")
    if url in _ds_cache:
        return _ds_cache[url]
    try:
        async with _ds_http().get(url, headers={"User-Agent": "DatabookNYC-MCP/1.0"},
                                  timeout=aiohttp.ClientTimeout(total=90)) as resp:
            if resp.status == 404:
                return None
            resp.raise_for_status()
            data = await resp.json(content_type=None)
    except Exception as e:
        logger.error(f"[digital-services] {path} unavailable: {exc_str(e)}")
        return None
    if isinstance(data, dict) and data.get("available") is False:
        return None
    _ds_cache[url] = data
    return data


SITE = "https://databook.nyc"


def _ds_contract_url(r: dict) -> str:
    """A contract's own page (/procurement/contract/{id} takes the City's contract id
    or a CTR id). Printed beside each row so the chat links the record, not the
    section (owner's first chat, 2026-10-06)."""
    key = r.get("contract_id") or r.get("ctr_id")
    return f"{SITE}/procurement/contract/{urllib.parse.quote(str(key), safe='')}" if key else ""


def _ds_vendor_url(vendor_id) -> str:
    """A vendor's profile, keyed on the PASSPort supplier id; '' when the name maps
    to more than one supplier (vendorids.unique_map gives None: a name is not an id)."""
    return f"{SITE}/procurement/vendor/{urllib.parse.quote(str(vendor_id), safe='')}" if vendor_id else ""


def _ds_amount(r: dict) -> str:
    """A row's figure by its kind: a master's is an REGISTERED AMOUNT, never "awarded"
    or committed money (the search used to print a master's limit as "awarded")."""
    if r.get("amount_kind") == "ceiling":
        cur = r.get("current_amount")
        shown = _ds_m(cur) if cur is not None else _ds_m(r.get('award_amount'))
        return (f"registered amount {shown} (master agreement; not spending)" if shown != "n/a"
                else "registered amount not registered")
    return _awarded(r)


def _ds_status(r: dict) -> str:
    """Running or ended, as the api decided it (licensewindow.is_ended)."""
    if r.get("ended") is True:
        return "ended"
    if r.get("ended") is False:
        return "running (not known to have ended)"
    return ""


def _ds_match_totals(t: dict) -> str:
    """The matches' own money, committed and registered amounts apart, ended stated."""
    if not t:
        return ""
    n, ne = t.get("committed_count", 0), t.get("committed_ended_count", 0)
    line = (f"Total for these matches: {_ds_m(t.get('committed_total'))} committed on {n:,} contracts "
            f"({ne:,} of them ended; {_ds_m(t.get('committed_running_total'))} on the {n - ne:,} not known to have ended)")
    if t.get("master_count"):
        line += (f"; plus {_ds_m(t.get('ceiling_total'))} registered amount on {t['master_count']:,} master "
                 f"agreements, not added (a registered amount is not spending)")
    return line


def _awarded(r: dict) -> str:
    """The award the way app/Custom/ContractAmount says it: never "$0" for a figure
    PASSPort does not have (no award on record, or nothing registered, #607)."""
    shown = _ds_m(r.get('award_amount'))     # display only; "n/a" when None
    if shown != "n/a":
        return f"awarded {shown}"
    if r.get("current_amount") is not None:
        return f"current value {_ds_m(r.get('current_amount'))} (no award on record)"
    return "value not registered"


def _ds_m(v) -> str:
    """Money as the pages print it: millions with one decimal, else whole dollars."""
    if v is None:
        return "n/a"
    v = float(v)
    return f"${v / 1e6:,.1f}M" if abs(v) >= 1e6 else f"${v:,.0f}"


def _ds_paid_split(money: dict) -> str:
    """All-years licence payments, split. The ORDINARY-contract part is printed
    here, by the tool, so the chat can quote it: Phase 0 (P08) showed a model
    that computes the remainder itself has that sentence removed by the
    grounding check, and the correct master figure goes with it."""
    paid, masters = money.get("paid"), money.get("paid_via_masters")
    out = f"all years {_ds_m(paid)}"
    if paid is not None and masters is not None:
        out += (f" ({_ds_m(masters)} of it through master agreements, "
                f"{_ds_m(float(paid) - float(masters))} through ordinary contracts)")
    elif masters is not None:
        out += f" ({_ds_m(masters)} of it through master agreements)"
    return out


def _ds_data_split(r: dict) -> str:
    """One function's data/tool split, with the data SHARE printed by the tool
    (Phase 0, D03: "how much is purchased data" wants the share, and a model may
    not compute it)."""
    value, content = r.get("value"), r.get("content_value")
    share = ""
    if value and content is not None and float(value) > 0:
        share = f" ({round(100 * float(content) / float(value))}% purchased data)"
    return (f"- {r.get('label')}: {_ds_m(value)} in all; purchased data "
            f"{_ds_m(content)}, tools {_ds_m(r.get('tool_value'))}{share}")


# ── Data tables for Ask Databook (phase C, owner 2026-10-06) ──────────────────
# A tool may hand its CLIENT the rows it just read, beside its text: the chat
# shows them as a table next to the answer ("artifacts are built from DATA, never
# written by the model"). The model still reads only the text, so what it is
# asked to answer from is unchanged; the table is the same lookup, as data.
#
# Shape (agent/artifacts.py checks it; js/ask.js draws it with textContent only):
#   {"kind": "table", "id", "title", "columns": [{"key", "label", "format"[, "href_key"]}],
#    "rows": [{key: raw value, key + "__text": the text the tool prints, href_key: url}],
#    "tiles": [{"label", "value", "text"}], "total_rows", "source_url", "note"[, "chart"]}
# `chart` (2026-10-06): {"kind": "bar" (ranked, horizontal) | "column" (over time),
# "label": a column key, "value": ONE money or number column key}. The page draws it
# from the same rows: one series, never two money columns stacked or summed.
# ⚠ Money is formatted HERE (_ds_m), the one owner: a cell reads exactly as the
# tool's text does, so the answer and its table cannot print a figure two ways.
# ⚠ Nothing is computed for a table that the text does not print: a tile is a
# figure the api returned, never a sum (limits and committed money stay apart).
ARTIFACT_MAX_ROWS = 50
ARTIFACT_FORMATS = ("text", "money", "number", "date", "link")


def _result_text(result) -> str:
    return "".join(c.text for c in (result.content or []) if getattr(c, "type", None) == "text")


def _art_text(v, fmt: str) -> str:
    if v is None or v == "":
        return ""
    if fmt == "money":
        return _ds_m(v)
    if fmt == "number":
        try:
            return f"{int(v):,}"
        except (TypeError, ValueError):
            return str(v)
    return str(v)


def _art_table(art_id: str, title: str, columns: list, rows: list, *, tiles=(), source_url: str = "",
               note: str = "", total=None, chart=None) -> dict:
    """`columns`: (key, label, format[, href_key]) tuples; `rows`: dicts holding those
    keys (and each href_key's url); `tiles`: (label, value, format) for figures the
    api returned; `total`: how many match when the rows are only the first of them."""
    cols = []
    for c in columns:
        key, label, fmt = c[0], c[1], c[2]
        assert fmt in ARTIFACT_FORMATS, fmt
        cols.append({"key": key, "label": label, "format": fmt, **({"href_key": c[3]} if len(c) > 3 else {})})
    out = []
    for r in rows[:ARTIFACT_MAX_ROWS]:
        row = {}
        for c in cols:
            v = r.get(c["key"])
            row[c["key"]] = v
            # A tool may give a cell its own words (e.g. "not tracked here" for a figure
            # Databook does not have): a missing value then reads as the text does.
            given = r.get(c["key"] + "__text")
            row[c["key"] + "__text"] = given if isinstance(given, str) else _art_text(v, c["format"])
            if c.get("href_key"):
                row[c["href_key"]] = r.get(c["href_key"]) or ""
        if r.get("_highlight"):
            row["_highlight"] = True
        out.append(row)
    table = {"kind": "table", "id": art_id, "title": title, "columns": cols, "rows": out,
             "tiles": [{"label": lab, "value": v, "text": _art_text(v, fmt)} for lab, v, fmt in tiles if v is not None],
             "total_rows": total if isinstance(total, int) and total >= len(out) else len(rows),
             "source_url": source_url, "note": note}
    if chart:
        kind, label_key, value_key = chart
        by_key = {c["key"]: c for c in cols}
        assert kind in ("bar", "column") and label_key in by_key and by_key.get(value_key, {}).get("format") in ("money", "number"), chart
        table["chart"] = {"kind": kind, "label": label_key, "value": value_key}
    return table


def _with_artifacts(text: str, *artifacts):
    """The tool's text, plus its table(s) for a client that shows them (the chat).
    Text-only clients see exactly what they saw before."""
    arts = [a for a in artifacts if a and a.get("rows")]
    if not arts:
        return text
    return CallToolResult(content=[TextContent(type="text", text=text)],
                          structuredContent={"result": text, "artifacts": arts})


def _ds_unavailable(what: str) -> str:
    return f"The Digital Services {what} is not available right now. Try again shortly."


_DS_UNAVAILABLE = ("Databook's Digital Services data is not available right now, so whether an agency matches "
                   "cannot be told. Try again shortly.")


async def _ds_resolve_org(agency: str):
    """An agency name or org id -> [(org_id, name)] among orgs with a Digital tab.

    Matches the published agency spellings (PASSPort's own strings, e.g. DoITT
    for OTI), the curated alias map, and the org register's names, so a current
    name finds an agency the contracts publish under an older one."""
    term = (agency or "").strip()
    # ⚠ None = the scope could not be read (api down, timeout): never "no agency matches"
    # (review 2026-11-14 M13). Callers answer _DS_UNAVAILABLE for it.
    scope = await _ds_get("/oce/digital-reform/agency-orgs")
    if scope is None:
        return None
    contract_ids = {int(i) for i in scope.get("org_ids") or []}
    ids = contract_ids | {int(i) for i in scope.get("estate_org_ids") or []}
    if term.isdigit():
        return [(int(term), None)] if int(term) in ids else []
    t = term.lower()
    hits = set()
    spell = {int(k): v for k, v in (scope.get("spellings") or {}).items()}
    aliases = {a.lower() for a in (agencyalias.agency_strings_for_term(term, logger) or [])}
    for oid, names in spell.items():
        if any(t in n.lower() or n.lower() in aliases for n in names):
            hits.add(oid)
    rows = await query(
        f"""
        SELECT id, {orgname.sql()} AS name FROM wegov_orgs
        WHERE id = ANY($1) AND retired_at IS NULL
          AND (name ILIKE $2 OR display_name ILIKE $2 OR alternate_name ILIKE $2)
        """, sorted(ids), f"%{term}%") if ids else []
    hits |= {r["id"] for r in rows}
    names = {r["id"]: r["name"] for r in await query(
        f"SELECT id, {orgname.sql()} AS name FROM wegov_orgs WHERE id = ANY($1)",
        sorted(hits))} if hits else {}
    return sorted(((oid, names.get(oid)) for oid in hits), key=lambda x: (x[1] or ""))


def _ds_tab_url(org_id: int, name: str) -> str:
    return f"https://databook.nyc/o/{org_id}-{slugify(name or 'org')}/digital"


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def about_databook() -> str:
    """
    Databook's own Help: who runs Databook, how to contact the team, how to report a problem or
    ask for a feature or tool, where the code is, the community Slack, accounts and access levels,
    and using Databook with AI.

    Read this FIRST for any question about Databook itself, and answer from it rather than from
    the web: older pages on the web (WeGov.NYC's addresses and forms, archived repositories) are
    out of date. Each section starts with its title and link; cite the link.
    """
    d = await _ds_get("/help/parts")
    parts = (d or {}).get("parts") if isinstance(d, dict) else None
    if not parts:
        return ("Databook's Help is not available right now. Help lives at https://databook.nyc/help; "
                "the team's address is support@databook.nyc.")
    out = ["**Databook Help** (https://databook.nyc/help): Databook's own answers about itself.\n"]
    for p in parts:
        src = p.get("source") or {}
        out.append(f"### {src.get('title') or 'Help'} — {src.get('link') or 'https://databook.nyc/help'}\n\n"
                   f"{(p.get('text') or '').strip()}\n")
    return "\n".join(out)


# ── Agency leadership and the project sites' public content (2026-12-02) ─────────────────────
# Leadership: what the org page shows (its head, derived from the NYC Green Book by
# api/enrich_agency.py; /get/orgs/profile, which strips orgprivate's columns) and its Green Book
# entries (the Public contacts tab, /get/orgs/section/{id}/nycgreenbook), each linked to its person
# page by modules/personid, the one perm-id scheme. Names, titles and divisions only.
# Project sites: GET /project-sites (the public Projects page's list) and
# /project-sites/{slug}/parts (routers/site_connector.public_site): exactly what a signed-out
# reader is served. A private site answers as no site does; members-only parts never arrive.

GREENBOOK_TITLE_RANKS = (
    # (pattern on the Office Title, rank), first match wins: assistants first (an "Assistant
    # Commissioner" is not a commissioner), then deputies, then the head-like titles.
    (re.compile(r"\b(assistant|associate|to the|secretary to|designee)\b", re.I), 20),
    (re.compile(r"\bfirst deputy\b", re.I), 80),
    (re.compile(r"\bdeputy\b", re.I), 70),
    (re.compile(r"\b(chancellor|commissioner|chair(man|woman|person)?|president|comptroller|"
                r"district attorney|public advocate|mayor|corporation counsel|chief medical examiner)\b", re.I), 90),
    (re.compile(r"\b(executive director|general counsel|chief of staff|chief executive|"
                r"administrator|chief operating officer)\b", re.I), 60),
    (re.compile(r"\b(chief|director)\b", re.I), 40),
)
LEADERSHIP_MAX = 100
SITE_TEXT_MAX = 60_000


def _gb_rank(title) -> int:
    for pattern, rank in GREENBOOK_TITLE_RANKS:
        if pattern.search(title or ""):
            return rank
    return 10


def _gb_name(r: dict) -> str:
    parts = [r.get("First Name"), r.get("Middle Initial"), r.get("Last Name"), r.get("Name Suffix")]
    return re.sub(r"\s+", " ", " ".join(str(x).strip() for x in parts if x and str(x).strip()))


def _gb_vacant(r: dict) -> bool:
    return any(str(r.get(k) or "").strip().lower() == "vacant" for k in ("First Name", "Last Name"))


# A Green Book title that names an organization's head: a commissioner, chair, president or
# other head-ranked title (90), or an executive director, administrator or chief executive,
# interim or acting included ("Interim Executive Director", "Commissioner/Chair"). Never a
# chief of staff or general counsel, which rank 60 among the entries but lead no body.
_GB_HEAD_STAFF = re.compile(r"\b(executive director|administrator|chief executive)\b", re.I)


def _gb_is_head(title) -> bool:
    rank = _gb_rank(title)
    return rank >= 90 or (rank == 60 and bool(_GB_HEAD_STAFF.search(title or "")))


def _gb_head_row(entries: list, head: str, title: str):
    """The current Green Book row of the derived head, or None when the Green Book no longer
    lists that person with that title under this organization."""
    if not head:
        return None
    return next((r for r in entries if _gb_name(r) == head
                 and (not title or (r.get("Office Title") or "").strip() == title)), None)


def _gb_top_head(entries: list):
    """The most senior Green Book row whose title names a head, or None."""
    ranked = sorted((r for r in entries if _gb_is_head(r.get("Office Title"))),
                    key=lambda r: (-_gb_rank(r.get("Office Title")), len(r.get("Office Title") or ""), _gb_name(r)))
    return ranked[0] if ranked else None


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_agency_leadership(agency: str, limit: int = 20) -> str:
    """
    Who leads a NYC organization: its head as its databook.nyc page shows it (derived from the
    NYC Green Book, the City's government directory) and its senior Green Book entries (name,
    office title, division), each linked to its person page, with the date Databook last
    loaded the Green Book.

    Args:
        agency: Organization name, acronym or org id (e.g. "Sanitation", "DSNY", "170010827").
        limit: How many Green Book entries to list, most senior first (default 20, at most 100).
    """
    org, others = await _workforce_org(agency)
    if not org:
        return f"No organization matches {agency!r}. Try its full name or org id (search_organizations)."
    oid = int(org["id"])
    prof = await _ds_get(f"/get/orgs/profile/{oid}")
    if prof is None:
        return "Databook's organization profiles are not available right now. Try again shortly."
    rows = prof.get("rows") if isinstance(prof, dict) else None
    if not rows:
        return f"Organization {oid} is not in Databook's register."
    p = rows[0]
    name = p.get("name") or org.get("name") or str(oid)
    page = f"{SITE}/o/{oid}-{slugify(name)}"
    if p.get("retired_at"):
        to = p.get("merged_into")
        return (f"**{name}** (org {oid}) is a retired duplicate record."
                + (f" Use org {to} (get_agency_leadership('{to}'))." if to else ""))
    gb = await _ds_get(f"/get/orgs/section/{oid}/nycgreenbook")
    ds = await _ds_get("/get/datasets/profile/Greenbook")
    ds = ((ds.get("rows") or [{}])[0] if isinstance(ds, dict) else None) or {}
    loaded = ds.get("Last Updated") or "on a date not recorded"
    lines = [f"# Leadership: {name} (org {oid})", "", f"Page: {page}"]
    if others:
        lines.append("Also matching: " + "; ".join(f"{o['name']} ({o['id']})" for o in others[:5])
                     + ". Pass an org id to choose one.")
    entries = [r for r in gb.get("rows") or [] if not _gb_vacant(r)] if isinstance(gb, dict) else []
    head, head_title = (p.get("derived_head_name") or "").strip(), (p.get("derived_head_title") or "").strip()
    lines.append("")
    listed = _gb_head_row(entries, head, head_title)
    top = _gb_top_head(entries)
    # No current entries (unreadable, or none in Databook's copy) contradict the page's head.
    if head and (listed is not None or not entries):
        hp = personid.greenbook_path(listed) if listed is not None else None
        verify = (" Databook marks it \"verify\": the match is on a director-level title, not a head's."
                  if p.get("derived_head_confidence") == "B" else "")
        lines.append(f"**Head:** {head}" + (f", {head_title}" if head_title else "")
                     + (f" ({SITE}{hp})" if hp else "") + ". Databook derives it, as the page shows it, as the "
                     f"highest-ranking office title the NYC Green Book lists for this organization.{verify}")
    elif top is not None:
        # ⚠ The Green Book row wins over a derived head it no longer lists, and names a head
        # where none was derived (2026-12-02: the Board of Correction named a director gone
        # from the Green Book while it listed an Interim Executive Director; TLC, whose Green
        # Book lists its Commissioner/Chair, read "no head"). The derivation had not run since
        # 07-30 (enrich_agency.py; data_scheduler.IMPORT_CSV_HOOK_TABLES).
        hp = personid.greenbook_path(top)
        stale = (f" The organization's page still names {head}" + (f", {head_title}" if head_title else "")
                 + ", whom the Green Book no longer lists under it; the page updates when Databook next "
                 "derives heads.") if head else ""
        lines.append(f"**Head:** {_gb_name(top)}, {(top.get('Office Title') or '').strip()}"
                     + (f" ({SITE}{hp})" if hp else "") + ": the most senior office title the NYC Green "
                     f"Book lists for this organization.{stale}")
    elif head:
        lines.append(f"**Head:** the organization's page names {head}" + (f", {head_title}" if head_title else "")
                     + ", but the NYC Green Book no longer lists that person under this organization, so "
                     "Databook cannot confirm a current head.")
    else:
        lines.append("**Head:** Databook does not name a head for this organization (it derives one only for "
                     "City agencies whose Green Book entries include a head's title).")
    lines.append("")
    if gb is None:
        lines.append("The organization's Green Book entries are not available right now. Try again shortly.")
    elif not entries:
        lines.append("The NYC Green Book lists no one under this organization in Databook's copy.")
    else:
        limit = max(1, min(int(limit or 20), LEADERSHIP_MAX))
        ranked = sorted(entries, key=lambda r: (-_gb_rank(r.get("Office Title")), _gb_name(r)))
        lines += [f"## NYC Green Book entries, most senior first ({min(limit, len(ranked))} of {len(ranked)})", "",
                  "| Name | Office title | Division | Person page |", "|---|---|---|---|"]
        for r in ranked[:limit]:
            hp = personid.greenbook_path(r)
            lines.append(f"| {_gb_name(r) or 'name not listed'} | {r.get('Office Title') or ''} | "
                         f"{r.get('Division Name') or ''} | {SITE + hp if hp else ''} |")
        if len(ranked) > limit:
            lines.append(f"\n{len(ranked) - limit} more on the Public contacts tab: {page}/public-contacts")
    lines += ["", f"Source: the NYC Green Book ({ds.get('Citation URL') or 'NYC Open Data mdcw-n682'}); "
                  f"Databook last loaded it {loaded}. The Green Book is the City's directory: a title there "
                  "is what it lists, not an appointment record."]
    return "\n".join(lines)


def _site_parts_text(parts: list) -> str:
    out = []
    for prt in parts or []:
        src = prt.get("source") or {}
        out.append(f"### {src.get('title') or 'Section'} — {src.get('link') or ''}\n\n{(prt.get('text') or '').strip()}\n")
    text = "\n".join(out)
    if len(text) > SITE_TEXT_MAX:
        text = text[:SITE_TEXT_MAX].rsplit("\n", 1)[0] + "\n\n(Cut here: the rest is on the page linked above.)"
    return text


async def _public_sites():
    d = await _ds_get("/project-sites")
    return d.get("projects") if isinstance(d, dict) and isinstance(d.get("projects"), list) else None


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def list_project_sites() -> str:
    """
    Databook's public project sites (databook.nyc/sites): Digital Services, Civil Service Reform,
    Databook Ops and others, each with its tagline, open questions and documents. Read one with
    read_project_site.
    """
    sites = await _public_sites()
    if sites is None:
        return "Databook's project sites are not available right now. The list is at https://databook.nyc/sites."
    if not sites:
        return "Databook has no public project sites right now (https://databook.nyc/sites)."
    lines = ["# Databook's project sites (public)", ""]
    for s in sites:
        slug = s.get("project")
        lines.append(f"- **{s.get('name') or slug}** (`{slug}`) — {SITE}/sites/{slug}: {s.get('tagline') or ''} "
                     f"{len(s.get('docs') or [])} documents, {s.get('open_questions') or 0} open questions; "
                     f"last published {str(s.get('published_at') or 'on a date not recorded')[:10]}.")
    lines += ["", "Private project sites are not listed: they are open to their members only."]
    return "\n".join(lines)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def read_project_site(site: str, document: Optional[str] = None) -> str:
    """
    One public project site as a signed-out reader sees it. Without a document: its documents
    and how many questions are open. With one (a slug from that list, or "questions" for the
    site's questions): its text, section by section, each with its link.

    Args:
        site: The site's slug or name (from list_project_sites), e.g. "civil-service-reform".
        document: A document slug, or "questions". Omit for the site's contents.
    """
    sites = await _public_sites()
    if sites is None:
        return "Databook's project sites are not available right now. They are at https://databook.nyc/sites."
    t = (site or "").strip().lower()
    match = next((s for s in sites if t in ((s.get("project") or "").lower(), (s.get("name") or "").lower())), None)
    if match is None:
        return (f"There is no public project site {site!r}. list_project_sites lists them: "
                + ", ".join(f"{s.get('name')} ({s.get('project')})" for s in sites) + ".")
    slug = match["project"]
    path = f"/project-sites/{urllib.parse.quote(slug, safe='')}/parts"
    idx = await _ds_get(path)
    if not isinstance(idx, dict) or not isinstance(idx.get("project"), dict):
        return f"The {match.get('name') or slug} site cannot be read right now. It is at {SITE}/sites/{slug}."
    proj, docs = idx["project"], idx.get("documents") or []
    doc = (document or "").strip()
    if not doc:
        lines = [f"# {proj.get('name')}", proj.get("tagline") or "", f"Site: {proj.get('link')}", "",
                 f"{proj.get('open_questions') or 0} open questions: read_project_site('{slug}', 'questions').", "",
                 "Documents (pass the slug as `document`):"]
        lines += [f"- `{d['slug']}`: {d.get('title') or d['slug']}" + (" (part of a page)" if d.get("partial") else "")
                  for d in docs]
        return "\n".join(lines)
    if doc != "questions" and doc not in {d.get("slug") for d in docs}:
        return (f"The {proj.get('name')} site has no document {doc!r}. Its documents: "
                + ", ".join(d["slug"] for d in docs) + " (or \"questions\").")
    d = await _ds_get(path, document=doc)
    if not isinstance(d, dict) or not isinstance(d.get("parts"), list):
        return f"That part of the {proj.get('name')} site cannot be read right now. It is at {proj.get('link')}."
    if not d["parts"]:
        return f"The {proj.get('name')} site shows nothing under {doc!r} to a signed-out reader ({proj.get('link')})."
    return f"**{proj.get('name')}** ({proj.get('link')}), as a signed-out reader sees it.\n\n" + _site_parts_text(d["parts"])


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_digital_services_overview() -> str:
    """
    Headline figures of Databook's analysis of how NYC buys technology.

    Returns the technology contract totals (committed money, master-agreement
    registered amounts kept separate), the Renewal Review Queue summary and its
    review-flag counts, technology master agreements, software licences and
    open-source matches, and agreements still in approval. Read figures from
    here rather than adding up search results: the analysis already applies the
    rules (one row per contract, registered amounts are not spend, registered contracts only).
    """
    d = await _ds_get("/oce/digital-reform/all", expiring_limit=1, contract_limit=1, vendor_limit=1)
    if not d:
        return _ds_unavailable("overview")
    ma = await _ds_get("/oce/digital-reform/masters") or {}
    lic = await _ds_get("/oce/licenses") or {}
    st, q = d.get("stats") or {}, (d.get("expiring") or {}).get("summary") or {}
    pipe = d.get("pipeline") or {}
    out = [f"**NYC technology contracts (Databook Digital Services analysis)**\n", DS_NOTE, "",
           f"- Technology contracts: {st.get('count', 0):,} ({st.get('active_count', 0):,} not known to have ended, "
           f"{st.get('ended_count', 0):,} ended)",
           f"- Committed value, all time: {_ds_m(st.get('committed_total'))} ({_ds_m(st.get('committed_active_total'))} "
           f"still running, {_ds_m(st.get('committed_ended_total'))} ended)",
           f"- Master agreements among them: {st.get('master_count', 0):,}, with {_ds_m(st.get('ceiling_total'))} of "
           f"registered amounts. A registered amount is not spend: never add it to committed value.",
           f"- Vendors holding at least one technology contract: {(d.get('scope') or {}).get('vendor_count') or (d.get('vendors') or {}).get('total', 0):,}",
           ]
    acc = (d.get("scope") or {}).get("accuracy") or {}
    if acc:
        out.append(f"- Accuracy of the AI classification that decides which contracts are technology: "
                   f"{acc.get('is_technology_pct')}% agreement on \"is this technology\" and "
                   f"{acc.get('is_licence_pct')}% on \"is this a licence\", on a {acc.get('sample_kind')} "
                   f"{acc.get('sample')}-contract sample drawn from {acc.get('drawn_from')} ({acc.get('measured')}); {acc.get('high_confidence_pct'):g}% "
                   f"on rows marked high-confidence. Labels are {acc.get('labels')}.")
    out += [
           "", "**Renewal Review Queue** (technology contracts expiring before 2030)",
           f"- {q.get('count', 0):,} contracts: {_ds_m(q.get('committed_value'))} committed across "
           f"{q.get('committed_count', 0):,}, plus {_ds_m(q.get('ceiling_value'))} of registered amounts on "
           f"{q.get('ceiling_count', 0):,} master agreements (not added)",
           f"- Software licences in the queue: {_ds_queue_licences(q)}",
           "- Review flags: " + "; ".join(f"{label} {q.get(k, 0):,}" for k, label in DS_FLAGS.items()),
           ]
    if ma:
        cbk = ma.get("checkbook") or {}
        # ⚠ The technology universe (the Agreements page), NOT every City master: this said
        # "citywide" after get_master_agreements was corrected (#723), and six of seven
        # models repeated it in the 2026-10-11 eval (O06).
        out += ["", "**Technology master agreements** (Databook's Digital Services Agreements page; "
                "other City masters are not counted here)",
                f"- {ma.get('count', 0):,} registered agreements ({ma.get('passport_count', 0):,} in PASSPort, "
                f"{ma.get('checkbook_only', 0):,} registered only in Checkbook NYC), {_ds_m(ma.get('total_ceiling'))} "
                f"of registered amounts (the amounts registered for them, not what was spent)",
                # ⚠ Audit M2: Checkbook's spent-to-date for an agreement adds up its ORDERS; no
                # payment is filed under a master's own id, so never say one is.
                f"- Checkbook NYC reports {_ds_m(cbk.get('spent_total'))} spent through {cbk.get('with_spending', 0):,} "
                f"of them (the sum of the orders placed under each); {(ma.get('active') or {}).get('count', 0):,} "
                f"are still running"]
    s = lic.get("summary") or {}
    if s:
        money = s.get("money") or {}
        conc = lic.get("concentration") or {}
        oss = (lic.get("oss") or {}).get("curated_total") or {}
        out += ["", "**Software licences**",
                f"- {s.get('contracts', 0):,} licence contracts, {_ds_m(s.get('total_value'))} committed, "
                f"{s.get('families', 0):,} publishers, {s.get('vendors', 0):,} vendors, "
                f"{s.get('agencies', 0):,} agencies",
                f"- City spends, FY{money.get('last_fy', '')}: {_ds_m(money.get('paid_last_fy'))} paid; "
                f"{_ds_paid_split(money)}",
                f"- Expiring before 2030: {s.get('expiring', 0):,} licence contracts, {_ds_m(s.get('expiring_committed'))} "
                f"committed plus {_ds_m(s.get('expiring_ceiling'))} registered amount on {s.get('expiring_masters', 0):,} masters",
                f"- Concentration of licence value: top publisher {conc.get('top1')}%, top 3 {conc.get('top3')}%, "
                f"top 5 {conc.get('top5')}%, top 10 {conc.get('top10')}%, top 20 {conc.get('top20')}%",
                f"- Reviewed open-source alternatives: {oss.get('families', 0)} publishers on {oss.get('contracts', 0)} "
                f"contracts; expiring before 2030 {_ds_m(oss.get('expiring_committed'))} committed plus "
                f"{_ds_m(oss.get('expiring_ceiling'))} registered amount"]
    if pipe:
        out += ["", "**Agreements still in approval** (no contract id yet)",
                f"- {pipe.get('count', 0):,} vehicles with {_ds_m(pipe.get('ceiling'))} of registered amounts. Excluded from "
                f"every total above: unsigned until PASSPort registers them."]
    out += ["", f"Source: {DS_SITE}"]
    return "\n".join(out)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_renewal_queue(
    agency: Optional[str] = None,
    flag: Optional[str] = None,
    expires_year: Optional[int] = None,
    category: Optional[str] = None,
    licenses_only: bool = False,
    sort: str = "soonest",
    limit: int = 20,
    group_by: Optional[str] = None,
) -> str:
    """
    The Renewal Review Queue: NYC technology contracts expiring before 2030, with
    transparent review flags.

    Args:
        agency: Agency name or org id (optional); current names find older spellings
        flag: One review flag (optional): build_your_own, class_lever, underused,
            non_competitive, renewal_chain, scope_growth, high_value_near_term,
            vendor_lock_in (or its label, e.g. "Vendor lock-in")
        expires_year: 2026-2029 (optional)
        category: Function category, e.g. "Cybersecurity", "GIS/mapping" (optional)
        licenses_only: Only software licences
        sort: "soonest" (default), "amount" (largest first) or "priority" (most flags first)
        limit: Rows to list (default 20, max 50)
        group_by: "agency" or "vendor" (optional): list the matching contracts
            grouped instead, most contracts first, committed money and master
            registered amounts apart. Agencies published under two spellings are merged.

    Returns:
        The queue's summary for the filter (committed money and master limits
        separately, flag counts) and the matching contracts with their flags.
    """
    limit = max(1, min(limit, 50))
    params = {"expiring_limit": limit, "contract_limit": 1, "vendor_limit": 1}
    label = None
    if agency:
        orgs = await _ds_resolve_org(agency)
        if orgs is None:
            return _DS_UNAVAILABLE
        if not orgs:
            return f"No agency with technology contracts matches '{agency}'."
        if len(orgs) > 1:
            return ("Several agencies match '" + agency + "'; pass one org id:\n" +
                    "\n".join(f"- {oid}: {n}" for oid, n in orgs[:15]))
        params["org"], label = orgs[0][0], orgs[0][1]
    if flag:
        key = flag.strip().lower().replace(" ", "_")
        by_label = {v.lower(): k for k, v in DS_FLAGS.items()}
        key = key if key in DS_FLAGS else by_label.get(flag.strip().lower())
        if not key:
            return f"Unknown flag '{flag}'. Flags: " + ", ".join(f"{k} ({v})" for k, v in DS_FLAGS.items())
        params["expiring_flag"] = key
    if expires_year:
        params["expiring_year"] = int(expires_year)
    if category:
        params["expiring_category"] = category
    if licenses_only:
        params["expiring_license"] = "1"
    params["expiring_sort"], params["expiring_order"] = {
        "amount": ("amount", "desc"), "priority": ("priority", "desc")}.get(sort, ("date", "asc"))
    d = await _ds_get("/oce/digital-reform/all", **params)
    if not d:
        return _ds_unavailable("Renewal Review Queue")
    e = d.get("expiring") or {}
    q, rows = e.get("summary") or {}, e.get("contracts") or []
    head = "Renewal Review Queue" + (f": {label}" if label else "")
    out = [f"**{head}**\n", DS_NOTE, "",
           f"- Matching contracts: {q.get('count', 0):,}: {_ds_m(q.get('committed_value'))} committed across "
           f"{q.get('committed_count', 0):,}, plus {_ds_m(q.get('ceiling_value'))} registered amount on "
           f"{q.get('ceiling_count', 0):,} master agreements (never added)",
           f"- Software licences: {_ds_queue_licences(q)}",
           "- Flags: " + "; ".join(f"{lab} {q.get(k, 0):,}" for k, lab in DS_FLAGS.items()),
           ]
    if not (agency or flag or expires_year or category):
        ls = (await _ds_get("/oce/licenses") or {}).get("summary") or {}
        if ls.get("expiring") is not None:
            out.append(f"- ⚠ The queue lists only the licence master agreements in its technology scope. Every "
                       f"licence contract expiring before 2030 (Products page; quote this for \"how many licence "
                       f"contracts expire\"): {_ds_licences_expiring(ls)}")
    if group_by in ("agency", "vendor"):
        groups = q.get("by_agency" if group_by == "agency" else "by_vendor")
        if groups is None:
            return _ds_unavailable("queue breakdown")
        out += ["", f"**By {group_by}** ({len(groups)} in all, most contracts first; {len(groups[:limit])} shown):"]
        for g in groups[:limit]:
            name = g.get("agency") if group_by == "agency" else g.get("vendor_name")
            also = (f" (published as: {', '.join(g['spellings'])})"
                    if group_by == "agency" and len(g.get("spellings") or []) > 1 else "")
            lim = (f" + {_ds_m(g.get('ceiling'))} registered amount on {g.get('masters')} masters"
                   if g.get("masters") else "")
            out.append(f"- {name}{also}: {g.get('count')} contracts, {_ds_m(g.get('committed'))} committed{lim}")
        # The queue page itself is in the Workspace (signed in, 2026-10-07): cite the public
        # Contracts page's renewals section, which carries the same figures.
        out.append(f"\nSource: {DS_SITE}/contracts#renewals")
        gkey = "agency" if group_by == "agency" else "vendor_name"
        table = _art_table(
            f"renewal_queue_by_{group_by}", head + f": by {group_by}",
            [(gkey, group_by.capitalize(), "text"), ("count", "Contracts", "number"),
             ("committed", "Committed", "money"), ("ceiling", "Registered amount", "money"),
             ("masters", "Master agreements", "number")],
            groups, tiles=_queue_tiles(q), source_url=f"{DS_SITE}/contracts#renewals",
            note="Committed money and master agreements' registered amounts are shown apart, never added.",
            chart=("bar", gkey, "committed"))
        return _with_artifacts("\n".join(out), table)
    out += ["", f"**Contracts ({len(rows)} shown, sorted {sort}):**"]
    table_rows = []
    for r in rows:
        kind = "registered amount (master agreement)" if r.get("amount_kind") == "ceiling" else "committed"
        flags = ", ".join(f["label"] for f in r.get("flags") or []) or "none"
        # RENEWAL PENDING (owner, 2026-10-05): the registered term is over, or there
        # is none, and an amendment awaiting registration would extend it. An agent
        # must not read it as "ends in -97 days".
        if r.get("renewal_pending"):
            term = (f"registered term ended {r.get('end_date')}" if r.get("end_date") else "no registered term")
            term += f"; RENEWAL PENDING: an amendment awaiting registration would run it to {r.get('pending_end_date')}"
        else:
            term = f"ends {r.get('end_date')} ({r.get('days_to_expiry')} days)"
        out.append(f"- {r.get('contract_id')}: {(r.get('contract_title') or '')[:70]}\n"
                   f"  {r.get('vendor_name')} | {r.get('agency')} | {term} "
                   f"| {(_ds_m(r.get('value')) + ' ' + kind) if r.get('value_recorded', True) else 'value not registered'}\n"
                   f"  Flags: {flags}\n"
                   f"  Contract page: {_ds_contract_url(r)}")
        recorded = r.get("value_recorded", True)
        table_rows.append({
            "contract_id": r.get("contract_id"), "contract_url": _ds_contract_url(r),
            "contract_title": r.get("contract_title"), "vendor_name": r.get("vendor_name"),
            "agency": r.get("agency"), "term": term, "value": r.get("value") if recorded else None,
            "kind": ("registered amount" if r.get("amount_kind") == "ceiling" else "committed") if recorded
                    else "value not registered",
            "flags": flags})
    out.append(f"\nSource: {DS_SITE}/contracts#renewals")
    table = _art_table(
        "renewal_queue", head,
        [("contract_id", "Contract", "link", "contract_url"), ("contract_title", "Title", "text"),
         ("vendor_name", "Vendor", "text"), ("agency", "Agency", "text"), ("term", "Term", "text"),
         ("value", "Value", "money"), ("kind", "Value is", "text"), ("flags", "Review flags", "text")],
        table_rows, tiles=_queue_tiles(q), source_url=f"{DS_SITE}/contracts#renewals", total=q.get("count"),
        note="A master agreement's figure is its registered amount, not spending; the two are never added.")
    return _with_artifacts("\n".join(out), table)


def _ds_queue_licences(q: dict) -> str:
    """The queue's software licences: committed money and the masters' authorized
    limit apart, never one total (the api's licence split, 2026-10-06)."""
    out = (f"{q.get('licenses', 0):,}: {_ds_m(q.get('licenses_committed'))} committed across "
           f"{q.get('licenses_committed_count', 0):,}")
    if q.get("licenses_ceiling_count"):
        out += (f", plus {_ds_m(q.get('licenses_ceiling'))} registered amount on "
                f"{q.get('licenses_ceiling_count'):,} master agreements (never added)")
    return out


def _ds_licences_expiring(s: dict) -> str:
    """EVERY licence contract expiring before 2030, as the Products page counts it
    (the api's licence summary). The queue lists only the licence master agreements
    in its technology scope (9 of 118 on 2026-10-11), so its licence count is the
    smaller one: DeepSeek quoted the queue's 428 for "how many licence contracts
    expire before 2030" (537) in the 2026-10-11 eval (P03)."""
    out = (f"{s.get('expiring', 0):,}: {_ds_m(s.get('expiring_committed'))} committed across "
           f"{s.get('expiring_contracts_committed', 0):,}")
    if s.get("expiring_masters"):
        out += (f", plus {_ds_m(s.get('expiring_ceiling'))} registered amount on "
                f"{s.get('expiring_masters'):,} master agreements (never added)")
    return out


def _queue_tiles(q: dict) -> list:
    """The queue summary's own figures (never summed here)."""
    return [("Matching contracts", q.get("count"), "number"),
            ("Committed", q.get("committed_value"), "money"),
            ("Registered amount (master agreements)", q.get("ceiling_value"), "money"),
            ("Software licences", q.get("licenses"), "number")]


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_opportunities(
    kind: Optional[str] = None,
    agency: Optional[str] = None,
    has_open_source: bool = False,
    build_with_ai: bool = False,
    months_min: Optional[float] = None,
    months_max: Optional[float] = None,
    value_min: Optional[float] = None,
    sort: str = "soonest",
    planning_window: bool = False,
    when: Optional[str] = None,
    limit: int = 20,
) -> str:
    """
    Opportunities: NYC technology contracts up for renewal and upcoming technology
    solicitations, as ONE list, each with its decision date, value, product line,
    open-source candidates and a 1-10 opportunity rating.

    Args:
        kind: "renewal" or "upcoming" (optional; both when omitted)
        agency: Agency name or org id (optional)
        has_open_source: Only entries whose product has an open-source candidate
            (reviewed, or AI-suggested and marked so)
        build_with_ai: Only AI-coding opportunities: software a small City team could
            build and maintain with AI coding tools, or customise from an open-source
            base (a strong or possible assessment, AI or Reviewed, marked so)
        months_min: Decision at least this many months from today (optional)
        months_max: Decision at most this many months from today (optional)
        value_min: At least this value in dollars (optional)
        sort: "soonest" (default), "value" (largest value first) or "score" (highest
            1-10 rating first; entries with no rating last)
        planning_window: The owner's planning window: decision 6 to 12 months away,
            highest rating first (overrides months and sort)
        when: "ahead" (a decision date today or later, as the public list opens),
            "overdue" (a renewal already pending, or a planned solicitation whose date
            has passed) or "planning_window" (optional; every entry when omitted)
        limit: Entries to list (default 20, max 50)

    Returns:
        The counts, then each entry: kind, agency, title, value (committed money, or a
        master agreement's registered amount, labelled; never added), decision date,
        method, product line and publisher, open-source candidates, the AI-coding
        assessment (each marked AI or Reviewed), the contract an upcoming solicitation
        likely replaces (with its confidence), the 1-10 rating with its points per part
        (open source up to 3.5, AI coding up to 3.5, size up to 3 from committed money),
        and the entry's public page.
    """
    limit = max(1, min(limit, 50))
    params = {"limit": limit, "sort": sort if sort in ("score", "value") else "soonest"}
    label = None
    if kind in ("renewal", "upcoming"):
        params["kind"] = kind
    if agency:
        orgs = await _ds_resolve_org(agency)
        if orgs is None:
            return _DS_UNAVAILABLE
        if not orgs:
            return f"No agency with technology contracts matches '{agency}'."
        if len(orgs) > 1:
            return ("Several agencies match '" + agency + "'; pass one org id:\n" +
                    "\n".join(f"- {oid}: {n}" for oid, n in orgs[:15]))
        params["org"], label = orgs[0][0], orgs[0][1]
    if has_open_source:
        params["has_oss"] = "1"
    if build_with_ai:
        params["ai_coding"] = "1"   # the filter's name (test_assessment_units allowlists it)
    if months_min is not None:
        params["months_min"] = months_min
    if months_max is not None:
        params["months_max"] = months_max
    if value_min:
        params["value_min"] = value_min
    if planning_window:
        params["preset"] = "planning_window"
    if when in ("ahead", "overdue", "planning_window"):
        params["when"] = when
    d = await _ds_get("/oce/opportunities", **params)
    if not d:
        return _ds_unavailable("Opportunities list")
    c, rows = d.get("counts") or {}, d.get("rows") or []
    out = [f"**Opportunities" + (f": {label}" if label else "") + "**\n", DS_NOTE,
           "The opportunity rating is Calculated, a fixed 1-10: open source up to 3.5 points + AI coding up to "
           "3.5 + size up to 3 (committed money only: $10M+ 3, $1M-$10M 2, $100K-$1M 1; a master agreement's "
           "registered amount adds 0); anything AI-suggested (not reviewed) counts 90%; no rating when there is no opportunity. "
           "An AI-marked value is a classifier's or the catalogue's proposal, not reviewed. "
           "Values are never added across entries.", "",
           f"- In the list: {c.get('renewal', 0):,} contracts up for renewal, {c.get('upcoming', 0):,} upcoming "
           f"technology solicitations ({c.get('linked', 0)} linked to the contract they likely replace)",
           f"- Matching this filter: {d.get('filtered_total', 0):,}; in the planning window (6-12 months): "
           f"{c.get('planning_window', 0):,}; decision ahead: {c.get('decision_ahead', 0):,}; overdue: "
           f"{c.get('overdue', 0):,}", "",
           f"**Entries ({len(rows)} shown, {(d.get('applied') or {}).get('sort')} first):**"]
    for e in rows:
        v = e.get("value") or {}
        money = ("value not recorded" if v.get("amount") is None else
                 f"{_ds_m(v['amount'])} " + ("registered amount (master agreement), not committed"
                                             if v.get("kind") == "registered" else "committed"))
        dec = e.get("decision") or {}
        when = (f"{dec.get('date')} ({dec.get('months_away')} months; {dec.get('basis')})"
                if dec.get("date") else dec.get("basis"))
        p = e.get("product") or {}
        prod = ({"line": f"{p.get('product_line')} by {p.get('publisher')}",
                 "publisher_only": f"{p.get('publisher')} (product line unknown)",
                 "unknown": f"{p.get('product')} (not matched to a known product)"}.get(p.get("status"), "not a licence"))
        oss = "; ".join(f"{x['candidate']} ({x['confidence']}, {'Reviewed' if x['provenance'] == 'reviewed' else 'AI'})"
                        for x in (e.get("oss") or {}).get("candidates", [])[:3]) or "none on record"
        line = (f"- [{e['kind']}] {e['id']}: {(e.get('title') or '')[:70]} | {(e.get('agency') or {}).get('name')} | "
                f"{money if e['kind'] == 'renewal' else 'no estimate published'} | decision {when} | "
                f"{e.get('method') or 'method not recorded'} | product: {prod} | open source: {oss}")
        if e.get("link"):
            l = e["link"]
            line += (f" | likely replaces {l['contract_id']} ({(l.get('title') or '')[:40]}; "
                     f"{'reviewed' if l.get('reviewed') else 'confidence ' + format(l['confidence'], '.2f')})")
        if e.get("replaced_by"):
            line += " | replacement solicitation: " + ", ".join(x["epin"] for x in e["replaced_by"])
        rb = e.get("rating_breakdown") or {}
        rs, ro, ra = rb.get("size") or {}, rb.get("open_source") or {}, rb.get("ai_coding") or {}
        ac = e.get("ai_coding") or {}
        # Every AI-coding value carries its provenance word (test_assessment_units.py).
        mark = "Reviewed" if ac.get("tier") == "curated" else "AI, not reviewed"
        line += (" | rating " + (f"{e['rating']}/10" if e.get("rating") is not None else "none (no opportunity on record)")
                 + f" (open source {ro.get('points')} of 3.5, AI coding "
                 + (f"{ra.get('points')} of 3.5 [{mark}]" if ac else "not assessed")
                 + f", size {rs.get('points')} of 3: {rs.get('why') or ''})")
        if ac:
            how = {"build-fresh": "build fresh", "customise-open-source": "customise an open-source base"}.get(
                ac.get("kind") or "", "")
            line += (f" | AI-coding opportunity [{mark}]: {ac.get('verdict')}"
                     + (f" ({how}{': ' + ac['oss_base'] if ac.get('oss_base') else ''})" if how else ""))
        line += f" | page: {DS_SITE}/opportunities/{e['kind']}/{e['id']}"
        out.append(line)
    out.append(f"\nSource: {DS_SITE}/opportunities (the public list), from GET /oce/opportunities")
    return "\n".join(out)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def search_technology_contracts(
    query_text: Optional[str] = None,
    agency: Optional[str] = None,
    method: Optional[str] = None,
    sort: str = "amount",
    limit: int = 20,
) -> str:
    """
    Search only the contracts Databook's analysis classifies as TECHNOLOGY.

    Use this rather than search_contracts for any question about technology
    spending: search_contracts covers every City contract (construction, social
    services, ...).

    It matches words in a title, vendor or agency, so it can miss a product's
    contracts whose titles do not name it. For a licensed PRODUCT's totals
    (committed, paid, up for renewal) use get_product_family, never a sum of
    these rows.

    Args:
        query_text: Words in the title, vendor or agency (optional)
        agency: Agency name or org id (optional)
        method: Procurement method, e.g. "Sole Source" (optional)
        sort: "amount" (default), "date" (newest start), "end_date"
        limit: Rows (default 20, max 50)
    """
    limit = max(1, min(limit, 50))
    params = {"contract_limit": limit, "expiring_limit": 1, "vendor_limit": 1,
              "contract_q": query_text, "contract_method": method,
              "contract_sort": sort if sort in ("amount", "date", "end_date") else "amount",
              "contract_order": "desc"}
    label = None
    if agency:
        orgs = await _ds_resolve_org(agency)
        if orgs is None:
            return _DS_UNAVAILABLE
        if not orgs:
            return f"No agency with technology contracts matches '{agency}'."
        if len(orgs) > 1:
            return ("Several agencies match '" + agency + "'; pass one org id:\n" +
                    "\n".join(f"- {oid}: {n}" for oid, n in orgs[:15]))
        params["org"], label = orgs[0][0], orgs[0][1]
    d = await _ds_get("/oce/digital-reform/all", **params)
    if not d:
        return _ds_unavailable("contract index")
    c = d.get("contracts") or {}
    rows = c.get("contracts") or []
    out = [f"**Technology contracts{': ' + label if label else ''}**: {c.get('total', 0):,} match, {len(rows)} shown"]
    totals = _ds_match_totals(c.get("match_totals") or {})
    out.append((totals + "\n") if totals else "")
    table_rows = []
    for r in rows:
        status = _ds_status(r)
        vurl = _ds_vendor_url(r.get("vendor_id"))
        table_rows.append({
            "contract_id": r.get("contract_id"), "contract_url": _ds_contract_url(r),
            "contract_title": r.get("contract_title"), "vendor_name": r.get("vendor_name"), "vendor_url": vurl,
            "agency": r.get("agency"), "method": r.get("procurement_method"),
            "start_date": r.get("start_date"), "end_date": r.get("end_date"), "status": status,
            "amount": _ds_amount(r)})
        out.append(f"- {r.get('contract_id')}: {(r.get('contract_title') or '')[:70]}\n"
                   f"  {r.get('vendor_name')} | {r.get('agency')} | {r.get('procurement_method')} | "
                   f"{r.get('start_date')} to {r.get('end_date')}{' (' + status + ')' if status else ''} | "
                   f"{_ds_amount(r)} | "
                   f"{r.get('segment') or 'unsegmented'}{' | software licence' if r.get('is_license') else ''}\n"
                   f"  Contract page: {_ds_contract_url(r)}" + (f" | Vendor page: {vurl}" if vurl else ""))
    out.append(f"\nSource: {DS_SITE}/contracts")
    t = c.get("match_totals") or {}
    table = _art_table(
        "technology_contracts", f"Technology contracts{': ' + label if label else ''}",
        [("contract_id", "Contract", "link", "contract_url"), ("contract_title", "Title", "text"),
         ("vendor_name", "Vendor", "link", "vendor_url"), ("agency", "Agency", "text"),
         ("method", "Method", "text"), ("start_date", "Start", "date"), ("end_date", "End", "date"),
         ("status", "Status", "text"), ("amount", "Amount", "text")],
        table_rows,
        tiles=[("Matching contracts", c.get("total"), "number"),
               ("Committed", t.get("committed_total"), "money"),
               ("Committed, not known to have ended", t.get("committed_running_total"), "money"),
               ("Registered amount (master agreements)", t.get("ceiling_total") if t.get("master_count") else None, "money")],
        source_url=f"{DS_SITE}/contracts", total=c.get("total"),
        note=f"{len(table_rows)} of {c.get('total', 0):,} matches. A master agreement's figure is its registered amount, "
             "not spending; the two are never added.")
    return _with_artifacts("\n".join(out), table)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_agency_digital_profile(agency: str) -> str:
    """
    One agency's technology picture: its technology contracts (committed money
    and master-agreement registered amounts separately), its Renewal Review Queue slice,
    vendors and publishers, and its public web estate.

    Args:
        agency: Agency name (current names find older published spellings, e.g.
            "Office of Technology and Innovation" finds DoITT's contracts) or org id
    """
    orgs = await _ds_resolve_org(agency)
    if orgs is None:
        return _DS_UNAVAILABLE
    if not orgs:
        return (f"No organization with a Digital tab matches '{agency}': it has neither "
                f"technology contracts in the analysis nor public web hosts.")
    if len(orgs) > 1:
        return ("Several organizations match '" + agency + "'; pass one org id:\n" +
                "\n".join(f"- {oid}: {n}" for oid, n in orgs[:15]))
    oid, name = orgs[0]
    if not name:
        r = await query_one(f"SELECT {orgname.sql()} AS n FROM wegov_orgs WHERE id = $1", oid)
        name = r["n"] if r else str(oid)
    scope = await _ds_get("/oce/digital-reform/agency-orgs") or {}
    in_contracts = oid in {int(i) for i in scope.get("org_ids") or []}
    out = [f"**{name}: Digital profile**\n", DS_NOTE, ""]
    tables = []
    if in_contracts:
        d = await _ds_get("/oce/digital-reform/all", org=oid, expiring_limit=5, contract_limit=1, vendor_limit=5)
        lic = await _ds_get("/oce/licenses", org=oid) or {}
        if not d:
            return _ds_unavailable("agency profile")
        st, q = d.get("stats") or {}, (d.get("expiring") or {}).get("summary") or {}
        out += [f"- Published as: {', '.join(scope.get('spellings', {}).get(str(oid), []))}",
                f"- Technology contracts: {st.get('count', 0):,}, {_ds_m(st.get('committed_total'))} committed; "
                f"{st.get('active_count', 0):,} active ({_ds_m(st.get('committed_active_total'))} committed)",
                f"- Master agreements: {st.get('master_count', 0):,}, with {_ds_m(st.get('ceiling_total'))} of "
                f"registered amounts (not money agreed to be paid; not added)",
                f"- Expiring before 2030: {q.get('count', 0):,} ({_ds_m(q.get('committed_value'))} committed"
                f"{', plus ' + _ds_m(q.get('ceiling_value')) + ' of master limits' if q.get('ceiling_value') else ''})",
                f"- Vendors holding its technology contracts: {(d.get('vendors') or {}).get('total', 0):,}",
                f"- Publishers it licenses: {(lic.get('totals') or {}).get('families', 0):,}"]
        soon = (d.get("expiring") or {}).get("contracts") or []
        soon_rows = []          # the same rows as a table (a new dict each: the payload is cached)
        if soon:
            out.append("\n**Expiring soonest:**")
            for r in soon:
                # Same wording as get_renewal_queue: a renewal-pending contract's
                # registered term is over, so "ends <past date>" would misread.
                if r.get("renewal_pending"):
                    term = ((f"registered term ended {r.get('end_date')}" if r.get("end_date") else "no registered term")
                            + f"; RENEWAL PENDING to {r.get('pending_end_date')}")
                else:
                    term = f"ends {r.get('end_date')}"
                val = _ds_m(r.get('value')) if r.get('value_recorded', True) else "value not registered"
                out.append(f"- {r.get('contract_id')}: {(r.get('contract_title') or '')[:60]} | {r.get('vendor_name')} | "
                           f"{term} | {val} | {_ds_contract_url(r)}")
                soon_rows.append({
                    "contract_id": r.get("contract_id"), "contract_url": _ds_contract_url(r),
                    "contract_title": r.get("contract_title"), "vendor_name": r.get("vendor_name"), "term": term,
                    "value": r.get("value") if r.get("value_recorded", True) else None,
                    "kind": (("registered amount" if r.get("amount_kind") == "ceiling" else "committed")
                             if r.get("value_recorded", True) else "value not registered")})
        tab = _ds_tab_url(oid, name)
        tables.append(_art_table(
            "agency_expiring", f"{name}: technology contracts expiring soonest",
            [("contract_id", "Contract", "link", "contract_url"), ("contract_title", "Title", "text"),
             ("vendor_name", "Vendor", "text"), ("term", "Term", "text"), ("value", "Value", "money"),
             ("kind", "Value is", "text")],
            soon_rows,
            total=q.get("count"), source_url=tab,
            tiles=[("Technology contracts", st.get("count"), "number"), ("Committed", st.get("committed_total"), "money"),
                   ("Active, committed", st.get("committed_active_total"), "money"),
                   ("Registered amounts (master agreements)", st.get("ceiling_total"), "money"),
                   ("Expiring before 2030", q.get("count"), "number")],
            note="A master agreement's figure is its registered amount, not spending; the two are never added."))
        vend = (d.get("vendors") or {})
        tables.append(_art_table(
            "agency_vendors", f"{name}: largest technology vendors",
            [("vendor_name", "Vendor", "link", "vendor_url"), ("contract_count", "Technology contracts", "number"),
             ("total_awarded", "Committed", "money"), ("total_ceiling", "Registered amount (master agreements)", "money")],
            [{**v, "vendor_url": _ds_vendor_url(v.get("vendor_id")), "total_ceiling": v.get("total_ceiling") or None}
             for v in vend.get("vendors") or []],
            total=vend.get("total"), source_url=tab, chart=("bar", "vendor_name", "total_awarded"),
            note="Committed money and registered amounts are shown apart, never added. Technology contracts only."))
    else:
        out.append("- No technology contracts in the Digital Services analysis. Its Digital tab shows only "
                   "its public web estate. This is not a finding that it spends nothing on technology.")
    we = await _ds_get(f"/oce/digital-reform/agency/{oid}/web-estate") or {}
    sm = we.get("summary") or {}
    if sm:
        running = [c["component"] for c in we.get("components") or []]
        out += ["", "**Public web estate** (independent passive audit; security posture is not published)",
                f"- Hosts: {sm.get('hosts', 0)}; showing a full page publicly: {sm.get('rendered', 0)}",
                "- States: " + ", ".join(f"{k} {v}" for k, v in (sm.get('by_page_kind') or {}).items()),
                f"- Software seen running across its hosts: {', '.join(running[:12]) or 'none'}"]
    out.append(f"\nSource: {_ds_tab_url(oid, name)}")
    return _with_artifacts("\n".join(out), *tables)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_product_families(query_text: Optional[str] = None, sort: str = "committed", limit: int = 15) -> str:
    """
    Software publishers the City licenses (e.g. Microsoft, Axon, Esri
    ArcGIS), each grouping the separate purchases of one product.

    Args:
        query_text: Publisher name contains (optional)
        sort: "committed" (default), "paid_fy" (latest fiscal year's payments),
            "paid" (all years), "contracts", "agencies"
        limit: Publishers (default 15, max 50)

    Returns committed value, registered amounts on masters, payments (latest
    fiscal year and all years), contracts, agencies, sellers and share of
    licence value. Payments and committed value are different questions: a
    publisher bought through master agreements can show large payments and little
    committed value.
    """
    lic = await _ds_get("/oce/licenses")
    if not lic:
        return _ds_unavailable("Products page")
    fams = lic.get("families") or []
    if query_text:
        t = query_text.lower()
        fams = [f for f in fams if t in (f.get("key") or "").lower()]
    key = {"paid_fy": "paid_last_fy", "paid": "paid", "contracts": "contracts",
           "agencies": "agencies"}.get(sort, "value")
    fams = sorted(fams, key=lambda f: -float(f.get(key) or 0))[:max(1, min(limit, 50))]
    total = float((lic.get("summary") or {}).get("total_value") or 0)
    fy = ((lic.get("summary") or {}).get("money") or {}).get("last_fy", "")
    ls = lic.get("summary") or {}
    # The licence vendor count is the Products page's (632 on 2026-10-11), not every
    # technology vendor (get_technology_vendors, 1,011): DeepSeek paired the families
    # with the second in the 2026-10-11 eval (P01).
    out = [f"**Publishers{' matching ' + repr(query_text) if query_text else ''}** "
           f"({len(lic.get('families') or [])} in all, sold by {ls.get('vendors', 0):,} licence vendors; "
           f"licence contracts expiring before 2030: {_ds_licences_expiring(ls)})\n"]
    # The page publishes the concentration; a model must never add the shares itself
    # (DeepSeek declined "the top 10's share" in the 2026-10-11 eval, P06, rightly
    # refusing to sum what this list printed one family at a time).
    conc = lic.get("concentration") or {}
    if conc and not query_text:
        out.append(f"Share of licence value held by the largest publishers (published, not to be re-added): "
                   f"top publisher {conc.get('top1')}%, top 3 {conc.get('top3')}%, top 5 {conc.get('top5')}%, "
                   f"top 10 {conc.get('top10')}%, top 20 {conc.get('top20')}%\n")
    for f in fams:
        share = f"{100 * float(f.get('value') or 0) / total:.1f}%" if total else "n/a"
        out.append(f"- **{f.get('key')}** ({f.get('slug')}): {f.get('contracts', 0)} contracts, "
                   f"{f.get('agencies', 0)} agencies, {f.get('vendors', 0)} sellers | committed "
                   f"{_ds_m(f.get('value'))} ({share} of licence value) | registered amount "
                   f"{_ds_m(f.get('authorized_limit'))} on {f.get('masters', 0)} masters | paid FY{fy} "
                   f"{_ds_m(f.get('paid_last_fy'))}, all years {_ds_m(f.get('paid'))} | expiring before 2030: "
                   f"{f.get('expiring', 0)}")
    out.append(f"\nSource: {DS_SITE}/products")
    # The share is the one the text prints (each family's committed over the licence total).
    frows = [{**f, "family_url": f"{DS_SITE}/products/{f['slug']}" if f.get("slug") else "",
              "share__text": f"{100 * float(f.get('value') or 0) / total:.1f}%" if total else ""} for f in fams]
    charted = {"paid_fy": "paid_last_fy", "paid": "paid"}.get(sort, "value")
    table = _art_table(
        "product_families", "Publishers" + (f" matching {query_text!r}" if query_text else ""),
        [("key", "Family", "link", "family_url"), ("value", "Committed", "money"), ("share", "Share of licence value", "text"),
         ("authorized_limit", "Registered amount", "money"), ("masters", "Master agreements", "number"),
         ("paid_last_fy", f"Paid, FY{fy}", "money"), ("paid", "Paid, all years", "money"),
         ("contracts", "Contracts", "number"), ("agencies", "Agencies", "number"), ("expiring", "Expiring before 2030", "number")],
        frows, source_url=f"{DS_SITE}/products", total=len(lic.get("families") or []),
        note="Committed money, master agreements' registered amounts and payments are different questions: never added.",
        chart=("bar", "key", charted))
    return _with_artifacts("\n".join(out), table)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_product_family(family: str, agency: Optional[str] = None, limit: int = 10) -> str:
    """
    One licensed publisher (e.g. Microsoft, Salesforce, Esri): what the City
    committed and PAID for it, and what each AGENCY paid, including through citywide
    master agreements (orders an agency places under a master another agency holds,
    credited to the ordering agency from Checkbook), and what is up for renewal
    (its contracts expiring before 2030). Use it for "how much does <agency> spend
    on <product>?" and "how much is committed on <product> contracts up for renewal?".

    Args:
        family: the publisher's name or its slug (get_product_families lists slugs)
        agency: optional agency name or org id: that agency's payments alone
        limit: agencies to list when no agency is given (default 10)
    """
    lic_family = await _ds_resolve_family(family)
    if isinstance(lic_family, str):
        return lic_family
    slug, d = lic_family
    m = (d.get("summary") or {}).get("money") or {}
    fy = m.get("last_fy") or ""
    out = [f"**{d.get('family')}** (all City agencies): {_ds_m(m.get('committed'))} committed on its contracts; "
           f"{_ds_m(m.get('authorized_limit'))} registered amount on {m.get('masters', 0)} master agreements "
           f"(not spending, never added)",
           f"- City paid, FY{fy}: {_ds_m(m.get('paid_last_fy'))}; {_ds_paid_split(m)}"]
    # "Up for renewal" is the family's contracts expiring before 2030, not its all-time
    # committed: DeepSeek gave SurveyMonkey's $738,974 for $519,055 (2026-10-11 eval, X05).
    row = next((f for f in ((await _ds_get("/oce/licenses") or {}).get("families") or [])
                if f.get("slug") == slug), None)
    if row is not None:
        exp = (f"- Up for renewal (expiring before 2030): {row.get('expiring', 0):,} of its "
               f"{row.get('contracts', 0):,} contracts, {_ds_m(row.get('expiring_committed'))} committed")
        if row.get("expiring_masters"):
            exp += (f", plus {_ds_m(row.get('expiring_ceiling'))} registered amount on "
                    f"{row.get('expiring_masters'):,} master agreements (never added)")
        out.append(exp + " (get_renewal_queue lists them with their end dates)")
    if m.get("paid_complete") is False:
        out.append(f"- ⚠ Payments are not fully traced: {m.get('masters_partial', 0)} master agreements partly and "
                   f"{m.get('masters_missing', 0)} not at all; {_ds_m(m.get('paid_gap'))} of master payments "
                   f"not attributed to an order")
    rows = d.get("agency_paid")
    if rows is None:
        out.append("- Agency payments are still loading; try again shortly.")
    elif agency:
        hits = []
        orgs = await _ds_resolve_org(agency) or []      # unavailable: the spelling match below still runs
        ids = {oid for oid, _ in orgs}
        hits = [r for r in rows if r.get("org_id") in ids] if ids else []
        if not hits:
            t = agency.strip().lower()
            hits = [r for r in rows if t in (r.get("agency") or "").lower()
                    or any(t in (sp or "").lower() for sp in r.get("spellings") or [])]
        if not hits:
            out.append(f"- {agency}: no payments recorded for {d.get('family')}, on its own contracts or "
                       f"through master agreements. That is not a finding that it pays nothing: an order "
                       f"Checkbook does not link to a master cannot be credited.")
        for r in hits[:3]:
            out.append(_ds_agency_paid(r, fy))
    else:
        hits = []
        out.append(f"\n**Paid by agency, all years** ({len(rows)} agencies; orders under masters credited "
                   f"to the agency that placed them):")
        for r in rows[:max(1, min(limit, 40))]:
            out.append(_ds_agency_paid(r, fy))
    # ⭐ The AI-coding assessment per product line (owner ruling 2), each with its
    # provenance word: AI (the classifier's, unreviewed) or Reviewed. test_assessment_units.py.
    for ac in d.get("ai_coding") or []:
        mark = "Reviewed" if ac.get("tier") == "curated" else "AI, not reviewed"
        where = ac.get("product_line") or d.get("family")
        how = {"build-fresh": "build fresh", "customise-open-source": "customise an open-source base"}.get(
            ac.get("kind") or "", "")
        out.append(f"- AI-coding opportunity, {where} [{mark}]: {ac.get('verdict')}"
                   + (f" ({how}{': ' + ac['oss_base'] if ac.get('oss_base') else ''})" if how else "")
                   + (f". {ac.get('scope_notes')}" if ac.get("scope_notes") else ""))
    out.append(f"\nSource: {DS_SITE}/products/{slug}")
    table = None
    if rows:
        # Every agency the lookup returned (the asked one, if any, marked): the same
        # payload the text quotes from, as rows.
        marked = {id(r) for r in hits[:3]}
        table = _art_table(
            f"product_family_{slug}", f"{d.get('family')}: paid by agency",
            [("agency", "Agency", "link", "tab_url"), ("paid", "Paid, all years", "money"),
             ("paid_orders", "Through master agreements", "money"), ("paid_own", "On its own contracts", "money"),
             ("paid_last_fy", f"Paid, FY{fy}", "money"), ("paid_last_fy_orders", f"FY{fy} through masters", "money"),
             ("contracts", "Contracts", "number"), ("orders", "Orders", "number")],
            [{**r, "tab_url": _ds_tab_url(r["org_id"], r.get("agency") or "") if r.get("org_id") else "",
              "_highlight": id(r) in marked} for r in rows],
            tiles=[(f"City paid, FY{fy}", m.get("paid_last_fy"), "money"),
                   ("Committed on its contracts", m.get("committed"), "money"),
                   ("Registered amount (master agreements)", m.get("authorized_limit"), "money")],
            source_url=f"{DS_SITE}/products/{slug}",
            note="Orders placed under a master agreement are credited to the agency that placed them. "
                 "A master agreement's registered amount is not spending and is never added.",
            chart=("bar", "agency", "paid"))
    return _with_artifacts("\n".join(out), table, _family_year_table(d, slug, m))


def _family_year_table(d: dict, slug: str, m: dict):
    """What the City paid for one publisher in each full fiscal year: the api's
    `spend_by_year`, as the publisher page's Spend-per-year chart draws it, with that
    page's caveats in the note."""
    sby = d.get("spend_by_year") or {}
    years = sby.get("years") or []
    if not years:
        return None
    rows = [{"label": y.get("label") or f"FY{y.get('fy')}", "paid": y.get("paid"), "own": y.get("own"),
             "orders": y.get("orders")} for y in years]
    note = "Paid in Checkbook by City fiscal year (July to June), on its own contracts and on the orders placed under its master agreements."
    if m.get("masters_fy_untraced"):
        note += (f" Orders under {m['masters_fy_untraced']} of its master agreements are not yet traced by year, "
                 "so these figures are low.")
    part = sby.get("partial") or {}
    if part.get("fy"):
        note += f" FY{part['fy']} is in progress and not shown: {_ds_m(part.get('paid'))} so far."
    if sby.get("since"):
        note += f" Orders under master agreements are traced from FY{sby['since']}."
    return _art_table(
        f"product_family_{slug}_by_year", f"{d.get('family')}: paid by fiscal year",
        [("label", "Fiscal year", "text"), ("paid", "Paid", "money"), ("own", "On its own contracts", "money"),
         ("orders", "Through master agreements", "money")],
        rows, source_url=f"{DS_SITE}/products/{slug}", note=note, chart=("column", "label", "paid"))


async def _ds_resolve_family(family: str):
    """(slug, payload) for a publisher named or slugged; or a message to return."""
    term = (family or "").strip()
    if not term:
        return "Name a publisher (get_product_families lists them)."
    d = await _ds_get(f"/oce/licenses/family/{urllib.parse.quote(slugify(term), safe='')}")
    if d and d.get("available") is not False and d.get("family"):
        return slugify(term), d
    # A retired family slug answers moved_to (license_family_alias): follow it once.
    to = (d or {}).get("moved_to") or ""
    if to:
        d = await _ds_get(f"/oce/licenses/family/{urllib.parse.quote(to, safe='')}")
        if d and d.get("available") is not False and d.get("family"):
            return to, d
    lic = await _ds_get("/oce/licenses") or {}
    fams = [f for f in (lic.get("families") or []) if term.lower() in (f.get("key") or "").lower() and f.get("slug")]
    exact = [f for f in fams if (f.get("key") or "").lower() == term.lower()]
    pick = exact or fams
    if not pick:
        return f"No licensed publisher matches '{family}'. get_product_families lists them."
    if len(pick) > 1:
        return ("Several publishers match '" + family + "'; pass one slug:\n" +
                "\n".join(f"- {f.get('key')} ({f.get('slug')})" for f in pick[:15]))
    d = await _ds_get(f"/oce/licenses/family/{urllib.parse.quote(pick[0]['slug'], safe='')}")
    if not d or d.get("available") is False:
        return _ds_unavailable("publisher page")
    return pick[0]["slug"], d


def _ds_agency_paid(r: dict, fy) -> str:
    """One agency's payments for a publisher, both routes, the master-order part stated."""
    name = r.get("agency") or "?"
    tab = f" | {_ds_tab_url(r['org_id'], name)}" if r.get("org_id") else ""
    return (f"- {name}: paid {_ds_m(r.get('paid'))} all years ({_ds_m(r.get('paid_orders'))} through orders "
            f"under master agreements, {_ds_m(r.get('paid_own'))} on its own contracts); FY{fy}: "
            f"{_ds_m(r.get('paid_last_fy'))} ({_ds_m(r.get('paid_last_fy_orders'))} through master agreements); "
            f"{r.get('contracts', 0)} contracts, {r.get('orders', 0)} orders{tab}")


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_open_source_alternatives(limit: int = 20) -> str:
    """
    Licensed products with a hand-reviewed open-source alternative, ordered by
    how much is up for renewal before 2030. Each alternative carries its
    confidence and the number of other governments known to run it; a partial
    match is recorded to be assessed, not proposed as a drop-in replacement.
    """
    lic = await _ds_get("/oce/licenses")
    oss = (lic or {}).get("oss") or {}
    if not oss:
        return _ds_unavailable("open-source page")
    t = oss.get("curated_total") or {}
    out = [f"**Reviewed open-source alternatives**: {t.get('families', 0)} publishers, "
           f"{t.get('contracts', 0)} contracts; expiring before 2030 {_ds_m(t.get('expiring_committed'))} committed "
           f"plus {_ds_m(t.get('expiring_ceiling'))} registered amount on {t.get('expiring_masters', 0)} master agreements\n"]
    rs = oss.get("reviewed_strong") or {}
    if rs.get("families"):
        out.insert(1, f"**Licence spending with a close open-source match** (reviewed alternatives rated strong, "
                      f"all years): {_ds_m(rs.get('value'))} committed across {rs.get('families')} publishers, "
                      f"{rs.get('contracts', 0)} contracts. Automatic catalogue matches are not reviewed and not counted.\n")
    cat = (lic or {}).get("catalogue") or {}
    if cat.get("entries"):
        out.append(f"Catalogue checked against: govoss.cat, {cat['entries']:,} entries (generated {cat.get('generated_at')})\n")
    for r in (oss.get("curated") or [])[:max(1, min(limit, 50))]:
        # ⭐ At its unit (owner ruling 5): the product line it is about, when the publisher
        # has several; the publisher alone when it has one.
        line = f" ({r.get('product_line')} product line)" if r.get("product_line") else ""
        out.append(f"- **{r.get('family')}**{line} -> {r.get('candidate')} ({r.get('licence')}), confidence "
                   f"{r.get('confidence')}, {r.get('gov_adopters')} government adopters | expiring "
                   f"{_ds_m(r.get('expiring_committed'))} committed, soonest end {r.get('soonest_end')}\n"
                   f"  {r.get('why') or ''} {r.get('url') or ''}".rstrip())
    out.append(f"\nSource: {DS_SITE}/products  (each product's own page names its reviewed alternatives)")
    shown = (oss.get("curated") or [])[:max(1, min(limit, 50))]
    table = _art_table(
        "open_source_alternatives", "Reviewed open-source alternatives",
        [("family", "Publisher", "text"), ("product_line", "Product line", "text"),
         ("candidate", "Open-source alternative", "text"),
         ("licence", "Licence", "text"), ("confidence", "Confidence", "text"),
         ("gov_adopters", "Government adopters", "number"), ("expiring_committed", "Expiring committed", "money"),
         ("soonest_end", "Soonest end", "date")],
        shown, total=len(oss.get("curated") or []), source_url=f"{DS_SITE}/products",
        tiles=[("Publishers reviewed", t.get("families"), "number"),
               ("Expiring before 2030, committed", t.get("expiring_committed"), "money"),
               ("Plus registered amount (master agreements)", t.get("expiring_ceiling"), "money")],
        note="Hand-reviewed alternatives. A partial match is recorded to be assessed, not proposed as a drop-in replacement.",
        chart=("bar", "family", "expiring_committed"))
    return _with_artifacts("\n".join(out), table)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_master_agreements(vendor: Optional[str] = None, sort: str = "limit", limit: int = 15,
                                master: Optional[str] = None) -> str:
    """
    Master agreements: parent contracts agencies buy against. Their figure is an
    REGISTERED AMOUNT (the amount registered for it; for a requirements contract, an estimate of need, not a cap), never spend; purchases are
    filed under separate order ids, which Checkbook links back to each master.

    Args:
        vendor: Vendor name contains (optional). Each agreement then says what was
            paid through the orders placed under it, where those are traced.
        sort: "limit" (largest running registered amounts by vendor, default) or "soonest"
            (running agreements ending first)
        limit: Rows (default 15, max 50)
        master: One master agreement's id (e.g. MA1-858-20211200826): the orders
            agencies placed under it, each agency's and the paid total, beside its
            registered amount and Checkbook's own spent-to-date.
    """
    if master:
        return await _one_master(master, max(1, min(limit, 50)))
    ma = await _ds_get("/oce/digital-reform/masters")
    if not ma:
        return _ds_unavailable("Agreements page")
    n = max(1, min(limit, 50))
    act = ma.get("active") or {}
    cbk = ma.get("checkbook") or {}
    # ⚠ The technology universe (the Agreements page), NOT every City master: it said
    # "citywide", and a vendor outside it (FJC Security: 3 masters, $1,734.9M) read
    # "0 agreements, $0" (2026-10-09). A vendor's own masters: get_vendor_profile.
    out = [f"**Technology master agreements** (Databook's Digital Services Agreements page; other City "
           f"masters are not counted here): {ma.get('count', 0):,}, {_ds_m(ma.get('total_ceiling'))} of registered "
           f"amounts (not spend); {act.get('count', 0):,} still running ({_ds_m(act.get('ceiling'))}). "
           f"Checkbook NYC reports {_ds_m(cbk.get('spent_total'))} spent through {cbk.get('with_spending', 0):,} of them "
           f"(the sum of each one's orders; nothing is paid under a master's own id).\n"]
    table = None
    ma_tiles = [("Master agreements", ma.get("count"), "number"),
                ("Registered amounts, all", ma.get("total_ceiling"), "money"),
                ("Still running", act.get("count"), "number"),
                ("Running registered amounts", act.get("ceiling"), "money")]
    ma_note = "A registered amount is the amount registered for an agreement (for a requirements contract, an estimate of need, not a cap): not spending, never added to it."
    if vendor:
        v = vendor.lower()
        rows = [r for r in ma.get("rows") or [] if v in (r.get("vendor_name") or "").lower()]
        running = [r for r in rows if r.get("active")]
        if not rows:
            out.append(f"**{vendor}**: no technology master agreement on the Agreements page. That is not "
                       f"\"none\": a vendor's master agreements outside technology are on its profile "
                       f"(get_vendor_profile).")
        else:
            out.append(f"**{vendor}**: {len(rows)} technology agreements ({len(running)} running), running registered amounts "
                       f"{_ds_m(sum(float(r.get('ceiling') or 0) for r in running))} (not spend)")
        # ⚠ A partial name can match several companies: name each, so they are never read as one.
        names = sorted({r.get("vendor_name") or "" for r in rows} - {""})
        if len(names) > 1 or any(len(ids) > 1 for ids in (await _vendor_name_ids(names)).values()):
            ids_by_name = await _vendor_name_ids(names)
            out.append(f"The filter matched {len(names)} vendor name(s); different names are different "
                       f"companies unless shown otherwise:")
            for nm in names[:10]:
                url, note = _vendor_link_note(nm, ids_by_name)
                k = sum(1 for r in rows if r.get("vendor_name") == nm)
                out.append(f"  - {nm}: {k} agreements" + (f" | {url}" if url else "")
                           + (f" | ⚠ {note}" if note and "shared" in note else ""))
        shown = sorted(rows, key=lambda r: -float(r.get("ceiling") or 0))[:n]
        # What was paid through each one's ORDERS, where Checkbook links them (only the
        # technology-licence masters are traced): by supplier id, never by the name.
        traced, loaded = {}, False
        for ids in (await _vendor_name_ids(names)).values():
            if len(ids) != 1:      # a shared name has no supplier id to trace by
                continue
            mo = await _ds_get("/oce/licenses/master-orders", vendor_id=ids[0]) or {}
            loaded = loaded or bool(mo.get("paid_loaded"))
            traced.update({m["normalized_contract_id"]: m for m in mo.get("masters") or []})
        for r in shown:
            spent = _ma_spent_words(r)
            m = traced.get(_cid_key(r.get("contract_id")))
            orders = (_master_paid_words(m, loaded) if m else
                      "not tracked here (only technology-licence masters are traced)")
            out.append(f"- {r.get('contract_id') or r.get('ctr_id')}: {(r.get('title') or '')[:60]} | {r.get('agency')} | "
                       f"ends {r.get('end_date')} | registered amount {_ds_m(r.get('ceiling'))} | {spent} | "
                       f"through its orders: {orders}{' | running' if r.get('active') else ''} | {_ds_contract_url(r)}")
        table = _art_table(
            "master_agreements_vendor", f"Master agreements: {vendor}", _MA_COLUMNS,
            [_ma_row(r) for r in shown], tiles=ma_tiles, source_url=f"{DS_SITE}/agreements", note=ma_note,
            total=len(rows))
        pipe = [p for p in ((await _ds_get("/oce/digital-reform/all", expiring_limit=1, contract_limit=1,
                                           vendor_limit=1) or {}).get("pipeline") or {}).get("rows") or []
                if v in (p.get("vendor_name") or "").lower()]
        for p in pipe:
            out.append(f"- In approval (no contract id yet, not in any total): {p.get('contract_title')} | "
                       f"{p.get('status')} | registered amount {_ds_m(p.get('ceiling'))}")
    elif sort == "soonest":
        out.append("**Running agreements ending soonest:**")
        table = _art_table(
            "master_agreements_soonest", "Running master agreements ending soonest",
            _MA_COLUMNS[:2] + [("vendor_name", "Vendor", "text")] + _MA_COLUMNS[2:],
            [_ma_row(r) for r in (ma.get("soonest") or [])[:n]], tiles=ma_tiles,
            source_url=f"{DS_SITE}/agreements", note=ma_note)
        for r in (ma.get("soonest") or [])[:n]:
            out.append(f"- {r.get('contract_id') or r.get('ctr_id') or ''}: {(r.get('title') or '')[:70]} | "
                       f"{r.get('vendor_name')} | ends {r.get('end_date')} | "
                       f"registered amount {_ds_m(r.get('ceiling'))} | {_ma_spent_words(r)} | {_ds_contract_url(r)}")
    else:
        bv = ma.get("by_vendor_active") or []
        out.append(f"**Largest running registered amounts, by vendor** ({len(bv)} vendors hold a running agreement):")
        for r in bv[:n]:
            out.append(f"- {r.get('vendor_name')}: {r.get('agreements')} agreements, {_ds_m(r.get('ceiling'))} registered amount")
        table = _art_table(
            "master_agreements_by_vendor", "Largest running registered amounts, by vendor",
            [("vendor_name", "Vendor", "text"), ("agreements", "Agreements", "number"),
             ("ceiling", "Running registered amount", "money")],
            bv[:n], tiles=ma_tiles, source_url=f"{DS_SITE}/agreements", note=ma_note, total=len(bv),
            chart=("bar", "vendor_name", "ceiling"))
    out.append(f"\nSource: {DS_SITE}/agreements")
    return _with_artifacts("\n".join(out), table)


async def _one_master(master: str, n: int) -> str:
    """One master's orders (P2.4), from /oce/licenses/master-orders; a master outside
    the traced set is named from the Agreements page and said to be untracked."""
    key = _cid_key(master)
    mo = await _ds_get("/oce/licenses/master-orders", master=master, limit=n)
    if mo is None:
        return ("The order trace for master agreements is not available right now. What was paid through "
                "this agreement's orders is unknown, never $0. Try again shortly.")
    ms = mo.get("masters") or []
    if not ms:
        ma = await _ds_get("/oce/digital-reform/masters") or {}
        row = next((r for r in ma.get("rows") or [] if _cid_key(r.get("contract_id")) == key), None)
        head = (f"**{row.get('contract_id')}**: {row.get('title')} | {row.get('vendor_name')} | {row.get('agency')} | "
                f"ends {row.get('end_date')} | registered amount {_ds_m(row.get('ceiling'))} | {_ds_contract_url(row)}\n"
                if row else f"**{master}**\n")
        return (head + "Orders under this agreement: not tracked here. Databook traces the orders placed under "
                "the technology-licence master agreements the Products page shows; this one is not among them, "
                "so what agencies bought under it is unknown here, never $0. get_contract_details has its record.")
    m = ms[0]
    loaded = bool(mo.get("paid_loaded"))
    url = _master_url(m)
    out = [f"**{m.get('contract_id')}**: {m.get('title')} | {m.get('vendor_name')} | held by {m.get('agency')} | "
           f"{m.get('start_date')} to {m.get('end_date')}",
           f"Page: {url}", "",
           "**Money** (each kind stated apart; never add them):",
           f"- Registered amount: {_ds_m(m.get('authorized_limit'))}"
           + (" (Checkbook's figure: PASSPort lists $0)" if m.get("limit_source") == "checkbook" else "")
           + ". The amount registered for it (for a requirements contract, an estimate of need, not a cap): not money committed, not money paid.",
           f"- Paid through its orders: {_master_paid_words(m, loaded)}.",
           f"- Share of the registered amount paid through orders: {_share(m.get('paid_orders'), m.get('authorized_limit'))}"
           + (" (a floor: some orders are not traced yet)" if m.get("status") == "partial" else "")
           + (" (more was paid than the registered amount recorded here)"
              if float(m.get("paid_orders") or 0) > float(m.get("authorized_limit") or 0) > 0 else "")
           if loaded and m.get("status") != "untraced" and m.get("paid_orders") is not None else
           "- Share of the registered amount used: not known here.",
           ]
    if m.get("cb_spent") is not None:
        out.append(f"- Checkbook's own spent-to-date for the agreement: {_ds_m(m.get('cb_spent'))} (the figure the "
                   f"trace is reconciled against).")
    orders = m.get("orders") or []
    tot = int(m.get("orders_total") or 0)
    if orders and loaded:
        ags = m.get("by_agency") or []
        out.append(f"\n**Who bought under it** (all {_plural(tot, 'order')}, by the ordering agency as Checkbook "
                   f"names it; the payee may be a reseller):")
        for a in ags[:10]:
            out.append(f"- {a.get('agency') or 'agency not recorded'}: {_ds_m(a.get('paid'))} on "
                       f"{_plural(int(a.get('orders') or 0), 'order')} ({_share(a.get('paid'), m.get('paid_orders'))} "
                       f"of paid through orders)")
        if len(ags) > 10:
            rest = ags[10:]
            out.append(f"- {len(rest):,} other agencies: {_ds_m(sum(float(a.get('paid') or 0) for a in rest))} on "
                       f"{_plural(sum(int(a.get('orders') or 0) for a in rest), 'order')}")
        out.append(f"\n**Largest orders** ({min(10, len(orders))} of {tot:,}):")
        for o in orders[:10]:
            out.append(f"- {o.get('order_id')} | {o.get('agency') or 'agency not recorded'} | paid {_ds_m(o.get('paid'))}")
    out.append(f"\nSource: {url}")
    table = None
    if orders:
        table = _art_table(
            "master_orders", f"{m.get('contract_id')}: orders placed under it",
            [("order_id", "Order", "link", "master_url"), ("agency", "Ordering agency", "text"),
             ("paid", "Paid", "money")],
            [{**o, "master_url": url, "paid__text": None if loaded else "loading"} for o in orders],
            tiles=[("Registered amount", m.get("authorized_limit"), "money"),
                   ("Paid through orders", m.get("paid_orders") if loaded and m.get("status") != "untraced" else None, "money"),
                   ("Checkbook spent-to-date", m.get("cb_spent"), "money")],
            source_url=url, total=int(m.get("orders_total") or 0),
            note="Each order links to the agreement it was placed under (Checkbook's parent_contract_id); "
                 "orders have no page of their own here. Paid and the registered amount are never added.",
            chart=None)
    return _with_artifacts("\n".join(out), table)


# One master agreement as a table row: the tool's own words for what it lacks.
_MA_COLUMNS = [("contract_id", "Agreement", "link", "contract_url"), ("title", "Title", "text"),
               ("agency", "Agency", "text"), ("end_date", "Ends", "date"),
               ("ceiling", "Registered amount", "money"), ("spent", "Spent to date (Checkbook)", "money"),
               ("running", "Running", "text")]


def _ma_spent_words(r: dict) -> str:
    """The Agreements page's `spent` in words: Checkbook's own spent-to-date for the AGREEMENT
    (every master, since audit M1 read it from checkbook_master_spent), which already covers
    the orders placed under it: printed beside "through its orders" unlabelled, a reader added
    the two (P2.4)."""
    if r.get("spent") is None:
        return "Checkbook's spent-to-date for the agreement: not tracked here"
    return (f"Checkbook's own spent-to-date for the agreement: {_ds_m(r.get('spent'))} (the same purchases "
            f"as its orders: never add the two)")


def _ma_row(r: dict) -> dict:
    return {"contract_id": r.get("contract_id") or r.get("ctr_id"), "contract_url": _ds_contract_url(r),
            "title": r.get("title"), "vendor_name": r.get("vendor_name"), "agency": r.get("agency"),
            "end_date": r.get("end_date"), "ceiling": r.get("ceiling"), "spent": r.get("spent"),
            "spent__text": ("not tracked here" if r.get("spent") is None else
                            f"{_ds_m(r.get('spent'))} (Checkbook's total for the agreement)"),
            "running": "running" if r.get("active") else ("ended" if r.get("active") is False else "")}


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_data_purchases(limit: int = 10) -> str:
    """
    What the City buys as DATA or content (subscriptions, imagery, reference
    data) and, separately, the tools it buys to work with data. The two overlap
    and are never added together.
    """
    d = await _ds_get("/oce/licenses/data")
    if not d:
        return _ds_unavailable("Data page")
    c, t, ov = d.get("content") or {}, d.get("tools") or {}, d.get("overlap") or {}
    m = c.get("money") or {}
    out = [f"**Bought as data or content**: {_ds_m(c.get('value'))} committed, {c.get('contracts', 0)} contracts, "
           f"{c.get('families', 0)} products, {c.get('agencies', 0)} agencies"
           + (f"; not included: {_ds_m(m.get('authorized_limit'))} registered amount on {m.get('masters', 0)} master agreements"
              if m.get('authorized_limit') else ""),
           f"**Bought as tools for data work**: {_ds_m(t.get('tool_value'))} committed, {t.get('tool_contracts', 0)} contracts",
           f"**Counted by both** (do not add the two): {_ds_m(ov.get('value'))} on {ov.get('contracts', 0)} contracts",
           "", "**Largest data products:**"]
    products = sorted(c.get("rows") or [], key=lambda r: -float(r.get("value") or 0))
    table = _art_table(
        "data_purchases", "Largest data products",
        [("key", "Product", "text"), ("value", "Committed", "money"), ("contracts", "Contracts", "number"),
         ("agencies", "Agencies", "number")],
        products[:max(1, min(limit, 50))],
        tiles=[("Bought as data or content", c.get("value"), "money"),
               ("Bought as tools for data work", t.get("tool_value"), "money"),
               ("Counted by both", ov.get("value"), "money")],
        source_url=f"{DS_SITE}/data", total=len(products),
        note="Data bought as content and tools bought for data work overlap: the two are never added.",
        chart=("bar", "key", "value"))
    for r in products[:max(1, min(limit, 50))]:
        out.append(f"- {r.get('key')}: {_ds_m(r.get('value'))} ({r.get('contracts', 0)} contracts, "
                   f"{r.get('agencies', 0)} agencies)")
    out.append("\n**By kind of data:**")
    for k in c.get("by_kind") or []:
        out.append(f"- {k.get('label') or k.get('key')}: {_ds_m(k.get('value'))}")
    out.append("\n**Tools, by function** (data part / tool part):")
    for r in t.get("rows") or []:
        out.append(_ds_data_split(r))
    out.append(f"\nSource: {DS_SITE}/data")
    return _with_artifacts("\n".join(out), table)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_technology_vendors(query_text: Optional[str] = None, limit: int = 15) -> str:
    """
    Vendors holding NYC technology contracts, largest COMMITTED value first (master-agreement
    registered amounts are reported beside it, never added or ranked on), with
    the publishers each resells, and how vendors mostly get their business
    (procurement route, counted by vendors, not dollars).

    Counts cover only contracts classified as technology, not a vendor's whole
    book of City business (get_vendor_profile has that).
    """
    d = await _ds_get("/oce/digital-reform/all", vendor_limit=max(1, min(limit, 50)), vendor_q=query_text,
                      vendor_sort="amount", vendor_order="desc", expiring_limit=1, contract_limit=1)
    if not d:
        return _ds_unavailable("Vendors page")
    v = d.get("vendors") or {}
    out = [f"**Technology vendors**: {v.get('total', 0):,} match\n"]
    # As the text says it: no master agreement, no "registered amount" (not "$0").
    vrows = [{**r, "vendor_url": _ds_vendor_url(r.get("vendor_id")), "families": len(r.get("sells") or []) or None,
              "total_ceiling": r.get("total_ceiling") or None} for r in v.get("vendors") or []]
    table = _art_table(
        "technology_vendors", "Technology vendors" + (f": {query_text}" if query_text else ""),
        [("vendor_name", "Vendor", "link", "vendor_url"), ("contract_count", "Technology contracts", "number"),
         ("agencies", "Agencies", "number"), ("total_awarded", "Committed", "money"),
         ("total_ceiling", "Registered amount (master agreements)", "money"),
         ("ceiling_count", "Master agreements", "number"), ("families", "Publishers sold", "number")],
        vrows, tiles=[("Matching vendors", v.get("total"), "number")], source_url=f"{DS_SITE}/vendors",
        total=v.get("total"),
        note="Committed money and master agreements' registered amounts are shown apart, never added. "
             "Counts cover technology contracts only.", chart=("bar", "vendor_name", "total_awarded"))
    for r in v.get("vendors") or []:
        sells = r.get("sells") or []
        out.append(f"- {r.get('vendor_name')} (id {r.get('vendor_id')}): {r.get('contract_count')} technology "
                   f"contracts, {r.get('agencies')} agencies, committed {_ds_m(r.get('total_awarded'))}"
                   + (f" (plus {_ds_m(r.get('total_ceiling'))} registered amount on {r.get('ceiling_count')} master "
                      f"agreements: registered, not money, never added)" if r.get('total_ceiling') else "")
                   + (f"; sells {len(sells)} publishers" if sells else "")
                   + (f" | Vendor page: {_ds_vendor_url(r.get('vendor_id'))}" if r.get('vendor_id') else ""))
    items = (d.get("vendor_methods") or {}).get("items") or []
    if items and not query_text:
        out.append("\n**How vendors mostly get in** (each vendor once, under its largest route by committed value):")
        for m in items[:6]:
            lim = f" + {_ds_m(m.get('ceiling'))} registered amount, not added" if m.get('ceiling') else ""
            out.append(f"- {m.get('method')}: {m.get('vendors')} vendors ({_ds_m(m.get('value'))} committed{lim})")
    out.append(f"\nSource: {DS_SITE}/vendors")
    return _with_artifacts("\n".join(out), table)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_web_estate_host(host: str) -> str:
    """
    One public City web host from the independent web-estate audit: what it is
    seen running (on evidence that it loads) versus only allowed or mentioned,
    and its accessibility checks. Server software, versions and security headers
    are deliberately NOT published.

    Args:
        host: e.g. "a866-dcwpbp.nyc.gov"
    """
    h = (host or "").strip().lower().removeprefix("https://").removeprefix("http://").split("/")[0]
    if not h:
        return 'Give a host name, e.g. "a866-dcwpbp.nyc.gov".'
    d = await _ds_get(f"/oce/digital-reform/web-estate/host/{urllib.parse.quote(h, safe='')}")
    # ⚠ None is an unreadable call: only the endpoint's own `found: false` says a host
    # is not in the audit (review 2026-11-14 M13).
    if d is None:
        return _ds_unavailable(f"web-estate audit (and so whether '{h}' is in it)")
    if not d.get("found"):
        return f"'{h}' is not in the web-estate audit."
    r, org = d.get("host") or {}, d.get("org") or {}
    strong = ("runtime", "header", "form-action", "tag-src")
    best = {}
    for c in d.get("components") or []:
        if c.get("evidence") == "link-only":
            continue
        cur = best.get(c["component"])
        if cur is None or (c["evidence"] in strong and cur not in strong):
            best[c["component"]] = c["evidence"]
    running = sorted(k for k, v in best.items() if v in strong)
    weak = sorted(k for k, v in best.items() if v not in strong)
    # The site's NAME (webestate.site_name at load), never the raw <title>: for a host
    # that refused the scanner the title is the refusal ("Access Denied").
    src_note = {"curated": " (name: Databook's reviewed list of site names)",
                "archive": f" (name as on the Internet Archive's capture of {r.get('name_captured')})",
                "browser": " (name seen in a real browser; the scanner was refused)"}
    out = [f"**{h}**: {r.get('name') or 'no site name found'}{src_note.get(r.get('name_source'), '')}",
           f"- Organization: {org.get('name') or 'not attributed'} | kind {r.get('host_kind')} | state {r.get('page_kind')} "
           f"| scanned {(d.get('scan') or {}).get('scanned')}",
           f"- Seen running: {', '.join(running) or 'nothing on publishable evidence'}",
           f"- Allowed or mentioned, not seen loading: {', '.join(weak) or 'none'}",
           "- Server software, versions and security headers are not published (restricted)."]
    src = f"{_ds_tab_url(org['id'], org.get('name'))}/estate/{h}" if org.get("id") else ""
    if src:
        out.append(f"\nSource: {src}")
    table = _art_table(
        "web_estate_host", f"{h}: software",
        [("component", "Software", "text"), ("seen", "Seen", "text")],
        [{"component": k, "seen": "running (seen loading)"} for k in running]
        + [{"component": k, "seen": "allowed or mentioned, not seen loading"} for k in weak],
        source_url=src, note="From an independent passive audit. Server software, versions and security headers are not published.")
    return _with_artifacts("\n".join(out), table)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_call_center_lens() -> str:
    """
    Where the technology boundary falls across phone-delivered City services:
    buying the channel (the contact centre) counts as technology; buying the
    care or help delivered through it does not. The outside half is never part
    of any technology total.
    """
    d = await _ds_get("/oce/digital-reform/call-centers")
    if not d:
        return _ds_unavailable("call-centre lens")
    ins, outs = d.get("inside") or {}, d.get("outside") or {}
    out = [f"**Phone-delivered services**: counted as technology {_ds_m(ins.get('value'))} ({ins.get('contracts', 0)} "
           f"contracts); not counted {_ds_m(outs.get('value'))} ({outs.get('contracts', 0)} contracts, not technology "
           f"spending and in no total)\n", "**What the contract buys** (counted / not counted):"]
    for k in d.get("kinds") or []:
        out.append(f"- {k.get('label')}: {_ds_m(k.get('inside_value'))} / {_ds_m(k.get('outside_value'))}")
    out.append("\n**Programs on both sides of the boundary:**")
    for p in d.get("straddling") or []:
        out.append(f"- {p.get('program')}: {p.get('contracts')} contracts, {p.get('inside_contracts')} counted as "
                   f"technology and {p.get('outside_contracts')} not")
    out.append(f"\nSource: {DS_SITE}/call-centers")
    return "\n".join(out)


# ============================================================================
# Procurement - Solicitation Tools
# ============================================================================

@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def search_solicitations(
    query_text: Optional[str] = None,
    agency: Optional[str] = None,
    status: Optional[str] = None,
    limit: int = 20
) -> str:
    """
    Search NYC procurement solicitations (RFPs, bids).

    A solicitation's status is not an award: "Responses Received" means bids are in.
    For what an agency is ABOUT TO AWARD, search_notices with section "Public Comment on
    Contract Awards"; for what it awarded, get_solicitation_details (its resulting contract).
    
    Args:
        query_text: Search in procurement name (optional)
        agency: Filter by agency name (partial match)
        status: Filter by status (e.g., "Open", "Closed")
        limit: Maximum results (default 20, max 50)
    
    Returns:
        List of matching solicitations
    """
    limit = max(1, min(int(limit or 1), 50))  # limit=0 read as "none found" (review 2026-11-14 L18)
    
    conditions = []
    params = []
    param_idx = 1
    
    if query_text:
        conditions.append(f""""Procurement Name" ILIKE ${param_idx}""")
        params.append(f"%{query_text}%")
        param_idx += 1
    
    if agency:
        # Same PASSPort vocabulary as contracts — measured: the unresolved set is
        # the SAME eleven strings in both tables.
        _cond, _prm, param_idx = await _passport_agency_condition(
            agency, param_idx, '"Agency"', table="solicitations", stored_col='"Agency"')
        conditions.append(_cond)
        params.extend(_prm)
    
    if status:
        conditions.append(f""""RFx Status" ILIKE ${param_idx}""")
        params.append(f"%{status}%")
        param_idx += 1
    
    where_clause = "WHERE " + " AND ".join(conditions) if conditions else ""
    params.append(limit)
    
    rows = await query(
        f"""
        SELECT *
        FROM solicitations
        {where_clause}
        ORDER BY {solicitationscope.sql_date('"Release Date"')} DESC NULLS LAST, "EPIN"
        LIMIT ${param_idx}
        """,
        *params
    )
    
    if not rows:
        return "No solicitations found matching the criteria"
    
    # Cross-reference with CROL to find City Record notice links
    epins = [r.get('EPIN', '') for r in rows if r.get('EPIN')]
    crol_map = {}
    if epins:
        epin_conditions = []
        epin_params = []
        for i, epin in enumerate(epins):
            epin_conditions.append(f'"ShortTitle" ILIKE ${i + 1}')
            epin_params.append(f"%{epin}%")
        
        crol_rows = await query(
            f"""
            SELECT "RequestID", "ShortTitle"
            FROM crol
            WHERE {" OR ".join(epin_conditions)}
            ORDER BY start_date_parsed DESC
            """,
            *epin_params
        )
        
        for cr in crol_rows:
            title = cr.get('ShortTitle', '')
            for epin in epins:
                if epin in title and epin not in crol_map:
                    crol_map[epin] = cr['RequestID']
    
    results = [f"**{_found(len(rows), limit, 'solicitation(s)')}:**\n"]
    for r in rows:
        epin = r.get('EPIN', '')
        ids = f"epin={epin}"
        if r.get('RFP-ID'):
            ids += f", rfp_id={r['RFP-ID']}"
        if r.get('BPM-ID'):
            ids += f", bpm_id={r['BPM-ID']}"
        if r.get('wegov-org-id'):
            ids += f", agency_id={r['wegov-org-id']}"
        
        databook_url = f"https://databook.nyc/procurement/solicitation/{epin}" if epin else "N/A"
        crol_request_id = crol_map.get(epin) if epin else None
        crol_url = f"https://a856-cityrecord.nyc.gov/RequestDetail/{crol_request_id}" if crol_request_id else "N/A"
        
        pname = r.get('Procurement Name', 'Unknown')
        results.append(
            f"- **{pname[:50]}...**\n"
            f"  IDs: [{ids}]\n"
            f"  Agency: {r.get('Agency', 'N/A')} | Status: {r.get('RFx Status', 'N/A')}\n"
            f"  Due: {r.get('Due Date', 'N/A')} | Method: {r.get('Procurement Method', 'N/A')}\n"
            f"  📊 Databook URL: {databook_url}\n"
            f"  📄 City Record: {crol_url}"
        )
    
    return "\n".join(results)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_solicitation_details(epin: str) -> str:
    """
    Get detailed information for a specific solicitation.
    
    Args:
        epin: The solicitation EPIN
    
    Returns:
        Full solicitation details with related contracts
    """
    solicitation = await query_one(
        """SELECT * FROM solicitations WHERE "EPIN" = $1""",
        epin
    )
    
    if not solicitation:
        return f"Solicitation with EPIN '{epin}' not found"
    
    # Check for resulting contracts: one per contract, amendments merged
    # (modules/contractgrain), at current value, masters labelled.
    contracts = await query(
        f"""
        SELECT c.contract_id, c.contract_title, c.vendor_name, c.status,
               {contractgrain.VALUE} AS value,
               {contractkind.sql_is_master('c.contract_id')} AS is_master,
               NOT ({contractgrain.REGISTERED.replace('contract_id', 'c.contract_id')}) AS in_approval
        FROM ({contractgrain.current_sql()}) c
        WHERE {solicitationlink.contracts_where("$1", "c")}
        ORDER BY value DESC NULLS LAST
        LIMIT 10
        """,
        (solicitation.get('EPIN', '') or epin).strip()
    )
    
    details = f"""
**Solicitation: {solicitation.get('EPIN', 'N/A')}**

**{solicitation.get('Procurement Name', 'Untitled')}**

**Details:**
- Agency: {solicitation.get('Agency', 'N/A')}
- Status: {solicitation.get('RFx Status', 'N/A')}
- Procurement Method: {solicitation.get('Procurement Method', 'N/A')}
- Industry: {solicitation.get('Industry', 'N/A')}
- Main Commodity: {solicitation.get('Main Commodity', 'N/A')}

**Timeline:**
- Release Date: {solicitation.get('Release Date', 'N/A')}
- Due Date: {solicitation.get('Due Date', 'N/A')}

**Databook IDs (for joining records):**
- EPIN: {solicitation.get('EPIN', 'N/A')}
- RFP ID: {solicitation.get('RFP-ID', 'N/A')}
- BPM ID: {solicitation.get('BPM-ID', 'N/A')}
- Agency ID: {solicitation.get('wegov-org-id', 'N/A')}
"""
    
    if not contracts:
        # Say it: silence read as "unknown", and DeepSeek answered "has DHS hired anyone for
        # its snow-removal RFI?" with the PREVIOUS snow-removal contract (2026-10-11 eval, B27).
        details += ("\n**Resulting contract:** none on record that names this solicitation (as of the "
                    "last PASSPort load; one may have been made since). A contract for similar work, "
                    "even with the same agency, is not this solicitation's result unless it is listed here.\n")
    if contracts:
        details += "\n**Resulting Contracts:**\n"
        for c in contracts:
            kind = (", in approval: not yet registered, not committed" if c['in_approval']
                    else ", master agreement: registered amount" if c['is_master'] else "")
            details += (f"- {c['contract_id'] or 'not yet registered'}: {(c['vendor_name'] or '')[:30]} "
                        f"({format_currency(c.get('value'))}{kind}) - {c['status']}\n")
    
    return details.strip()


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_open_solicitations(limit: int = 20) -> str:
    """
    Get solicitations that are open or about to open: released with a due date that
    has not passed (listed first, soonest due), then planned ones released in the last
    90 days (a planned due date is only PASSPort's plan).

    Args:
        limit: Maximum results (default 20, max 50)

    Returns:
        One row per solicitation (EPIN) with its status and due date, with Databook and
        City Record links
    """
    limit = max(1, min(int(limit or 1), 50))  # limit=0 read as "none found" (review 2026-11-14 L18)
    # ⚠ The ONE definition of "upcoming" (modules/solicitationscope, shared with the
    # Workspace's upcoming solicitations). This tool used its own: status ILIKE
    # '%open%' OR '%active%', and PASSPort has neither status (Released, Planned,
    # Responses Received, Selections Made, Closed), so it ALWAYS answered "none"
    # while 96 released solicitations were due ahead (measured 2026-10-09). It also
    # sorted the M/D/YYYY due date as text.
    today = datetime.now(ZoneInfo("America/New_York")).date()
    found = await query(
        f"SELECT * FROM ({solicitationscope.UPCOMING_SQL}) x "
        # Released (open for responses) first, soonest due; then Planned, whose due date
        # is only PASSPort's plan and is often already past.
        "ORDER BY (x.status = 'Released') DESC, x.due_date ASC NULLS LAST, "
        "x.release_date DESC NULLS LAST, x.epin LIMIT $2",
        today, limit,
    )
    rows = [{"EPIN": r.get("epin"), "Procurement Name": r.get("name"), "Agency": r.get("agency"),
             "Procurement Method": r.get("method"), "Due Date": r.get("due_text"),
             "RFx Status": r.get("status")} for r in found]

    if not rows:
        return "No solicitation is released with a due date ahead, nor planned in the last 90 days."
    
    # Cross-reference with CROL to find City Record notice links
    epins = [r.get('EPIN', '') for r in rows if r.get('EPIN')]
    crol_map = {}
    if epins:
        # Build OR conditions to search CROL for notices mentioning any EPIN
        epin_conditions = []
        epin_params = []
        for i, epin in enumerate(epins):
            epin_conditions.append(f'"ShortTitle" ILIKE ${i + 1}')
            epin_params.append(f"%{epin}%")
        
        crol_rows = await query(
            f"""
            SELECT "RequestID", "ShortTitle"
            FROM crol
            WHERE {" OR ".join(epin_conditions)}
            ORDER BY start_date_parsed DESC
            """,
            *epin_params
        )
        
        # Map each EPIN to its CROL RequestID
        for cr in crol_rows:
            title = cr.get('ShortTitle', '')
            for epin in epins:
                if epin in title and epin not in crol_map:
                    crol_map[epin] = cr['RequestID']
    
    results = [f"**Open and upcoming solicitations ({len(rows)} shown, soonest due first; "
               f"Released = out for responses, Planned = announced, not yet released):**\n"]
    for r in rows:
        epin = r.get('EPIN', '')
        databook_url = f"https://databook.nyc/procurement/solicitation/{epin}" if epin else "N/A"
        crol_request_id = crol_map.get(epin) if epin else None
        crol_url = f"https://a856-cityrecord.nyc.gov/RequestDetail/{crol_request_id}" if crol_request_id else "N/A"
        
        pname = r.get('Procurement Name', 'Unknown')
        results.append(
            f"- **{pname[:50]}...**\n"
            f"  Agency: {r.get('Agency', 'N/A')} | Method: {r.get('Procurement Method', 'N/A')}\n"
            f"  Due: {r.get('Due Date', 'N/A')} | Status: {r.get('RFx Status', 'N/A')}\n"
            f"  📊 Databook URL: {databook_url}\n"
            f"  📄 City Record: {crol_url}"
        )
    
    return "\n".join(results)


# ============================================================================
# NYC Jobs Tools
# ============================================================================
#
# ⚠⚠ `nycjobs` HAS ONE ROW PER LISTING, NOT PER POSTING. The portal lists most postings
# twice, once Internal and once External, under one Job ID (measured 2026-10-12: 2,697
# rows, 1,390 Job IDs; 1,279 IDs listed both ways; a reposted ID can carry 4 or 6 rows).
# Counting rows printed "Found 26 job postings" for OTI's 13. A posting is a Job ID.
# "Posting Date" is MM/DD/YYYY text and "Post Until" DD-MON-YYYY text: sort and compare
# them as parsed dates, never as strings (a text sort orders by month). 145 of the 1,390
# IDs were past every Post Until date and still listed: a closed posting is excluded
# unless asked for. The /jobs page folds its rows by the same rule
# (test_jobs_postings.py pins both).

_JOBS_SCOPE_NOTE = (
    "Scope: these are postings on the City's central careers portal (cityjobs.nyc.gov) only. "
    "Employers that run their own hiring systems, such as the Department of Education, CUNY, "
    "the Board of Elections and the City Council, do not post here, and some other offices "
    "post only some of their jobs here. So this is not a count of every City vacancy, and an "
    "agency with no postings here may simply hire elsewhere."
)

# Parsed dates. A value in another shape parses to NULL rather than raising.
_JOB_POSTED_SQL = (r"""to_date(substring("Posting Date" from '^\d{1,2}/\d{1,2}/\d{4}'), 'MM/DD/YYYY')""")
_JOB_UNTIL_SQL = (r"""CASE WHEN trim("Post Until") ~ '^\d{1,2}-[A-Za-z]{3}-\d{4}$' """
                  r"""THEN to_date(trim("Post Until"), 'DD-MON-YYYY') END""")


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def search_jobs(
    query_text: Optional[str] = None,
    agency: Optional[str] = None,
    category: Optional[str] = None,
    limit: int = 20,
    include_closed: bool = False
) -> str:
    """
    Search NYC government job postings on the City's central careers portal.

    Args:
        query_text: Search in job title or description (optional)
        agency: Filter by agency name (partial match)
        category: Filter by job category (e.g., "Engineering", "Legal")
        limit: Maximum results (default 20, max 50)
        include_closed: Also list postings whose Post Until date has passed (default: no)

    Returns:
        Postings counted once each by Job ID (the portal lists most of them twice,
        internally and externally), with posting date, Post Until date, number of
        positions and salary. Closed postings are excluded unless include_closed is set.

    ⚠ SCOPE — THIS IS ONE PORTAL, NOT ALL CITY HIRING. `nycjobs` is the City's
    central careers portal (cityjobs.nyc.gov), and it is a CURRENT snapshot, not a
    history. Employers that run their own hiring systems are absent: the
    Department of Education (teachnyc.net), CUNY, the Board of Elections and the
    City Council have no postings here, and some independently elected offices post only some
    jobs here (measured 2026-10-12: four District Attorneys and three Borough
    Presidents do post here). The output says so; repeat it when reporting a count.
    ⚠ Payroll tools are unaffected — `payrolldata` does cover those employers.
    """
    limit = max(1, min(limit, 50))

    conditions = []
    params = []
    param_idx = 1

    if query_text:
        conditions.append(f"""("Business Title" ILIKE ${param_idx} OR "Job Description" ILIKE ${param_idx})""")
        params.append(f"%{query_text}%")
        param_idx += 1

    if agency:
        # Normalizer-mapped table — resolve through wegov-org-id, not a seed.
        _cond, _prm, param_idx = await _org_mapped_agency_condition(agency, param_idx, '"Agency"')
        conditions.append(_cond)
        params.extend(_prm)

    if category:
        conditions.append(f""""Job Category" ILIKE ${param_idx}""")
        params.append(f"%{category}%")
        param_idx += 1

    where_clause = " AND ".join(conditions) if conditions else "1=1"

    # One row per Job ID. A reposted ID's latest dates win; it is open while any of its
    # listings is open, and a posting with no Post Until date is open (none published).
    sql = f"""
        WITH listing AS (
            SELECT "Job ID" AS job_id, "Agency" AS agency, "Business Title" AS title,
                   "Salary Range From" AS sal_from, "Salary Range To" AS sal_to,
                   "Salary Frequency" AS sal_freq, "Job Category" AS category,
                   "Career Level" AS career_level, "Posting Type" AS posting_type,
                   nullif(regexp_replace(coalesce("# Of Positions", ''), '[^0-9]', '', 'g'), '')::int AS positions,
                   {_JOB_POSTED_SQL} AS posted,
                   {_JOB_UNTIL_SQL} AS until,
                   nullif(trim(coalesce("Post Until", '')), '') IS NULL AS no_until
            FROM nycjobs
            WHERE {where_clause}
        ), posting AS (
            SELECT job_id, MAX(agency) AS agency, MAX(title) AS title,
                   MAX(sal_from) AS sal_from, MAX(sal_to) AS sal_to, MAX(sal_freq) AS sal_freq,
                   MAX(category) AS category, MAX(career_level) AS career_level,
                   string_agg(DISTINCT posting_type, ' and ') AS posting_types,
                   COUNT(*) AS listings, MAX(positions) AS positions,
                   MAX(posted) AS posted, MAX(until) AS until, bool_or(no_until) AS no_until,
                   (bool_or(no_until) OR MAX(until) >= CURRENT_DATE) AS is_open
            FROM listing
            GROUP BY job_id
        ), counted AS (
            SELECT p.*,
                   COUNT(*) FILTER (WHERE is_open OR ${param_idx}) OVER () AS postings,
                   COUNT(*) FILTER (WHERE NOT is_open) OVER () AS closed,
                   SUM(listings) FILTER (WHERE is_open OR ${param_idx}) OVER () AS listing_rows,
                   SUM(positions) FILTER (WHERE is_open OR ${param_idx}) OVER () AS openings,
                   CURRENT_DATE AS as_of
            FROM posting p
        )
        SELECT * FROM counted
        WHERE is_open OR ${param_idx}
        ORDER BY posted DESC NULLS LAST, job_id DESC
        LIMIT ${param_idx + 1}
    """
    params.extend([bool(include_closed), limit])

    rows = await query(sql, *params)

    if not rows:
        what = "postings" if include_closed else "open postings"
        return (f"No {what} on the City's central careers portal match your criteria.\n\n"
                f"{_JOBS_SCOPE_NOTE}")

    first = rows[0]
    as_of = first.get('as_of')
    as_of_s = as_of.isoformat() if hasattr(as_of, 'isoformat') else str(as_of)
    postings = int(first.get('postings') or 0)
    closed = int(first.get('closed') or 0)
    openings = first.get('openings')
    head = (f"**{postings:,} job posting{'s' if postings != 1 else ''}** match "
            f"({'open or closed' if include_closed else f'open as of {as_of_s}'})")
    if openings:
        head += f", for {int(openings):,} positions (the postings' # Of Positions)"
    results = [
        head + ".",
        f"Each posting is counted once by Job ID; the portal lists most postings twice, "
        f"internally and externally ({int(first.get('listing_rows') or 0):,} listings).",
    ]
    if not include_closed:
        results.append(
            f"{closed:,} matching posting{'s' if closed != 1 else ''} past {'their' if closed != 1 else 'its'} "
            f"Post Until date {'are' if closed != 1 else 'is'} excluded; pass include_closed=true to list them."
            if closed else "No matching posting is past its Post Until date.")
    results += ["", _JOBS_SCOPE_NOTE, "",
                f"Showing {len(rows)} of {postings:,}, newest posting first:", ""]

    def _d(v):
        return v.isoformat() if hasattr(v, 'isoformat') else (str(v) if v else None)

    for r in rows:
        salary_low = format_currency(r.get('sal_from'))
        salary_high = format_currency(r.get('sal_to'))
        posted = _d(r.get('posted')) or "posting date not published"
        if r.get('until'):
            until = f"Post Until {_d(r['until'])}" + ("" if r.get('is_open') else " (closed)")
        else:
            until = "no Post Until date published"
        pos = r.get('positions')
        pos_s = f" · {int(pos):,} position{'s' if int(pos) != 1 else ''}" if pos else ""
        listed = (r.get('posting_types') or '').lower()
        results.append(
            f"- **{r['title']}** [ID: {r['job_id']}]\n"
            f"  Agency: {r['agency']}\n"
            f"  Posted {posted} · {until}{pos_s} · listed {listed or 'type not stated'}\n"
            f"  Salary: {salary_low} - {salary_high} ({r.get('sal_freq') or 'frequency not stated'})\n"
            f"  Category: {r.get('category') or 'not stated'} | Level: {r.get('career_level') or 'not stated'}"
        )

    return "\n".join(results)


def _job_text(text, cap: int, url: str) -> str:
    """A posting's text field, whole up to `cap` characters; past that, cut and SAID so."""
    t = (text or "").strip()
    if not t:
        return "Not stated in the posting."
    if len(t) <= cap:
        return t
    return (t[:cap].rstrip() + "…\n\n"
            f"[Cut at {cap:,} of {len(t):,} characters. Full posting: {url}]")


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_job_details(job_id: str) -> str:
    """
    Get detailed information for a specific job posting on the City's central careers portal.

    Says whether the posting is open today (by its Post Until date), how it is listed
    (internally, externally or both: one Job ID), and links the posting. Long text is
    cut only past several thousand characters, and the output says so.

    Args:
        job_id: The job ID (e.g., "784250" from search_jobs)
    """
    # ⚠ One posting can be several rows (Internal and External listings, reposts), so
    # read them all: the newest listing's fields are shown, and the posting is open while
    # any listing is (no Post Until published = open), as in search_jobs.
    rows = await query(
        f"""
        SELECT *, {_JOB_POSTED_SQL} AS _posted, {_JOB_UNTIL_SQL} AS _until,
               nullif(trim(coalesce("Post Until", '')), '') IS NULL AS _no_until,
               CURRENT_DATE AS _today
        FROM nycjobs WHERE "Job ID" = $1
        ORDER BY _posted DESC NULLS LAST, "Posting Type"
        """,
        str(job_id).strip()
    )

    if not rows:
        return f"Job posting {job_id} not found on the City's central careers portal."

    row = rows[0]
    jid = str(row['Job ID']).strip()
    url = f"https://cityjobs.nyc.gov/jobs?q={jid}"

    def _d(v):
        return v.isoformat() if hasattr(v, 'isoformat') else (str(v) if v else None)

    today = _d(row.get('_today'))
    untils = [r['_until'] for r in rows if r.get('_until')]
    if any(r.get('_no_until') for r in rows):
        status = f"**Open** as of {today}: no Post Until date is published."
    elif untils and max(untils) >= row['_today']:
        status = f"**Open** as of {today}: Post Until {_d(max(untils))}."
    elif untils:
        status = f"**Closed** as of {today}: its Post Until date, {_d(max(untils))}, has passed."
    else:
        status = (f"Open or closed is unknown as of {today}: the Post Until date "
                  f"'{row.get('Post Until')}' could not be read.")

    types = sorted({(r.get('Posting Type') or '').strip() for r in rows} - {''})
    listed = (f"Listed {len(rows)} times on the portal under this one Job ID "
              f"({' and '.join(types) or 'type not stated'})" if len(rows) > 1
              else f"Listed once ({types[0] if types else 'type not stated'})")
    if len({(_d(r.get('_posted')), _d(r.get('_until'))) for r in rows}) > 1:
        listed += "; the listings carry different dates, and the newest is shown"
    listed += "."

    lo, hi = _rate_value(row.get('Salary Range From')), _rate_value(row.get('Salary Range To'))
    freq = (row.get('Salary Frequency') or '').strip() or 'frequency not stated'
    if lo is None and hi is None:
        salary = "No salary range published in the posting."
    else:
        salary = (f"**{format_currency(lo) if lo else 'not stated'} - "
                  f"{format_currency(hi) if hi else 'not stated'}** ({freq}, as the posting states)")
    code = (row.get('Title Code No') or '').strip()
    title_link = f" {SITE}/t/{code}" if code else ""

    return f"""# {row['Business Title']}

**Agency:** {row['Agency']}
**Job ID:** {jid}
**Status:** {status}
**Posting Date:** {_d(row.get('_posted')) or row.get('Posting Date') or 'not published'}
**Post Until:** {_d(row.get('_until')) or row.get('Post Until') or 'not published'}
**Listing:** {listed}
**Posting:** {url}

## Position Details
- **Civil Service Title:** {row.get('Civil Service Title') or 'N/A'}
- **Title Code:** {code or 'N/A'}{title_link}
- **Job Category:** {row.get('Job Category') or 'N/A'}
- **Career Level:** {row.get('Career Level') or 'N/A'}
- **Full/Part Time:** {row.get('Full-Time/Part-Time indicator') or 'N/A'}
- **# Of Positions:** {row.get('# Of Positions') or 'not stated'}
- **Work Location:** {row.get('Work Location') or 'N/A'}

## Salary
{salary}

## Job Description
{_job_text(row.get('Job Description'), 6000, url)}

## Minimum Qualifications
{_job_text(row.get('Minimum Qual Requirements'), 3000, url)}

## Preferred Skills
{_job_text(row.get('Preferred Skills'), 2000, url)}

## How to Apply
{_job_text(row.get('To Apply'), 2000, url)}

## Residency Requirement
{_job_text(row.get('Residency Requirement'), 2000, url)}

Source: Jobs NYC Postings (NYC Open Data kpav-sd4t), the City's central careers portal.
"""


# ============================================================================
# Payroll/Salary Tools
# ============================================================================
#
# Both tools read `payrolldata`, NYC Open Data's Citywide Payroll Data (Fiscal Year),
# k397-673e. ⚠⚠ THREE TRAPS, each measured on DSNY FY2025 (2026-10-12) and each
# shipped before this rewrite:
#  1. "Fiscal Year" is TEXT. An int parameter crashed every year-scoped call
#     ("invalid input for query argument $3: 2024 (expected str, got int)"), and the
#     MCP layer coerces a string argument to int first, so no caller could pass one.
#  2. "Base Salary" is a RATE in the unit of "Pay Basis": per Annum, per Day, per Hour,
#     Prorated Annual. One average over all of them read $77,664 for DSNY; the
#     per-Annum staff average $86,886, and the $15.91 "minimum" was an hourly rate.
#     A rate is also not what was paid: the payroll's #1 by rate was paid less in the
#     year than a per-Day welder who could never rank. Rank by Regular Gross Paid.
#  3. A row is a payroll RECORD, not a person: one person can hold several records at
#     one agency (2,806 people, 5,654 records citywide in FY2025, mostly DOE), and a
#     year's records include people who left (DSNY: 1,197 CEASED of 11,144).
# The source carries no employee id, so a person is counted by name + agency start
# date at each agency; someone paid by two agencies counts once at each.

_PAYROLL_SOURCE = "Citywide Payroll Data (Fiscal Year), NYC Open Data k397-673e"

# Pay-basis order and the unit each base rate is in. A basis the source adds later
# is still printed, with its own name as the unit.
_PAY_BASIS_UNITS = {
    'per Annum': 'per year',
    'Prorated Annual': 'per year (prorated annual)',
    'per Day': 'per day',
    'per Hour': 'per hour',
}

# ⚠ Some records filed with Pay Basis "per Hour" carry a rate no hourly title is paid:
# FY2025 had 848 "per Hour" records over $1,000, all DOE Custodian Engineers at $79,778
# to $190,941 "an hour"; the highest rate under it was $585.01 (Civil Service Commission
# chair), nothing between (NYC Open Data k397-673e, measured 2026-12-04). They are annual salaries filed as
# hourly. The data is left as published; the tools set them aside from every hourly
# figure and say how many. One constant, `test_mcp_pay_tools.py`.
_MAX_HOURLY_RATE = 1000

_HOURLY_RATE_NOTE = (f"over ${_MAX_HOURLY_RATE:,} an hour, which no hourly title is paid: "
                     "they look like annual rates filed as hourly")


def _hourly_rate_implausible_sql(rate_sql: str) -> str:
    """SQL predicate: a "per Hour" record whose rate is over _MAX_HOURLY_RATE."""
    return (f"(lower(trim(\"Pay Basis\")) = 'per hour' AND {rate_sql} > {int(_MAX_HOURLY_RATE)})")


def _hourly_rate_implausible(basis, rate) -> bool:
    if str(basis or '').strip().lower() != 'per hour':
        return False
    try:
        return float(rate) > _MAX_HOURLY_RATE
    except (TypeError, ValueError):
        return False


# The person key: what makes two payroll records the same person at one agency.
_PAYROLL_PERSON_KEY = ('concat_ws(\'|\', "Agency Name", "First Name", "Mid Init", '
                       '"Last Name", "Agency Start Date")')


def _fy_span(fy) -> str:
    """'FY2025 (July 1, 2024 to June 30, 2025)': the City's fiscal year, as dates."""
    try:
        y = int(str(fy).strip())
    except (TypeError, ValueError):
        return f"FY{fy}"
    return f"FY{y} (July 1, {y - 1} to June 30, {y})"


def _payroll_year_condition(fiscal_year, param_idx):
    """The fiscal-year predicate. "Fiscal Year" is text: compare as text, pass a str."""
    if fiscal_year is not None and str(fiscal_year).strip():
        y = str(fiscal_year).strip()
        if not y.isdigit():
            raise ValueError(f"fiscal_year must be a year such as 2025, not {fiscal_year!r}")
        return f'"Fiscal Year"::text = ${param_idx}', [y], param_idx + 1
    return '"Fiscal Year"::text = (SELECT MAX("Fiscal Year"::text) FROM payrolldata)', [], param_idx


async def _payroll_years_held() -> str:
    """The fiscal years Databook's copy holds, for a reply that found none."""
    rows = await query('SELECT MIN("Fiscal Year"::text) AS lo, MAX("Fiscal Year"::text) AS hi FROM payrolldata')
    if rows and rows[0].get('hi'):
        return f"Databook's copy of the payroll holds FY{rows[0]['lo']} to FY{rows[0]['hi']}."
    return "Databook's copy of the payroll could not be read."


def _money_or_absent(v) -> str:
    """A summed source field, or "not published" when no record carries it (never $0)."""
    return format_currency(v) if v is not None else "not published"


def _filters_text(agency, title):
    parts = []
    if agency:
        parts.append(f'agency matching "{agency}"')
    if title:
        parts.append(f'title matching "{title}"')
    return ("; " + ", ".join(parts)) if parts else " (all agencies)"


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_salary_stats(
    agency: Optional[str] = None,
    title: Optional[str] = None,
    fiscal_year: Optional[int] = None
) -> str:
    """
    Pay statistics for NYC government employees, from the City's payroll (no names).

    Args:
        agency: Filter by agency name (partial match, optional)
        title: Filter by job title (partial match, optional)
        fiscal_year: City fiscal year, July 1 to June 30 (e.g. 2025 = July 2024 to
            June 2025). Defaults to the latest year in the payroll.

    Returns:
        People paid in the year (and how many were still active on June 30), the base
        rate per pay basis (annual, daily and hourly rates are never averaged
        together), and the year's Regular Gross Paid, Total OT Paid and Total Other Pay.

    ⚠ Source: NYC Open Data's Citywide Payroll (Fiscal Year), the same source as the
    site's Payroll page (Finances) and each agency's Workforce tab since 2026-10-27.
    Checkbook NYC's payroll is NOT used: it files uniformed overtime under other pay.
    """
    conditions = []
    params = []
    param_idx = 1

    if agency:
        # Normalizer-mapped table — resolve through wegov-org-id, not a seed.
        _cond, _prm, param_idx = await _org_mapped_agency_condition(agency, param_idx, '"Agency Name"')
        conditions.append(_cond)
        params.extend(_prm)

    if title:
        conditions.append(f""""Title Description" ILIKE ${param_idx}""")
        params.append(f"%{title}%")
        param_idx += 1

    try:
        _cond, _prm, param_idx = _payroll_year_condition(fiscal_year, param_idx)
    except ValueError as e:
        return str(e)
    conditions.append(_cond)
    params.extend(_prm)

    where_clause = " AND ".join(conditions)
    rate = _num('"Base Salary"')
    # A "per Hour" rate over _MAX_HOURLY_RATE is an annual rate filed as hourly: kept out of
    # every rate figure, counted, and said (_MAX_HOURLY_RATE).
    implausible = _hourly_rate_implausible_sql(rate)
    rated = f"{rate} > 0 AND NOT {implausible}"

    # GROUPING SETS: one row per pay basis plus the all-bases row (basis_all = 1), so
    # the people counts are DISTINCT within each, never a sum of per-basis counts.
    sql = f"""
        SELECT
            "Pay Basis" AS basis,
            GROUPING("Pay Basis") AS basis_all,
            COUNT(*) AS records,
            COUNT(DISTINCT {_PAYROLL_PERSON_KEY}) AS people,
            COUNT(DISTINCT {_PAYROLL_PERSON_KEY}) FILTER (
                WHERE upper(trim("Leave Status as of June 30")) = 'ACTIVE') AS people_active,
            COUNT(DISTINCT {_PAYROLL_PERSON_KEY}) FILTER (
                WHERE upper(trim("Leave Status as of June 30")) = 'CEASED') AS people_ceased,
            COUNT(*) FILTER (WHERE {rated}) AS rated_records,
            COUNT(*) FILTER (WHERE {implausible}) AS hourly_set_aside,
            AVG({rate}) FILTER (WHERE {rated}) AS avg_rate,
            MIN({rate}) FILTER (WHERE {rated}) AS min_rate,
            MAX({rate}) FILTER (WHERE {rated}) AS max_rate,
            SUM({_num('"Regular Gross Paid"')}) AS regular_gross,
            SUM({_num('"Total OT Paid"')}) AS ot_paid,
            SUM({_num('"Total Other Pay"')}) AS other_pay,
            MAX("Fiscal Year"::text) AS fiscal_year
        FROM payrolldata
        WHERE {where_clause}
        GROUP BY GROUPING SETS (("Pay Basis"), ())
    """

    rows = await query(sql, *params)
    total = next((r for r in rows if r.get('basis_all') == 1), None)

    if not total or not total.get('records'):
        year = f"FY{str(fiscal_year).strip()}" if fiscal_year else "the latest fiscal year"
        return (f"No payroll records for {year}{_filters_text(agency, title)}. "
                f"{await _payroll_years_held()}")

    fy = total['fiscal_year']
    people = int(total['people'] or 0)
    active = int(total['people_active'] or 0)
    ceased = int(total['people_ceased'] or 0)
    other_status = people - active - ceased

    out = [
        f"# Payroll, {_fy_span(fy)}{_filters_text(agency, title)}",
        "",
        f"Source: {_PAYROLL_SOURCE}. Rates and amounts are as the City publishes them.",
        "",
        f"**People paid in {_fy_span(fy)}: {people:,}** "
        f"({int(total['records']):,} payroll records). The payroll has no employee ID, so a "
        f"person is counted by name and agency start date at each agency; someone paid by "
        f"two agencies counts at each.",
        f"- Active on June 30, {fy}: {active:,}",
        f"- Left during the year (status CEASED): {ceased:,}",
    ]
    if other_status > 0:
        out.append(f"- On leave or another status on June 30, {fy}: {other_status:,}")

    out += [
        "",
        "## Base rate, by pay basis",
        "A base rate is a rate in the unit of its pay basis (per year, day or hour), not "
        "what was paid; rates of different bases are never averaged together.",
        "",
        "| Pay basis | People | Average base rate | Lowest to highest |",
        "|---|---:|---:|---:|",
    ]
    order = list(_PAY_BASIS_UNITS)
    by_basis = sorted((r for r in rows if r.get('basis_all') != 1),
                      key=lambda r: (order.index(r['basis']) if r.get('basis') in order else len(order),
                                     str(r.get('basis'))))
    for r in by_basis:
        basis = r.get('basis') or 'pay basis not stated'
        unit = _PAY_BASIS_UNITS.get(r.get('basis'), basis)
        if r.get('rated_records'):
            avg = f"{format_currency(r['avg_rate'])} {unit}"
            rng = f"{format_currency(r['min_rate'])} to {format_currency(r['max_rate'])} {unit}"
        elif r.get('hourly_set_aside'):
            # Every rate in this basis was over _MAX_HOURLY_RATE: published, but set aside.
            avg = rng = "rates set aside (see the note below)"
        else:
            avg = rng = "no base rate published"
        out.append(f"| {basis} | {int(r['people'] or 0):,} | {avg} | {rng} |")
    set_aside = sum(int(r.get('hourly_set_aside') or 0) for r in by_basis)
    if set_aside:
        out += ["",
                f"Note: {set_aside:,} \"per Hour\" payroll record{'s' if set_aside != 1 else ''} "
                f"left out of the hourly rates above: {'their rates are' if set_aside != 1 else 'its rate is'} "
                f"{_HOURLY_RATE_NOTE}. The City's data is shown unchanged; the people are still counted."]

    out += [
        "",
        f"## Paid in {_fy_span(fy)}, all pay bases (source fields, each stated apart)",
        f"- Regular Gross Paid: {_money_or_absent(total['regular_gross'])}",
        f"- Total OT Paid: {_money_or_absent(total['ot_paid'])}",
        f"- Total Other Pay (lump sums, retroactive pay and other): {_money_or_absent(total['other_pay'])}",
        "",
        "Source: NYC Open Data's Citywide Payroll, the same source as Databook's Payroll page "
        "and the agency Workforce tabs. Checkbook NYC's payroll is not used: it files "
        "uniformed overtime under other pay, so its overtime figure reads far lower.",
    ]
    return "\n".join(out)


# ── Workforce and provisionals (handoff 2026-10-19 §7 A7) ───────────────────
# Both read tables built after load, never the raw sources: org_workforce_* by
# build_org_workforce (payroll, Civil List) and provisionals_by_title by
# build_provisionals (DCAS's quarterly report, uxsm-hzx3, its undated total rows
# dropped). test_mcp_workforce_tools.py.

def _n(v) -> str:
    return "—" if v is None else f"{int(v):,}"


def _usd(v) -> str:
    return "—" if v is None else f"${float(v):,.0f}"


async def _workforce_org(agency: str):
    """(org, others): the org an agency term or id names. Several orgs can match a
    term ("sanitation" names 6); the one with the most people paid in its newest
    fiscal year is chosen and the rest are returned so the answer can name them."""
    t = (agency or "").strip()
    if t.isdigit():
        ids = [int(t)]
    else:
        ids = await agencyalias.org_ids_for_term(lambda sql, prm: query(sql, *prm), t, logger) or []
    if not ids:
        return None, []
    rows = await query(
        "SELECT o.id, o.name, (SELECT f.people FROM org_workforce_fy f WHERE f.org_id = o.id::text "
        "ORDER BY f.fiscal_year DESC LIMIT 1) AS people FROM wegov_orgs o WHERE o.id = ANY($1::int[]) "
        "ORDER BY 3 DESC NULLS LAST, o.name", [int(i) for i in ids])
    if not rows:
        return None, []
    return rows[0], rows[1:]


# A year-over-year change in people paid is "large" from this share of the earlier year
# (and at least _JUMP_MIN people); it is "driven by" day- or hour-paid titles when they
# account for at least half of it, in the same direction.
_JUMP_SHARE, _JUMP_MIN = 0.10, 100


def _workforce_jump_notes(fy_rows: list, title_rows: list) -> list:
    """Notes for each pair of adjacent fiscal years whose people-paid change is large and
    mostly in titles paid by the day or hour (seasonal, part-time, per-session staff).

    A title counts as day- or hour-paid in a year when fewer than half its payroll records
    carry a per Annum base (annual_base_count / records, build_org_workforce's columns).
    Per-title counts are people distinct WITHIN a title, so "excluding those titles" is
    an approximation (someone in two titles counts in each) and says "about"."""
    people = {int(r['fiscal_year']): int(r['people']) for r in fy_rows
              if r.get('fiscal_year') is not None and r.get('people') is not None}
    titles: dict = {}
    for r in title_rows or ():
        if r.get('fiscal_year') is None or not r.get('title'):
            continue
        titles.setdefault(r['title'], {})[int(r['fiscal_year'])] = r

    def _hourly(r):
        rec = int(r.get('records') or 0)
        return rec > 0 and int(r.get('annual_base_count') or 0) < rec / 2

    notes = []
    years = sorted(people)
    for old, new in zip(years, years[1:]):
        if new != old + 1:
            continue
        delta = people[new] - people[old]
        if abs(delta) < max(_JUMP_MIN, _JUMP_SHARE * people[old]):
            continue
        moved = []
        for t, by in titles.items():
            a, b = by.get(old), by.get(new)
            # Day- or hour-paid in whichever year it has more people (a title that appeared
            # is judged by its new year, one that vanished by its old one).
            lead = b if (b and (not a or int(b.get('people') or 0) >= int(a.get('people') or 0))) else a
            if not lead or not _hourly(lead):
                continue
            d = int((b or {}).get('people') or 0) - int((a or {}).get('people') or 0)
            if d:
                moved.append((t, d, int((a or {}).get('people') or 0), int((b or {}).get('people') or 0)))
        part = sum(d for _, d, _, _ in moved)
        if not part or (part > 0) != (delta > 0) or abs(part) < abs(delta) / 2:
            continue
        top = sorted((m for m in moved if (m[1] > 0) == (delta > 0)), key=lambda m: (-abs(m[1]), m[0]))[:3]
        named = "; ".join(f"{t.title()} {a:,} to {b:,}" for t, _, a, b in top)
        notes.append(
            f"⚠ FY{new}: people paid {'rose' if delta > 0 else 'fell'} by {abs(delta):,} "
            f"({abs(delta) / people[old]:.0%}) from FY{old}, and a net {abs(part):,} of that "
            f"{'rise' if delta > 0 else 'fall'} is in titles paid mostly by the day or hour (seasonal, "
            f"part-time or per-session work), led by {named}. Leaving those titles out, the change is about "
            f"{delta - part:+,} people. Starts and separations move with them.")
    return notes


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_agency_workforce(agency: str) -> str:
    """
    An agency's workforce: people paid, starts and separations by fiscal year, its
    most-held titles, the Civil List by calendar year, its provisional employees and
    its newest Local Law 18 demographics. The same figures as the org profile's
    Workforce tab (databook.nyc/o/{id}-{slug}/workforce).

    Args:
        agency: Agency name, acronym or org id (e.g. "Sanitation", "NYPD", "170010827").

    ⚠ Definitions: "people paid" counts a name plus agency start date in Citywide
    Payroll (it has no employee id); "started" means the AGENCY start date falls in
    the fiscal year, so a transfer counts; "left" is the payroll status Ceased on
    June 30. Local Law 18 withholds groups under five people: its counts are a floor.
    """
    org, others = await _workforce_org(agency)
    if not org:
        return f"No organization matches {agency!r}. Try its full name or org id (search_organizations)."
    oid = str(org["id"])
    fy = await query("SELECT fiscal_year, people, starts, ceased, gross, ot, other FROM org_workforce_fy "
                     "WHERE org_id = $1 ORDER BY fiscal_year DESC LIMIT 6", oid)
    titles = await query("SELECT fiscal_year, rank, title, people, median_annual_base, gross FROM org_workforce_titles "
                         "WHERE org_id = $1 ORDER BY rank LIMIT 10", oid)
    cl = await query("SELECT calendar_year, people FROM org_workforce_cl WHERE org_id = $1 "
                     "ORDER BY calendar_year DESC LIMIT 3", oid)
    lines = [f"# Workforce: {org['name']} (org {oid})", ""]
    if others:
        lines.append("Also matching: " + "; ".join(f"{o['name']} ({o['id']})" for o in others[:5])
                     + ". Pass an org id to choose one.\n")
    if fy:
        lines += ["## By fiscal year (Citywide Payroll)", "",
                  "| Fiscal year | People paid | Started | Left (Ceased) | Regular gross | Overtime |",
                  "|---|---:|---:|---:|---:|---:|"]
        lines += [f"| {_fy_span(r['fiscal_year'])} | {_n(r['people'])} | {_n(r['starts'])} | {_n(r['ceased'])} "
                  f"| {_usd(r['gross'])} | {_usd(r['ot'])} |" for r in fy]
        lines.append("")
        # A jump in people paid driven by seasonal or part-time titles (paid by the day or
        # hour) is said, never left to read as a change in the agency's staff (2026-12-02:
        # DSNY 11,144 -> 17,528 was 6,220 City Seasonal Aides). payroll_fy_title is the same
        # build's per-title rollup (build_org_workforce), never the payroll itself.
        years = [int(r['fiscal_year']) for r in fy if r.get('fiscal_year') is not None]
        if len(years) > 1:
            try:
                by_title = await query(
                    "SELECT fiscal_year, title, people, records, annual_base_count FROM payroll_fy_title "
                    "WHERE org_id = $1 AND fiscal_year BETWEEN $2 AND $3", oid, min(years), max(years))
            except asyncpg.exceptions.UndefinedTableError:
                by_title = []
            notes = _workforce_jump_notes(fy, by_title)
            if notes:
                lines += notes + [""]
    else:
        lines.append("No payroll records map to this organization.\n")
    if titles:
        lines += [f"## Most-held titles, FY{titles[0]['fiscal_year']}", "",
                  "| # | Title | People paid | Median annual base (per Annum records) | Regular gross |",
                  "|---:|---|---:|---:|---:|"]
        lines += [f"| {r['rank']} | {r['title']} | {_n(r['people'])} | "
                  f"{_usd(r['median_annual_base']) if r['median_annual_base'] is not None else 'paid by the day or hour'} "
                  f"| {_usd(r['gross'])} |" for r in titles]
        lines.append("")
    if cl:
        lines.append("Civil List (people in civil service titles, by calendar year): "
                     + ", ".join(f"{r['calendar_year']}: {_n(r['people'])}" for r in cl) + ".\n")
    prov = await query("SELECT report_date, sum(total) AS total, sum(pure_total) AS pure, sum(step_total) AS step, "
                       "sum(pure_25 + step_25) AS m25 FROM provisionals_by_title WHERE org_id = $1 "
                       "GROUP BY report_date ORDER BY report_date DESC LIMIT 1", oid)
    if prov:
        p = prov[0]
        lines.append(f"Provisional employees on {p['report_date']}: {_n(p['total'])} (pure {_n(p['pure'])}, "
                     f"step {_n(p['step'])}); {_n(p['m25'])} have served 25 months or more "
                     "(DCAS quarterly report on provisionals; get_provisionals for titles).\n")
    year = await query_one('SELECT max("Data Year") AS y FROM ll18payanddemo WHERE "wegov-org-id" = $1', oid)
    if year and year.get("y"):
        g = await query('SELECT "Gender" AS k, sum(CASE WHEN "Number of Employees" ~ \'^\\d+$\' '
                        'THEN "Number of Employees"::int END) AS n, count(*) FILTER (WHERE "Number of Employees" !~ \'^\\d+$\') AS withheld '
                        'FROM ll18payanddemo WHERE "wegov-org-id" = $1 AND "Data Year" = $2 GROUP BY 1 ORDER BY 2 DESC NULLS LAST',
                        oid, year["y"])
        lines.append(f"Local Law 18, {year['y']} (December 31 snapshot), counted people by gender: "
                     + ", ".join(f"{r['k']} {_n(r['n'])} ({_n(r['withheld'])} groups withheld)" for r in g)
                     + ". Groups under five people are published as \"<5\", so these counts are a floor.\n")
    lines.append(f"Page: https://databook.nyc/o/{oid}-{slugify(org['name'])}/workforce")
    return "\n".join(lines)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_provisionals(agency: Optional[str] = None, title: Optional[str] = None,
                           report_date: Optional[str] = None) -> str:
    """
    Provisional employees (appointed to a title without having passed its exam), from
    DCAS's Charter Mandated Quarterly Report on Provisionals (NYC Open Data uxsm-hzx3),
    by agency and title, for one quarterly report date (default: the newest).

    Args:
        agency: Agency name, acronym or org id (optional).
        title: Title code (e.g. "10251") or words in the title (optional).
        report_date: A report date, e.g. 2026-03-31 or March 31, 2026 (optional; the report is quarterly from 2008).

    Returns the total, pure and step provisionals, months served (0-9, 10-24, 25+)
    and the rows with the most. "Step" provisionals serve provisionally in a
    promotion title.
    """
    where, params = [], []
    who = ""
    if agency:
        org, _others = await _workforce_org(agency)
        if not org:
            return f"No organization matches {agency!r}."
        params.append(str(org["id"]))
        where.append(f"org_id = ${len(params)}")
        who = f" at {org['name']}"
    if title:
        t = title.strip()
        if re.fullmatch(r"[0-9A-Za-z]{4,5}", t) and any(c.isdigit() for c in t):
            params.append(t.upper().rjust(5, "0"))
            where.append(f"title_code = ${len(params)}")
        else:
            params.append(f"%{t}%")
            where.append(f"title_description ILIKE ${len(params)}")
        who += f" in titles matching {title!r}"
    if report_date:
        rd = datetext.order(report_date)        # any date the tools print, "March 31, 2026" included
        if not rd:
            return "report_date must be a date, e.g. `2026-03-31` or March 31, 2026."
        params.append(rd)
        where.append(f"report_date = ${len(params)}::text::date")
    else:
        where.append("report_date = (SELECT max(report_date) FROM provisionals_by_title)")
    cond = " AND ".join(where)
    tot = await query_one(
        "SELECT max(report_date) AS d, sum(total) AS total, sum(pure_total) AS pure, sum(step_total) AS step, "
        "sum(pure_0_9 + step_0_9) AS m0, sum(pure_10_24 + step_10_24) AS m10, sum(pure_25 + step_25) AS m25 "
        f"FROM provisionals_by_title WHERE {cond}", *params)
    if not tot or not tot.get("total"):
        return f"No provisional employees{who} on that report date."
    rows = await query(
        "SELECT agency_name, org_id, title_code, title_description, total, pure_25 + step_25 AS m25 "
        f"FROM provisionals_by_title WHERE {cond} ORDER BY total DESC, agency_name, title_code LIMIT 25", *params)
    lines = [f"# Provisional employees{who}, {tot['d']}", "",
             f"**{_n(tot['total'])}** (pure {_n(tot['pure'])}, step {_n(tot['step'])}). Months served: "
             f"0-9: {_n(tot['m0'])} · 10-24: {_n(tot['m10'])} · 25+: {_n(tot['m25'])}.", "",
             "| Agency | Title | Provisionals | 25+ months |", "|---|---|---:|---:|"]
    lines += [f"| {r['agency_name']} | {r['title_description']} ({r['title_code']}) | {_n(r['total'])} | {_n(r['m25'])} |"
              for r in rows]
    lines += ["", "Source: DCAS Charter Mandated Quarterly Report on Provisionals (NYC Open Data uxsm-hzx3), "
              "via Databook. A title's agencies: https://databook.nyc/t/{code}/provisionals"]
    return "\n".join(lines)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_top_salaries(
    agency: Optional[str] = None,
    fiscal_year: Optional[int] = None,
    limit: int = 20
) -> str:
    """
    NYC government employees ranked by what they were paid in a fiscal year.

    Args:
        agency: Filter by agency name (optional)
        fiscal_year: City fiscal year, July 1 to June 30 (defaults to the latest in the payroll)
        limit: Maximum results (default 20, max 50)

    Returns:
        One row per person per agency, ranked by Regular Gross Paid in the year, with
        Total OT Paid and the base rate (with its pay basis) stated apart, never added.
    """
    limit = max(1, min(limit, 50))

    conditions = []
    params = []
    param_idx = 1

    if agency:
        # Normalizer-mapped table — resolve through wegov-org-id, not a seed.
        _cond, _prm, param_idx = await _org_mapped_agency_condition(agency, param_idx, '"Agency Name"')
        conditions.append(_cond)
        params.extend(_prm)

    try:
        _cond, _prm, param_idx = _payroll_year_condition(fiscal_year, param_idx)
    except ValueError as e:
        return str(e)
    conditions.append(_cond)
    params.extend(_prm)

    where_clause = " AND ".join(conditions)

    # One row per person per agency: a person's records at one agency are summed
    # (Regular Gross Paid with Regular Gross Paid, OT with OT); the title, pay basis
    # and rate shown are those of their largest record.
    sql = f"""
        WITH r AS (
            SELECT "First Name" AS first_name, "Last Name" AS last_name,
                   {_PAYROLL_PERSON_KEY} AS person,
                   "Agency Name" AS agency_name, "Title Description" AS title,
                   "Pay Basis" AS basis, "Fiscal Year"::text AS fy,
                   {_num('"Base Salary"')} AS base_rate,
                   {_num('"Regular Gross Paid"')} AS regular_gross,
                   {_num('"Total OT Paid"')} AS ot_paid
            FROM payrolldata
            WHERE {where_clause}
        )
        SELECT MAX(first_name) AS first_name, MAX(last_name) AS last_name,
               MAX(agency_name) AS agency_name, MAX(fy) AS fy,
               COUNT(*) AS records,
               SUM(regular_gross) AS regular_gross,
               SUM(ot_paid) AS ot_paid,
               (array_agg(title ORDER BY regular_gross DESC NULLS LAST))[1] AS title,
               (array_agg(basis ORDER BY regular_gross DESC NULLS LAST))[1] AS basis,
               (array_agg(base_rate ORDER BY regular_gross DESC NULLS LAST))[1] AS base_rate
        FROM r
        GROUP BY person
        HAVING SUM(regular_gross) > 0
        ORDER BY SUM(regular_gross) DESC
        LIMIT ${param_idx}
    """
    params.append(limit)

    rows = await query(sql, *params)

    if not rows:
        year = f"FY{str(fiscal_year).strip()}" if fiscal_year else "the latest fiscal year"
        return (f"No payroll records for {year}{_filters_text(agency, None)}. "
                f"{await _payroll_years_held()}")

    fy = rows[0]['fy']
    results = [
        f"# Top {len(rows)} by Regular Gross Paid, {_fy_span(fy)}{_filters_text(agency, None)}",
        "",
        f"Source: {_PAYROLL_SOURCE}. Ranked by Regular Gross Paid, what the City paid in "
        f"regular pay in the fiscal year. Total OT Paid is shown apart and is not added in; "
        f"the base rate is a rate in its pay basis' unit, not what was paid. One row per "
        f"person per agency (a person's records at one agency are summed).",
        "",
    ]
    flagged = 0
    for i, r in enumerate(rows, 1):
        unit = _PAY_BASIS_UNITS.get(r.get('basis'), r.get('basis') or 'pay basis not stated')
        rate = (f"{format_currency(r['base_rate'])} {unit}"
                if r.get('base_rate') else "no base rate published")
        if _hourly_rate_implausible(r.get('basis'), r.get('base_rate')):
            flagged += 1
            rate += " as filed (likely an annual rate filed as hourly)"
        ot = (format_currency(r['ot_paid']) if r.get('ot_paid') is not None
              else "not published")
        records = int(r.get('records') or 1)
        rec_note = f" (summed over {records} payroll records)" if records > 1 else ""
        results.append(
            f"{i}. **{r['first_name']} {r['last_name']}**: Regular Gross Paid "
            f"{format_currency(r['regular_gross'])}{rec_note}\n"
            f"   {r['title']}, {r['agency_name']}\n"
            f"   Total OT Paid: {ot} · Base rate: {rate}"
        )
    if flagged:
        results += ["", f"Note: {flagged} base rate{'s' if flagged != 1 else ''} above "
                        f"{'are' if flagged != 1 else 'is'} filed \"per Hour\" but "
                        f"{_HOURLY_RATE_NOTE}. Shown as the City publishes them; the ranking "
                        f"is by Regular Gross Paid and is unaffected."]

    return "\n".join(results)


# ============================================================================
# City Facilities and Schools Tools
# ============================================================================
#
# ⚠⚠ TWO SOURCES, TWO JOBS. Until 2026-10-12 all four tools read the Facilities
# Database (`facilitydb`, DCP ji82-xba5), so `search_schools` listed after-school
# programs, day cares and pre-Ks as "schools" with no school code, status or year,
# and `get_school_stats` printed "Total: 6,050 education facilities" (after-school
# programs, proprietary schools and colleges included) where the /schools page says
# 1,843 open schools. The SCHOOL tools now read what the school pages read: Databook's
# school register (`school_register`, modules/schoolregister, since 2026-11-30: every
# school with a DOE Quality Report in the newest report year, placed on its building;
# it replaced the 2019-20 School Locations list) and the SCA enrollment report through
# `modules/schoolfigures` (newest snapshot by DATE, every figure dated, read for the
# school's BUILDING) — `test_mcp_schools_facilities.py`. Every other education facility
# stays with `search_facilities`, and the school tools say so.
#
# ⚠ "Found N" must never be the row limit: both search tools count their matches
# and print "N of M" when the list is cut (25 Manhattan firehouses by default,
# when there are 48).

_SCHOOLS = f"{schoolregister.TABLE} s"

# A school's borough is the first letter of its location code (K430 = Brooklyn).
_SCHOOL_BOROUGHS = {"M": "Manhattan", "X": "Bronx", "K": "Brooklyn", "Q": "Queens", "R": "Staten Island"}
_BOROUGH_LETTER = {
    "manhattan": "M", "new york": "M", "bronx": "X", "the bronx": "X", "brooklyn": "K",
    "kings": "K", "queens": "Q", "staten island": "R", "richmond": "R",
}

_SCHOOLS_SOURCE = ("Databook's school register: the schools in NYC DOE's School Quality Reports for {year} "
                   "(NYC Open Data dnpx-dfnc), placed on their buildings by DOE Building Space Usage (wavz-fkw8) "
                   "and DCP's Facilities Database (ji82-xba5)")
_ENROLLMENT_SOURCE = "SCA Enrollment, Capacity & Utilization report (NYC Open Data gkd7-3vk7)"
_FACILITIES_SOURCE = "NYC Facilities Database (Department of City Planning, NYC Open Data ji82-xba5)"

# Words that name an education facility that is not a school on the City's school list.
_NOT_ON_SCHOOL_LIST = ("after", "pre-k", "prek", "pre-kindergarten", "day care", "daycare", "child care",
                       "private", "non-public", "nonpublic", "parochial", "religious", "college",
                       "university", "proprietary", "ged", "head start", "early education")

# NYC's bounding box, generously. A geocode outside it is the source's "not located"
# (the Facilities Database writes 0,0 for those), never a place to print.
_NYC_LAT = (40.4, 41.0)
_NYC_LON = (-74.3, -73.6)


def _school_borough_letter(borough):
    """'Brooklyn' -> 'K'; '' -> None; an unknown name -> False (the caller says so)."""
    b = " ".join((borough or "").lower().split())
    if not b:
        return None
    return _BOROUGH_LETTER.get(b, False)


def _page_slug(name: str) -> str:
    """Laravel's Str::slug, which the site builds /s/{code}-{slug} with."""
    import unicodedata
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    s = s.replace("@", "-at-").replace("_", "-").lower()
    s = re.sub(r"[^a-z0-9\s-]", "", s)
    return re.sub(r"[\s-]+", "-", s).strip("-")


def _school_url(code: str, name: str) -> str:
    return f"{SITE}/s/{code}-{_page_slug(name)}"


def _nyc_coords(lat, lon):
    """'(40.7180, -74.0138)' for a real NYC geocode; '' for a missing or 0,0 one."""
    try:
        la, lo = float(lat), float(lon)
    except (TypeError, ValueError):
        return ""
    if not (_NYC_LAT[0] <= la <= _NYC_LAT[1] and _NYC_LON[0] <= lo <= _NYC_LON[1]):
        return ""
    return f"({la:.4f}, {lo:.4f})"


def _int_text(v) -> str:
    try:
        return f"{int(v):,}"
    except (TypeError, ValueError):
        return str(v)


async def _source_updated(table: str):
    """The date the PUBLISHER last updated `table` (Socrata rowsUpdatedAt, polled by the
    scheduler into dataset_registry) as 'YYYY-MM-DD', or None. Never the ingest date: a
    2019 list re-ingested yesterday is still a 2019 list."""
    try:
        r = await query_one(
            "SELECT last_source_updated_at FROM dataset_registry WHERE table_name = $1", table)
    except Exception as e:  # an absent registry costs the date only; the answer still stands
        logger.warning(f"[schools] source date for {table} unavailable: {exc_str(e)}")
        return None
    ts = (r or {}).get("last_source_updated_at")
    return ts.date().isoformat() if hasattr(ts, "date") else None


def _facility_filters(query_text, facility_type, borough):
    conditions, params = [], []
    if query_text:
        params.append(f"%{query_text}%")
        conditions.append(f"facname ILIKE ${len(params)}")
    if facility_type:
        params.append(f"%{facility_type}%")
        conditions.append(f"(factype ILIKE ${len(params)} OR facsubgrp ILIKE ${len(params)})")
    if borough:
        params.append(f"%{borough}%")
        conditions.append(f"boro ILIKE ${len(params)}")
    return (" AND ".join(conditions) if conditions else "TRUE"), params


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def search_facilities(
    query_text: Optional[str] = None,
    facility_type: Optional[str] = None,
    borough: Optional[str] = None,
    limit: int = 25
) -> str:
    """
    Search the NYC Facilities Database: every public and publicly funded site the
    City tracks (firehouses, libraries, parks, hospitals, day cares, pre-Ks,
    after-school programs, private schools, colleges, offices and more).
    For public schools on the City's school list (with school codes and
    enrollment), use search_schools.

    Args:
        query_text: Search facility name (optional)
        facility_type: Filter by type or subgroup (e.g., "Firehouse", "Public Library", "After-School")
        borough: Filter by borough (Manhattan, Brooklyn, Queens, Bronx, Staten Island)
        limit: Maximum rows listed (default 25, max 50); the total matching is always stated

    Returns:
        How many facilities match, and the first `limit` with addresses and operators
    """
    limit = max(1, min(int(limit or 25), 50))
    where, params = _facility_filters(query_text, facility_type, borough)

    total_row = await query_one(f"SELECT COUNT(*) AS n FROM facilitydb WHERE {where}", *params)
    total = int((total_row or {}).get("n") or 0)
    updated = await _source_updated("facilitydb")
    source = _FACILITIES_SOURCE + (f", updated at source {updated}" if updated else "")
    if not total:
        return f"No facilities found matching your criteria. Source: {source}."

    rows = await query(f"""
        SELECT uid, facname, address, boro, zipcode, facgroup, facsubgrp,
               factype, latitude, longitude, optype, opname
        FROM facilitydb
        WHERE {where}
        ORDER BY facname, uid
        LIMIT ${len(params) + 1}
    """, *params, limit)

    if len(rows) < total:
        head = (f"Found {total:,} facilities; listing the first {len(rows)} by name "
                f"(raise limit, up to 50, or narrow the search to see more):\n")
    else:
        head = f"Found {total:,} {'facility' if total == 1 else 'facilities'}:\n"
    results = [head, f"Source: {source}.\n"]
    unlocated = 0
    for r in rows:
        coords = _nyc_coords(r.get('latitude'), r.get('longitude'))
        if not coords:
            unlocated += 1
            coords = "(not located by the source)"
        operator = r.get('opname') or r.get('optype')
        results.append(
            f"- **{r['facname']}** [{r['factype']}]\n"
            f"  {r['address']}, {r['boro']} {r['zipcode']}\n"
            f"  Group: {r['facgroup']} > {r['facsubgrp']} {coords}"
            + (f"\n  Operator: {operator}" if operator else "")
        )
    if unlocated:
        results.append(f"\n{unlocated} listed facilit{'y has' if unlocated == 1 else 'ies have'} no map "
                       f"location in the source, so no coordinates are shown.")
    return "\n".join(results)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_facility_types(group: Optional[str] = None) -> str:
    """
    Count NYC facilities by kind, from the NYC Facilities Database.
    Without `group`: every facility group and subgroup, with counts and the total.
    With `group` (e.g. "Emergency Services", "Libraries", "Day Care"): every facility
    type in the matching group(s).

    Args:
        group: Optional facility group name (or part of one) to list its types

    Returns:
        Complete counts, grouped and ordered, with the total and the source's date
    """
    params = []
    where = "TRUE"
    if group:
        params.append(f"%{group}%")
        where = "facgroup ILIKE $1"
    level = "factype" if group else "NULL::text"
    rows = await query(f"""
        SELECT facgroup, facsubgrp, {level} AS factype, COUNT(*) AS count
        FROM facilitydb
        WHERE {where}
        GROUP BY facgroup, facsubgrp{', factype' if group else ''}
    """, *params)
    updated = await _source_updated("facilitydb")
    source = _FACILITIES_SOURCE + (f", updated at source {updated}" if updated else "")
    if not rows:
        return (f"No facility group matches '{group}'. Call get_facility_types() for every group. "
                f"Source: {source}." if group else f"The Facilities Database is empty. Source: {source}.")

    groups = {}
    for r in rows:
        g = (r.get('facgroup') or '(no group)').strip() or '(no group)'
        groups.setdefault(g, []).append(r)
    total = sum(int(r['count']) for r in rows)
    # Groups largest first; inside a group, largest first; ties by name. Each group once.
    ordered = sorted(groups.items(), key=lambda kv: (-sum(int(x['count']) for x in kv[1]), kv[0]))

    title = f"# NYC Facility Types: {group}" if group else "# NYC Facilities by Group and Subgroup"
    kinds = (f"{len(rows):,} facility types" if group else
             f"{len(groups):,} groups, {len(rows):,} subgroups")
    results = [title, "",
               f"**Total: {total:,} facilities** in {kinds}. Every {'type' if group else 'subgroup'} "
               f"is listed. Source: {source}.", ""]
    for g, items in ordered:
        g_total = sum(int(x['count']) for x in items)
        results.append(f"## {g} ({g_total:,})")
        for r in sorted(items, key=lambda x: (-int(x['count']), str(x.get('facsubgrp')), str(x.get('factype')))):
            label = f"{r['facsubgrp']} > {r['factype']}" if group else f"{r['facsubgrp']}"
            results.append(f"- {label}: {int(r['count']):,}")
        results.append("")
    if not group:
        results.append("For the facility types inside a group, call get_facility_types(group=\"<group name>\").")
    return "\n".join(results).rstrip()


def _school_filters(query_text, school_type, borough_letter, district):
    """WHERE clauses over `_SCHOOLS` (alias s), and their params."""
    conditions, params = [], []
    if query_text:
        q = query_text.strip()
        params.append(f"%{q}%")
        params.append(q.upper())
        conditions.append(f"(s.name ILIKE ${len(params) - 1} "
                          f"OR s.location_code = ${len(params)} OR s.dbn = ${len(params)})")
    if school_type:
        t = school_type.strip().lower()
        if "charter" in t:
            conditions.append("s.charter")
        elif t in ("doe", "district", "public", "district public", "doe public"):
            conditions.append("NOT s.charter")
        else:
            params.append(f"%{school_type.strip()}%")
            conditions.append(f"(s.level ILIKE ${len(params)} OR s.school_type ILIKE ${len(params)})")
    if borough_letter:
        params.append(borough_letter)
        conditions.append(f"left(s.location_code, 1) = ${len(params)}")
    if district:
        d = str(district).strip().lstrip("0") or "0"
        params.append(d)
        # 75, 79 and 84 are DBN districts (special education, alternative, charter); 1-32 geographic
        conditions.append(f"(s.geo_district = ${len(params)} OR s.district::text = ${len(params)})")
    return (" AND ".join(conditions) if conditions else "TRUE"), params


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def search_schools(
    query_text: Optional[str] = None,
    school_type: Optional[str] = None,
    borough: Optional[str] = None,
    district: Optional[str] = None,
    include_closed: bool = False,
    limit: int = 25
) -> str:
    """
    Search NYC public schools (DOE district schools and charter schools) in Databook's
    school register: the same list Databook's /schools pages use, every school with a
    DOE School Quality Report in the newest school year. Each result has its school
    code and DBN, level, address, its Databook page, and its building's newest enrollment
    with the date. Closed schools are not in the register. No current City source names
    principals or publishes grades per school. After-school programs, pre-Ks, day cares,
    private schools and colleges are NOT on this list: use search_facilities for those.

    Args:
        query_text: School name (or part of one), or a school code such as "K430" or DBN "13K430"
        school_type: "charter", "DOE", or a level such as "Elementary", "Middle", "High school",
            "K-8", "Secondary", "Transfer", "Special education", "Early childhood"
        borough: Manhattan, Brooklyn, Queens, Bronx, Staten Island
        district: School district number (geographic 1-32, or 75 special education, 79 alternative, 84 charter)
        include_closed: Kept for older callers; the register lists current schools only
        limit: Maximum rows listed (default 25, max 50); the total matching is always stated

    Returns:
        How many schools match, and the first `limit`, each with code, page link and dated enrollment
    """
    limit = max(1, min(int(limit or 25), 50))
    t = (school_type or "").strip().lower()
    if t and any(w in t for w in _NOT_ON_SCHOOL_LIST):
        return (f"\"{school_type}\" is not a kind of school on the City's public school list "
                f"(DOE district and charter schools). After-school programs, pre-K and day care, "
                f"private and religious schools, colleges and other education facilities are in the "
                f"NYC Facilities Database: call search_facilities(facility_type=\"{school_type}\").")
    letter = _school_borough_letter(borough)
    if letter is False:
        return (f"Unknown borough '{borough}'. Use Manhattan, Brooklyn, Queens, Bronx or Staten Island.")

    where, params = _school_filters(query_text, school_type, letter, district)
    counts = await query_one(f"""
        SELECT COUNT(*) AS n, max(s.report_year) AS report_year
        FROM {_SCHOOLS} WHERE {where}
    """, *params) or {}
    total = int(counts.get("n") or 0)
    if not counts.get("report_year"):
        counts = {**counts, **(await query_one(
            f"SELECT max(report_year) AS report_year FROM {schoolregister.TABLE}") or {})}
    year = schoolfigures.school_year(counts.get("report_year")) or "latest"
    source = _SCHOOLS_SOURCE.format(year=year)
    pointer = ("After-school programs, pre-K, day care, private schools and colleges are not on this "
               "list: use search_facilities for those.")
    closed = (" The register lists current schools only: a school that has closed is not in it."
              if include_closed else "")
    if not total:
        return f"No schools found matching your criteria.{closed}\n\nSource: {source}. {pointer}"

    q = (query_text or "").strip()
    rank = ""
    if q:
        # The name itself first, then names that START with the query as a whole word (so "Stuyvesant" leads with
        # Stuyvesant High School, not two "Bedford Stuyvesant" charters), then a whole-word match
        # (so "P.S. 1" does not lead with P.S. 100), then the rest.
        params_r = params + [r"\m" + re.escape(q) + r"\M", q.lower()]
        w, e = len(params_r) - 1, len(params_r)
        rank = (f"(lower(s.name) = ${e}) DESC, (left(lower(s.name), length(${e})) = ${e} AND s.name ~* ${w}) DESC, "
                f"(s.name ~* ${w}) DESC, ")
    else:
        params_r = list(params)
    rows = await query(f"""
        SELECT s.location_code, s.dbn, s.name, s.address, s.charter, s.level,
               s.geo_district, s.district, s.bldg, s.borough
        FROM {_SCHOOLS}
        WHERE {where}
        ORDER BY {rank}s.name, s.location_code
        LIMIT ${len(params_r) + 1}
    """, *params_r, limit)

    # ⚠ Enrollment is the school's BUILDING's (the register's `bldg`), never the building whose code
    # equals the school's: that was another building, or none, for every school on a campus.
    enrol = {}
    bldgs = sorted({r['bldg'] for r in rows if r.get('bldg')})
    if bldgs:
        for e in await query(schoolfigures.enrollment_by_building_sql(), bldgs):
            enrol[e['bldg']] = e

    what = "school" if total == 1 else "schools"
    if len(rows) < total:
        head = (f"Found {total:,} {what}; listing the first {len(rows)} "
                f"(raise limit, up to 50, or narrow the search to see more).")
    else:
        head = f"Found {total:,} {what}."
    results = [head + closed]
    results.append(f"Source: {source}. Enrollment: {_ENROLLMENT_SOURCE}, each school building's newest "
                   f"snapshot (every school in the building).\n")

    for r in rows:
        code, name = r['location_code'], r['name']
        kind = "Charter school" if r.get('charter') else "DOE school"
        b = r.get('bldg')
        e = enrol.get(b) or {}
        if not b:
            students = "Students: no building on record for this school"
        elif e.get('res') is not None:
            students = f"Students: {_int_text(e['res'])} in building {b}, as of {e['as_of']}"
        else:
            students = f"Students: building {b} is not in the SCA enrollment report"
        dist = r.get('geo_district') or r.get('district') or 'not stated'
        results.append(
            f"- **{name}** (school code {code}, DBN {r.get('dbn')})\n"
            f"  {kind}: {r.get('level') or 'level not stated'}; on DOE's {year} list\n"
            f"  {r.get('address') or 'address not on record'}, {r.get('borough')}; school district {dist}\n"
            f"  {students}\n"
            f"  Page: {_school_url(code, name)}"
        )
    results.append(f"\n{pointer}")
    return "\n".join(results)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_school_stats(district: Optional[str] = None) -> str:
    """
    How many NYC public schools there are (DOE district and charter), and how many
    students, citywide or for one geographic school district: the figures Databook's
    /schools and school district pages show. Schools from Databook's school register
    (every school with a DOE Quality Report in the newest school year, stated), by
    borough, manager and level; enrollment from the SCA report's newest snapshot, dated.
    After-school programs, pre-K, private schools and colleges are not counted here:
    use search_facilities / get_facility_types.

    Args:
        district: Optional geographic school district number (1-32)

    Returns:
        School counts with their year, and dated enrollment
    """
    d = (str(district).strip().lstrip("0") or "0") if district not in (None, "") else None
    where_d = "WHERE s.geo_district = $1" if d else ""
    args = (d,) if d else ()

    head = await query_one(f"""
        SELECT count(*) AS n, max(s.report_year) AS report_year
        FROM {_SCHOOLS} {where_d}
    """, *args) or {}
    n = int(head.get("n") or 0)
    if d and not n:
        return (f"No schools in the school register sit in geographic school district {d}. "
                f"Geographic districts are 1-32; District 75 (special education), 79 (alternative) and "
                f"84 (charter) schools are counted in the geographic district where they sit.")
    year = schoolfigures.school_year(head.get("report_year")) or "latest"

    breakdown = await query(f"""
        SELECT left(s.location_code, 1) AS boro, CASE WHEN s.charter THEN 'Charter' ELSE 'DOE' END AS managed,
               s.level AS category, COUNT(*) AS n
        FROM {_SCHOOLS} {where_d}
        GROUP BY 1, 2, 3
    """, *args)
    students = await query_one(schoolfigures.enrollment_sql("district" if d else "city"), *args) or {}

    def tally(key):
        out = {}
        for r in breakdown:
            k = r.get(key) or "not stated"
            out[k] = out.get(k, 0) + int(r['n'])
        return sorted(out.items(), key=lambda kv: (-kv[1], kv[0]))

    scope = f"Geographic School District {d}" if d else "New York City"
    page = f"{SITE}/d/sd-{d}_school-district-{d}/schools" if d else f"{SITE}/schools"
    lines = [
        f"# Public Schools: {scope}",
        "",
        f"**Schools: {n:,}** (DOE's {year} School Quality Reports: every school with a report that year).",
    ]
    if students.get("res") is not None:
        lines.append(f"**Students: {_int_text(students['res'])}**, enrollment as of {students.get('as_of')} "
                     f"({_ENROLLMENT_SOURCE}{', by the report' + chr(39) + 's own district' if d else ''}).")
    else:
        lines.append(f"Students: not in the SCA enrollment report for {scope}.")
    lines += ["",
              f"Note: the school count is DOE's {year} list; the enrollment is "
              f"{students.get('as_of') or 'not available'}. They are different dates, so do not divide one by "
              f"the other.", ""]
    lines.append(f"## Schools by borough ({year})")
    for k, cnt in tally("boro"):
        lines.append(f"- {_SCHOOL_BOROUGHS.get(k, k)}: {cnt:,}")
    lines += ["", f"## Schools by who runs them ({year})"]
    for k, cnt in tally("managed"):
        lines.append(f"- {'DOE district schools' if k == 'DOE' else 'Charter schools' if k == 'Charter' else k}: {cnt:,}")
    lines += ["", f"## Schools by level ({year})"]
    for k, cnt in tally("category"):
        lines.append(f"- {k}: {cnt:,}")
    lines += ["",
              f"Source: {_SCHOOLS_SOURCE.format(year=year)}.",
              f"Page: {page}",
              "After-school programs, pre-K, day care, private schools, colleges and other education "
              "facilities are not on this list: use search_facilities or get_facility_types for those."]
    return "\n".join(lines)


# ============================================================================
# Budget Tools
# ============================================================================
#
# ⚠⚠ Both tools read the /finances/budget page's OWN endpoints (/oce/budget/summary,
# /oce/budget/agencies: Checkbook's expense budget, one row per agency per City fiscal
# year), so a tool and its page agree by construction. They compute nothing but the
# sum of one agency's own spellings.
#
# Until 2026-10-12 they read NYC Open Data mwzb-yiwb (expensebudgetonnycopendata) and
# summed ALL of its publications: three 2026 publications made every agency ~3x too
# big (DSNY "FY2027 Total Adopted $5,963,890,968" against the page's $2,136,988,620),
# its "Adopted" column under "FY2027" is FY2026's adopted, an ILIKE on "Health" summed
# DOHMH and H+H under one name, and any fiscal_year errored (the column is text).
# Never go back to that table for a total: one publication of it is one snapshot of a
# plan, not a ledger.

BUDGET_URL = "https://databook.nyc/finances/budget"

# Checkbook files these citywide budget lines as "agencies". They are not agencies,
# and a ranking must say so.
_BUDGET_CITYWIDE_LINES = {
    "MISCELLANEOUS", "PENSION CONTRIBUTIONS", "DEBT SERVICE", "GENERAL RESERVE",
    "MAC DEBT SERVICE FUNDING", "PRIOR YEAR PAYABLES", "ENERGY ADJUSTMENT", "LEASE ADJUSTMENT",
    "FEDERAL / STATE ACTIONS", "FEDERAL ACTIONS", "FRINGE BENEFITS COST CONTAINMENT",
    "IT EFFICIENCY SAVINGS", "PROCUREMENT PEG",
}

_BUDGET_KINDS = ("Adopted = the budget the Council adopted for the year; Modified = that budget as "
                 "amended since (the current appropriation); Committed = money encumbered against it; "
                 "Spent = cash expense paid. They are stages of one budget: never add them.")


def _budget_citywide_line(name: str) -> bool:
    return " ".join((name or "").split()).upper() in _BUDGET_CITYWIDE_LINES


def _budget_today():
    return datetime.now().date()


def _budget_fy_text(fy: int, today=None) -> str:
    """'FY2026 (July 1, 2025 to June 30, 2026; ended, books closed)': the City's fiscal
    year with its dates and how final its figures are, by the page's own rule (a year is
    treated as closed from October after it ends: routers/budget_revenue._latest_full_fy)."""
    d = today or _budget_today()
    start = datetime(fy - 1, 7, 1).date()
    end = datetime(fy, 6, 30).date()
    if d < start:
        state = "not yet begun: adopted figures only"
    elif d <= end:
        state = "IN PROGRESS: committed and spent are to date, not the year's total"
    elif d < datetime(fy, 10, 1).date():
        state = "ended; its books are still closing, so figures may still change"
    else:
        state = "ended, books closed"
    return f"FY{fy} (City fiscal year July 1, {fy - 1} to June 30, {fy}; {state})"


def _budget_year_rows(summary) -> dict:
    """{year: row} for every year /oce/budget/summary serves: its complete years
    (`by_year`) AND the year in progress (`partial`).

    ⚠⚠ `_split_years` moves the year in progress out of `by_year` into `partial` so the
    page's chart never draws it as complete. Reading `by_year` alone, both budget tools
    said "FY2027 is outside it" while Checkbook carried FY2027 and get_city_revenue served
    it (MCP audit 2026-12-02). The year in progress is labelled by `_budget_fy_text`
    ("IN PROGRESS: committed and spent are to date") wherever it is printed —
    `test_mcp_budget_in_progress_year.py`."""
    out = {}
    for key in ("by_year", "partial"):
        for y in (summary or {}).get(key) or []:
            if y.get("year"):
                out[int(y["year"])] = y
    return out


def _budget_year_arg(fiscal_year):
    """An int, '2026' or 'FY2026' -> 2026; anything else -> None (the caller says so)."""
    if fiscal_year is None or fiscal_year == "":
        return None
    s = str(fiscal_year).strip().upper().removeprefix("FY").strip()
    return int(s) if s.isdigit() and len(s) == 4 else False


async def _budget_agencies(fy=None):
    """Every agency row of one fiscal year, exactly as /finances/budget's table gets
    them (the endpoint's default year when fy is None). None when unavailable."""
    first = await _ds_get("/oce/budget/agencies", fiscal_year=fy, limit=200)
    if not first:
        return None
    rows = list(first.get("data") or [])
    for p in range(2, min(int(first.get("pages") or 1), 5) + 1):
        more = await _ds_get("/oce/budget/agencies", fiscal_year=fy, limit=200, page=p)
        if more is None:
            return None  # a missing page would sum short: unavailable (review 2026-11-14 M13)
        rows += more.get("data") or []
    return {"fiscal_year": int(first.get("fiscal_year")), "rows": rows}


def _budget_money_lines(r: dict, fy_text: str) -> list:
    """Adopted / Modified / Committed / Spent for one agency-year, each labelled. A year
    with a budget but nothing committed or spent is NOT "$0 spent": Checkbook has recorded
    none yet (Health and Hospitals Corporation, FY2027 on 2026-10-12: $1.75B modified, $0
    committed and $0 spent, while its FY2026 shows $1.87B spent)."""
    a, m, c, s = (float(r.get(k) or 0) for k in ("adopted", "modified", "committed", "spent"))
    if not any((a, m, c, s)):
        return [f"- Checkbook lists this agency with no budget in {fy_text} (no appropriation that "
                f"year, e.g. it was merged or not yet created)."]
    out = [f"- Adopted: {_ds_m(a)}", f"- Modified: {_ds_m(m)}"]
    if (m or a) and not c and not s:
        out.append(f"- Committed and spent: none recorded in Checkbook for {fy_text} so far. That is not "
                   f"proof nothing was spent: payments can post late, or outside Checkbook's expense data.")
    else:
        u = r.get("utilization")
        out.append(f"- Committed: {_ds_m(c)}")
        out.append(f"- Spent: {_ds_m(s)}" + (f" ({float(u) * 100:.1f}% of modified, as the budget page "
                                              f"computes it)" if m and u is not None else ""))
    return out


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_agency_budget(
    agency: str,
    fiscal_year: Optional[int] = None
) -> str:
    """
    One agency's City expense budget, as Databook's Budget page shows it (Checkbook
    NYC): adopted, modified, committed and spent for a City fiscal year, plus the
    four years before it.

    Args:
        agency: Agency name, acronym or org id. Checkbook's spellings of one agency
            are merged; a name matching several agencies (e.g. "Health": DOHMH and
            Health + Hospitals) returns them to choose from, never a sum.
        fiscal_year: NYC fiscal year, named for the year it ends (FY2026 = July 1,
            2025 to June 30, 2026). Defaults to the Budget page's year: the latest
            year whose books have closed.

    Returns:
        The four budget figures with their labels and year, the recent history, the
        agency's profile and the Budget page to check them on. Object-class detail
        is not in this tool.
    """
    fy = _budget_year_arg(fiscal_year)
    if fy is False:
        return f"fiscal_year must be a year such as {_current_fy() - 1} (FY{_current_fy() - 1})."
    summary = await _ds_get("/oce/budget/summary")
    years = sorted(_budget_year_rows(summary))
    if fy is not None and years and not years[0] <= fy <= years[-1]:
        return (f"The City expense budget on Databook (Checkbook) runs FY{years[0]} to FY{years[-1]}; "
                f"FY{fy} is outside it.")
    data = await _budget_agencies(fy)
    if not data or not data["rows"]:
        return ("The City expense budget is not available right now (the budget data could not be read). "
                "Try again shortly; never read this as $0.")
    fy = data["fiscal_year"]
    rows = data["rows"]
    found = await _group_agency_strings(str(agency or "").strip(), [r["agency"] for r in rows])
    if not found:
        return (f"No agency in the City expense budget for FY{fy} matches '{agency}'. Checkbook names "
                f"agencies its own way (e.g. OTI is \"Department of Information Technology and "
                f"Telecommunications\"); search_organizations finds the org. Agencies outside the City "
                f"expense budget (NYCHA, the MTA) are not in it. Budget page: {BUDGET_URL}?fiscal_year={fy}")
    if len(found) > 1:
        money = {r["agency"] for r in rows if any(float(r.get(k) or 0) for k in
                                                   ("adopted", "modified", "committed", "spent"))}
        lines = [f"- {g['label']}" + (f" (Checkbook files it as: {'; '.join(g['spellings'])})"
                                     if g["spellings"] != [g["label"]] else "")
                 + ("" if money & set(g["spellings"]) else f" (no budget in FY{fy})") for g in found[:30]]
        more = f"\n- ... and {len(found) - 30} more: narrow the name." if len(found) > 30 else ""
        return (f"'{agency}' matches {len(found)} agencies in the City expense budget. Ask which is meant, "
                f"then call again with its name (no figure is given for a name that matches several: "
                f"they are different agencies, never added):\n" + "\n".join(lines) + more)
    g = found[0]
    spell = set(g["spellings"])

    def one(rs):
        mine = [r for r in rs if r.get("agency") in spell]
        if not mine:
            return None
        out = {k: sum(float(r.get(k) or 0) for r in mine) for k in ("adopted", "modified", "committed", "spent")}
        # The page's measure (routers/budget_revenue: spent / modified), over the merged spellings.
        out["utilization"] = out["spent"] / out["modified"] if out["modified"] else None
        return out

    r = one(rows)
    label = g["label"]
    fy_text = _budget_fy_text(fy)
    page = f"{BUDGET_URL}?fiscal_year={fy}"
    out = [f"**{label}: City expense budget, {fy_text}**", f"Budget page: {page}"]
    if g.get("org_id"):
        out.append(f"Agency profile: {SITE}/o/{g['org_id']}-{slugify(label)}")
    if len(g["spellings"]) > 1:
        out.append(f"Checkbook files this agency as: {'; '.join(g['spellings'])} (all counted here, once).")
    elif g["spellings"] != [label]:
        out.append(f"Checkbook's name for it: {g['spellings'][0]}")
    if _budget_citywide_line(label):
        out.append("Note: this is a citywide budget line, not an agency.")
    out += ["", f"**{fy_text}**"] + _budget_money_lines(r, f"FY{fy}")

    # The years before it (and the newest year, when it is later): the same endpoint, per year.
    hist_years = [y for y in range(fy - 4, fy) if not years or y >= years[0]]
    newest = years[-1] if years else None
    # Asked for no year: the page's year is the latest CLOSED one, so the year in progress
    # (what "this year's budget" means) follows it, labelled as in progress.
    extra = [newest] if fiscal_year in (None, "") and newest and newest > fy else []
    reads = await asyncio.gather(*[_budget_agencies(y) for y in hist_years + extra])
    if extra:
        if reads[-1] is None:
            out += ["", f"**{_budget_fy_text(newest)}**", "- Not available right now (could not be read)."]
        else:
            nr = one(reads[-1].get("rows") or [])
            if nr:
                out += ["", f"**{_budget_fy_text(newest)}**"] + _budget_money_lines(nr, f"FY{newest}")
    # ⚠ A year that could not be read is "not available", never "not in Checkbook's budget"
    # (review 2026-11-14 M13).
    hist = [(y, d, one((d or {}).get("rows") or [])) for y, d in zip(hist_years, reads[:len(hist_years)])]
    if hist:
        out += ["", "**Earlier fiscal years** (adopted / modified / spent):"]
        for y, d, h in hist:
            if d is None:
                out.append(f"- FY{y}: not available right now (could not be read)")
            elif h is None:
                out.append(f"- FY{y}: not in Checkbook's budget under these names")
            elif not h["committed"] and not h["spent"] and (h["modified"] or h["adopted"]):
                out.append(f"- FY{y}: adopted {_ds_m(h['adopted'])} / modified {_ds_m(h['modified'])} / "
                           f"none recorded in Checkbook")
            else:
                out.append(f"- FY{y}: adopted {_ds_m(h['adopted'])} / modified {_ds_m(h['modified'])} / "
                           f"spent {_ds_m(h['spent'])}")
    out += ["", _BUDGET_KINDS, f"Source: Checkbook NYC, as Databook's Budget page shows it: {page}"]
    return "\n".join(out)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def compare_agency_budgets(
    fiscal_year: Optional[int] = None,
    limit: int = 20
) -> str:
    """
    The City's expense budget for one fiscal year and its agencies ranked by
    modified budget, as Databook's Budget page shows them (Checkbook NYC).

    Args:
        fiscal_year: NYC fiscal year, named for the year it ends (FY2026 = July 1,
            2025 to June 30, 2026). Defaults to the Budget page's year: the latest
            year whose books have closed.
        limit: Number of agencies to list (default 20, max 50).

    Returns:
        The citywide totals (adopted, modified, committed where published, spent),
        then agencies ranked by modified budget with each one's adopted, spent and
        utilization as the page prints it. Citywide lines Checkbook files as agencies
        (Pension Contributions, Debt Service, Miscellaneous) are marked as such.
    """
    fy = _budget_year_arg(fiscal_year)
    if fy is False:
        return f"fiscal_year must be a year such as {_current_fy() - 1} (FY{_current_fy() - 1})."
    try:
        limit = max(1, min(int(limit or 20), 50))
    except (TypeError, ValueError):
        limit = 20
    summary = await _ds_get("/oce/budget/summary")
    years = sorted(_budget_year_rows(summary))
    if fy is not None and years and not years[0] <= fy <= years[-1]:
        return (f"The City expense budget on Databook (Checkbook) runs FY{years[0]} to FY{years[-1]}; "
                f"FY{fy} is outside it.")
    data = await _budget_agencies(fy)
    if not data or not data["rows"]:
        return ("The City expense budget is not available right now (the budget data could not be read). "
                "Try again shortly; never read this as $0.")
    fy = data["fiscal_year"]
    fy_text = _budget_fy_text(fy)
    page = f"{BUDGET_URL}?fiscal_year={fy}"
    out = [f"**NYC expense budget, {fy_text}**", f"Budget page: {page}", ""]

    # Citywide: the page's own totals (the summary's headline for its year; its by-year
    # chart, which publishes no committed figure, for any other year).
    tot = (summary or {}).get("totals") or {}
    by = _budget_year_rows(summary)
    if summary and summary.get("latest_year") == fy and tot:
        out += ["**Citywide**"] + _budget_money_lines(tot, f"FY{fy}")
    elif fy in by:
        y = by[fy]
        out += ["**Citywide**", f"- Adopted: {_ds_m(y.get('adopted'))}", f"- Modified: {_ds_m(y.get('modified'))}",
                "- Committed: not published citywide for this year on the Budget page",
                f"- Spent: {_ds_m(y.get('spent'))}"]
    else:
        out += ["**Citywide**: the totals are not available right now."]

    rows = sorted((r for r in data["rows"] if any(float(r.get(k) or 0) for k in
                                                   ("adopted", "modified", "committed", "spent"))),
                  key=lambda r: (-float(r.get("modified") or 0), str(r.get("agency"))))
    # ⚠ An agency Checkbook files under two strings is ONE agency: merged on org id before
    # it is ranked (CLAUDE.md; DCWP is two strings in Checkbook).
    merged = await agencyalias.group_by_org(_PgAdapter(), [dict(r) for r in rows], "agency",
                                            ["modified", "adopted", "committed", "spent"], logger)
    merged.sort(key=lambda r: (-float(r.get("modified") or 0), str(r.get("agency"))))
    out += ["", f"**Agencies by modified budget** (top {min(limit, len(merged))} of {len(merged)} with a budget "
                f"in FY{fy}):"]
    for i, r in enumerate(merged[:limit], 1):
        name = r.get("agency")
        m, s, c = float(r.get("modified") or 0), float(r.get("spent") or 0), float(r.get("committed") or 0)
        if not c and not s:
            spent = "committed and spent: none recorded in Checkbook (not proof of $0)"
        else:
            spent = (f"spent {_ds_m(s)}" + (f" ({s / m * 100:.1f}% of modified)" if m else ""))
        tag = " [citywide budget line, not an agency]" if _budget_citywide_line(name) else ""
        spl = r.get("spellings") or []
        also = f" (Checkbook: {'; '.join(spl)})" if len(spl) > 1 else ""
        out.append(f"{i}. {name}{tag}{also}: modified {_ds_m(m)} | adopted {_ds_m(r.get('adopted'))} | {spent}")
    if fiscal_year in (None, "") and years and years[-1] > fy:
        out += ["", f"{_budget_fy_text(years[-1])} is the year in progress: call again with "
                    f"fiscal_year={years[-1]} for its adopted budget."]
    out += ["", _BUDGET_KINDS,
            "Utilization (spent as a share of modified) is the Budget page's own measure.",
            f"Source: Checkbook NYC, as Databook's Budget page shows it: {page}"]
    return "\n".join(out)


# ============================================================================
# Districts, City revenue, M/WBE spending, a capital project's plan lines
# (2026-12-02). Each tool reads the endpoint its page reads and prints what the
# page prints: no SQL of its own, no figure the endpoint did not return.
# ============================================================================

_SEED_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seed")
_district_seed_cache: dict = {}


def _district_seed(name: str) -> dict:
    """api/seed/district_types.json (the 16 boundary sets' ONE definition) or
    district_geo.json (2020 NTA codes -> names), read once; {} when unreadable."""
    if name not in _district_seed_cache:
        try:
            with open(os.path.join(_SEED_DIR, name), encoding="utf-8") as fh:
                _district_seed_cache[name] = json.load(fh)
        except Exception as e:  # noqa: BLE001
            logger.error(f"[districts] seed {name} unreadable: {exc_str(e)}")
            return {}
    return _district_seed_cache[name]


# The four original district pages (App\Custom\DistrictName::LEGACY and ::PREFIX).
_DIST_LEGACY_PREFIX = {"cd": "Community District", "cc": "City Council District", "sd": "School District",
                       "nta": ""}
_DIST_BOROUGHS = {"1": "Manhattan", "2": "Bronx", "3": "Brooklyn", "4": "Queens", "5": "Staten Island"}


def _cd_name(code: str, types: dict) -> str | None:
    """A real community district with its borough, "Brooklyn Community District 2" for 302 (owner, 2026-12-03;
    district_types.json `boroughs`, the rule modules/districtgeo.cd_name owns); None for any other code."""
    b = ((types.get("cd") or {}).get("boroughs") or {}).get(code[:1])
    if not b or not re.fullmatch(r"[1-5]\d\d", code) or not 1 <= int(code[1:]) <= b[1]:
        return None
    return f"{b[0]} Community District {int(code[1:])}"


def _district_arg(dist_type, dist_id):
    """(type, id, name) for a district, or (None, message). A 2020 NTA is named by its
    code (BK0101) or its 2020 name ("Greenpoint"); 2010 NTAs are not District pages."""
    types = (_district_seed("district_types.json").get("types") or {})
    t = str(dist_type or "").strip().lower()
    did = " ".join(str(dist_id or "").split())
    if t not in types or not did:
        return None, ("Give dist_type as one of " + ", ".join(sorted(types) or ["cd", "cc", "nta", "sd"])
                      + " (e.g. cd 302, cc 33, nta BK0101, pp 75, bb 3) and a district id.")
    if t == "nta":
        names = _district_seed("district_geo.json").get("nta_names") or {}
        code = did.upper()
        if code not in names:
            hits = [c for c, n in names.items() if n.lower() == did.lower()] or \
                   [c for c, n in names.items() if len(did) >= 4 and did.lower() in n.lower()]
            if len(hits) != 1:
                if not hits:
                    return None, (f"No 2020 neighborhood (NTA) matches '{did}'. Give its 2020 code (e.g. "
                                  f"BK0101) or name; 2010 NTAs have no valid crosswalk and no district page.")
                return None, (f"'{did}' matches {len(hits)} neighborhoods; call again with one code:\n"
                              + "\n".join(f"- {c}: {names[c]}" for c in sorted(hits)[:20]))
            code = hits[0]
        return (t, code, f"{names[code]} ({code})"), None
    if did.isdigit() and t not in ("cd", "zipcode", "dsny"):
        did = str(int(did))
    if t in _DIST_LEGACY_PREFIX:
        return (t, did, (t == "cd" and _cd_name(did, types)) or f"{_DIST_LEGACY_PREFIX[t]} {did}"), None
    if t == "bb":
        return (t, did, _DIST_BOROUGHS.get(did, f"Borough {did}")), None
    return (t, did, f"{types[t].get('one') or t} {did}"), None


def _district_url(t: str, did: str, section: str = "") -> str:
    """The district's page (DistrictName::href): /d/{type}-{id}_{slug}; the four original
    types have a page per section (/census, /311-requests, ...), the others one page."""
    legacy = t in _DIST_LEGACY_PREFIX
    one = _DIST_LEGACY_PREFIX[t] if legacy else \
        ((_district_seed("district_types.json").get("types") or {}).get(t, {}).get("one") or t)
    slug = slugify(f"{one} {did}") or t
    url = f"{SITE}/d/{t}-{urllib.parse.quote(did, safe='')}_{slug}"
    return f"{url}/{section}" if legacy and section else url


async def _district_get(path: str):
    """(HTTP status, JSON) from the district-data api, which says 404 for no such district
    or tab, 504 while NYC Open Data is still being fetched and 503 when a source did not
    answer (_ds_get folds all three into None). Status None: the api could not be reached."""
    url = f"{DS_API_BASE}{path}"
    if url in _ds_cache:
        return 200, _ds_cache[url]
    try:
        async with _ds_http().get(url, headers={"User-Agent": "DatabookNYC-MCP/1.0"},
                                  timeout=aiohttp.ClientTimeout(total=40)) as resp:
            try:
                data = await resp.json(content_type=None)
            except Exception:  # noqa: BLE001
                data = None
            if resp.status == 200 and data is not None:
                _ds_cache[url] = data
            return resp.status, data
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[districts] {path} unavailable: {exc_str(e)}")
        return None, None


def _district_failed(status, what: str) -> str:
    if status == 504:
        return (f"{what}: still being fetched (NYC Open Data can take a minute for one "
                f"district). Try again in a minute; this is not a finding that there are no records.")
    return f"{what}: not available right now (the source did not answer). Try again shortly; never read this as none."


def _census_value(r: dict) -> str:
    est, fmt = r.get("estimate"), r.get("format")
    if est is None:
        return "not published"
    if fmt == "money":
        s = f"${float(est):,.0f}"
    elif fmt == "decimal":                 # one decimal place, as the page prints it
        s = f"{float(est):.1f}"
    else:
        s = f"{int(round(float(est))):,}"
    if r.get("moe") is not None:
        m = r["moe"]
        s += f" (± {float(m):,.0f})" if fmt != "decimal" else f" (± {float(m):.1f})"
    if r.get("percent") is not None:
        s += f", {float(r['percent']) * 100:.1f}%"
    if r.get("reliable") is False:
        s += " [NYC Planning marks this estimate unreliable]"
    return s


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_district_profile(dist_type: str, dist_id: str) -> str:
    """
    One district's profile as its databook.nyc page shows it: census figures (ACS
    five-year estimates, NYC Planning) and the NYC Open Data tabs it has.

    Args:
        dist_type: cd (community district), cc (council), nta (2020 neighborhood),
            sd (school), bb (borough), pp (police precinct), zipcode, and the other
            District sets (fb, dsny, hc, sa, ss, nycongress, ed, bid, ct)
        dist_id: e.g. "302", "33", "BK0101" or "Greenpoint", "75", "11201"

    Returns:
        Census figures with margins and source, each tab with its page; read one
        with get_district_data.
    """
    arg, msg = _district_arg(dist_type, dist_id)
    if not arg:
        return msg
    t, did, name = arg
    q = urllib.parse.quote(did, safe="")
    (cs, census), (ts, tabs) = await asyncio.gather(
        _district_get(f"/get/district-data/{t}/{q}/census"),
        _district_get(f"/get/district-data/{t}/{q}/opendata"))
    if cs == 404 and ts == 404:
        return (f"Databook has no {name}. District lists: {SITE}/districts/{t}")
    page = _district_url(t, did)
    out = [f"**{name}**", f"District page: {page}", ""]
    if cs == 200 and isinstance(census, dict) and census.get("rows"):
        src = census.get("source") or {}
        out.append(f"**Census** ({census.get('survey') or 'ACS five-year estimates'}; geography: "
                   f"{census.get('geography') or 'not stated'}; source: {src.get('name') or 'NYC Planning'} "
                   f"{src.get('url') or ''}".rstrip() + "):")
        if census.get("method") == "tracts":
            out.append("- These figures are built over the census tracts mostly inside the district "
                       "(it has no census geography of its own): an approximation, as the page says.")
        if census.get("note"):
            out.append(f"- Note: {census['note']}")
        group = None
        for r in census["rows"]:
            if r.get("group") != group:
                group = r.get("group")
                out.append(f"_{group}_")
            out.append(f"- {r.get('indicator')}: {_census_value(r)}")
        if t in _DIST_LEGACY_PREFIX:
            out.append(f"Census page: {_district_url(t, did, 'census')}")
    elif cs == 404:
        out.append("**Census**: NYC Planning publishes no census figures for this district's geography.")
    else:
        out.append("**Census**: " + _district_failed(cs, "The census figures"))
    out.append("")
    rows = (tabs or {}).get("rows") if ts == 200 else None
    if rows:
        out.append(f"**NYC Open Data tabs** ({len(rows)}; each lists the newest records filed for this "
                   f"district: get_district_data reads one):")
        for r in rows:
            out.append(f"- {r.get('name')} (dataset=\"{r.get('key')}\"; source {r.get('citation')})"
                       + (f": {_district_url(t, did, r.get('key'))}" if t in _DIST_LEGACY_PREFIX else ""))
    elif ts == 200:
        out.append("**NYC Open Data tabs**: none for this kind of district.")
    else:
        out.append("**NYC Open Data tabs**: " + _district_failed(ts, "The list of tabs"))
    more = {"cd": "capital projects (get_capital_district)", "cc": "capital projects (get_capital_district) and "
            "its Council member (get_council_member)", "sd": "schools (get_school_stats, search_schools) and "
            "capital projects (get_capital_district)", "nta": "capital projects (get_capital_district)"}.get(t)
    if more:
        out += ["", f"The page's other sections: {more}."]
    return "\n".join(out)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_district_data(dist_type: str, dist_id: str, dataset: str = "", limit: int = 10) -> str:
    """
    One NYC Open Data tab of a district page (311 requests, HPD violations, DOB
    permits, evictions, ...): the newest records filed for the district and the total.

    Args:
        dist_type: as get_district_profile (cd, cc, nta, sd, bb, pp, zipcode, ...)
        dist_id: e.g. "302", "33", "BK0101"
        dataset: The tab's key from get_district_profile (e.g. "311-requests");
            omitted, the district's tabs are listed
        limit: Newest records to print (default 10, max 50)

    Returns:
        The total, the newest records, the source dataset, its date and the tab's page.
    """
    arg, msg = _district_arg(dist_type, dist_id)
    if not arg:
        return msg
    t, did, name = arg
    try:
        limit = max(1, min(int(limit or 10), 50))
    except (TypeError, ValueError):
        limit = 10
    q = urllib.parse.quote(did, safe="")
    key = str(dataset or "").strip().lower()
    ts, tabs = await _district_get(f"/get/district-data/{t}/{q}/opendata")
    if ts == 404:
        return f"Databook has no {name}. District lists: {SITE}/districts/{t}"
    known = {r.get("key"): r for r in ((tabs or {}).get("rows") or [])} if ts == 200 else {}
    if ts == 200 and key not in known:
        if not known:
            return f"{name} has no NYC Open Data tabs. District page: {_district_url(t, did)}"
        head = (f"{name} has no tab '{key}'. " if key else "") + f"{name}'s NYC Open Data tabs (pass one as dataset):"
        return "\n".join([head] + [f"- \"{k}\": {r.get('name')}" for k, r in known.items()])
    if not key:
        return _district_failed(ts, "The list of tabs")
    st, d = await _district_get(f"/get/district-data/{t}/{q}/opendata/{urllib.parse.quote(key, safe='')}")
    if st == 404:
        return f"{name} has no tab '{key}'. get_district_profile lists its tabs."
    if st != 200 or not isinstance(d, dict):
        return _district_failed(st, f"The '{key}' tab for {name}")
    src = d.get("source") or {}
    rows = d.get("rows") or []
    page = _district_url(t, did, key)
    out = [f"**{name}: {src.get('name') or key}**", f"Page: {page}",
           f"Source: NYC Open Data, {src.get('url') or 'dataset not stated'}"]
    if d.get("copy"):
        out.append(f"- Served by Databook's daily copy of the dataset (last refreshed {d.get('as_of') or 'date not stated'}).")
    elif d.get("fetched_at"):
        out.append(f"- Read live, NYC Open Data, at {d['fetched_at']}.")   # an instant: shown in New York time
    total = d.get("total")
    if total is None:
        out.append(f"- Records for this district: the total did not come back in time (the source's count is "
                   f"slow); the page shows the newest {d.get('limit') or len(rows):,} it found.")
    else:
        out.append(f"- Records for this district: {int(total):,} in all; the page lists the newest "
                   f"{min(int(total), int(d.get('limit') or len(rows))):,}.")
    if not rows:
        out.append("- No records are filed for this district in this dataset.")
        return "\n".join(out)
    out += ["", f"**Newest {min(limit, len(rows))}:**"]
    for r in rows[:limit]:
        out.append("- " + "; ".join(f"{k}: {v}" for k, v in r.items() if v not in (None, "")))
    return "\n".join(out)


REVENUE_URL = f"{SITE}/finances/revenue"
_REVENUE_KINDS = ("Adopted and modified are the revenue budget: what the City expected to collect (modified is "
                  "the budget as amended). Recognized is revenue the City recorded as received. Realization "
                  "is recognized ÷ modified, the Revenue page's own measure. Never add them.")


def _revenue_fy_text(fy: int, latest) -> str:
    """The Revenue page's rule: a year up to `latest_year` (the latest whose books have
    closed) has a final modified budget; a later one is in progress."""
    closed = latest is not None and fy <= int(latest)
    return (f"FY{fy} (City fiscal year July 1, {fy - 1} to June 30, {fy}; "
            + ("closed)" if closed else "IN PROGRESS: recognized is to date, modified a current estimate)"))


def _realization(r: dict, floor=None, cap=False) -> str:
    """The endpoint's realization as the page prints it; none under the page's floor."""
    v = r.get("realization")
    word = "Realization" if cap else "realization"
    if v is None:
        return (f"{word} not shown: the modified revenue budget is under "
                + (_ds_m(floor) if floor else "the page's floor") + ", so the ratio would mislead")
    return f"{word} {float(v) * 100:.1f}%"


# ⚠⚠ Checkbook files the City's CITYWIDE revenue under the Mayor's agency string
# "Mayoralty": FY2026 recognized $89.4B there, beside TAXES $86.3B citywide, and the tool
# printed it as "Office of the Mayor ... recognized $89,436.6M" with no word (MCP audit
# 2026-12-02). It is not what the Mayor's Office collects. The row is kept as the page
# shows it and marked. `test_mcp_districts_revenue.py`.
_REVENUE_CITYWIDE_FILINGS = {"MAYORALTY"}
_REVENUE_CITYWIDE_NOTE = ("Checkbook files the City's citywide revenue under \"Mayoralty\" (the Mayor's "
                          "agency code), so this row is Checkbook's citywide filing, not money the Office "
                          "of the Mayor itself collects.")


def _revenue_citywide_row(r: dict) -> bool:
    names = (r or {}).get("spellings") or [(r or {}).get("agency")]
    return any(" ".join(str(n or "").split()).upper() in _REVENUE_CITYWIDE_FILINGS for n in names)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_city_revenue(fiscal_year: Optional[int] = None, agency: str = "", category: str = "",
                           limit: int = 15) -> str:
    """
    NYC's revenue for one fiscal year as Databook's Revenue page shows it (Checkbook
    NYC): adopted and modified revenue budget, recognized revenue, realization, by
    agency and by revenue category.

    Args:
        fiscal_year: NYC fiscal year (FY2026 = July 2025 to June 2026). Defaults to
            the page's: the latest year whose books have closed.
        agency: One collecting agency (name, acronym or org id)
        category: One revenue category (e.g. "Taxes")
        limit: Agencies to list (default 15, max 50)
    """
    fy = _budget_year_arg(fiscal_year)
    if fy is False:
        return f"fiscal_year must be a year such as {_current_fy() - 1} (FY{_current_fy() - 1})."
    if (agency or "").strip() and (category or "").strip():
        return "Pass agency OR category: the Revenue page does not cross them."
    try:
        limit = max(1, min(int(limit or 15), 50))
    except (TypeError, ValueError):
        limit = 15
    s = await _ds_get("/oce/revenue/summary", fiscal_year=fy)
    if not s or not s.get("available"):
        return "City revenue is not available right now (the revenue data could not be read). Try again shortly; never read this as $0."
    years = sorted({int(y["year"]) for y in (s.get("by_year") or []) + (s.get("partial") or []) if y.get("year")})
    if fy is not None and years and not years[0] <= fy <= years[-1]:
        return f"City revenue on Databook (Checkbook) runs FY{years[0]} to FY{years[-1]}; FY{fy} is outside it."
    fy = int(s.get("fiscal_year") or s.get("latest_year"))
    latest = s.get("latest_year")
    page = f"{REVENUE_URL}?fiscal_year={fy}"
    fy_text = _revenue_fy_text(fy, latest)
    tail = ["", _REVENUE_KINDS, f"Source: Checkbook NYC, as Databook's Revenue page shows it: {page}"]

    if (category or "").strip():
        term = " ".join(category.split()).lower()
        cats = s.get("by_category") or []
        hits = [c for c in cats if str(c.get("category") or "").lower() == term] or \
               [c for c in cats if term in str(c.get("category") or "").lower()]
        if len(hits) != 1:
            names = "\n".join(f"- {c.get('category')}" for c in cats)
            return ((f"'{category}' matches {len(hits)} of the Revenue page's categories for FY{fy}; call again "
                     f"with one:\n" if hits else
                     f"No revenue category the page lists for FY{fy} (its largest {len(cats)}) matches "
                     f"'{category}'. They are:\n") + names)
        c = hits[0]
        return "\n".join([f"**Revenue category {c.get('category')}: {fy_text}**", f"Revenue page: {page}", "",
                          f"- Modified: {_ds_m(c.get('modified'))}", f"- Recognized: {_ds_m(c.get('recognized'))}",
                          f"- {_realization(c, cap=True)}",
                          "- The page lists no adopted figure per category."] + tail)

    ag = await _ds_get("/oce/revenue/agencies", fiscal_year=fy, limit=200)
    rows = (ag or {}).get("data") or []
    floor = (ag or {}).get("realization_floor")
    if (agency or "").strip():
        if not ag:
            return "Revenue by agency is not available right now. Try again shortly; never read this as $0."
        spellings = [sp for r in rows for sp in (r.get("spellings") or [r.get("agency")]) if sp]
        found = await _group_agency_strings(str(agency).strip(), spellings)
        if not found:
            return (f"No agency in the City's revenue for FY{fy} matches '{agency}'. Revenue is filed under the "
                    f"agency that COLLECTS it, which is not always the one that spends it. Page: {page}")
        picked = [r for r in rows if set(r.get("spellings") or [r.get("agency")]) & set(found[0]["spellings"])]
        if len(found) > 1 or len(picked) != 1:
            return (f"'{agency}' matches {len(found)} agencies in the City's revenue; call again with one "
                    f"(never added):\n" + "\n".join(f"- {g['label']}" for g in found[:30]))
        r = picked[0]
        label = r.get("name") or r.get("agency")
        out = [f"**{label}: revenue it collects, {fy_text}**", f"Revenue page: {page}"]
        if r.get("org_id"):
            out.append(f"Agency profile: {SITE}/o/{r['org_id']}-{slugify(label)}")
        if (r.get("spellings") or [label]) != [label]:
            out.append(f"Checkbook files it as: {'; '.join(r.get('spellings') or [])}")
        if _revenue_citywide_row(r):
            out.append(f"Note: {_REVENUE_CITYWIDE_NOTE}")
        out += ["", f"- Adopted: {_ds_m(r.get('adopted'))}", f"- Modified: {_ds_m(r.get('modified'))}",
                f"- Recognized: {_ds_m(r.get('recognized'))}", f"- {_realization(r, floor, cap=True)}"]
        return "\n".join(out + tail)

    t = s.get("totals") or {}
    out = [f"**NYC revenue, {fy_text}**", f"Revenue page: {page}", "",
           f"- Adopted: {_ds_m(t.get('adopted'))}",
           f"- Modified: {_ds_m(t.get('modified'))}" + (" (by year end)" if latest and fy <= int(latest) else " (current estimate)"),
           f"- Recognized: {_ds_m(t.get('recognized'))}", f"- {_realization(t, cap=True)}"]
    cats = s.get("by_category") or []
    if cats:
        out += ["", "**Largest revenue categories** (by recognized):"]
        out += [f"{i}. {c.get('category')}: recognized {_ds_m(c.get('recognized'))} of modified "
                f"{_ds_m(c.get('modified'))}, {_realization(c)}" for i, c in enumerate(cats, 1)]
    if rows:
        out += ["", f"**By agency** (the agency that collects the revenue; top {min(limit, len(rows))} of "
                    f"{(ag or {}).get('total') or len(rows)} by recognized):"]
        out += [f"{i}. {r.get('name') or r.get('agency')}"
                + (" [citywide revenue as Checkbook files it, not this office's own]"
                   if _revenue_citywide_row(r) else "")
                + f": adopted {_ds_m(r.get('adopted'))} | modified "
                f"{_ds_m(r.get('modified'))} | recognized {_ds_m(r.get('recognized'))} | {_realization(r, floor)}"
                for i, r in enumerate(rows[:limit], 1)]
        if any(_revenue_citywide_row(r) for r in rows[:limit]):
            out.append(f"({_REVENUE_CITYWIDE_NOTE})")
    else:
        out += ["", "Revenue by agency is not available right now."]
    hist = [y for y in s.get("by_year") or [] if y.get("year")][-5:]
    if hist:
        out += ["", "**Recognized, recent closed years:** "
                + "; ".join(f"FY{y['year']}: {_ds_m(y.get('recognized'))}" for y in hist)]
    part = [y for y in s.get("partial") or [] if y.get("year")]
    if part:
        out.append("In progress (not final): " + "; ".join(
            f"FY{y['year']} recognized to date {_ds_m(y.get('recognized'))}" for y in part)
            + f". Ask with fiscal_year={part[-1]['year']} for its figures.")
    return "\n".join(out + tail)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_mwbe_spending(fiscal_year: Optional[int] = None, agency: str = "") -> str:
    """
    City payments to M/WBE firms (Checkbook NYC's minority- and women-owned business
    categories), citywide or for one agency, as the Spending page and the agency's
    Procurement tab show them, with M/WBE sub-vendor payments reported by primes
    stated apart, never added.

    Args:
        fiscal_year: NYC fiscal year of the payments. Defaults: citywide, the current
            year (the Spending page's); an agency, the pages' recent-years window.
        agency: Agency name, acronym or org id
    """
    fy = _budget_year_arg(fiscal_year)
    if fy is False:
        return f"fiscal_year must be a year such as {_current_fy() - 1}."
    if fy is not None and not 2010 <= fy <= _current_fy():
        return f"Checkbook payments on Databook run FY2010 to FY{_current_fy()}; FY{fy} is outside them."
    term = " ".join(str(agency or "").split())
    if not term and fy is None:
        fy = _current_fy()
    years, window, _ = await _spend_window(fy)
    label, page, params = "Citywide", f"{SPENDING_URL}?fiscal_year={fy}" if fy else SPENDING_URL, {}
    if term:
        facets = await _ds_get("/oce/transactions/facets", fiscal_year=fy)
        rows = (facets or {}).get("agency") or []
        if not rows:
            return _spend_unavailable(f"'{term}'")
        found = await _group_agency_strings(term, [r["value"] for r in rows])
        if not found:
            nycha = await _nycha_note(term)
            return nycha or (f"No agency in Checkbook's payments matches '{term}'; search_organizations finds the org.")
        if len(found) > 1:
            return (f"'{term}' matches {len(found)} agencies in Checkbook's payments; call again with one:\n"
                    + "\n".join(f"- {g['label']}" for g in found))
        g = found[0]
        label = g["label"]
        if g.get("org_id"):
            params = {"org_id": g["org_id"]}
            page = _agency_procurement_url(g["org_id"], label, g["spellings"][0])
        else:
            sp = g["spellings"][0]
            if len(g["spellings"]) > 1 or any(v["value"] != sp and sp.lower() in v["value"].lower() for v in rows):
                return (f"{label} cannot be read on its own here: the M/WBE figures match an agency name by "
                        f"substring, and '{sp}' is inside another agency's name. See get_spending for its payments.")
            params = {"agency": sp}
            page = _agency_procurement_url(None, label, sp)
    d = await _ds_get("/oce/spending/mwbe", fiscal_year=fy, **params)
    if d is None:
        return _spend_unavailable(f"{label}'s M/WBE payments" if term else "M/WBE firms")
    if not d.get("available"):
        return "Checkbook's M/WBE categories are not loaded on Databook right now, so no M/WBE figure can be given."
    cert, wo, em = d.get("certified_mwbe") or {}, d.get("woman_owned") or {}, d.get("emerging") or {}
    out = [f"**{label}: City payments to M/WBE firms, {window}**", f"Page: {page}", "",
           "**City payments** (Checkbook; money paid, not committed or registered amounts):",
           f"- Certified M/WBE: {_ds_m(cert.get('total_amount'))} in {int(cert.get('payment_count') or 0):,} payments",
           f"- Woman-owned: {_ds_m(wo.get('total_amount'))} in {int(wo.get('payment_count') or 0):,} payments "
           f"(a flag that overlaps the categories: not added to them)",
           f"- Emerging business (EBE): {_ds_m(em.get('total_amount'))} in {int(em.get('payment_count') or 0):,} payments"]
    cats = d.get("by_category") or []
    if cats:
        out += ["", "**By Checkbook's M/WBE category** (\"Non-M/WBE\" and \"Individuals and Others\" are not "
                    "certified M/WBE; the latter includes payees that are not businesses):"]
        out += [f"- {c.get('category')}: {_ds_m(c.get('total_amount'))} in {int(c.get('payment_count') or 0):,} payments"
                + (f" ({_spend_explorer_url(fy, mwbe_category=c.get('category'))})" if fy and not term else "")
                for c in cats]
    sub = d.get("sub_vendor_reported") or {}
    sc = sub.get("certified_mwbe") or {}
    if sc:
        out += ["", f"**M/WBE sub-vendors, {sub.get('label') or 'reported by primes'}:** "
                    f"{_ds_m(sc.get('total_amount'))} in {int(sc.get('payment_count') or 0):,} payments to certified "
                    f"M/WBE subs. That money is already inside the primes' payments above: never add the two."]
    out += ["", "No M/WBE share is printed: Databook's pages publish none, and a share depends on which payments "
                "it is taken over (all City payments include payroll and other non-vendor payees)."]
    return "\n".join(out)


def _cap_commitment_lines(d: dict, url: str) -> list:
    """A project's planned-commitment lines (CPDB capitalprojectscommitments), as the
    project page and the minor-project page (/capital/minor-projects/{maprojid}) list
    them: one row per budget line and planned date. Listed, never summed (their total
    is the planned-commitments measure above)."""
    c = d.get("commitments") or {}
    rows = c.get("rows") or []
    if not rows:
        return [f"\n**Planned commitment lines:** {c.get('reason') or 'none published'}"]
    out = [f"\n**Planned commitment lines (Capital Commitment Plan; {len(rows)}):**"]
    for r in rows[:15]:
        when = r.get("plancommdate_label") or r.get("plancommdate") or "date not published"
        try:
            amt = _cap_m(r.get("plannedcommit_total"))
        except (TypeError, ValueError):
            amt = "not published"
        out.append(f"- {when}: {r.get('commitmentdescription') or 'commitment'} ({r.get('typcname') or 'type not published'}), "
                   f"budget line {r.get('budgetline') or 'not published'}, planned {amt}")
    if len(rows) > 15:
        out.append(f"- ... and {len(rows) - 15} more on the project page: {url}")
    return out


# ============================================================================
# Prompts - Reusable templates for common analysis patterns
# ============================================================================

@mcp.prompt()
def analyze_agency(agency_name: str) -> str:
    """Generate a comprehensive analysis request for a NYC agency."""
    return f"""Please provide a comprehensive analysis of the {agency_name}:

1. Search for the organization and get its profile
2. Find recent City Record notices related to this agency
3. Search for capital projects they're managing
4. Look up their procurement contracts and solicitations
5. Check their budget allocation
6. Summarize key findings about budget, staffing, and current initiatives"""


@mcp.prompt()
def procurement_research(vendor_or_topic: str) -> str:
    """Research NYC procurement activity for a vendor or topic."""
    return f"""Research NYC procurement for "{vendor_or_topic}":

1. Search for relevant vendors and contracts
2. Look up open solicitations matching this topic
3. Get the agency's procurement profile (get_agency_procurement)
4. Identify what was actually paid, by year (get_spending): paid is never committed money"""


@mcp.prompt()  
def explore_database() -> str:
    """Get an overview of available NYC government data."""
    return """Help me understand what data is available in the NYC Government Databook:

1. Get the database overview to see all available data categories
2. Explain the key entities: organizations, people, contracts, capital projects
3. Show me some example searches I can do
4. Highlight any interesting statistics or trends"""


@mcp.prompt()
def job_search(criteria: str) -> str:
    """Search for NYC government job opportunities."""
    return f"""Search for NYC government jobs matching: "{criteria}"

1. Search available job postings
2. Show salary ranges and requirements
3. Identify which agencies are hiring for these roles
4. List any related civil service titles"""


# ============================================================================
# NYC Council Legislation Tools (intro.nyc)
# ============================================================================

# TTL cache for intro.nyc HTTP responses (5-minute expiry, 200 items max)
_legislation_cache = TTLCache(maxsize=200, ttl=300)


# ⚠ A failed read is remembered too, briefly: the hearing tools read the unauthenticated
# api.github.com (60 requests an hour per address), so a caller repeating a year that
# 404s or a fetch that fails must not spend that quota on every call (review 2026-11-14
# L21). Short, so a passing outage clears within two minutes.
_legislation_misses = TTLCache(maxsize=500, ttl=120)


async def _fetch_json(url: str) -> dict | list | None:
    """Fetch JSON from a URL with TTL caching to reduce load on intro.nyc. None when it
    is missing or cannot be read (both remembered for two minutes).

    TLS is always verified: there is no unverified retry, in production or anywhere
    (review 2026-11-14 L19). A local Python that lacks CA certificates is fixed there."""
    if url in _legislation_cache:
        logger.info(f"CACHE HIT: {url}")
        return _legislation_cache[url]
    if url in _legislation_misses:
        return None

    logger.info(f"HTTP FETCH: {url}")
    headers = {"User-Agent": "DatabookNYC-MCP/1.0"}
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                if resp.status == 404:
                    _legislation_misses[url] = True
                    return None
                resp.raise_for_status()
                data = await resp.json(content_type=None)
                _legislation_cache[url] = data
                return data
    except Exception as e:
        logger.error(f"HTTP FETCH ERROR ({url}): {exc_str(e)}")
        _legislation_misses[url] = True
        return None


# ---- Council bills and local laws: read from Databook's copy -----------------------
# The copy (`council_bills`, refresh_council_legislation.py, four times a day) replaced a live read
# of the GitHub mirror, one request per bill, capped at 1,000 bills a year and at 60
# requests an hour: defects 21, 22, 31 (modules/councilbills).


async def _bill_sync():
    """The newest load of the copy (mirror_synced_at, loaded_at, bills), or None when
    the copy is not loaded: said as such, never read as "no bills"."""
    try:
        return await query_one(
            f"SELECT mirror_synced_at, loaded_at, bills FROM {councilbills.SYNC_TABLE} ORDER BY id DESC LIMIT 1")
    except asyncpg.UndefinedTableError:
        return None
    except Exception as e:  # noqa: BLE001
        logger.error(f"council_bills copy unreadable: {exc_str(e)}")
        return None


def _bill_notes(sync) -> str:
    stale = councilbills.staleness(sync.get("mirror_synced_at"), sync.get("loaded_at"))
    return ("\n\n" + (stale + "\n" if stale else "")
            + councilbills.as_of_line(sync.get("mirror_synced_at"), sync.get("loaded_at")))


def _like(text: str) -> str:
    return "%" + re.sub(r"([\\%_])", r"\\\1", text.strip()) + "%"


def _bill_line(r: dict, title_chars: int = 400) -> str:
    law = councilbills.local_law_text(r.get("local_law"))
    url = councilbills.bill_url(r["file"])
    sponsors = r.get("sponsors") or []
    lead = sponsors[0] if sponsors else "none listed"
    more = f" (+{len(sponsors) - 1} co-sponsors)" if len(sponsors) > 1 else ""
    return (f"- **{r['file']}**" + (f" → {law}" if law else "") + f": {r.get('name') or '(no name)'}\n"
            f"  {councilbills.cut(r.get('title'), title_chars, url)}\n"
            f"  Status: {r.get('status') or 'unknown'} | Introduced: {r.get('intro_date') or 'unknown'}"
            f" | Lead sponsor: {lead}{more}\n"
            f"  [intro.nyc]({url})")


_BILL_COLS = ("file, intro_number, intro_year, name, title, status, committee, intro_date, local_law, "
              "ll_year, ll_number, enactment_date, council_vote_date, mayor_action, mayor_action_date, sponsors")


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def search_legislation(
    query_text: str,
    year: Optional[int] = None,
    status: Optional[str] = None,
    limit: int = 20
) -> str:
    """
    Search NYC Council bills (Introductions) by words in the bill's plain-language name,
    its legal title or its summary. Every bill in Databook's copy (refreshed four times a day) of the Council's
    Legistar records is searched (1996 on); the output says how many matched and how
    many it shows, newest first.

    Args:
        query_text: Words to find, as a phrase (e.g. "litter basket", "e-bike")
        year: Only bills INTRODUCED in this year (optional; default: every year)
        status: Only bills whose status contains this (e.g. "Enacted", "Committee",
            "Filed"). Optional.
        limit: Most bills to print (default 20, max 50)

    Returns:
        "N bills match", then the newest `limit` of them with status, introduced date,
        lead sponsor and intro.nyc link
    """
    limit = max(1, min(limit, 50))
    q = (query_text or "").strip()
    if not q:
        return "Give words to search for (e.g. \"litter basket\")."
    sync = await _bill_sync()
    if not sync:
        return councilbills.UNAVAILABLE
    where = ["(name ILIKE $1 OR title ILIKE $1 OR summary ILIKE $1)"]
    args = [_like(q)]
    if year:
        args.append(int(year))
        where.append(f"intro_year = ${len(args)}")
    if status:
        args.append(_like(status))
        where.append(f"status ILIKE ${len(args)}")
    w = " AND ".join(where)
    total = (await query_one(f"SELECT count(*) AS n FROM {councilbills.TABLE} WHERE {w}", *args))["n"]
    scope = (f" introduced in {year}" if year else "") + (f" with status containing '{status}'" if status else "")
    if not total:
        return (f"No NYC Council bill{scope} has '{q}' in its name, title or summary "
                f"(searched {sync['bills']:,} bills)." + _bill_notes(sync))
    args.append(limit)
    rows = await query(
        f"SELECT {_BILL_COLS} FROM {councilbills.TABLE} WHERE {w} "
        f"ORDER BY intro_date DESC NULLS LAST, intro_year DESC, intro_number DESC LIMIT ${len(args)}", *args)
    shown = f"all {total}" if total <= limit else f"the newest {len(rows)} of {total}"
    header = (f"**{total} NYC Council bill(s){scope} match '{q}'** in name, title or summary "
              f"(searched {sync['bills']:,} bills); showing {shown}, newest first.\n\n")
    return header + "\n".join(_bill_line(r) for r in rows) + _bill_notes(sync)


def _detail_from_row(r: dict) -> dict:
    """A copy row in the shape intro.nyc serves, for the formatter."""
    hist = r.get("history")
    if isinstance(hist, str):
        hist = json.loads(hist)
    return {"File": r["file"], "Name": r.get("name"), "Title": r.get("title"), "Summary": r.get("summary"),
            "StatusName": r.get("status"), "BodyName": r.get("committee"),
            "IntroDate": str(r.get("intro_date") or ""), "EnactmentDate": str(r.get("enactment_date") or ""),
            "LocalLaw": r.get("local_law"), "Sponsors": [{"FullName": s} for s in (r.get("sponsors") or [])],
            "History": hist or []}


def _format_bill(bill: dict, number: str, year: int, source_note: str, other_years: list) -> str:
    file = bill.get("File") or f"Int {number}-{year}"
    m = re.match(r"^\s*int\s+(\d{1,4})-(\d{4})", str(file), re.I)
    if m:
        file = f"Int {int(m.group(1)):04d}-{m.group(2)}"
    url = councilbills.bill_url(file)
    history = bill.get("History") or []
    e = councilbills.enactment(history)
    law = councilbills.local_law_text(bill.get("LocalLaw"))
    lines = [f"**{file}**" + (f" → {law}" if law else "") + (f": {bill['Name']}" if bill.get("Name") else ""), ""]
    if other_years:
        lines += [f"_There is also an Int {number} in {', '.join(str(y) for y in other_years)} "
                  f"(bill numbers restart each session); pass year= for another._", ""]
    lines += [f"**{bill.get('Title') or 'Untitled'}**", "",
              f"Status: **{bill.get('StatusName') or 'unknown'}**",
              f"Committee: {bill.get('BodyName') or 'none'}",
              f"Introduced: {councilbills.day(bill.get('IntroDate')) or 'unknown'}"]
    lines += councilbills.enactment_lines(e, bill.get("LocalLaw"), bill.get("EnactmentDate"))
    for h in reversed(history):
        t = h.get("Tally") if isinstance(h.get("Tally"), dict) else (
            councilbills.tally(h["Votes"]) if h.get("Votes") else None)
        if t and (h.get("Action") or "").strip() == councilbills.COUNCIL_APPROVED:
            break   # the Council-vote line above already carries this roll call
        if t:
            lines.append(f"Most recent roll call ({councilbills.day(h.get('Date')) or 'undated'}, "
                         f"{h.get('BodyName') or ''}, {(h.get('Action') or '').strip()}): {councilbills.vote_line(t)}")
            break
    summary = bill.get("Summary") or ""
    lines += ["", "**Summary:** " + (councilbills.cut(summary, 1500, url) if summary else "none published")]
    sponsors, requested = councilbills.split_sponsors(
        [s.get("FullName", "") for s in (bill.get("Sponsors") or []) if s.get("FullName")])
    lines += ["", f"**Sponsors ({len(sponsors)}):**"] + [f"  - {s}" for s in sponsors]
    if requested:
        lines.append("Introduced " + "; ".join(requested) + " (not counted as a sponsor)")
    events = councilbills.dedupe_history(history)
    merged = len(history) - len(events)
    shown = events[-8:]
    span = f"all {len(events)}" if len(events) <= 8 else f"the last {len(shown)} of {len(events)}"
    lines += ["", f"**Legislative history** ({span} event{'' if len(events) == 1 else 's'}"
              + (f"; {merged} repeated entr{'y' if merged == 1 else 'ies'} of the same action, day and body shown once"
                 if merged else "") + "):"]
    for h in shown:
        lines.append(f"  - **{councilbills.day(h.get('Date')) or 'undated'}**: "
                     f"{(h.get('Action') or '').strip()} ({h.get('BodyName') or ''})")
    lines += ["", f"[intro.nyc]({url}) · {source_note}"]
    return "\n".join(lines).strip()


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_legislation_detail(intro_number: str, year: Optional[int] = None) -> str:
    """
    Full details of one NYC Council bill (Introduction): name, title, status, the
    Council's vote (date and every vote value: Yes, No, Abstain, Absent, ...), what the
    Mayor did (signed, returned unsigned, vetoed, veto overridden), the local law it
    became, summary, sponsors and history.

    Args:
        intro_number: The bill number, with or without leading zeros or "Int"
            (e.g. "30", "0030", "Int 0994-2024")
        year: The year the bill was INTRODUCED. Optional: without it, the newest bill
            with that number is shown and other years holding the number are named.

    Returns:
        Bill details, live from intro.nyc (Databook's copy if intro.nyc is unreachable)
    """
    parsed = councilbills.parse_intro(intro_number)
    if not parsed:
        return f"'{intro_number}' is not a bill number (try \"30\", \"0030\" or \"Int 0030-2026\")."
    number, named_year = parsed
    year = int(year) if year else named_year
    sync = await _bill_sync()
    other_years, row = [], None
    if sync:
        rows = await query(
            f"SELECT {_BILL_COLS}, summary, history::text AS history FROM {councilbills.TABLE} WHERE intro_number = $1 "
            f"ORDER BY intro_year DESC", number)
        if not year and rows:
            year = rows[0]["intro_year"]
            other_years = [r["intro_year"] for r in rows[1:]]
        row = next((r for r in rows if r["intro_year"] == year), None)
    year_note = ""
    if not year:
        year = councilbills.current_year()
        year_note = f" (no year given and Databook's copy is not loaded, so {year} was assumed)"
    bill = await _fetch_json(f"https://intro.nyc/{number}-{year}.json")
    if bill:
        note = "_Read live at intro.nyc (NYC Council Legistar)._"
    elif row:
        bill = _detail_from_row(row)
        note = "_intro.nyc did not answer; this is Databook's copy._" + _bill_notes(sync).replace("\n\n", " ", 1)
    else:
        return (f"Bill Int {number}-{year}{year_note} was not found on intro.nyc"
                + (" or in Databook's copy" if sync else "")
                + ". Check the year it was INTRODUCED (bill numbers restart each session).")
    return _format_bill(bill, number, year, note, other_years)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_council_member(
    slug: Optional[str] = None,
    name: Optional[str] = None,
    district: Optional[int] = None,
) -> str:
    """
    A NYC Council member's profile: district, role, contact, and the posts they hold
    TODAY, each labelled by kind (committee, subcommittee, caucus, delegation, ...).
    Find the member by district number, by name, or by URL slug.

    Data: the Council's Legistar records (jehiah/nyc_legislation mirror) for posts and
    contact; the Council's own roster on NYC Open Data (uvw5-9znb) for districts.

    Args:
        slug: Member slug, e.g. "lincoln-restler" (a full name also works here)
        name: Member name or part of it, e.g. "Restler", "Gale Brewer"
        district: Council district number 1-51, e.g. 33 ("who represents District 33?")

    Returns:
        The member's profile, or the candidates when a name matches several people
    """
    today = hearingcalendar.now_ny().date()
    roster, roster_err = await _council_roster()

    def roster_line(row):
        span = f"{row['start'].isoformat() if row['start'] else '?'} to {row['end'].isoformat() if row['end'] else '?'}"
        return f"District {row['district']} ({span})"

    person, picked = None, None
    if district is not None:
        try:
            district = int(district)
        except (TypeError, ValueError):
            return f"'{district}' is not a Council district number (1-51)."
        if not 1 <= district <= 51:
            return f"There is no Council District {district}: New York City has districts 1-51."
        if roster is None:
            return ("The Council's district roster could not be read right now, so a member cannot be found "
                    "by district. Try again shortly, or look up the member by name.")
        picked = councilmembers.member_for_district(roster, district, today)
        if not picked:
            return (f"The Council's roster ({councilmembers.ROSTER_SOURCE}) lists no member sitting for "
                    f"District {district} on {today.isoformat()}; the seat may be vacant or the roster behind. "
                    "See https://council.nyc.gov/districts/.")
        person = await _fetch_person(councilmembers.slugify(picked["name"]))
        if person and str(person.get("ID")) != str(picked["person_id"]):
            person = None
        if not person:
            return (f"District {district} is represented by **{picked['name']}** ({roster_line(picked)}, per "
                    f"{councilmembers.ROSTER_SOURCE}); their Legistar record could not be read right now.")
    else:
        term = (name or slug or "").strip()
        if not term:
            return "Give a district number, a name, or a slug (e.g. district=33, name=\"Restler\")."
        person = await _fetch_person(councilmembers.slugify(term))
        if not person:
            matches = councilmembers.find_by_name(roster or [], term, today)
            if len(matches) == 1:
                picked = matches[0]
                person = await _fetch_person(councilmembers.slugify(picked["name"]))
            elif len(matches) > 1:
                lines = [f"- {m['name']}: {roster_line(m)} — get_council_member(name=\"{m['name']}\")"
                         for m in matches[:15]]
                more = f"\n({len(matches) - 15} more not shown: add a word to the name.)" if len(matches) > 15 else ""
                return f"'{term}' matches {len(matches)} people on the Council's roster:\n" + "\n".join(lines) + more
            if not person:
                hint = (" (the Council's district roster could not be read right now, so only an exact "
                        "name or slug works)" if roster is None else "")
                return (f"No Council member matches '{term}'{hint}. Try a last name (name=\"Restler\"), a "
                        "district (district=33) or a slug (\"lincoln-restler\").")

    slug_out = person.get("Slug") or councilmembers.slugify(person.get("FullName") or "")
    seat = councilmembers.term_for_person(roster or [], person.get("ID"), today)
    # a body listed under two names (a renamed committee) is shown under the name that last met, from the
    # stored hearings (modules/councilhearings); unread, both names are shown as one post
    last_met = {}
    renamed = [n for g in councilmembers.renamed_groups(person, today) for n in g]
    if renamed:
        try:
            rows = await query("SELECT body_name, max(starts_at) AS last FROM council_hearings "
                               "WHERE body_name = ANY($1::text[]) AND starts_at <= now() GROUP BY body_name", renamed)
            last_met = {r["body_name"]: r["last"] for r in rows}
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[council] last meetings of renamed bodies unread: {exc_str(e)}")
    posts = councilmembers.current_posts(person, today, last_met)
    council_role = ", ".join(t for t, _ in posts.get("council", [])) or None

    out = [f"**{person.get('FullName') or slug_out}**", ""]
    if seat:
        sitting = seat["start"] and seat["end"] and seat["start"] <= today <= seat["end"]
        out.append(f"District: **{seat['district']}**" + ("" if sitting else " (former; their last term)")
                   + f", term {seat['start'].isoformat() if seat['start'] else '?'} to "
                   f"{seat['end'].isoformat() if seat['end'] else '?'}")
    elif roster is None:
        out.append("District: not available (the Council's district roster could not be read right now)")
    else:
        out.append("District: not on the Council's roster")
    if council_role:
        out.append(f"Role: {council_role}")
    else:
        last = councilmembers.last_council_term(person)
        out.append("Role: not a sitting Council member today"
                   + (f" (last Council term ended {(last.get('End') or '')[:10]})" if last else ""))
    out += [f"Email: {person.get('Email') or 'not listed'}", f"Website: {person.get('WWW') or 'not listed'}"]
    for label, key in (("District office", "DistrictOffice"), ("Legislative office", "LegislativeOffice")):
        o = person.get(key) or {}
        addr = ", ".join(x.strip() for x in (o.get("Address"), o.get("City")) if x and x.strip())
        if addr:
            out.append(f"{label}: {addr}" + (f", {o.get('State')} {o.get('Zip') or ''}".rstrip() if o.get("State") else ""))

    out += ["", f"**Posts held today ({today.isoformat()}, New York)**, by kind as the Council's Legistar names the body:"]
    shown = 0
    for kind in councilmembers.KIND_ORDER:
        if kind == "council" or not posts.get(kind):
            continue
        out.append(f"{councilmembers.KIND_HEADINGS[kind]} ({len(posts[kind])}):")
        out += [f"  - {t}: {b}" for t, b in posts[kind]]
        shown += 1
    if not shown:
        out.append("  None on record today.")
    out += ["", f"Sources: Legistar person record via the jehiah/nyc_legislation mirror; district from "
            f"{councilmembers.ROSTER_SOURCE}."]
    out.append(f"[Legislative record on intro.nyc](https://intro.nyc/councilmembers/{slug_out})")
    return "\n".join(out)


# The Council's district roster: small (558 rows), changes once a term.
_council_roster_cache = TTLCache(maxsize=1, ttl=3600)


async def _council_roster():
    """(roster, None) or (None, error). Read as row_to_json so the CSV's column spelling
    ('Council Member ID') and Socrata's ('council_member_id') both parse."""
    if "roster" in _council_roster_cache:
        return _council_roster_cache["roster"], None
    try:
        rows = await query("SELECT row_to_json(c)::text AS j FROM ccmembers c")
        roster = councilmembers.parse_roster(json.loads(r["j"]) for r in rows)
    except Exception as e:
        logger.error(f"[council] ccmembers roster unreadable: {exc_str(e)}")
        return None, exc_str(e)
    if not roster:
        logger.error("[council] ccmembers roster parsed to zero rows")
        return None, "empty"
    _council_roster_cache["roster"] = roster
    return roster, None


async def _fetch_person(slug: str):
    if not slug:
        return None
    p = await _fetch_json(f"https://raw.githubusercontent.com/jehiah/nyc_legislation/master/people/{slug}.json")
    return p if isinstance(p, dict) and p.get("OfficeRecords") is not None else None


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_recent_legislation(
    year: Optional[int] = None,
    status: Optional[str] = None,
    limit: int = 10
) -> str:
    """
    The most recently INTRODUCED NYC Council bills, newest first, with each bill's
    plain-language name and full title. Read from Databook's copy (refreshed four times a day) of the
    Council's Legistar records; the output says how many bills there are and how many
    it shows.

    Args:
        year: Only bills introduced in this year (optional; default: the newest bills
            of any year, i.e. the current session)
        status: Only bills whose status contains this (e.g. "Enacted", "Committee"). Optional.
        limit: Most bills to print (default 10, max 30)

    Returns:
        The newest bills with status, introduced date, lead sponsor and link
    """
    limit = max(1, min(limit, 30))
    sync = await _bill_sync()
    if not sync:
        return councilbills.UNAVAILABLE
    where, args = [], []
    if year:
        args.append(int(year))
        where.append(f"intro_year = ${len(args)}")
    if status:
        args.append(_like(status))
        where.append(f"status ILIKE ${len(args)}")
    w = ("WHERE " + " AND ".join(where)) if where else ""
    total = (await query_one(f"SELECT count(*) AS n FROM {councilbills.TABLE} {w}", *args))["n"]
    scope = (f" of {year}" if year else "") + (f" with status containing '{status}'" if status else "")
    if not total:
        return f"No NYC Council bills{scope} in Databook's copy." + _bill_notes(sync)
    args.append(limit)
    rows = await query(
        f"SELECT {_BILL_COLS} FROM {councilbills.TABLE} {w} "
        f"ORDER BY intro_date DESC NULLS LAST, intro_year DESC, intro_number DESC LIMIT ${len(args)}", *args)
    header = (f"**Most recently introduced NYC Council bills{scope}:** the newest {len(rows)} of "
              f"{total:,}, newest first.\n\n")
    return header + "\n".join(_bill_line(r, title_chars=600) for r in rows) + _bill_notes(sync)


_MAYOR_WORDS = {
    "signed": "signed by the Mayor {d}",
    "returned unsigned": "returned UNSIGNED by the Mayor {d} (law under the City Charter rule)",
    "charter rule": "not signed; law under the City Charter rule",
    "veto overridden": "vetoed {d}; veto overridden by the Council",
    "vetoed": "vetoed {d}",
}


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_local_laws(year: Optional[int] = None, limit: int = 20) -> str:
    """
    NYC local laws ENACTED in a year (Local Law 1 of that year onward), newest first,
    with the total enacted so far. A local law's year is the year it was enacted; the
    bill it came from may have been introduced years earlier (Local Law 23 of 2026 is
    Int 0994-2024). Each law says whether the Mayor signed it, returned it unsigned
    (it became law under the City Charter rule) or vetoed it and was overridden.

    Args:
        year: Year of enactment (default: this year, in New York)
        limit: Most laws to print (default 20, max 50)

    Returns:
        "N local laws enacted in YEAR", then the newest `limit` of them
    """
    limit = max(1, min(limit, 50))
    year = int(year) if year else councilbills.current_year()
    sync = await _bill_sync()
    if not sync:
        return councilbills.UNAVAILABLE
    total = (await query_one(f"SELECT count(*) AS n FROM {councilbills.TABLE} WHERE ll_year = $1", year))["n"]
    so_far = " so far" if year == councilbills.current_year() else ""
    if not total:
        return (f"No local laws of {year} in Databook's copy (a local law's year is its enactment year)."
                + _bill_notes(sync))
    rows = await query(
        f"SELECT {_BILL_COLS} FROM {councilbills.TABLE} WHERE ll_year = $1 ORDER BY ll_number DESC LIMIT $2",
        year, limit)
    top = rows[0]["ll_number"]
    shown = (f"all {total}" if total <= limit
             else f"the newest {len(rows)} (Local Laws {rows[-1]['ll_number']}–{top})")
    out = [f"**{total} NYC local laws enacted in {year}{so_far}** (highest number: Local Law {top} of {year}); "
           f"showing {shown}, newest first. A law's year is its enactment year; its bill may be older.\n"]
    for r in rows:
        url = councilbills.bill_url(r["file"])
        mayor = _MAYOR_WORDS.get(r.get("mayor_action"), "the Mayor's action is not recorded").format(
            d=r.get("mayor_action_date") or "")
        out.append(f"- **Local Law {r['ll_number']} of {year}** ({r['file']}, introduced "
                   f"{r.get('intro_date') or 'unknown'}): {r.get('name') or councilbills.cut(r.get('title'), 200, url)}\n"
                   f"  Council vote: {r.get('council_vote_date') or 'not recorded'} | "
                   f"Enacted: {r.get('enactment_date') or 'unknown'} | {mayor}\n"
                   f"  [intro.nyc]({url}/local-law)")
    return "\n".join(out) + _bill_notes(sync)


# ============================================================================
# NYC Council Hearing / Event Tools
# ============================================================================

# Council hearing calendar rules (what is upcoming, in New York time; which agency a
# committee oversees) live in modules/hearingcalendar, pure and tested.
_HEARING_FETCHES = asyncio.Semaphore(8)


async def _hearing_listing(year: int):
    """The mirror's event files for one year, or None when the listing cannot be read
    (said as such: an unreadable calendar is not an empty one)."""
    entries = await _fetch_json(f"https://api.github.com/repos/jehiah/nyc_legislation/contents/events/{year}")
    if not isinstance(entries, list):
        return None
    out = []
    for e in entries:
        ev = hearingcalendar.parse_event_filename(e.get("name", ""), year)
        if ev:
            out.append(ev)
    return out


async def _hearing_event(ev: dict):
    async with _HEARING_FETCHES:
        return await _fetch_json(
            f"https://raw.githubusercontent.com/jehiah/nyc_legislation/master/events/{ev['year']}/{ev['filename']}")


async def _calendar_synced():
    """When the mirror last synced the Council's events, as an instant ('2026-10-12 20:45:00+00:00'; the text
    boundary, dates_shown, writes it in New York time), or None."""
    s = await _fetch_json("https://raw.githubusercontent.com/jehiah/nyc_legislation/master/last_sync.json")
    v = s.get("Events") if isinstance(s, dict) else None
    return f"{v[:10]} {v[11:16]}:00+00:00" if isinstance(v, str) and len(v) >= 16 else None


async def _find_event(event_id: str, year=None):
    """(listing entry, years searched, unreadable years). Looks in the year asked for,
    then this year, last year and next year (New York), so an event is found without
    its year; until 2026-10-12 a wrong or missing year read as "not found"."""
    event_id = str(event_id).strip()
    this = hearingcalendar.now_ny().year
    years = []
    for y in ([int(year)] if year else []) + [this, this - 1, this + 1]:
        if y not in years:
            years.append(y)
    unread = []
    for y in years:
        listing = await _hearing_listing(y)
        if listing is None:
            unread.append(y)
            continue
        ev = next((e for e in listing if e["event_id"] == event_id), None)
        if ev:
            return ev, years, unread
    return None, years, unread


def _hearing_line(ev: dict, data, label: str) -> str:
    committee = ev["committee_slug"].replace("-", " ").title()
    agenda = ""
    location = ""
    if hearingcalendar.event_status(data) == "deferred":
        label = "DEFERRED (not to be held as listed)"
    if data:
        committee = data.get("BodyName") or committee
        location = data.get("Location") or ""
        matters, _ = hearingcalendar.agenda_matters(data.get("Items", []))
        bills = [f"{m['file']}: {m['name'][:60]}" for m in matters if m["on_agenda"]]
        if bills:
            agenda = f"\n  Agenda ({len(bills)} items): " + "; ".join(bills[:3]) + (
                f" +{len(bills) - 3} more" if len(bills) > 3 else "")
        else:
            agenda = "\n  Agenda: no items posted yet"
    else:
        agenda = "\n  (event details could not be read; date, time and committee are the calendar listing's)"
    url = (data or {}).get("InSiteURL") or (
        f"https://legistar.council.nyc.gov/MeetingDetail.aspx?LEGID={ev['event_id']}&GID=61" if ev["event_id"] else "")
    return (f"- {label}: **{hearingcalendar.when_text(ev['start'])}** — {committee}"
            + (f"\n  {location}" if location else "") + agenda
            + (f"\n  [Legistar]({url})" if url else "")
            + (f" · Event ID: {ev['event_id']} (year {ev['year']})" if ev["event_id"] else ""))


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_upcoming_hearings(
    days_ahead: int = 14,
    days_behind: int = 0,
    limit: int = 50,
    committee: Optional[str] = None,
) -> str:
    """
    NYC Council hearings and meetings (committee hearings and Stated Meetings) from
    now forward, soonest first, in New York time. A hearing later today is upcoming.
    The output states how many events the window holds and how many it shows.

    Data: the Council's Legistar calendar via the jehiah/nyc_legislation mirror.

    Args:
        days_ahead: Days ahead to include, through the end of that day (default 14, max 60)
        days_behind: Also list hearings HELD in the past N days, separately, newest
            first (default 0: none)
        limit: Most events to print per list (default 50, max 50)
        committee: Optional committee words, e.g. "land use", "sanitation",
            "city council" (Stated Meetings)

    Returns:
        Upcoming hearings (and, if asked, held ones), each with committee, place,
        agenda preview, Legistar link and event id (for get_hearing_detail)
    """
    limit = max(1, min(limit, 50))
    days_ahead = max(0, min(days_ahead, 60))
    days_behind = max(0, min(days_behind, 60))
    now, end, start = hearingcalendar.window(None, days_ahead, days_behind)

    events, unread = [], []
    for year in sorted({start.year, now.year, end.year}):
        listing = await _hearing_listing(year)
        if listing is None:
            unread.append(year)
            continue
        events += listing
    if unread and not events:
        return ("The Council hearing calendar could not be read right now (the mirror's event listing "
                "for " + ", ".join(map(str, unread)) + " did not load). Try again shortly; this is not "
                "an empty calendar.")
    if committee:
        events = [e for e in events if hearingcalendar.matches_committee(e, committee)]
    upcoming, held = hearingcalendar.split_events(events, now, days_ahead, days_behind)

    shown_up, shown_held = upcoming[:limit], held[:limit]
    details = await asyncio.gather(*(_hearing_event(e) for e in shown_up + shown_held))
    det_up, det_held = details[:len(shown_up)], details[len(shown_up):]
    statuses = [hearingcalendar.event_status(d) for d in det_up]
    n_deferred, n_unknown = statuses.count("deferred"), statuses.count("unknown")

    scope = f" for committees matching '{committee}'" if committee else ""
    out = [f"**NYC Council hearings{scope}** (New York time; now {hearingcalendar.when_text(now)})", ""]
    status_note = ""
    if n_deferred:
        status_note = (f" {n_deferred} of {'them' if len(shown_up) == len(upcoming) else f'the {len(shown_up)} shown'}"
                       f" {'is' if n_deferred == 1 else 'are'} marked DEFERRED by the Council and will not be held as listed.")
    out.append(f"**Upcoming, {datetext.month_day(now) if now.year == end.year else datetext.date(now)} through {datetext.date(end)}: "
               f"{len(upcoming)} event{'s' if len(upcoming) != 1 else ''}"
               + (f"; showing the first {len(shown_up)}, soonest first" if len(shown_up) < len(upcoming)
                  else (", soonest first" if upcoming else "")) + ".**" + status_note)
    out += [_hearing_line(e, d, "Upcoming") for e, d in zip(shown_up, det_up)]
    if len(shown_up) < len(upcoming):
        out.append(f"- {len(upcoming) - len(shown_up)} more upcoming events, the last on "
                   f"{upcoming[-1]['date_str']}, are not shown: call again with fewer days_ahead or a "
                   f"committee filter.")
    if days_behind:
        out += ["", f"**Held, {datetext.date(start)} until now: {len(held)} event"
                f"{'s' if len(held) != 1 else ''}"
                + (f"; showing the {len(shown_held)} most recent" if len(shown_held) < len(held) else
                   (", most recent first" if held else "")) + ".**"]
        out += [_hearing_line(e, d, "Held") for e, d in zip(shown_held, det_held)]
    if unread:
        out += ["", "Not covered: the calendar for " + ", ".join(map(str, unread))
                + " could not be read, so its events are missing from these counts."]
    synced = await _calendar_synced()
    out += ["", "Status: each listed event's own status on the Council's Legistar calendar, which marks a "
            "postponed meeting \"Deferred\" (it has no separate cancelled status)"
            + (f", as of the mirror's last calendar sync, {synced}" if synced else
               "; when the mirror last synced could not be read")
            + (f". {n_unknown} event{'s' if n_unknown != 1 else ''} could not be read, so {'its' if n_unknown == 1 else 'their'} "
               "status is unknown" if n_unknown else "")
            + f". A hearing can be deferred after that: confirm on the Council's calendar, {hearingcalendar.CALENDAR_URL}"]
    return "\n".join(out)


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_hearing_detail(event_id: str, year: Optional[int] = None) -> str:
    """
    Full details of one NYC Council hearing or meeting: committee, date and time (New
    York), place, whether the Council's calendar marks it deferred, the matters on
    its agenda in agenda order (procedural entries such as roll call and invocation
    are counted, not listed), attendance, and document/video links.

    Data: the Council's Legistar calendar via the jehiah/nyc_legislation mirror.

    Args:
        event_id: The Legistar event ID (e.g., "22756"), from get_upcoming_hearings
        year: Optional; the event is found without it (this, last and next year are searched)

    Returns:
        Hearing details with agenda matters, attendance, and links
    """
    ev, years, unread = await _find_event(event_id, year)
    if not ev:
        if unread and len(unread) == len(years):
            return "The Council hearing calendar could not be read right now. Try again shortly."
        searched = ", ".join(str(y) for y in years if y not in unread)
        miss = f" ({', '.join(map(str, unread))} could not be read)" if unread else ""
        return (f"Event {event_id} is not on the Council's calendar for {searched}{miss}. "
                "Use get_upcoming_hearings to find valid event IDs.")
    event = await _hearing_event(ev)
    if not event:
        return f"Event {event_id} could not be read right now. Try again shortly."

    deferred = hearingcalendar.event_status(event) == "deferred"
    held = ev["start"] < hearingcalendar.now_ny()
    when_note = ("DEFERRED: the Council's calendar marks this meeting deferred; it will not be held as listed"
                 if deferred else ("held" if held else "upcoming"))
    found_note = (f"\n(Found in the {ev['year']} calendar, not {year}.)"
                  if year and int(year) != ev["year"] else "")

    items = event.get("Items", []) or []
    matters, procedural = hearingcalendar.agenda_matters(items)
    on_agenda = [m for m in matters if m["on_agenda"]]
    off_agenda = [m for m in matters if not m["on_agenda"]]

    def line(i, m):
        link = f" [intro.nyc](https://intro.nyc/{m['file'][4:]})" if m["file"].startswith("Int ") else ""
        kind = f" ({m['type']})" if m["type"] else ""
        act = f"\n     Action: {m['action']}" if m["action"] else ""
        return f"  {i}. **{m['file']}**{kind}{link}\n     {m['name'][:160]}{act}"

    agenda = [line(i, m) for i, m in enumerate(on_agenda, 1)]
    if off_agenda:
        agenda += ["", f"Also recorded at the meeting, not on the printed agenda ({len(off_agenda)}):"]
        agenda += [line(i, m) for i, m in enumerate(off_agenda, len(on_agenda) + 1)]
    repeats = sum(1 for it in items if (it.get("MatterFile") or "").strip()) - len(matters)
    notes = []
    if procedural:
        notes.append(f"{procedural} procedural entr{'y' if procedural == 1 else 'ies'} (roll call, invocation, "
                     "minutes, section headings) not listed")
    if repeats > 0:
        notes.append(f"{repeats} repeat listing{'s' if repeats != 1 else ''} of the same matter (filed again "
                     "under another calendar of the meeting) folded into one")
    if notes:
        agenda += ["", "(" + "; ".join(notes) + ".)"]

    roll_call = ""
    for item in items:
        if item.get("RollCall"):
            present = [r["FullName"] for r in item["RollCall"] if r.get("Value") == "Present"]
            absent = [r["FullName"] for r in item["RollCall"] if r.get("Value") in ("Absent", "Medical")]
            roll_call = f"\n**Attendance** ({len(present)} present, {len(absent)} absent):\n"
            roll_call += f"  Present: {', '.join(present)}\n"
            if absent:
                roll_call += f"  Absent: {', '.join(absent)}\n"
            break

    links = []
    if event.get("AgendaFile"):
        links.append(f"[Agenda PDF]({event['AgendaFile']})")
    if event.get("MinutesFile"):
        links.append(f"[Minutes PDF]({event['MinutesFile']})")
    if event.get("VideoPath"):
        links.append(f"[Video]({event['VideoPath']})")
    if event.get("InSiteURL"):
        links.append(f"[Legistar]({event['InSiteURL']})")
    links.append(f"[Council calendar]({hearingcalendar.CALENDAR_URL})")

    comment = (event.get("Comment") or "").strip()
    out = [f"# {event.get('BodyName') or ev['committee_slug'].replace('-', ' ').title()}", "",
           f"**When:** {hearingcalendar.when_text(ev['start'])} ({when_note}){found_note}",
           f"**Where:** {event.get('Location') or 'not stated in the calendar'}"]
    if comment:
        out.append(f"**Note on the calendar:** {comment}")
    out.append(f"**Agenda status:** {event.get('AgendaStatusName') or 'not stated'} · "
               f"**Minutes:** {event.get('MinutesStatusName') or 'not stated'}")
    out += ["", f"## Agenda ({len(on_agenda)} matter{'s' if len(on_agenda) != 1 else ''}, in agenda order)", ""]
    out += agenda if (on_agenda or off_agenda) else ["  No agenda matters are posted for this event yet."]
    if roll_call:
        out.append(roll_call)
    out += ["", " · ".join(links)]
    return "\n".join(out).strip()


@mcp.tool(annotations=READ_ONLY_ANNOTATIONS)
@log_tool_call
async def get_hearing_briefing(event_id: str, year: Optional[int] = None) -> str:
    """
    A data brief for one NYC Council hearing: its agenda, the agency the committee
    oversees (from a curated committee-to-agency map, resolved to the org), that
    agency's procurement as its Databook Procurement tab states it, and its recent
    City Record notices. The agency data describes the agency, not the bills: it is
    context, never evidence about any agenda item. A committee that oversees no
    single agency (Finance, Land Use, Stated Meetings) gets the agenda alone, said so.

    Args:
        event_id: The Legistar event ID (e.g., "22756"), from get_upcoming_hearings
        year: Optional; the event is found without it (this, last and next year are searched)
    """
    ev, years, unread = await _find_event(event_id, year)
    if not ev:
        if unread and len(unread) == len(years):
            return "The Council hearing calendar could not be read right now. Try again shortly."
        return (f"Event {event_id} is not on the Council's calendar for "
                f"{', '.join(str(y) for y in years if y not in unread)}. "
                "Use get_upcoming_hearings to find valid event IDs.")
    event = await _hearing_event(ev)
    if not event:
        return f"Event {event_id} could not be read right now. Try again shortly."

    committee = event.get("BodyName") or ev["committee_slug"].replace("-", " ").title()
    held = ev["start"] < hearingcalendar.now_ny()
    deferred = hearingcalendar.event_status(event) == "deferred"
    matters, _ = hearingcalendar.agenda_matters(event.get("Items", []))
    items = [(m["file"], m["name"]) for m in matters if m["name"]]

    out = [f"# Hearing data brief: {committee}",
           f"**When:** {hearingcalendar.when_text(ev['start'])} ("
           + ("DEFERRED: the Council's calendar marks this meeting deferred" if deferred
              else ('held' if held else 'upcoming')) + ")",
           f"**Where:** {event.get('Location') or 'not stated in the calendar'}", "",
           f"## Agenda ({len(items)} items)"]
    for i, (f, n) in enumerate(items, 1):
        link = f" [intro.nyc](https://intro.nyc/{f[4:]})" if f.startswith("Int ") else ""
        out.append(f"{i}. **{f or 'Item'}**: {n[:110]}{link}")
    if not items:
        out.append("No agenda items are posted for this event yet.")

    # ⚠ Dropped 2026-10-12 rather than printed wrong: the budget and capital blocks matched
    # agencies by name fragment and failed silently (the capital columns fixed in
    # data_pipeline.py on 2026-09-06 never reached this copy), and the job count was
    # postings of no stated date. Each is SAID absent, never left to read as "none".
    absent = ["Budget: not included (not yet read per agency by org id here)",
              "Capital projects: not included (same reason)",
              "Job postings: not included (the postings table states no posting date)"]
    strings = hearingcalendar.agencies_for_committee(committee)
    if not strings:
        out += ["", "## Agency data",
                f"Not attached: the {committee} oversees no single City agency on Databook's committee map, "
                f"so no agency's contracts or notices are shown (a keyword match would attach unrelated "
                f"agencies). The agenda above is the brief."]
        return "\n".join(out)

    omap = await agencyalias.resolve_many(_PgAdapter(), strings, logger)
    org_ids = list(dict.fromkeys(omap[s] for s in strings if s in omap))
    first_string = {}
    for s in strings:
        if s in omap:
            first_string.setdefault(omap[s], s)
    unresolved = [s for s in strings if s not in omap]
    if unresolved:
        logger.error(f"[hearing-brief] committee agency strings resolve to no org: {unresolved}")
    names = await agencyalias.org_names(_PgAdapter(), org_ids, logger)

    out += ["", f"## The agency this committee oversees" if len(org_ids) == 1 else
            f"## The agencies this committee oversees ({len(org_ids)})",
            "Context about the agency, not about any bill on the agenda: none of these figures is "
            "linked to an agenda item."]
    for oid in org_ids[:3]:
        label = names.get(oid) or first_string[oid]
        prof = f"{SITE}/o/{oid}-{slugify(label)}"
        out += ["", f"### {label}", f"Profile: {prof}"]

        # Procurement: the agency's Procurement tab's own endpoint (the page and this agree).
        d = await _ds_get("/oce/agency/procurement", name=first_string[oid])
        st = (d or {}).get("stats") or {}
        if not d or st.get("committed") is None:
            out.append("- Procurement: not available right now (its source could not be read); not $0.")
        else:
            out.append(f"- Committed: {_ds_m(st['committed'])} across {int(st.get('committed_count') or 0):,} "
                       f"registered contracts, all years, at current value (else award); "
                       f"{_agency_procurement_url(oid, label, first_string[oid])}")
            if st.get("ceiling_count"):
                out.append(f"- Master agreements: {int(st['ceiling_count']):,}, registered amounts "
                           f"{_ds_m(st.get('ceiling'))}; a registered amount is not money committed or paid, never added.")
            top = sorted((c for c in d.get("contracts") or [] if c.get("amount_kind") == "committed"),
                         key=lambda c: -float(c.get("value") or 0))[:3]
            if top:
                out.append("- Largest committed contracts:")
                for c in top:
                    out.append(f"  - {c.get('contract_id') or c.get('ctr_id')}: "
                               f"{(c.get('contract_title') or 'Untitled')[:60]} | {c.get('vendor') or 'vendor not stated'}"
                               f" | {_ds_m(c.get('value'))} committed | {_ds_contract_url(c)}")

        # City Record notices filed under this org (the normalizer's org id), last 30 days.
        try:
            rows = await query(
                """
                SELECT start_date_parsed, "SectionName", "ShortTitle", "RequestID"
                FROM crol
                WHERE "wegov-org-id" = $1 AND start_date_parsed >= current_date - 30
                ORDER BY start_date_parsed DESC, "RequestID" DESC
                LIMIT 3
                """, str(oid))
        except Exception as e:
            logger.error(f"[hearing-brief] City Record notices for org {oid} failed: {exc_str(e)}")
            out.append("- City Record notices: not available right now (the query failed); not none.")
        else:
            if rows:
                out.append("- City Record notices, last 30 days (newest 3):")
                for r in rows:
                    out.append(f"  - {r['start_date_parsed']} [{r.get('SectionName') or 'section not stated'}] "
                               f"{(r.get('ShortTitle') or 'untitled')[:70]}: "
                               f"https://a856-cityrecord.nyc.gov/RequestDetail/{r.get('RequestID', '')}")
            else:
                out.append("- City Record notices: none filed under this agency in the last 30 days.")
    if len(org_ids) > 3:
        out.append(f"\n{len(org_ids) - 3} more overseen agencies are not shown.")
    if unresolved:
        absent.append("Agency data for " + "; ".join(unresolved) + ": its name resolves to no org")
    out += ["", "**Not in this brief:** " + "; ".join(absent) + "."]
    return "\n".join(out)


@mcp.prompt()
def hearing_prep(event_description: str) -> str:
    """Research and prepare a data brief for an upcoming NYC Council hearing."""
    return f"""Prepare a comprehensive data briefing for an NYC Council hearing about: "{event_description}"

1. Use `get_upcoming_hearings()` to find the relevant hearing
2. Use `get_hearing_detail()` to get the full agenda and linked legislation
3. Use `get_hearing_briefing()` to get cross-referenced data from Databook
4. For each bill on the agenda, use `get_legislation_detail()` to understand the legislative history
5. Identify the key agencies involved and use `get_agency_budget()` to check their budgets
6. Search for related contracts with `search_contracts()`
7. Synthesize into a structured briefing: hearing overview, bills summary, relevant data, and key takeaways"""


# ============================================================================
# Resources - Static data for context
# ============================================================================

@mcp.resource("resource://databook/overview")
def databook_overview() -> str:
    """Overview of NYC Government Databook capabilities and data categories."""
    return """# NYC Government Databook - MCP Server

## Available Data Categories

- **Organizations**: 100+ NYC agencies, boards, commissions, and offices
- **People**: City employee directory with titles, agencies, and salaries
- **Civil Service Titles**: Job classifications, salary grades, and exam info
- **City Record Notices**: Public hearings, contract awards, bid opportunities
- **Capital Projects**: Infrastructure and construction projects with budgets
- **Procurement**: Active contracts, solicitations, and registered vendors
- **Schools**: K-12 school data, enrollment, and facilities
- **City Facilities**: Buildings, parks, and public spaces
- **NYC Council Legislation**: Bills, resolutions, local laws, council members (via intro.nyc)

## Getting Started

Use `get_database_overview()` to see current record counts for each category.
For procurement (contracts, vendors, payments, master agreements, technology spending), read
`resource://databook/procurement-guide` first, or load the `ask_databook` prompt.
Search tools use partial matching - try "Parks" or "DOT" for agencies.

## Key IDs for Joining Records

- `org_id` / `agency_id`: Links to organizations
- `epin` / `normalized_epin`: Links contracts to solicitations
- `contract_id` / `ctr_id`: Unique contract identifiers"""


TOOL_GROUPS_URI = "resource://databook/tool-groups"


@mcp.resource(TOOL_GROUPS_URI, mime_type="application/json")
async def tool_groups() -> str:
    """The server's tool groups (TOOL_GROUPS, the map `?tools=` trims by), with the tools that write
    (readOnlyHint not True), those that name City employees (NAMES_EMPLOYEES), and the routing guide
    (modules/toolguide: each group's summary, each tool's "Use when..." line). Ask Databook reads its
    tools and its group guide from here (agent/scope.py; docs/ASK-TOOL-ROUTING-PLAN.md)."""
    tools = await mcp.list_tools()
    writes = sorted(t.name for t in tools if not (t.annotations and t.annotations.readOnlyHint))
    return json.dumps({"groups": TOOL_GROUPS, "writes": writes, "names_employees": sorted(NAMES_EMPLOYEES),
                       "summaries": GROUP_SUMMARIES, "use_when": USE_WHEN}, sort_keys=True)


# The procurement guide for AI agents (owner, 2026-10-18): ONE text, api/seed/agent-guide-procurement.md,
# also served by the app at /procurement/data-sources.md from a byte-identical copy (test_agent_guide.py).
AGENT_GUIDE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seed", "agent-guide-procurement.md")


@mcp.resource("resource://databook/procurement-guide", mime_type="text/markdown")
def procurement_guide() -> str:
    """How to answer NYC procurement questions with Databook's tools: which tool answers what, and the rules
    (three kinds of money never summed, master agreements, fiscal years, vendors) that keep answers right."""
    with open(AGENT_GUIDE_PATH, encoding="utf-8") as f:
        return f.read()


# The glossary (owner, 2026-10-18: ONE owner of every term's wording, App\Custom\Glossary). Read from the
# app's /glossary.md, which renders that class: no copy of the wording lives here (test_mcp_leadership_sites.py).
APP_BASE = os.getenv("DATABOOK_APP_BASE", "http://nginx").rstrip("/")
APP_HOST = os.getenv("DATABOOK_APP_HOST", "databook.nyc")


async def _app_text(path: str):
    """GET an app page as text (cached 5 minutes); None when unavailable. Over the Docker network
    to nginx, named as databook.nyc so the page's links are the public ones."""
    url = f"{APP_BASE}{path}"
    if url in _ds_cache:
        return _ds_cache[url]
    try:
        async with _ds_http().get(url, headers={"User-Agent": "DatabookNYC-MCP/1.0", "Host": APP_HOST},
                                  allow_redirects=False, timeout=aiohttp.ClientTimeout(total=30)) as resp:
            if resp.status != 200:
                logger.error(f"[app] {path} answered {resp.status}")
                return None
            text = await resp.text()
    except Exception as e:
        logger.error(f"[app] {path} unavailable: {exc_str(e)}")
        return None
    _ds_cache[url] = text
    return text


@mcp.resource("resource://databook/glossary", mime_type="text/markdown")
async def glossary() -> str:
    """What Databook's terms mean (registered amount, committed, paid, fiscal year, provisional...),
    in the one wording every databook.nyc page uses (https://databook.nyc/glossary)."""
    text = await _app_text("/glossary.md")
    return text or ("Databook's glossary is not available right now. "
                    "It is at https://databook.nyc/glossary.")


@mcp.resource("resource://databook/joinable-ids")
def joinable_ids_reference() -> str:
    """Reference guide for IDs that enable joining records across tables."""
    import json
    return json.dumps({
        "description": "Key IDs for joining records across Databook tables",
        "contracts": {
            "primary": "contract_id",
            "alternate": ["ctr_id"],
            "joins_to_solicitations": "epin",
            "joins_to_agencies": "agency_id"
        },
        "solicitations": {
            "primary": "epin",
            "alternate": ["rfp_id", "bpm_id", "normalized_epin"],
            "joins_to_agencies": "agency_id"
        },
        "organizations": {
            "primary": "org_id",
            "alternate": ["agency_id", "acronym"]
        },
        "capital_projects": {
            "primary": "maprojid (three-digit agency code + FMS id)",
            "note": "an FMS id alone is not unique: 1,160 are used by more than one agency",
            "joins_to_agencies": "wegov_org_id"
        },
        "people": {
            "joins_to_agencies": "agency",
            "joins_to_titles": "title_code"
        }
    }, indent=2)


# ============================================================================
# Entry Point
# ============================================================================


# ── The Ask Databook rules, as an MCP prompt (owner, 2026-10-06) ──────────────
# Someone using their OWN AI tool (Claude Code, Claude Desktop) can load these and
# answer the way databook.nyc's chat does: `/mcp__databook-nyc__ask_databook` in
# Claude Code. The rules are agent/scope.py's, VERBATIM except two: the scope reply
# (the chat's out_of_scope tool does not exist here) and the sentence check (it runs
# only on databook.nyc, so here the rule is the model's to keep).
# test_mcp_access.py pins every verbatim paragraph to agent/scope.py.
ASK_DATABOOK_RULES = """You are answering questions with Databook's tools (databook.nyc), in the way Databook's own chat, Ask Databook, answers them. Databook joins New York City's open data; its Digital Services analysis covers how the City buys and runs technology, and the govoss.cat catalogue (a separate MCP server) covers open-source alternatives.

Scope: answer only about how the City buys and runs technology (the Digital Services tools) and about open-source alternatives. When a question is about anything else (capital projects, jobs, salaries, budgets, legislation, schools, contracts that are not technology), say so in one sentence and point to https://databook.nyc, which covers it.

Questions about Databook itself are always in scope, whatever the area: who runs it, how to contact the team, how to report a problem or ask for a feature, tool or data, where its code is, its Slack, accounts, sign-in and access levels, and using it with AI. For those, call about_databook first and answer from it alone, with its links; never search the web about Databook, and never use anything you remember about it: older pages (WeGov.NYC's addresses and forms, archived repositories) are out of date. If Help does not answer it, say so and give https://databook.nyc/help and support@databook.nyc.

Use as few lookups as the question needs: most need one or two, and never use more than six. If a question would need more, answer from the lookups you made and say plainly what you did not check (for example, which agencies or vendors you did not look at). A long search runs out of time.

Never compute a figure yourself: no percentages, shares, differences or sums the tools did not print. On databook.nyc every sentence of an answer is checked, and a sentence carrying a figure no tool returned is removed. Nothing checks what you show the user, so this rule is yours to keep: quote the tools' figures and stop there. Only an answer you file (file_answer) is checked, after you have given it.

For what an agency spends or pays on a product (Microsoft, Salesforce, Esri...), use get_product_family with that agency: it gives what the agency PAID, including through citywide master agreements other agencies hold, which the agency's own contracts never show. A product's own figures (committed on it, paid, up for renewal) also come from get_product_family: a contract search matches titles and misses contracts whose titles do not name the product.

When the question asks how much, lead with the total a tool prints for exactly that question. If no tool prints one, list what you found and say plainly that Databook does not publish a total for it; never add the items up yourself.

For each contract you name, give its id as the tool prints it (CT1-..., MA1-...) and say whether it is still running or has ended, as the tool states it; a question in the present tense ("is spending") about contracts that have all ended needs that said first.

Call a master agreement's figure its registered amount, never a "ceiling" or a "cap". get_master_agreements counts the City's technology master agreements only (the Agreements page): say so whenever you quote its counts or totals, and never call them all of the City's master agreements. Use the labels people read on Databook's pages, never an internal code or key (no backticked values such as `licence`). When a tool gives the page of a specific contract, vendor or agency, link that page rather than a section page.

A question that names a contract id (for example "About contract CT1-002-20268802000 ...") comes from that contract's review page: look the contract up first with get_contract_details, use get_vendor_profile for the vendor's other City work, search_notices or get_organization_notices for its City Record notices, and search_solicitations or get_open_solicitations for whether it is being rebid.

When you have answered, call file_answer with the question and your answer exactly as you gave it, then give the user the link it returns: Databook checks your figures against what its tools returned in this session and keeps the City files they came from. It needs the user's personal Databook key; without one, say so and give the answer as it is."""


# The chat answers every area since 2026-12-05 (#1617; ASK_SCOPE retired), so this prompt does
# too: the scope rule names every area, and the procurement and civil-service rules are
# scope.PROCUREMENT_RULES and scope.CIVIL_SERVICE_RULES verbatim (test_mcp_access.py).
_SCOPE_DS_RULE = """Scope: answer only about how the City buys and runs technology (the Digital Services tools) and about open-source alternatives. When a question is about anything else (capital projects, jobs, salaries, budgets, legislation, schools, contracts that are not technology), say so in one sentence and point to https://databook.nyc, which covers it."""
_SCOPE_PROCUREMENT_RULE = """Scope: answer about New York City government as Databook's tools cover it: how the City buys things (any agency's contracts, vendors, master agreements and the orders under them, what the City has paid, solicitations, City Record procurement notices and M/WBE spending); Databook's Digital Services analysis of how the City buys and runs technology; open-source alternatives (govoss.cat); the civil service and workforce; the expense budget and revenue; capital projects; the City Council's bills, laws, members and hearings; City Record notices and agencies' public hearings; City organizations and who leads them; and places: buildings and their owners and managing agents, schools, City facilities, districts, public safety and housing built. When a question is about anything else (something no tool covers, or NYCHA's own spending and contracts), say so in one sentence and point to https://databook.nyc, which covers it."""
_PROCUREMENT_RULES = """Money comes in three kinds, never added together and never called by each other's names: committed (a registered contract's value, which already includes its amendments: never add a contract's amendment rows), paid (Checkbook: money out the door) and a master agreement's registered amount (the amount registered for it; for a requirements contract, an estimate of need, not a cap; formerly called its "authorized limit"). Committed money is not "spent". A figure a tool says is not tracked is unknown, never $0. For what an agency has paid use get_spending; for what it has committed, get_agency_procurement.

New York City's fiscal year runs July 1 to June 30 (FY2025 is July 1, 2024 to June 30, 2025): say so when you quote one, and never read it as a calendar year. Dates are written like "March 31, 2030"; "ends soonest" means the earliest date, not the first in text order.

A vendor name that two suppliers share cannot be split: when a tool says so, say so and ask which supplier is meant; never give one total as if it were one organization's. M/WBE certification is matched on the vendor's name: say so whether it matched or not (with the source and its date), and no match is not proof a vendor is uncertified.

"About to award", "who will win" or "has anyone been hired": a solicitation's status (Released, Responses Received) is not an award. An agency's intent to award is published in the City Record section "Public Comment on Contract Awards" (search_notices with that section); an award is a contract that get_solicitation_details lists as the solicitation's result. An earlier contract for similar work is not this solicitation's award, and a contract whose term has ended is not running, whatever its PASSPort status says."""
_CIVIL_SERVICE_RULES = """For the civil service: a specific exam is get_exams (when applications open and close, the fee); a title is find_titles or search_civil_titles for its code, then get_title_profile (people on the Civil List, pay, eligible lists, time to list, its exams); job postings are search_jobs and get_job_details; provisional appointments, get_provisionals; an agency's workforce, get_agency_workforce; pay statistics from the payroll by agency or title, get_salary_stats. To rank or filter titles (by pay, by how many people hold them, by agencies, open postings, active lists, upcoming exams or provisional share) use find_titles with its filters and sort, not one title at a time. A title's pay is budgeted pay (Position Schedule), Civil List salary or payroll pay: say which one you quote, and never present one as another.

Databook does not record a title's jurisdictional class (competitive, non-competitive, exempt or labor), so it cannot say by itself that a title needs no exam: when a question turns on that, say so plainly, then give what the tools do print (the title's exams, its eligible lists, its provisionals) without inferring the class from them. Civil List "people" counts everyone who held a title during the calendar year, not positions. Job postings come from one portal (cityjobs.nyc.gov): the Department of Education, CUNY and some other employers hire elsewhere, so say so when you count postings. Never name, look up or describe one employee."""
ASK_DATABOOK_RULES_PROCUREMENT = ASK_DATABOOK_RULES.replace(_SCOPE_DS_RULE, _SCOPE_PROCUREMENT_RULE).replace(
    "\n\nWhen you have answered, call file_answer",
    "\n\n" + _PROCUREMENT_RULES + "\n\n" + _CIVIL_SERVICE_RULES + "\n\nWhen you have answered, call file_answer")
assert ASK_DATABOOK_RULES_PROCUREMENT != ASK_DATABOOK_RULES and _PROCUREMENT_RULES in ASK_DATABOOK_RULES_PROCUREMENT
assert _CIVIL_SERVICE_RULES in ASK_DATABOOK_RULES_PROCUREMENT


@mcp.prompt(name="ask_databook",
            description="Answer like Databook's own chat, Ask Databook: every area Databook's tools cover, "
                        "never compute a figure, money kinds apart, never name one employee, link the record.")
def ask_databook() -> str:
    return ASK_DATABOOK_RULES_PROCUREMENT



# The whole server's rules, for an agent that uses every area (registries' readers: the
# ask_databook prompt above keeps the chat's narrower scope, so it would refuse a jobs or
# budget question this server answers). The same rules as the server's instructions, with
# the procurement rules in full; no scope line (docs/MCP-OVERVIEW.md, 2026-12-02).
DATABOOK_RULES = ("You are answering questions with Databook's tools (databook.nyc), which join New York "
                  "City government's own published data. Answer from the tools; when no tool covers a "
                  "question, say so and point to https://databook.nyc.\n\n"
                  + MCP_INSTRUCTIONS.split("Rules that keep answers right:", 1)[1].split("\n\nThe prompt", 1)[0].strip()
                  + "\n\n" + _PROCUREMENT_RULES
                  + "\n\nWhen you have answered, and if this connection carries a personal Databook key, call "
                  "file_answer with the question and your answer exactly as you gave it, and give the user the "
                  "link it returns: Databook checks your figures against what its tools returned.")


@mcp.prompt(name="databook_rules",
            description="The rules for answering with every Databook tool: quote figures as printed, "
                        "money kinds apart, fiscal years, sources and links, AI-assisted values marked.")
def databook_rules() -> str:
    return DATABOOK_RULES


# ============================================================================
# file_answer: an answer from the user's own AI tool, filed with its evidence
# ============================================================================
#
# Owner, 2026-10-07: an answer written by someone's OWN model through this server
# gets the record a chat answer gets (routers/answers.py): its figures checked
# against what Databook's tools returned in THIS session (grounding.py, the chat's
# own check; a byte-identical copy, test_mcp_file_answer.py), the City files behind
# those tools pinned, and a page at /answers/{id}, private to the key's owner until
# they publish it.
#
# - A personal key is required: a record belongs to a person (private, theirs to
#   publish or delete). Anonymous callers are told how to get one.
# - The evidence is the session's own tool results (remember_result), never the
#   client's account of them.
# - The api files it (POST /provenance/mcp-answers, MCP_RECORD_KEY: this server's
#   role is read-only) and holds each person to 100 a day.
import re as _re
_LIST_BULLET = _re.compile(r"^\s*(?:[-*\u2022+]|[*_]{0,2}\d{1,3}[.)][*_]{0,2})\s+")
MCP_RECORD_KEY_ENV = "MCP_RECORD_KEY"
FILE_ANSWER_CHARS = 20_000
_NEEDS_KEY = ("Filing an answer needs a personal Databook key, so the record belongs to you "
              "(private until you publish it). Create one, free, at "
              "https://databook.nyc/my/ai-tools and add it to this server's connection as "
              "'Authorization: Bearer dbk_...'. Your answer was not filed.")


def _bearer_key() -> str:
    req = _request()
    auth = req.headers.get("authorization", "") if req is not None else ""
    key = auth[7:].strip() if auth[:7].lower() == "bearer " else ""
    return key if key.startswith("dbk_") else ""


@mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False,
                       "openWorldHint": False})
@log_tool_call
async def file_answer(question: str, answer: str, model: str = "", contract_id: str = "",
                      question_id: str = "") -> str:
    """
    File your finished answer on Databook, with the City files it rests on.

    Call this once you have answered, with the user's question and your answer
    exactly as you gave it. Databook checks every figure in it (money, counts,
    percentages, dates, contract ids) against what Databook's tools returned in this
    session, removes any sentence whose figure no tool returned, keeps the City
    files behind the tools you used, and returns a link to the record. Give the user
    that link. The record is private to the key's owner until they publish it.

    Needs a personal Databook key on this connection (free: databook.nyc/my/ai-tools).
    Figures from other servers (for example govoss.cat) cannot be checked here, so
    sentences carrying them are removed.

    Args:
        question: The user's question.
        answer: Your answer, as you gave it.
        model: The model that wrote it (for example "claude-opus-5-5"), if you know it.
        contract_id: When researching a Renewal Review contract (get_review_questions), its
            id: the filed answer is then saved as evidence for your review of it.
        question_id: The id of the question it answers, from get_review_questions.

    Returns:
        The record's link, and what the check removed.
    """
    question, answer = (question or "").strip(), (answer or "").strip()
    if not question or not answer:
        return "Give both the question and your answer. Nothing was filed."
    if len(question) > 4000 or len(answer) > FILE_ANSWER_CHARS:
        return (f"That is too long to file (question up to 4,000 characters, answer up to "
                f"{FILE_ANSWER_CHARS:,}). Nothing was filed.")
    key = _bearer_key()
    if not key:
        return _NEEDS_KEY
    record_key = os.getenv(MCP_RECORD_KEY_ENV, "")
    if not record_key:
        return "Filing is not available on this server right now. Nothing was filed."
    import hashlib
    row = await query_one("SELECT id, person_id FROM mcp_key WHERE key_hash = $1 AND revoked_at IS NULL",
                          hashlib.sha256(key.encode()).hexdigest())
    if not row:
        return "This key is not valid or was revoked. Nothing was filed."
    ev = session_evidence(_request_session_id())
    if not ev:
        return ("There is nothing to check this answer against: no Databook tool has returned "
                "anything in this session (or it was more than six hours ago). Look the figures up "
                "with Databook's tools, then file the answer. Nothing was filed.")
    g = grounding.ground(answer, ev["texts"])
    body = {"question": question, "answer": g.answer, "model": (model or "").strip()[:200],
            "tools": sorted(set(ev["tools"])), "removed": [[s_, list(bad)] for s_, bad in g.removed][:200],
            "checked": g.checked, "person_id": row["person_id"], "key_id": row["id"]}
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(f"{DS_API_BASE}/provenance/mcp-answers", json=body,
                                    headers={"X-MCP-Record-Key": record_key, "User-Agent": "DatabookNYC-MCP/1.0"},
                                    timeout=aiohttp.ClientTimeout(total=60)) as resp:
                status = resp.status
                data = await resp.json(content_type=None)
    except Exception as e:  # noqa: BLE001 - told to the caller, and logged
        logger.error(f"[file_answer] not filed: {exc_str(e)}")
        return "Databook could not file the answer just now. Try again shortly. Nothing was filed."
    if status == 429:
        return (data or {}).get("detail") or "You have filed today's limit of answers. Nothing was filed."
    if status != 200 or not isinstance(data, dict) or not data.get("id"):
        logger.error(f"[file_answer] api answered {status}: {str(data)[:200]}")
        return "Databook could not file the answer just now. Try again shortly. Nothing was filed."
    saved_as_evidence = ""
    if contract_id or question_id:
        # ⚠ Its own name: `ev` is this session's evidence, read again below; the reply may
        # be any JSON, and the record is already filed (review 2026-11-14 L20).
        st, saved = await _review_post(_review_path(contract_id, "evidence"),
                                       {"person_id": row["person_id"], "key_id": row["id"],
                                        "record_id": int(data["id"]), "question_id": question_id.strip()})
        saved = saved if isinstance(saved, dict) else {}
        evid = next((e.get("id") for e in saved.get("evidence") or []
                     if isinstance(e, dict) and e.get("record_id") == data["id"]), None)
        saved_as_evidence = (f"Saved as evidence (id {evid if evid is not None else '?'}) "
                             f"for question {question_id} of {contract_id}." if st == 200
                             else f"Filed, but NOT saved as evidence: {saved.get('detail') or 'try again'}.")
    out = [f"Filed as answer #{data['id']}: {SITE}/answers/{data['id']}",
           "It is private to you until you publish it on that page (sign in to Databook to open it).",
           f"Figures checked: {g.checked} sentence(s) carried a figure."]
    if g.removed:
        out.append(f"Removed {len(g.removed)} sentence(s): their figures were not in any Databook tool "
                   "result in this session. Tell the user, and do not repeat those figures as Databook's:")
        # A removed list item keeps its own bullet in the record; not here, under ours.
        out += [f"- {_LIST_BULLET.sub('', s_)} (unbacked: {', '.join(bad)})" for s_, bad in g.removed[:20]]
    else:
        out.append("Nothing was removed.")
    if saved_as_evidence:
        out.append(saved_as_evidence)
    if ev.get("dropped"):
        out.append(f"Note: {ev['dropped']} older tool result(s) in this long session were no longer kept, "
                   "so figures only they printed could not be checked.")
    out.append(f"Sources kept: {len(data.get('evidence') or [])}.")
    return "\n".join(out)

if __name__ == "__main__":
    mcp.run()



# ============================================================================
# Reviewing a Renewal Review contract with your own AI tool (PR 7 of
# docs/RENEWAL-REVIEW-RESEARCH-PLAN.md; owner, 2026-10-07)
# ============================================================================
#
# The same review as the website's, done from Claude Code, Claude Desktop or any MCP
# client: get_review_questions -> research with Databook's tools -> file_answer with
# contract_id and question_id (saved as evidence) -> submit_contract_review. The
# person's own model does the work, so it uses no Databook chat quota. Every call
# needs their personal key and the volunteer grant; the api re-checks both
# (routers/contract_review.py, /contract-review/mcp/...).

REVIEW_CONTRACT_RULES = """You are helping a Databook volunteer review one New York City technology contract that \
is ending or up for renewal. The goal is a review: should it be renewed, is it good value for money, \
and is there an open-source or better alternative.

Work in this order:
1. Call get_review_questions(contract_id) for the contract's facts, its questions, and the \
reviewer's evidence and review so far.
2. Research the questions with Databook's tools (get_contract_details, get_vendor_profile, \
search_notices, get_product_family, get_open_source_alternatives, search_solicitations, ...). \
Quote the tools' figures; never compute a figure yourself.
3. For each answer worth keeping, call file_answer with contract_id and question_id: Databook \
checks its figures against this session's lookups and saves it as evidence.
4. Draft the review WITH the person, in their words, then call submit_contract_review. \
Recommendation: renew, renew-with-changes, rebid, replace, not-enough-information. Value for money \
and open-source opportunity: 1 to 5. Confidence: low, medium, high. At least one piece of evidence.

The review is the person's judgment, not yours: ask them, and never submit without their go-ahead. \
Call a master agreement's figure its registered amount: the most it may spend, not money spent. A \
review from someone not yet trusted waits for a moderator before it counts."""


@mcp.prompt(name="review_contract",
            description="Review a Renewal Review contract with your own AI: questions, research, evidence, review.")
def review_contract(contract_id: str) -> str:
    return REVIEW_CONTRACT_RULES + f"\n\nThe contract: {contract_id}."


async def _key_row():
    """(row, None) for this connection's active personal key, or (None, message)."""
    import hashlib
    key = _bearer_key()
    if not key:
        return None, ("Reviewing a contract needs a personal Databook key on this connection "
                      "(free, for volunteers: https://databook.nyc/my/ai-tools).")
    if not os.getenv(MCP_RECORD_KEY_ENV, ""):
        return None, "Reviewing is not available on this server right now."
    row = await query_one("SELECT id, person_id FROM mcp_key WHERE key_hash = $1 AND revoked_at IS NULL",
                          hashlib.sha256(key.encode()).hexdigest())
    if not row:
        return None, "This key is not valid or was revoked."
    return row, None


def _review_path(contract_id: str, action: str):
    """The api's review route for one contract, its id quoted as ONE path segment: the
    POST carries X-MCP-Record-Key, so a "../" in a caller's id must never move it to
    another route (review 2026-11-14 L17). None for an id that is only dots, which no
    quoting keeps in its segment."""
    cid = (contract_id or "").strip()
    if not cid.strip("."):
        return None
    return f"/contract-review/mcp/{urllib.parse.quote(cid, safe='')}/{action}"


async def _review_post(path, body: dict):
    """POST to the api's review route as the MCP server: (status, json)."""
    if path is None:
        return 404, {"detail": "that contract is not in the Renewal Review Queue"}
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(f"{DS_API_BASE}{path}", json=body,
                                    headers={"X-MCP-Record-Key": os.getenv(MCP_RECORD_KEY_ENV, ""),
                                             "User-Agent": "DatabookNYC-MCP/1.0"},
                                    timeout=aiohttp.ClientTimeout(total=60)) as resp:
                return resp.status, await resp.json(content_type=None)
    except Exception as e:  # noqa: BLE001 - told to the caller, and logged
        logger.error(f"[review] {path} failed: {exc_str(e)}")
        return 0, {"detail": "Databook could not be reached just now. Try again shortly."}


def _review_detail(status, data) -> str:
    d = (data or {}).get("detail") if isinstance(data, dict) else None
    if status == 404 and not d:
        d = "that contract is not in the Renewal Review Queue"
    return d or "Databook could not do that just now. Try again shortly."


@mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True,
                       "openWorldHint": False})
@log_tool_call
async def get_review_questions(contract_id: str) -> str:
    """
    Start (or continue) reviewing one Renewal Review contract with your own AI tool.

    Returns the contract's facts as the queue shows them, its signed snapshot, the
    questions worth researching (from its review flags, every contract's, and a few
    suggested by AI), the evidence you have saved for it, and your review so far.
    Research the questions with Databook's tools, file each answer worth keeping with
    file_answer(..., contract_id, question_id), then submit_contract_review.

    Needs your personal Databook key and volunteer access (https://databook.nyc/my/volunteer).
    The first call for a contract may take a few seconds (its AI questions are made then).

    Args:
        contract_id: The contract's id, e.g. "CT1-002-20268802000".
    """
    row, msg = await _key_row()
    if row is None:
        return msg
    st, d = await _review_post(_review_path(contract_id, "brief"),
                               {"person_id": row["person_id"], "key_id": row["id"]})
    if st != 200 or not isinstance(d, dict):
        return f"Could not open that review: {_review_detail(st, d)}."
    c = contract = d["contract"]
    limit = c.get("amount_kind") == "ceiling"
    lines = [f"# {c.get('contract_title') or c['contract_id']} ({c['contract_id']})",
             f"{c.get('agency', '')} · {c.get('vendor_name', '')} · {c.get('procurement_method', '')} · "
             f"{c.get('start_date', '?')} to {c.get('end_date', '?')}",
             f"{'Registered amount' if limit else 'Committed'}: {format_currency(c.get('value'))}"
             + (f" · original award {format_currency(contract.get('award_amount'))}" if contract.get('award_amount') is not None else "")
             + (f" · paid (Checkbook) {format_currency(c.get('spent'))}" if c.get("spent") is not None else " · paid: not tracked here"),
             f"Review page: {SITE}/review/opportunities/renewal/{c['contract_id']}"]
    if c.get("build_vs_buy"):
        lines.append(f"AI build-vs-buy: {c['build_vs_buy']} (an AI estimate, check it): {c.get('ai_rationale', '')}")
    if d.get("snapshot"):
        lines.append(f"Signed snapshot of these facts: {d['snapshot']['hash']} ({d['snapshot']['signed_at']})")
    lines.append("\n## Questions (id: question)")
    for q in d["questions"]:
        tag = "AI suggested" if q.get("source") == "ai" else (q.get("label") or q.get("source", ""))
        lines.append(f"- {q['id']} [{q['group']}; {tag}]: {q['text']}" + (f" Why: {q['why']}" if q.get("why") and q.get("source") != "ai" else ""))
    if d.get("ai_unavailable"):
        lines.append("(AI-suggested questions could not be made just now.)")
    lines.append("\n## Your evidence (evidence id: the answer)")
    lines += [f"- {e['id']}: {e.get('answer_question') or 'answer #' + str(e['record_id'])} (for {e['question_id']})"
              for e in d["evidence"]] or ["- none yet: file answers with file_answer(..., contract_id, question_id)"]
    r = d.get("review")
    lines.append("\n## Your review")
    lines.append(f"- {r['recommendation']}, value for money {r['value_for_money']}/5, open source {r['oss_opportunity']}/5, "
                 f"{r['status']} ({str(r['created_at'])[:10]}). Submitting again replaces it." if r else "- not submitted yet")
    lines.append("\nRecommendations: " + ", ".join(d["recommendations"]) + ". Confidence: " + ", ".join(d["confidence"]) + ".")
    return "\n".join(lines)


@mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False,
                       "openWorldHint": False})
@log_tool_call
async def submit_contract_review(contract_id: str, recommendation: str, value_for_money: int,
                                 oss_opportunity: int, confidence: str, rationale: str,
                                 evidence_ids: Optional[list[int]] = None, oss_alternative: str = "",
                                 oss_link: str = "", proprietary_alt: str = "", publish: bool = False) -> str:
    """
    Submit (or replace) the person's review of a Renewal Review contract. Only with their
    go-ahead: it is their judgment, in their words.

    Needs your personal Databook key and volunteer access. A review from someone not yet
    trusted waits for a moderator before it counts. Others' reviews of the contract open
    to the person once theirs is in.

    Args:
        contract_id: The contract's id.
        recommendation: renew, renew-with-changes, rebid, replace, or not-enough-information.
        value_for_money: 1 (poor) to 5 (excellent).
        oss_opportunity: 1 (none) to 5 (strong): the opportunity to use open source instead.
        confidence: low, medium or high.
        rationale: Why, in the person's words (at least a sentence).
        evidence_ids: Their evidence ids (get_review_questions); omit to use all of it.
        oss_alternative: An open-source alternative, if they name one.
        oss_link: Its https link (govoss.cat or the project).
        proprietary_alt: A better proprietary alternative, if any.
        publish: True to publish the review (credited as they chose on databook.nyc) once it counts.
    """
    row, msg = await _key_row()
    if row is None:
        return msg + " Nothing was submitted."
    if evidence_ids is None:
        st, d = await _review_post(_review_path(contract_id, "brief"),
                                   {"person_id": row["person_id"], "key_id": row["id"]})
        if st != 200:
            return f"Could not submit: {_review_detail(st, d)}. Nothing was submitted."
        evidence_ids = [e["id"] for e in d.get("evidence") or []]
    review = {"recommendation": recommendation, "value_for_money": value_for_money,
              "oss_opportunity": oss_opportunity, "confidence": confidence, "rationale": rationale,
              "evidence_ids": evidence_ids, "oss_alternative": oss_alternative, "oss_link": oss_link,
              "proprietary_alt": proprietary_alt, "publish": bool(publish)}
    st, d = await _review_post(_review_path(contract_id, "review"),
                               {"person_id": row["person_id"], "key_id": row["id"], "review": review})
    if st != 200:
        return f"Not submitted: {_review_detail(st, d)}."
    return (f"Review #{d['id']} submitted ({'it counts now' if d['status'] == 'accepted' else 'waiting for a moderator'}). "
            f"The person can see it at {SITE}/review/opportunities/renewal/{contract_id.strip()}; submitting again here replaces it.")
