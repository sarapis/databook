"""The chat's "thinking" state: each tool call, said in plain English.

The squirrel gathers (docs/ASK-DATABOOK-PLAN.md): while the agent works, the
person sees what it is looking at, by the names the site uses, never the tool's
name. Shown: what the agent DID (tool calls). Never shown: what the model says
it is thinking (Gemini thought parts), which no event carries.

⚠ Every tool the chat can call (every MCP group's, since #1617) needs a label here (test_steps.py); an unlabelled one
would surface as a raw function name in front of a reader.
"""
from __future__ import annotations

LABELS = {
    "get_digital_services_overview": "Reading the Digital Services overview",
    "get_renewal_queue": "Checking the Renewal Review Queue",
    "search_technology_contracts": "Searching the City's technology contracts",
    "get_agency_digital_profile": "Opening {agency}'s Digital tab",
    "get_product_families": "Looking at licensed products",
    "get_product_family": "Looking up what agencies paid for a product",
    "get_open_source_alternatives": "Looking up open-source alternatives Databook has reviewed",
    "get_master_agreements": "Checking master agreements",
    "get_data_purchases": "Looking at data the City buys",
    "get_technology_vendors": "Looking at technology vendors",
    "get_web_estate_host": "Looking at the public web host {host}",
    "get_call_center_lens": "Checking call-center contracts",
    "search_organizations": "Finding the agency",
    "get_contract_details": "Reading the contract and its amendments",
    "get_vendor_profile": "Looking up the vendor's City work",
    "search_notices": "Searching City Record notices",
    "get_organization_notices": "Reading the agency's City Record notices",
    "search_solicitations": "Searching City solicitations",
    "get_open_solicitations": "Checking open solicitations",
    "search_entries": "Searching the open-source catalogue (govoss.cat)",
    "get_entry": "Reading an open-source catalogue entry (govoss.cat)",
    "list_sources": "Listing the government catalogues (govoss.cat)",
    "get_stats": "Counting the open-source catalogue (govoss.cat)",
    # Procurement: unlabelled until W0 (2026-10-26), they showed as
    # "Looking something up".
    "get_agency_procurement": "Opening {agency}'s Procurement tab",
    "get_contract_stats": "Counting City contracts",
    "get_notice_stats": "Counting recent City Record notices",
    "get_solicitation_details": "Reading the solicitation",
    "get_spending": "Looking up what the City has paid (Checkbook)",
    "search_contracts": "Searching the City's contracts",
    "search_vendors": "Finding the vendor",
    # Civil Service Reform's site assistant (scope.SITE_TOOLS_BY_SITE, 2026-10-28): each is also
    # the title of the source an answer lists (site_answer.cite_lookups).
    "get_exams": "Looking up the exam schedule",
    "find_titles": "Finding civil service titles",
    "search_civil_titles": "Searching civil service titles",
    "get_title_profile": "Opening the title's page",
    "search_jobs": "Searching City job postings",
    "get_job_details": "Reading the job posting",
    "get_provisionals": "Looking up provisional appointments",
    "get_agency_workforce": "Opening {agency}'s Workforce tab",
    # The chat's civil_service area (2026-12-02) adds payroll pay statistics (no names).
    "get_salary_stats": "Looking up City pay statistics (payroll)",
    "about_databook": "Reading Databook's Help",
    # Every other MCP group (#1617, 2026-12-05: every tool in the chat by default).
    "get_mwbe_spending": "Looking up M/WBE payments (Checkbook)",
    "get_opportunities": "Checking upcoming technology decisions",
    "get_organization_profile": "Opening the organization's profile",
    "get_agency_leadership": "Looking up who leads the organization (Green Book)",
    "search_city_news": "Reading the City newsrooms' releases",
    "get_database_overview": "Reading what Databook holds",
    "list_project_sites": "Listing Databook's project sites",
    "read_project_site": "Reading a project site",
    "get_agency_budget": "Opening the agency's budget",
    "compare_agency_budgets": "Comparing agency budgets",
    "get_city_revenue": "Looking up City revenue",
    "search_capital_projects": "Searching capital projects",
    "get_project_details": "Reading the capital project",
    "get_agency_projects": "Opening the agency's capital projects",
    "get_capital_district": "Looking up the district's capital projects",
    "get_flood_resilience_projects": "Looking up flood resilience projects",
    "search_legislation": "Searching Council bills",
    "get_legislation_detail": "Reading the Council bill",
    "get_council_member": "Looking up the Council member",
    "get_recent_legislation": "Checking recently introduced bills",
    "get_local_laws": "Looking up local laws",
    "get_upcoming_hearings": "Checking upcoming Council hearings",
    "get_hearing_detail": "Reading the Council hearing",
    "get_hearing_briefing": "Preparing the hearing brief",
    "get_recent_events": "Checking upcoming agency hearings and meetings",
    "search_facilities": "Searching City facilities",
    "get_facility_types": "Counting City facilities",
    "search_schools": "Searching schools",
    "get_school_stats": "Counting schools and students",
    "find_building": "Finding the building",
    "get_building": "Opening the building's page",
    "get_owner": "Looking up the owner's or manager's buildings",
    "get_public_safety": "Looking up crime complaints by precinct",
    "get_housing_development": "Looking up housing built and demolished",
    "get_district_profile": "Opening the district's page",
    "get_district_data": "Reading the district's records",
    # A project chat's reads of its project site (project_tools.py).
    "about_this_site": "Reading the project's overview",
    "read_document": "Reading a project document",
    "list_questions": "Listing the project's open questions",
    "read_question": "Reading one of the project's questions",
    # Web search (web_tools.py, W1): admins first, then Pro.
    "web_search": "Searching the web",
    "read_page": "Reading a web page",
}
_FALLBACK = "Looking something up"


def label(name: str, args: dict | None = None) -> str:
    """The step text for one tool call. An argument fills its slot only when it is
    a short plain string; otherwise the label drops back to its generic form."""
    text = LABELS.get(name, _FALLBACK)
    args = args or {}
    for key in ("agency", "host"):
        slot = "{" + key + "}"
        if slot in text:
            value = args.get(key)
            if isinstance(value, str) and 0 < len(value) <= 80 and "\n" not in value:
                text = text.replace(slot, value.strip())
            else:
                generic = {"agency": "the agency", "host": ""}[key]
                text = text.replace("{" + key + "}'s", generic + "'s").replace(slot, generic)
                text = " ".join(text.split())
    return text + "…"
