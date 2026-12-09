"""Which data sources an agent answer rested on, from the tools it called.

The civic-AI agent answers through the MCP tools in mcp_server.py. Each tool either
queries Postgres tables directly (42 of 51, 2026-10-03) or reads one of the Digital
Services /oce endpoints (12), so a tool name resolves to the tables and lake domains
behind it. answer records (routers/answers.py) turn those into evidence: the City file
each table was loaded from (source_provenance), pinned in the raw archive.

⚠ The tables are read from each tool's SQL by pattern, which can also catch English
in an output string ("data from the City"). Callers intersect with the tables that
EXIST, so that noise drops out. Docstrings and comments are not read at all, and a
table read through a helper module is named in HELPER_MODULES.
"""
from __future__ import annotations

import ast
import copy
import os
import re

# What each /oce endpoint the MCP tools read is built from. "lake:<domain>" is the
# Parquet lake (its evidence is the partition's page manifest, not a table).
ENDPOINT_SOURCES = {
    "/oce/digital-reform/all": ["contracts", "digital_contract_enrichment", "crol", "license_family",
                                "license_family_class", "license_product_class", "lake:spending"],
    "/oce/digital-reform/agency-orgs": ["contracts", "digital_contract_enrichment", "lake:spending"],
    "/oce/digital-reform/agency/": ["contracts", "digital_contract_enrichment", "web_estate_host", "lake:spending"],
    # Checkbook's figure per master from checkbook_master_spent, the order totals from
    # master_paid_total (audit M1, 2026-10-20: checkbook_contract_meta is no longer read).
    "/oce/digital-reform/masters": ["contracts", "checkbook_masters", "checkbook_master_enrichment",
                                    "checkbook_master_spent", "master_paid_total", "lake:spending"],
    # The vendor profile page's endpoint: get_vendor_profile prints its identity (vendors),
    # committed money, limits and contracts (contracts), paid (the spending lake) and, since
    # P2.3 (2026-10-08), the SBS certification, MOCS evaluations (PASSPort export, dated by
    # vendor_enrichment_meta), the LL34 filing and the NY DOS entity.
    "/oce/vendor/": ["contracts", "vendors", "lake:spending", "sbscertifiedbiz", "vendor_evaluations",
                     "vendor_enrichment_meta", "doing_business_crosswalk", "doing_business_people",
                     "doing_business_entities", "dos_entity_enrichment"],
    # The contract page's endpoint: get_contract_details prints the contract and its
    # amendment rows (contracts), paid (the spending lake), the solicitation's name,
    # the MOCS evaluations and the curated program it belongs to (P1.1, 2026-10-08).
    "/oce/contract/": ["contracts", "lake:spending", "solicitations", "vendor_evaluations", "contract_program"],
    # The agency Procurement tab's endpoint: contracts and solicitations by the agency's
    # spellings (resolved through the org directory) and vendor ids (vendors).
    "/oce/agency/procurement": ["contracts", "solicitations", "vendors", "wegov_orgs"],
    # The Spending pages' endpoints (get_spending, P2.1): Checkbook payments in the lake.
    # /transactions and /spending/top also resolve each payee's supplier id (vendors) and
    # each contract id's PASSPort record (contracts); /subvendors resolves payees only.
    "/oce/transactions": ["lake:spending", "vendors", "contracts"],
    "/oce/transactions/facets": ["lake:spending"],
    "/oce/transactions/charts": ["lake:spending"],
    "/oce/spending/top": ["lake:spending", "vendors", "contracts"],
    "/oce/spending/subvendors": ["lake:spending", "vendors"],
    "/oce/digital-reform/call-centers": ["contracts", "digital_contract_enrichment"],
    "/oce/digital-reform/web-estate/host/": ["web_estate_host", "web_estate_scan", "web_estate_component"],
    "/oce/licenses": ["contracts", "license_family", "license_family_class", "license_product_class",
                      "license_replacement_candidate", "license_catalogue_meta", "lake:spending"],
    "/oce/licenses/data": ["contracts", "license_family", "license_product_class", "lake:spending"],
    # One family: its contracts, and every order placed under its masters, credited to
    # the ordering agency (refresh_master_orders.py -> checkbook_order_parent).
    # The orders placed under the traced masters, per master or per vendor (P2.4).
    "/oce/licenses/master-orders": ["contracts", "checkbook_masters", "checkbook_order_parent",
                                    "checkbook_master_spent", "lake:spending"],
    "/oce/licenses/family/": ["contracts", "license_family", "license_family_class", "license_product_class",
                              "checkbook_masters", "checkbook_order_parent", "lake:spending"],
    # The capital pages' endpoints (the capital MCP tools, 2026-10-12): the derived spine
    # and the City publications it is built from: CPDB (capitalprojectslist,
    # capitalprojectscommitments for budget lines) and the Capital Projects Dashboard.
    "/get/capital/project/": ["capital_projects", "capital_project_history", "capital_project_districts",
                              "capital_project_geometry", "capitalprojectslist", "capitalprojectscommitments",
                              "capprojectsbudgetsandschedule", "capprojectsschedulehistory",
                              "capprojectsbudgetspendhistory", "capitalprojectsdollarscomp"],
    "/get/capital/projects": ["capital_projects", "capital_project_geometry", "capitalprojectslist",
                              "capprojectsbudgetsandschedule"],
    "/get/capital/projects/filters": ["capital_projects"],
    "/get/capital/projects/by-district/": ["capital_projects", "capital_project_districts", "capitalprojectslist"],
    "/get/capital/stats/": ["capital_program_stats", "capital_projects", "capitalprojectslist",
                            "capprojectsbudgetsandschedule"],
    "/get/capital/stats/org/": ["capital_program_stats", "capital_projects", "capitalprojectslist",
                                "capprojectsbudgetsandschedule"],
    "/get/capital/overview": ["capital_program_stats", "capitalprojectslist", "capprojectsbudgetsandschedule"],
}

