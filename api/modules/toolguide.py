"""How a model picks a Databook MCP tool: one summary per tool group and one "Use when..." line per
tool (owner, 2026-12-05, #1617: every tool in the chat by default, "documented for easy routing").

ONE text, three readers:
- the MCP server (mcp_server.py) puts each tool's line FIRST in its description, so every client sees
  it, and publishes both maps in resource://databook/tool-groups;
- Ask Databook (agent/scope.py) builds its group guide from the summaries;
- the admin page /admin/ask/tools (routers/ask_tools.py) shows them beside each switch.

Pure data, no imports: the api and the agent's tests read it with ast.literal_eval, the MCP image
copies modules/. ⚠ A new tool or group needs its line here: test_tool_guide.py fails until it has one.
A line says WHEN to call the tool (the question it answers), not what it returns; the tool's own
description says that.
"""

GROUP_SUMMARIES = {
    "about": "Use this group for questions about Databook itself (who runs it, help, access, using it with AI), "
             "what data it holds, and its public project sites.",
    "organizations": "Use this group for finding a City organization (agency, board, office) by name and reading its "
                     "profile, its leadership, its City Record notices and the news City newsrooms publish.",
    "procurement": "Use this group for how the City buys things: contracts, vendors, payments (Checkbook), "
                   "solicitations, master agreements and M/WBE spending, for any agency.",
    "technology": "Use this group for how the City buys and runs technology: Databook's Digital Services analysis, "
                  "licensed software publishers, open-source alternatives, renewals and the public web estate.",
    "jobs": "Use this group for the civil service and the workforce: titles, exams, eligible lists, provisionals, "
            "job postings, pay statistics and an agency's headcount.",
    "budget": "Use this group for the City's expense budget, revenue and what agencies spend, by fiscal year.",
    "capital": "Use this group for the City's capital projects (building and infrastructure): a project, an "
               "agency's capital programme, a district's projects, flood resilience.",
    "council": "Use this group for the City Council: bills, local laws, votes, members, hearings and meetings.",
    "notices": "Use this group for the City Record: notices of any kind, public hearings and meetings agencies "
               "publish, and notice counts.",
    "places": "Use this group for questions about a place: a building or lot and its owner, schools, City "
              "facilities, a district's profile and data, public safety and housing built.",
}

