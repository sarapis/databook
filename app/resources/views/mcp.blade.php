@extends('layout')


@section('head')
	<meta name="description" content="Connect to NYC government data using the Model Context Protocol (MCP). Open tools that read, spanning organizations, the Digital Services technology analysis, people, salaries, jobs, contracts, vendors, capital projects, budgets, legislation, schools, facilities, and City Record notices, and, with a free personal key, tools to file your answer with its sources or review a contract. Works with Claude, Cursor, VS Code, and any MCP client." />
	<style>
		/* Page-local code block — dark navy surface, mono, token-driven (see handoff5 spec 03-mcp) */
		.codeblock {
			position: relative;
			background: var(--db-navy-900);
			color: #e7ecf3;
			padding: var(--db-space-4, 32px);
			border-radius: var(--db-radius);
			border: 1px solid var(--db-navy-800);
			font-family: var(--db-font-mono);
			font-size: var(--db-text-sm);
			line-height: 1.6;
			overflow-x: auto;
		}
		.codeblock .tok-key { color: #8fd6ff; }
		.codeblock .tok-str { color: #8fe0a3; }
		.codeblock .tok-com { color: #7e93ad; }
		.codeblock .codeblock-copy {
			position: absolute;
			top: var(--db-space-2, 16px);
			right: var(--db-space-2, 16px);
			padding: 0.2rem 0.6rem;
			font-size: var(--db-text-xs, 0.8125rem);
			background: rgba(255,255,255,0.08);
			color: #e7ecf3;
			border: 1px solid rgba(255,255,255,0.18);
			border-radius: var(--db-radius-sm);
			cursor: pointer;
		}
		.codeblock .codeblock-copy:hover { background: rgba(255,255,255,0.16); }
		/* Inline path token — light surface, mono */
		.config-path {
			display: inline-block;
			background: var(--db-bg-secondary);
			border: 1px solid var(--db-border);
			padding: 0.2rem 0.6rem;
			border-radius: var(--db-radius-sm);
			font-family: var(--db-font-mono);
			font-size: var(--db-text-sm);
		}
	</style>
@endsection


@section('menubar')
	@include('sub.menubar', ['active' => 'about'])
@endsection

@section('content')

{{-- Navy hero band — "For developers" treatment (handoff5 b3-mcp) --}}
<div class="db-hero">
	<div class="inner_container">
		<div class="container db-hero-inner">
			<div class="db-hero-copy">
				<div class="db-eyebrow" style="color:var(--db-accent);">For developers</div>
				<h1><i class="bi bi-plug me-2"></i>Databook MCP Server</h1>
				<p>Query NYC government data from any Model Context Protocol client &mdash; Claude, Cursor, VS Code, ChatGPT, or your own agent &mdash; through Databook's normalized datasets: organizations and people, salaries and jobs, contracts, vendors and solicitations, capital projects and budgets, legislation, schools, facilities, and City Record notices.</p>
				<div class="mt-3">
					<span id="mcpStatus" class="db-badge db-badge-neutral"><span class="db-dot"></span> Checking status</span>
					<span class="db-badge db-badge-neutral ms-2">open &middot; no sign-in</span>
				</div>
			</div>
		</div>
	</div>
</div>

<div class="inner_container">
	<div class="container" style="padding-top: var(--db-space-4); padding-bottom: var(--db-space-5);">

		{{-- Readable prose measure (~70ch) for the intro --}}
		<div class="db-prose" style="max-width: 70ch;">
			<p class="db-page-lead">
				The Databook MCP server exposes our normalized civic datasets as tools any MCP-compatible
				client can call. It's the same data behind this site, served in a machine-readable shape —
				open to read without signing in (writing needs a personal key) and backed by the same official NYC sources documented on each
				<a href="{{ route('about.tables') }}">database tables page</a>.
			</p>
		</div>

		{{-- ───────────────────────── Quick Start ───────────────────────── --}}
		<div class="db-eyebrow" style="margin-top: var(--db-space-5);">Connect</div>
		<h2 class="mb-4">Quick Start</h2>

		<div class="db-alert db-alert-info mb-4" role="alert">
			<i class="bi bi-plug"></i>
			<div class="db-alert-body">
				<strong>Works with any MCP client &mdash; not just Claude.</strong> This is a standard
				remote MCP server (Streamable HTTP, no authentication), so any MCP-compatible client or
				agent can use it &mdash; Claude, Claude Code, Cursor, VS Code, ChatGPT / OpenAI Agents,
				Gemini, or your own app built on an MCP SDK. Just point the client at the endpoint:
				<code>https://api.databook.nyc/mcp</code>. The steps below use Claude Desktop as one example, and <a href="https://modelcontextprotocol.io" target="_blank" rel="noopener">MCP</a> is the open standard behind it &mdash; a common way for AI assistants to call external tools and data.
			</div>
		</div>

		<div class="db-card mb-4">
			<div class="db-card-body">
				<h4 class="db-card-title"><i class="bi bi-mouse me-2" style="color: var(--db-accent);"></i>Option 1: Add via Claude Desktop UI (Easiest)</h4>
				<p>In Claude Desktop, click on the <strong>MCP Servers</strong> icon in the sidebar, then click <strong>"Add custom connector"</strong>:</p>

				<div class="row">
					<div class="col-md-6">
						<div class="mb-3">
							<label class="form-label fw-bold">Name</label>
							<div class="input-group">
								<input type="text" class="db-input form-control" value="DatabookNYC" id="connectorName" readonly>
								<button class="db-btn db-btn-outline btn-outline-secondary" onclick="copyField('connectorName')" type="button" aria-label="Copy name"><i class="bi bi-clipboard" aria-hidden="true"></i></button>
							</div>
						</div>
					</div>
					<div class="col-md-6">
						<div class="mb-3">
							<label class="form-label fw-bold">Remote MCP server URL</label>
							<div class="input-group">
								<input type="text" class="db-input form-control" value="https://api.databook.nyc/mcp" id="connectorUrl" readonly>
								<button class="db-btn db-btn-outline btn-outline-secondary" onclick="copyField('connectorUrl')" type="button" aria-label="Copy URL"><i class="bi bi-clipboard" aria-hidden="true"></i></button>
							</div>
						</div>
					</div>
				</div>
				<p class="mb-0" style="color: var(--db-text-muted);"><i class="bi bi-info-circle me-1"></i> Leave OAuth fields empty — no authentication required.</p>
			</div>
		</div>

		<div class="db-card mb-4">
			<div class="db-card-body">
				<h4 class="db-card-title"><i class="bi bi-file-earmark-code me-2" style="color: var(--db-accent);"></i>Option 2: Edit Config File</h4>
				<p>Alternatively, add to your Claude Desktop configuration file:</p>

				<div class="mb-3">
					<strong>macOS:</strong>
					<code class="config-path">~/Library/Application Support/Claude/claude_desktop_config.json</code>
				</div>
				<div class="mb-4">
					<strong>Windows:</strong>
					<code class="config-path">%APPDATA%\Claude\claude_desktop_config.json</code>
				</div>

				<div class="codeblock mb-4">
					<button class="codeblock-copy" onclick="copyConfig()" type="button" aria-label="Copy configuration"><i class="bi bi-clipboard me-1" aria-hidden="true"></i>Copy</button>
<pre class="mb-0" id="mcp-config">{
  <span class="tok-key">"mcpServers"</span>: {
    <span class="tok-key">"databook-nyc"</span>: {
      <span class="tok-key">"url"</span>: <span class="tok-str">"https://api.databook.nyc/mcp"</span>
    }
  }
}</pre>
				</div>

				<div class="db-alert db-alert-info" role="alert">
					<i class="bi bi-info-circle"></i>
					<div class="db-alert-body">
						<strong>Note:</strong> Restart Claude Desktop after adding the connector. You'll then have Databook's tools for querying NYC government data (listed below).
					</div>
				</div>
			</div>
		</div>

		{{-- ───────────────────────── Available Tools ───────────────────────── --}}
		<div class="db-card mb-4">
			<div class="db-card-body">
				<h4 class="db-card-title"><i class="bi bi-terminal me-2" style="color: var(--db-accent);" aria-hidden="true"></i>Option 3: Other MCP clients</h4>
				<p>Any MCP client connects to the same endpoint &mdash; no API key. For example, with the Claude Code CLI:</p>
				<div class="codeblock mb-3">
					<button class="codeblock-copy" onclick="copyCmd()" type="button" aria-label="Copy command"><i class="bi bi-clipboard me-1" aria-hidden="true"></i>Copy</button>
<pre class="mb-0" id="mcp-cmd">claude mcp add --transport http databook-nyc https://api.databook.nyc/mcp</pre>
				</div>
				<p style="color: var(--db-text-muted);">Cursor, VS Code, Cline, Continue, Zed, and the OpenAI / Gemini agent SDKs all accept the same remote MCP URL.</p>
				<p><strong>Answer with Databook's rules.</strong> The server offers two prompts. <code>databook_rules</code> covers every
					area: quote figures as the tools print them, keep the kinds of money apart, state fiscal years, sources and dates,
					and link the record. <code>ask_databook</code> is the narrower scope of Databook's own chat: how the City buys things
					and runs technology only. In Claude Code, type <code>/mcp__databook-nyc__databook_rules</code>; other clients list
					them with the server's prompts.
					<em>Databook's chat also checks every figure in its answers and removes a sentence carrying one no source returned;
					your own tool does not, so the rules are its to keep.</em></p>
				<p><strong>Only the tools you need.</strong> Add <code>?tools=</code> and one or more areas to the address, for
					example <code>https://api.databook.nyc/mcp?tools=jobs,budget</code>, and your assistant loads only those
					tools (plus <code>about_databook</code>), which keeps its context small. The areas:
					<code>organizations</code>, <code>procurement</code>, <code>technology</code>, <code>jobs</code>,
					<code>budget</code>, <code>capital</code>, <code>council</code>, <code>notices</code>, <code>places</code>.
					Without <code>?tools=</code>, every tool is listed.</p>
				<p class="mb-0"><strong>A higher limit.</strong> With a Databook account,
					<a href="{{ url('/my/ai-tools') }}">create a free personal key</a> and add it to the command:
					<code>claude mcp add --transport http databook-nyc https://api.databook.nyc/mcp --header "Authorization: Bearer dbk_&hellip;"</code>.
					A claude.ai or Claude Desktop connector cannot send a key; it uses the open limit.</p>
			</div>
		</div>

		<div class="db-eyebrow" style="margin-top: var(--db-space-5);">Reference</div>
		<h2 class="mb-2">Available Tools (78 total)</h2>
		<p class="mb-4">Each tool, what it is for and which parts of Ask Databook use it are listed on the
			<a href="{{ route('maintenance.mcp-tools') }}">MCP tools</a> page of the Databook Ops project.</p>

		<div class="row">
			<div class="col-md-6">
				<div class="db-card mb-4">
					<div class="db-card-body">
						<h5 class="db-card-title"><i class="bi bi-building me-2" style="color: var(--db-accent);"></i>Organizations</h5>
						<table class="db-table table table-sm">
							<tbody>
								<tr><td><code>search_organizations</code></td><td>Search agencies, boards, offices by name</td></tr>
								<tr><td><code>get_organization_profile</code></td><td>Get detailed org profile with headcount and spending</td></tr>
								<tr><td><code>get_organization_notices</code></td><td>Get recent City Record notices for an org</td></tr>
								<tr><td><code>search_city_news</code></td><td>What the City's own newsrooms published (Mayor, agencies, Council, Comptroller, Borough Presidents, District Attorneys, community boards): headline, date, publisher, its own summary and link; by organization, words and dates</td></tr>
								<tr><td><code>get_agency_leadership</code></td><td>Who leads an organization: its head and senior NYC Green Book entries, linked to their person pages, with the date the Green Book was loaded</td></tr>
							</tbody>
						</table>
					</div>
				</div>

				<div class="db-card mb-4">
					<div class="db-card-body">
						<h5 class="db-card-title"><i class="bi bi-people me-2" style="color: var(--db-accent);"></i>People</h5>
						<table class="db-table table table-sm">
							<tbody>
								<tr><td><code>search_people</code></td><td>Search the Civil List by last name and first initial</td></tr>
							</tbody>
						</table>
					</div>
				</div>

				<div class="db-card mb-4">
					<div class="db-card-body">
						<h5 class="db-card-title"><i class="bi bi-person-badge me-2" style="color: var(--db-accent);"></i>Civil Service Titles</h5>
						<table class="db-table table table-sm">
							<tbody>
								<tr><td><code>search_civil_titles</code></td><td>Search civil service job titles</td></tr>
								<tr><td><code>get_title_positions</code></td><td>People on the Civil List and budgeted positions for a title</td></tr>
								<tr><td><code>get_title_profile</code></td><td>One title across the City: people, positions, provisionals, postings, lists and time to list, by agency</td></tr>
								<tr><td><code>get_exams</code></td><td>Exams on DCAS's schedule: when applications open and close, with each notice's fee, test and requirements (AI-read)</td></tr>
								<tr><td><code>find_titles</code></td><td>Find titles by how agencies use them: agency, union, size, budgeted pay, single-agency titles, open postings, lists, upcoming exams</td></tr>
							</tbody>
						</table>
					</div>
				</div>

				<div class="db-card mb-4">
					<div class="db-card-body">
						<h5 class="db-card-title"><i class="bi bi-briefcase me-2" style="color: var(--db-accent);"></i>Jobs &amp; Salaries</h5>
						<table class="db-table table table-sm">
							<tbody>
								<tr><td><code>search_jobs</code></td><td>Search NYC government job postings</td></tr>
								<tr><td><code>get_job_details</code></td><td>Get details for a specific job posting</td></tr>
								<tr><td><code>get_salary_stats</code></td><td>Get salary statistics for city employees</td></tr>
								<tr><td><code>get_top_salaries</code></td><td>Get highest-paid city employees</td></tr>
								<tr><td><code>get_agency_workforce</code></td><td>An agency's people paid, starts and separations by year, top titles, Civil List, provisionals and demographics</td></tr>
								<tr><td><code>get_provisionals</code></td><td>Provisional employees by agency and title, from DCAS's quarterly report</td></tr>
							</tbody>
						</table>
					</div>
				</div>

				<div class="db-card mb-4">
					<div class="db-card-body">
						<h5 class="db-card-title"><i class="bi bi-hammer me-2" style="color: var(--db-accent);"></i>Capital Projects</h5>
						<table class="db-table table table-sm">
							<tbody>
								<tr><td><code>search_capital_projects</code></td><td>Search capital projects by name, id, agency, phase or borough, with the true number of matches</td></tr>
								<tr><td><code>get_project_details</code></td><td>One project as its page shows it: the six money measures, the Dashboard phase and forecast with the period they are from, and its planned commitment lines (the minor-projects page's table)</td></tr>
								<tr><td><code>get_agency_projects</code></td><td>An agency's capital programme (or the City's): counts, the six measures with the projects each covers, the largest projects</td></tr>
								<tr><td><code>get_capital_district</code></td><td>The capital projects located in a council, community or school district or a neighborhood, and the ones that cannot be placed</td></tr>
							</tbody>
						</table>
					</div>
				</div>

				<div class="db-card mb-4">
					<div class="db-card-body">
						<h5 class="db-card-title"><i class="bi bi-house-door me-2" style="color: var(--db-accent);"></i>Buildings, owners &amp; maps</h5>
						<table class="db-table table table-sm">
							<tbody>
								<tr><td><code>find_building</code></td><td>Find a building by street address: its BIN, BBL and building page (NYC Planning's address search)</td></tr>
								<tr><td><code>get_building</code></td><td>One building as its page shows it: lot, zoning, assessment, units, districts, zoned schools, registered owner, HPD violations, evictions and housing records</td></tr>
								<tr><td><code>get_owner</code></td><td>A building's owner portfolio (linked by its owners' HPD registration contacts) or management portfolio (linked by its managing agent), by the BBL of any of its buildings, or owner names in the City's lot records</td></tr>
								<tr><td><code>get_flood_resilience_projects</code></td><td>Capital projects OMB rates for flood resilience: totals per rating (never added together) and each project's planned amounts</td></tr>
								<tr><td><code>get_public_safety</code></td><td>NYPD complaints so far this year and hate crimes, for one police precinct or citywide, with the period they cover</td></tr>
								<tr><td><code>get_housing_development</code></td><td>Citywide Housing Database projects and the homes they add and remove, and DOB jobs first permitted in the last twelve months</td></tr>
							</tbody>
						</table>
					</div>
				</div>

				<div class="db-card mb-4">
					<div class="db-card-body">
						<h5 class="db-card-title"><i class="bi bi-cpu me-2" style="color: var(--db-accent);"></i>Digital Services (technology analysis)</h5>
						<p class="text-muted" style="font-size: var(--db-text-sm);">The same figures as the Digital Services pages: technology contracts only, master agreements' registered amounts kept apart from committed money, review flags as prompts to investigate.</p>
						<table class="db-table table table-sm">
							<tbody>
								<tr><td><code>get_digital_services_overview</code></td><td>Headline figures of the technology analysis</td></tr>
								<tr><td><code>get_renewal_queue</code></td><td>Technology contracts expiring before 2030, with review flags</td></tr>
								<tr><td><code>get_opportunities</code></td><td>Renewals and upcoming technology solicitations as one list, with open-source candidates and a 1-10 opportunity rating</td></tr>
								<tr><td><code>search_technology_contracts</code></td><td>Search only contracts classified as technology</td></tr>
								<tr><td><code>get_agency_digital_profile</code></td><td>One agency's technology contracts, queue slice and web estate</td></tr>
								<tr><td><code>get_product_families</code></td><td>Licensed software by publisher, payments and limits</td></tr>
								<tr><td><code>get_product_family</code></td><td>One publisher: what each agency paid for its products, including through citywide master agreements</td></tr>
								<tr><td><code>get_open_source_alternatives</code></td><td>Reviewed open-source alternatives to licensed products</td></tr>
								<tr><td><code>get_master_agreements</code></td><td>Master agreements: registered amounts, never spend; one agreement's orders and what was paid through them</td></tr>
								<tr><td><code>get_data_purchases</code></td><td>Data the City buys, and tools for data work</td></tr>
								<tr><td><code>get_technology_vendors</code></td><td>Vendors holding technology contracts</td></tr>
								<tr><td><code>get_web_estate_host</code></td><td>One public City web host: what it is seen running</td></tr>
								<tr><td><code>get_call_center_lens</code></td><td>Where the technology boundary falls on phone services</td></tr>
							</tbody>
						</table>
					</div>
				</div>
				<div class="db-card mb-4">
					<div class="db-card-body">
						<h5 class="db-card-title"><i class="bi bi-file-earmark-text me-2" style="color: var(--db-accent);"></i>Contracts &amp; Procurement</h5>
						<table class="db-table table table-sm">
							<tbody>
								<tr><td><code>search_contracts</code></td><td>Search contracts with filters</td></tr>
								<tr><td><code>get_contract_details</code></td><td>One contract as its page shows it: committed, paid and registered amount apart, where the figure came from, amendment history</td></tr>
								<tr><td><code>get_contract_stats</code></td><td>Aggregate contract statistics; for one agency, its procurement profile as its page shows it</td></tr>
								<tr><td><code>get_agency_procurement</code></td><td>One agency's procurement profile as its Procurement tab shows it: committed, registered amounts and in approval apart, top vendors, largest contracts</td></tr>
								<tr><td><code>get_spending</code></td><td>Checkbook payments (money paid) for an agency, vendor, contract or the City, by fiscal year, stated apart from committed money and registered amounts</td></tr>
								<tr><td><code>get_mwbe_spending</code></td><td>City payments to M/WBE firms by Checkbook category, citywide or for one agency, with sub-vendor payments reported by primes stated apart</td></tr>
								<tr><td><code>search_solicitations</code></td><td>Search RFPs and bids</td></tr>
								<tr><td><code>get_solicitation_details</code></td><td>Get solicitation details</td></tr>
								<tr><td><code>get_open_solicitations</code></td><td>Get currently open opportunities</td></tr>
							</tbody>
						</table>
					</div>
				</div>
			</div>

			<div class="col-md-6">
				<div class="db-card mb-4">
					<div class="db-card-body">
						<h5 class="db-card-title"><i class="bi bi-shop me-2" style="color: var(--db-accent);"></i>Vendors</h5>
						<table class="db-table table table-sm">
							<tbody>
								<tr><td><code>search_vendors</code></td><td>Search registered NYC vendors</td></tr>
								<tr><td><code>get_vendor_profile</code></td><td>Vendor details with contract history, M/WBE certification, performance evaluations, Doing Business filings, legal entity and orders under its master agreements</td></tr>
							</tbody>
						</table>
					</div>
				</div>

				<div class="db-card mb-4">
					<div class="db-card-body">
						<h5 class="db-card-title"><i class="bi bi-cash-stack me-2" style="color: var(--db-accent);"></i>Budget</h5>
						<table class="db-table table table-sm">
							<tbody>
								<tr><td><code>get_agency_budget</code></td><td>One agency's City expense budget (adopted, modified, committed, spent) by fiscal year, as the Budget page shows it</td></tr>
								<tr><td><code>compare_agency_budgets</code></td><td>The City expense budget for a fiscal year, agencies ranked by modified budget, as the Budget page shows it</td></tr>
								<tr><td><code>get_city_revenue</code></td><td>City revenue for a fiscal year as the Revenue page shows it: adopted and modified revenue budget, recognized revenue and realization, by agency or category</td></tr>
							</tbody>
						</table>
					</div>
				</div>

				<div class="db-card mb-4">
					<div class="db-card-body">
						<h5 class="db-card-title"><i class="bi bi-bank me-2" style="color: var(--db-accent);"></i>Legislation</h5>
						<table class="db-table table table-sm">
							<tbody>
								<tr><td><code>search_legislation</code></td><td>Search every Council bill by name, title or summary</td></tr>
								<tr><td><code>get_legislation_detail</code></td><td>Get full details for a specific bill</td></tr>
								<tr><td><code>get_council_member</code></td><td>Get a Council member profile and committees</td></tr>
								<tr><td><code>get_recent_legislation</code></td><td>Get the most recently introduced bills</td></tr>
								<tr><td><code>get_local_laws</code></td><td>Get local laws enacted in a given year</td></tr>
							</tbody>
						</table>
					</div>
				</div>

				<div class="db-card mb-4">
					<div class="db-card-body">
						<h5 class="db-card-title"><i class="bi bi-calendar-event me-2" style="color: var(--db-accent);"></i>Council Hearings</h5>
						<table class="db-table table table-sm">
							<tbody>
								<tr><td><code>get_upcoming_hearings</code></td><td>Get upcoming and recent committee hearings</td></tr>
								<tr><td><code>get_hearing_detail</code></td><td>Get full details for a specific hearing</td></tr>
								<tr><td><code>get_hearing_briefing</code></td><td>Generate a data briefing for a hearing</td></tr>
							</tbody>
						</table>
					</div>
				</div>

				<div class="db-card mb-4">
					<div class="db-card-body">
						<h5 class="db-card-title"><i class="bi bi-newspaper me-2" style="color: var(--db-accent);"></i>City Record (CROL)</h5>
						<table class="db-table table table-sm">
							<tbody>
								<tr><td><code>search_notices</code></td><td>Search City Record notices</td></tr>
								<tr><td><code>get_notice_stats</code></td><td>Get notice statistics (last 30 days)</td></tr>
								<tr><td><code>get_recent_events</code></td><td>Get upcoming public events and hearings</td></tr>
							</tbody>
						</table>
					</div>
				</div>

				<div class="db-card mb-4">
					<div class="db-card-body">
						<h5 class="db-card-title"><i class="bi bi-mortarboard me-2" style="color: var(--db-accent);"></i>Schools</h5>
						<table class="db-table table table-sm">
							<tbody>
								<tr><td><code>search_schools</code></td><td>Search public and charter schools on the City's school list: school code, page link, dated enrollment</td></tr>
								<tr><td><code>get_school_stats</code></td><td>Open public schools and students, citywide or by school district, every figure dated</td></tr>
							</tbody>
						</table>
					</div>
				</div>

				<div class="db-card mb-4">
					<div class="db-card-body">
						<h5 class="db-card-title"><i class="bi bi-map me-2" style="color: var(--db-accent);"></i>Districts</h5>
						<table class="db-table table table-sm">
							<tbody>
								<tr><td><code>get_district_profile</code></td><td>A district's census figures (with margins) and the NYC Open Data tabs its page has, for community, council, school and 2020 neighborhood districts and the other district sets</td></tr>
								<tr><td><code>get_district_data</code></td><td>One NYC Open Data tab of a district page (311, HPD violations, DOB permits, ...): the total and the newest records, with the source and its date</td></tr>
							</tbody>
						</table>
					</div>
				</div>

				<div class="db-card mb-4">
					<div class="db-card-body">
						<h5 class="db-card-title"><i class="bi bi-geo-alt me-2" style="color: var(--db-accent);"></i>Facilities</h5>
						<table class="db-table table table-sm">
							<tbody>
								<tr><td><code>search_facilities</code></td><td>Search the Facilities Database (firehouses, libraries, parks, day cares, after-school programs and more)</td></tr>
								<tr><td><code>get_facility_types</code></td><td>Count facilities by group and subgroup, or a group's types, with the total</td></tr>
							</tbody>
						</table>
					</div>
				</div>

				<div class="db-card mb-4">
					<div class="db-card-body">
						<h5 class="db-card-title"><i class="bi bi-database me-2" style="color: var(--db-accent);"></i>General</h5>
						<table class="db-table table table-sm">
							<tbody>
								<tr><td><code>get_database_overview</code></td><td>Get summary of all available data</td></tr>
								<tr><td><code>about_databook</code></td><td>Databook's own Help: who runs it, how to contact the team, report a problem or ask for a feature, access levels</td></tr>
							</tbody>
						</table>
					</div>
				</div>

				<div class="db-card mb-4">
					<div class="db-card-body">
						<h5 class="db-card-title"><i class="bi bi-journal-text me-2" style="color: var(--db-accent);"></i>Project sites</h5>
						<table class="db-table table table-sm">
							<tbody>
								<tr><td><code>list_project_sites</code></td><td>Databook's public <a href="{{ url('/sites') }}">project sites</a>: each one's tagline, documents and open questions</td></tr>
								<tr><td><code>read_project_site</code></td><td>One public site's documents or questions, section by section with links, exactly as a signed-out reader sees them</td></tr>
							</tbody>
						</table>
					</div>
				</div>

				<div class="db-card mb-4">
					<div class="db-card-body">
						<h5 class="db-card-title"><i class="bi bi-patch-check me-2" style="color: var(--db-accent);"></i>Your answers</h5>
						<table class="db-table table table-sm">
							<tbody>
								<tr><td><code>file_answer</code></td><td>File your AI tool's answer on Databook: its figures checked against this session's tool results, the City files kept, a private page you can publish (needs a <a href="{{ url('/my/ai-tools') }}">personal key</a>). Give it a contract and question from <code>get_review_questions</code> to save it as evidence for your review</td></tr>
								<tr><td><code>get_review_questions</code></td><td>Review a Renewal Review contract with your own AI: its facts, signed snapshot, the questions worth researching, and your evidence and review so far (volunteers, with a <a href="{{ url('/my/ai-tools') }}">personal key</a>; the <code>review_contract</code> prompt walks through it)</td></tr>
								<tr><td><code>submit_contract_review</code></td><td>Submit your review of that contract: recommendation, value for money and open-source opportunity (1 to 5), alternatives, confidence, why, and the evidence it rests on (volunteers, with a personal key)</td></tr>
							</tbody>
						</table>
					</div>
				</div>
			</div>
		</div>

		{{-- ───────────────────────── Example Prompts ───────────────────────── --}}
		<div class="row">
			<div class="col-lg-12">
				<div class="db-card mb-4 h-100">
					<div class="db-card-body">
						<h2 class="mb-4"><i class="bi bi-chat-dots me-2" style="color: var(--db-accent);"></i>Example Prompts</h2>
						<p>Once connected, try asking your AI assistant:</p>
						<ul class="db-prose list-unstyled mb-0">
							<li class="mb-2"><i class="bi bi-chevron-right me-2" style="color: var(--db-text-muted);"></i>"How many capital projects does the Department of Parks and Recreation have?"</li>
							<li class="mb-2"><i class="bi bi-chevron-right me-2" style="color: var(--db-text-muted);"></i>"Search for IT contracts with the Department of Education"</li>
							<li class="mb-2"><i class="bi bi-chevron-right me-2" style="color: var(--db-text-muted);"></i>"Find civil service titles related to engineer"</li>
							<li class="mb-2"><i class="bi bi-chevron-right me-2" style="color: var(--db-text-muted);"></i>"What solicitations are currently open?"</li>
							<li class="mb-2"><i class="bi bi-chevron-right me-2" style="color: var(--db-text-muted);"></i>"Get the profile for the Health Department"</li>
							<li class="mb-2"><i class="bi bi-chevron-right me-2" style="color: var(--db-text-muted);"></i>"Show me recent City Record notices about public hearings"</li>
							<li class="mb-2"><i class="bi bi-chevron-right me-2" style="color: var(--db-text-muted);"></i>"Find NYC Council legislation about housing"</li>
							<li class="mb-2"><i class="bi bi-chevron-right me-2" style="color: var(--db-text-muted);"></i>"What are the upcoming Council committee hearings?"</li>
						</ul>
					</div>
				</div>
			</div>
		</div>

		{{-- ───────────────────────── Limits & terms / Technical ───────────────────────── --}}
		<div class="db-eyebrow" style="margin-top: var(--db-space-5);">Limits &amp; terms</div>
		<h2 class="mb-4">Technical Details</h2>

		<div class="db-card mb-4">
			<div class="db-card-body">
				<h5 class="db-card-title"><i class="bi bi-braces me-2" style="color: var(--db-accent);" aria-hidden="true"></i>Example call</h5>
				<p>Tools are invoked with a standard MCP <code>tools/call</code> request and return a text result. For example, <code>search_organizations</code>:</p>
				<div class="codeblock mb-3">
<pre class="mb-0">POST https://api.databook.nyc/mcp
{
  "method": "tools/call",
  "params": {
    "name": "search_organizations",
    "arguments": { "query_text": "parks", "limit": 1 }
  }
}</pre>
				</div>
				<div class="codeblock mb-0">
<pre class="mb-0">Found 1 organization(s) matching 'parks':
- Department of Parks and Recreation (DPR) [ID: 170010846]
  Type: Mayoral Agency</pre>
				</div>
			</div>
		</div>

		<div class="db-card mb-4">
			<div class="db-card-body">
				<h5 class="db-card-title"><i class="bi bi-info-circle me-2" style="color: var(--db-accent);" aria-hidden="true"></i>Usage &amp; data</h5>
				<ul class="db-prose mb-0">
					<li><strong>No key needed; fair use.</strong> The endpoint is public; every tool reads, except <code>file_answer</code>, which files your answer, and the two review tools; those need a key. It is limited to 60 requests a minute per address (an agent's question is a few requests). A free <a href="{{ url('/my/ai-tools') }}">personal key</a> raises that to 300 a minute. Faster bursts get HTTP 429; wait a moment and retry.</li>
					<li><strong>Your answer, with its sources.</strong> Call <code>file_answer</code> when your tool has answered (the <code>ask_databook</code> prompt asks it to): Databook checks every figure against what its tools returned in that session, removes a sentence carrying a figure none returned, keeps the City files behind the tools used, and returns a link to the record, private to you until you publish it. Up to 100 a day, with a <a href="{{ url('/my/ai-tools') }}">personal key</a>.</li>
					<li><strong>Data tables.</strong> The Digital Services tools return their rows beside their text (MCP <code>structuredContent.artifacts</code>), as tables a client can show; the text is unchanged for clients that do not.</li>
					<li><strong>Protocol.</strong> MCP revision <code>2025-06-18</code> over Streamable HTTP.</li>
					<li><strong>Freshness.</strong> Tools read the same normalized datasets as this site, refreshed on Databook's regular schedule &mdash; see the <a href="{{ route('about.tables') }}">database tables</a> for each dataset.</li>
					<li><strong>Attribution.</strong> Data originates from official NYC sources and is provided as-is for public use. Verify against the official source of record before relying on it for decisions.</li>
				</ul>
			</div>
		</div>

		<div class="db-card mb-4">
			<div class="db-card-body">
				<div class="row">
					<div class="col-md-4 mb-3 mb-md-0">
						<strong><i class="bi bi-hdd-network me-1" style="color: var(--db-accent);"></i> MCP Endpoint:</strong><br>
						<code>https://api.databook.nyc/mcp</code>
					</div>
					<div class="col-md-4 mb-3 mb-md-0">
						<strong><i class="bi bi-shield-lock me-1" style="color: var(--db-accent);"></i> Authentication:</strong><br>
						None needed &mdash; public. Leave OAuth fields empty. An optional
						<a href="{{ url('/my/ai-tools') }}">personal key</a> raises the limit and lets you file answers.
					</div>
					<div class="col-md-4">
						<strong><i class="bi bi-book me-1" style="color: var(--db-accent);"></i> API Documentation:</strong><br>
						<a href="https://api.databook.nyc/docs" target="_blank" rel="noopener">api.databook.nyc/docs</a>
					</div>
				</div>
			</div>
		</div>

		<div class="mt-4">
			<a href="https://api.databook.nyc/docs" target="_blank" rel="noopener" class="db-btn db-btn-primary"><i class="bi bi-book me-1"></i> Full docs</a>
			<a href="https://github.com/sarapis/databook" target="_blank" rel="noopener" class="db-btn db-btn-outline ms-2"><i class="bi bi-github me-1"></i> GitHub</a>
		</div>

	</div>
</div>

<script>
function copyField(fieldId) {
	const field = document.getElementById(fieldId);
	navigator.clipboard.writeText(field.value).then(() => {
		const btn = field.nextElementSibling;
		btn.innerHTML = '<i class="bi bi-check2"></i>';
		setTimeout(() => {
			btn.innerHTML = '<i class="bi bi-clipboard"></i>';
		}, 2000);
	});
}

function copyConfig() {
	const configText = `{
  "mcpServers": {
    "databook-nyc": {
      "url": "https://api.databook.nyc/mcp"
    }
  }
}`;
	navigator.clipboard.writeText(configText).then(() => {
		const btn = document.querySelector('.codeblock-copy');
		btn.innerHTML = '<i class="bi bi-check2 me-1"></i>Copied!';
		setTimeout(() => {
			btn.innerHTML = '<i class="bi bi-clipboard me-1"></i>Copy';
		}, 2000);
	});
}

function copyCmd() {
	const pre = document.getElementById('mcp-cmd');
	navigator.clipboard.writeText(pre.innerText).then(() => {
		const btn = pre.parentElement.querySelector('.codeblock-copy');
		btn.innerHTML = '<i class="bi bi-check2 me-1" aria-hidden="true"></i>Copied!';
		setTimeout(() => {
			btn.innerHTML = '<i class="bi bi-clipboard me-1" aria-hidden="true"></i>Copy';
		}, 2000);
	});
}

// Live status badge: reflect the real API health rather than a hardcoded "Online".
(function () {
	const el = document.getElementById('mcpStatus');
	if (!el) return;
	const set = (cls, txt) => {
		el.className = 'db-badge ' + cls;
		el.innerHTML = '<span class="db-dot"></span> ' + txt;
	};
	fetch('https://api.databook.nyc/health', { mode: 'cors' })
		.then(r => (r.ok ? r.json() : null))
		.then(d => set(d && d.status === 'ok' ? 'db-badge-success' : 'db-badge-neutral',
			d && d.status === 'ok' ? 'Online' : 'Status unavailable'))
		.catch(() => set('db-badge-neutral', 'Status unavailable'));
})();
</script>
@endsection