# Tools whose tables are read in a way no pattern can see.
TOOL_OVERRIDES = {
    "search_contracts": ["contracts"],
    # Both read `_SCHOOLS`, the school register (modules/schoolregister).
    "search_schools": ["school_register"],
    "get_school_stats": ["school_register"],
    # The district pages' live tabs (routers/districtdata.py, via _district_get): NYC Open
    # Data read per request or from a daily copy, and NYC Planning's FactFinder. No table.
    "get_district_profile": ["endpoint:/get/district-data/census", "endpoint:/get/district-data/opendata"],
    "get_district_data": ["endpoint:/get/district-data/opendata"],
}

# Helper MODULES that build a tool's SQL: a tool (or a helper it calls) that uses one
# reads these tables. Before 2026-10-07 the grain's SQL was invisible here, so
# get_vendor_profile and get_solicitation_details cited no `contracts` at all.
HELPER_MODULES = {
    "contractgrain": ["contracts"],          # current_sql(): SELECT ... FROM contracts
    "solicitationlink": ["contracts"],       # contracts_where(): a filter on contracts
    "agencyalias": ["wegov_orgs"],           # the agency directory
    "schoolfigures": ["scaenrollmentcapacity"],  # enrollment_sql(): the SCA enrolment report
    "councilbills": ["council_bills"],       # the Council legislation copy (TABLE)
    "citynews": ["feed_item", "feed_source", "wegov_orgs"],   # the City newsrooms' store and their publishers
}

# The govoss.cat MCP server's tools: an external catalogue Databook does not load as a
# City file; its evidence is the catalogue version Databook last pulled.
EXTERNAL_PREFIX = "external:govoss.cat"