USE_WHEN = {
    # about
    "about_databook": "Use when the question is about Databook itself: who runs it, contact, reporting a problem, "
                      "requesting a feature, its code, Slack, accounts and access, or using it with AI.",
    "get_database_overview": "Use when asked what data Databook holds overall, or how many records of each kind.",
    "list_project_sites": "Use when asked which project sites Databook publishes, or to find one before reading it.",
    "read_project_site": "Use when the question is about one project site's documents or open questions.",
    # organizations
    "search_organizations": "Use when you need an organization's id from its name, acronym or former name, "
                            "before any tool that takes an organization.",
    "get_organization_profile": "Use when asked what an organization is or does: its type, parent, mission, "
                                "address and the sections Databook has for it.",
    "get_organization_notices": "Use when asked what an organization has published lately in the City Record.",
    "search_people": "Use when asked to find a person on the City's Civil List by last name.",
    "get_agency_leadership": "Use when asked who leads an organization (its head, commissioner, executive "
                             "director) or who its senior staff are.",
    "search_city_news": "Use when asked what the City or an organization has announced or said lately (press "
                        "releases, statements, community board meetings), or what the City's newsrooms published "
                        "about a subject.",
    # procurement
    "search_contracts": "Use when looking for City contracts by agency, vendor, words in the title, value or date.",
    "get_contract_details": "Use when the question is about one contract (by its id): its value, what was paid, "
                            "its term, amendments and procurement method.",
    "get_contract_stats": "Use when asked for counts or totals of contracts, citywide or for one agency in a "
                          "fiscal year.",
    "get_agency_procurement": "Use when asked how one agency buys: its committed money, top vendors and "
                              "procurement routes.",
    "get_spending": "Use when asked what the City actually PAID (Checkbook), to an agency, a vendor or on a "
                    "contract.",
    "search_vendors": "Use when you need a vendor's id or name as registered, from part of its name.",
    "get_vendor_profile": "Use when the question is about one vendor: its City contracts, money committed and "
                          "paid, evaluations and filings.",
    "search_solicitations": "Use when looking for solicitations (RFPs, bids) by words, agency or EPIN.",
    "get_solicitation_details": "Use when the question is about one solicitation, by its EPIN.",
    "get_open_solicitations": "Use when asked what the City is buying now: solicitations open or about to open.",
    "get_master_agreements": "Use when asked about master agreements (parent contracts agencies order "
                             "against) and their registered amounts.",
    "get_mwbe_spending": "Use when asked how much the City paid minority- and women-owned businesses (M/WBE), "
                         "citywide or for one agency.",
    "file_answer": "Use when, with the person's go-ahead, you file a finished answer on Databook with its sources.",
    # technology
    "get_digital_services_overview": "Use when asked for the headline figures of how the City buys technology.",
    "get_renewal_queue": "Use when asked which technology contracts are up for renewal and why they are flagged.",
    "get_opportunities": "Use when asked which technology decisions are coming up: renewals and planned "
                         "solicitations, with their ratings.",
    "search_technology_contracts": "Use when looking for contracts Databook classifies as technology.",
    "get_agency_digital_profile": "Use when asked how one agency buys and runs technology.",
    "get_product_families": "Use when asked which software publishers the City licenses, or the largest ones.",
    "get_product_family": "Use when the question is about one software publisher or product (Microsoft, Esri...): "
                          "what the City and each agency committed and paid.",
    "get_open_source_alternatives": "Use when asked which licensed products have an open-source alternative.",
    "get_data_purchases": "Use when asked what data or content the City buys, or the data tools it buys.",
    "get_technology_vendors": "Use when asked which vendors hold the most City technology business.",
    "get_web_estate_host": "Use when the question is about one public City website (host): what it runs and its "
                           "accessibility checks.",
    "get_call_center_lens": "Use when asked whether call centres and phone-delivered services count as technology.",
    "get_review_questions": "Use when the person wants to review one Renewal Review contract with their own AI tool.",
    "submit_contract_review": "Use when, with the person's go-ahead, you submit their review of a Renewal Review "
                              "contract.",
    # jobs
    "search_civil_titles": "Use when you need a civil service title's code from words in its name.",
    "get_title_positions": "Use when asked how many people hold a title and its budgeted positions, with a "
                           "sample of the employees.",
    "get_title_profile": "Use when the question is about one civil service title across the City: headcount, "
                         "positions, exams, lists, postings and the agencies using it.",
    "get_exams": "Use when asked about civil service exams: which are open, when applications close, fees and tests.",
    "find_titles": "Use when looking for titles by how the City uses them: agency, union, size, pay, postings, "
                   "lists, exams or provisional share.",
    "search_jobs": "Use when looking for City job postings by words, agency or title.",
    "get_job_details": "Use when the question is about one job posting.",
    "get_salary_stats": "Use when asked what City employees are paid in a title or agency (statistics, no names).",
    "get_agency_workforce": "Use when asked about an agency's workforce: headcount, hires and separations, top "
                            "titles, provisionals, demographics.",
    "get_provisionals": "Use when asked about provisional employees (appointed without passing the exam), by "
                        "agency or title.",
    "get_top_salaries": "Use when asked who was paid the most in a fiscal year.",
    # budget
    "get_agency_budget": "Use when asked about one agency's expense budget: adopted, modified, committed, spent.",
    "compare_agency_budgets": "Use when asked for the City's whole expense budget or which agencies have the "
                              "largest budgets.",
    "get_city_revenue": "Use when asked about the City's revenue: budgeted, recognized, by agency or category.",
    # capital
    "search_capital_projects": "Use when looking for capital projects by name, agency, phase or borough.",
    "get_project_details": "Use when the question is about one capital project: its money, phase, schedule and "
                           "forecast completion.",
    "get_agency_projects": "Use when asked about one agency's capital programme.",
    "get_capital_district": "Use when asked which capital projects are in one district.",
    "get_flood_resilience_projects": "Use when asked about capital projects for flood resilience.",
    # council
    "search_legislation": "Use when looking for Council bills by words in their name, title or summary.",
    "get_legislation_detail": "Use when the question is about one Council bill: its status, vote, sponsors and "
                              "what the Mayor did.",
    "get_council_member": "Use when the question is about one Council member: district, role, committees, contact.",
    "get_recent_legislation": "Use when asked which bills were introduced most recently.",
    "get_local_laws": "Use when asked which local laws were enacted in a year.",
    "get_upcoming_hearings": "Use when asked what Council hearings or Stated Meetings are coming up.",
    "get_hearing_detail": "Use when the question is about one Council hearing or meeting and its agenda.",
    "get_hearing_briefing": "Use when preparing for a Council hearing: its agenda with the overseen agency's "
                            "procurement and notices.",
    # notices
    "search_notices": "Use when looking for City Record notices by words, agency, type or date.",
    "get_notice_stats": "Use when asked how many City Record notices were published lately, by kind or agency.",
    "get_recent_events": "Use when asked what public hearings or meetings City agencies have coming up (not the "
                         "Council's).",
    # places
    "search_facilities": "Use when looking for City facilities (firehouses, libraries, parks, day cares...) by "
                         "name, kind or place.",
    "get_facility_types": "Use when asked how many facilities of each kind the City tracks.",
    "search_schools": "Use when looking for public schools by name, DBN, district or borough.",
    "get_school_stats": "Use when asked how many public schools or students there are, citywide or in a "
                        "school district.",
    "find_building": "Use when you have a street address and need the building's BIN and BBL.",
    "get_building": "Use when the question is about one building: its lot, zoning, owner, manager, violations "
                    "and evictions.",
    "get_owner": "Use when asked what else a building's owner or managing agent holds (their portfolio).",
    "get_public_safety": "Use when asked about crime complaints by police precinct, or hate crimes.",
    "get_housing_development": "Use when asked how much housing the City has added or removed, or new DOB permits.",
    "get_district_profile": "Use when the question is about one district (community, council, school...): its "
                            "census figures and data tabs.",
    "get_district_data": "Use when asked for one district's records of one kind (311 requests, HPD violations, "
                         "permits, evictions).",
}