_NOT_TABLES = {"select", "lateral", "unnest", "jsonb_array_elements", "generate_series", "read_parquet"}
_SQL_RE = re.compile(r'(?i)\b(?:FROM|JOIN)\s+"?([a-z_][\w-]*)"?')
_DS_GET_RE = re.compile(r"""_ds_get\(\s*f?['"](/(?:oce|get/capital)[^'"?{]*)""")
_cache: dict | None = None


def _is_tool(fn) -> bool:
    for d in fn.decorator_list:
        target = d.func if isinstance(d, ast.Call) else d
        if isinstance(target, ast.Attribute) and target.attr == "tool" and \
                isinstance(target.value, ast.Name) and target.value.id == "mcp":
            return True
    return False


def _code(fn) -> str:
    """A function's code without its docstring or comments (English there named
    "tables" such as `the`), as the parser sees it."""
    node = copy.deepcopy(fn)
    body = node.body
    if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
            and isinstance(body[0].value.value, str):
        node.body = body[1:] or [ast.Pass()]
    node.decorator_list = []
    # An import inside a function ("from urllib.parse import ...") is not a table.
    for n in ast.walk(node):
        for field in ("body", "orelse", "finalbody"):
            stmts = getattr(n, field, None)
            if isinstance(stmts, list):
                kept = [x for x in stmts if not isinstance(x, (ast.Import, ast.ImportFrom))]
                setattr(n, field, kept or [ast.Pass()])
    return ast.unparse(node)


def _derive(mcp_source: str) -> dict:
    """Each tool's sources: the SQL and /oce endpoints in ITS OWN code (parsed, not
    sliced: until 2026-10-07 a tool's text ran to the next tool, so get_contract_stats
    took on the Digital Services helpers that follow it and cited the spending lake),
    plus those of every module-level helper it calls, transitively, plus the tables of
    any helper module it uses (HELPER_MODULES)."""
    tree = ast.parse(mcp_source)
    funcs = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    tools = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and _is_tool(n)]
    tool_names = {t.name for t in tools}
    own: dict = {}
    for name, fn in funcs.items():
        code = _code(fn)
        srcs = {t.lower() for t in _SQL_RE.findall(code)} - _NOT_TABLES
        for ep in _DS_GET_RE.findall(code):
            srcs.update(ENDPOINT_SOURCES.get(ep, [f"endpoint:{ep}"]))
        calls = set()
        for n in (x for stmt in fn.body for x in ast.walk(stmt)):   # the body, not the decorators
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in HELPER_MODULES:
                srcs.update(HELPER_MODULES[n.value.id])
            if isinstance(n, ast.Name) and n.id in funcs and n.id != name and n.id not in tool_names:
                calls.add(n.id)
        own[name] = (srcs, calls)
    out = {}
    for t in tools:
        srcs, seen, todo = set(), set(), [t.name]
        while todo:
            f = todo.pop()
            if f in seen:
                continue
            seen.add(f)
            s_, calls = own[f]
            srcs |= s_
            todo.extend(calls)
        srcs.update(TOOL_OVERRIDES.get(t.name, []))
        out[t.name] = sorted(srcs)
    return out


def tool_sources(mcp_source: str | None = None) -> dict:
    """{tool name: [source, ...]} derived from mcp_server.py (cached), or from the
    given source text (not cached)."""
    global _cache
    if mcp_source is not None:
        return _derive(mcp_source)
    if _cache is None:
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "mcp_server.py")
        with open(path, encoding="utf-8") as fh:
            _cache = _derive(fh.read())
    return _cache


def sources_for(tools, mcp_tools: dict | None = None) -> list:
    """Every distinct source behind the tools an answer called. A tool the Databook
    MCP server does not define is the govoss.cat catalogue's (the agent has two)."""
    mcp_tools = tool_sources() if mcp_tools is None else mcp_tools
    out = set()
    for t in tools or []:
        out.update(mcp_tools.get(t, [EXTERNAL_PREFIX]))
    return sorted(out)
