@extends('layout')

@section('menubar')
	@include('sub.menubar', ['active' => null])
@endsection

@section('content')
<div class="inner_container">
	<div class="container" style="padding-bottom: var(--db-space-6); max-width: 960px;">

		<x-db.page-head title="Blade components" :trail="[[route('maintenance.home'), 'Databook Ops'], [route('maintenance.styleguide'), 'Styleguide']]">
			The <code>&lt;x-db.*&gt;</code> layer: thin wrappers that emit the canonical <code>.db-*</code> markup. Same CSS, less copy-paste. See <a href="{{ route('maintenance.styleguide') }}">the Styleguide</a> for the full visual reference.
		</x-db.page-head>

		{{-- Every page the left menu's Data section links to opens with this (owner, 2026-10-30;
		     test_data_page_head.py). The trail defaults to SiteNav::dataTrail(): Data / the section. --}}
		<x-db.eyebrow>Section head &lt;x-db.section-head&gt;: a band's heading under the page head</x-db.eyebrow>
		<div class="db-card" style="margin:12px 0 12px; padding: var(--db-space-2) var(--db-space-3);">
			<x-db.section-head title="Blog" icon="newspaper" more="#" more-label="More posts" />
			<x-db.section-head title="City Briefing" icon="buildings"><x-slot:aside><span class="db-badge">Friday, November 13</span></x-slot:aside></x-db.section-head>
		</div>
		<x-db.eyebrow>Page head &lt;x-db.page-head&gt;: every Data page's header</x-db.eyebrow>
		<div class="db-card" style="margin:12px 0 12px; padding: 0 var(--db-space-3);">
			<x-db.page-head title="Vendors" description="Search and filter vendors doing business with New York City."
				:trail="[['/', 'City Government'], ['/procurement', 'Procurement']]" />
		</div>
		<div class="db-card" style="margin:0 0 12px; padding: 0 var(--db-space-3);">
			<x-db.page-head title="Budget Lines" :trail="[['/', 'City Government'], ['/projects/about', 'Capital Projects']]">
				A description with a <a href="#">link</a> goes in the slot. A page's own controls go in <code>actions</code>, on the right; on a phone the head stacks.
				<x-slot:actions><x-db.button variant="outline" size="sm">An action</x-db.button></x-slot:actions>
			</x-db.page-head>
		</div>
		<p class="db-text-muted small" style="margin:0 0 32px;">Title 24px (20px on a phone), one short description, the trail in place of an eyebrow.
			Not <code>&lt;x-db.hero&gt;</code>: the navy hero is for landing pages (the home page), never a Data page.</p>

		<x-db.eyebrow>Hero &lt;x-db.hero&gt;: landing pages only</x-db.eyebrow>
		<div style="margin:12px 0 32px;">
			<x-db.hero eyebrow="Landing page" title="A navy hero">
				<p>For a site's front door (the home page, a project site's landing). Every Data page uses the page head above instead.</p>
			</x-db.hero>
		</div>

		<x-db.eyebrow>Buttons</x-db.eyebrow>
		<div style="display:flex; gap:12px; flex-wrap:wrap; align-items:center; margin:12px 0 32px;">
			<x-db.button variant="primary"><x-db.icon name="arrow-right"/> Primary</x-db.button>
			<x-db.button variant="outline">Outline</x-db.button>
			<x-db.button variant="ghost">Ghost</x-db.button>
			<x-db.button variant="primary" size="sm">Small</x-db.button>
			<x-db.button variant="primary" size="lg">Large</x-db.button>
			<x-db.button variant="primary" href="{{ route('maintenance.styleguide') }}">As link</x-db.button>
		</div>

		<x-db.eyebrow>Badges</x-db.eyebrow>
		<div style="display:flex; gap:8px; flex-wrap:wrap; margin:12px 0 32px;">
			<x-db.badge tone="success" dot>Active</x-db.badge>
			<x-db.badge tone="warning">Pending</x-db.badge>
			<x-db.badge tone="danger">Closed</x-db.badge>
			<x-db.badge tone="info">Info</x-db.badge>
			<x-db.badge tone="neutral">Neutral</x-db.badge>
			<x-db.badge tone="navy">Navy</x-db.badge>
		</div>

		{{-- A building or lot by its main address, BIN and BBL beneath (owner, 2026-11-30; App\Custom\PlaceLabel). The maps'
		     twin is DBMapShell.ui.place(). Without an address, "BIN n" or "Lot BBL" leads. --}}
		<x-db.eyebrow>Place &lt;x-db.place&gt;: a building or lot</x-db.eyebrow>
		<div style="display:flex; gap:32px; flex-wrap:wrap; margin:12px 0 32px;">
			<x-db.place address="250 BROADWAY" bin="1001409" bbl="1001260001" href="#" />
			<x-db.place bin="1001409" bbl="1001260001" href="#" />
			<x-db.place bbl="1001260001" />
		</div>

		<x-db.eyebrow>Card + stat grid</x-db.eyebrow>
		<div style="margin:12px 0 32px;">
			<x-db.card title="Agency snapshot">
				<x-db.stat-grid>
					{{-- Value slot keeps the live hooks (id + prj_stat) --}}
					<x-db.stat label="Agencies" accent><span id="agencies_no" class="prj_stat">167</span></x-db.stat>
					<x-db.stat label="Modified budget" sub="FY27">$13.4B</x-db.stat>
					<x-db.stat label="Contracts">55,806</x-db.stat>
				</x-db.stat-grid>
			</x-db.card>
		</div>

		<x-db.eyebrow>Project card (/sites)</x-db.eyebrow>
		<div class="row" style="margin:12px 0 32px;">
			{{-- Sample rows in ProjectsIndex's shape: the figure is the project's Home's first
			     (from the api, never typed in a real view); without one the card has none. --}}
			<div class="col-md-6 col-lg-4 mb-3">
				<x-db.project-card slug="civil-service-reform" :site="['name' => 'A project', 'tagline' => 'What it studies, in one line.', 'documents' => 4, 'open' => 12, 'updated' => '2026-11-03', 'members' => false, 'figure' => ['value' => '123', 'suffix' => ' days', 'label' => 'its Home\'s first figure, as a document marks it']]" />
			</div>
			<div class="col-md-6 col-lg-4 mb-3">
				<x-db.project-card slug="ops" :site="['name' => 'A members-only project', 'tagline' => 'A card with no figure.', 'documents' => null, 'open' => null, 'updated' => null, 'members' => true, 'figure' => null]" />
			</div>
		</div>

		<x-db.eyebrow>Tabs</x-db.eyebrow>
		<div style="margin:12px 0 32px;">
			<x-db.tabs>
				<x-db.tab href="#" active>Overview</x-db.tab>
				<x-db.tab href="#">Headcount</x-db.tab>
				<x-db.tab href="#">Procurement</x-db.tab>
			</x-db.tabs>
		</div>

		<x-db.eyebrow>Table</x-db.eyebrow>
		<div style="margin:12px 0 32px;">
			<x-db.table-wrap>
				<x-db.table id="demoTable">
					<thead><tr><th>Vendor</th><th>Agency</th><th class="db-num">Award</th><th>Status</th></tr></thead>
					<tbody>
						<tr><td class="fw-semibold">Acme Builders</td><td>DOT</td><td class="db-num">$1,240,000</td><td><x-db.badge tone="success">Active</x-db.badge></td></tr>
						<tr><td class="fw-semibold">Skanska USA</td><td>DDC</td><td class="db-num">$980,500</td><td><x-db.badge tone="warning">Pending</x-db.badge></td></tr>
					</tbody>
				</x-db.table>
			</x-db.table-wrap>
		</div>

		<x-db.eyebrow>Search + alerts</x-db.eyebrow>
		<div style="margin:12px 0 16px; max-width:320px;">
			<x-db.search name="q" placeholder="Search agencies…" />
		</div>
		<x-db.alert tone="success" class="mb-2">Saved successfully.</x-db.alert>
		<x-db.alert tone="warning" class="mb-2">Some data may be incomplete.</x-db.alert>
		<x-db.alert tone="info" dismissible>Dismissible info alert.</x-db.alert>

		<x-db.eyebrow>Empty state</x-db.eyebrow>
		<div style="margin:12px 0 32px;">
			<x-db.empty icon="inbox" title="No results">Try a different filter or search term.</x-db.empty>
		</div>

		<x-db.eyebrow>Chart card &lt;x-db.chart-card&gt;</x-db.eyebrow>
		<div style="margin:12px 0 32px; max-width: 420px;">
			<x-db.chart-card title="Commitments by fiscal year">
				<div class="db-text-muted small" style="height: 120px; display:flex; align-items:center; justify-content:center;">a &lt;canvas&gt; drawn with js/db-charts.js (DBChart.palette, DBChart.slice for part-to-whole)</div>
			</x-db.chart-card>
		</div>

		<x-db.eyebrow>Glossary term &lt;x-db.term&gt;</x-db.eyebrow>
		<p style="margin:12px 0 32px;">A master agreement's figure is its <x-db.term slug="registered-amount">registered amount</x-db.term>, not money spent. Every term's wording lives once, in <code>App\Custom\Glossary</code> (<a href="/glossary">/glossary</a>).</p>

		<x-db.eyebrow>Follow &lt;x-db.follow&gt;</x-db.eyebrow>
		<div style="margin:12px 0 32px;">
			<p class="small db-text-muted mb-2">One button and panel for every kind; its words and options come from the kinds file (<code>App\Custom\FollowKinds</code>). Offered signed in, or signed out when a Turnstile site key is set; a reader who follows it sees "Following".</p>
			<x-db.follow kind="title" target="70210" />
		</div>

		<x-db.eyebrow>AI helper &lt;x-db.ai-helper&gt;</x-db.eyebrow>
		<div style="margin:12px 0 32px;">
			<p class="small db-text-muted mb-2">One box for every small AI feature (<code>docs/AI-HELPERS-PLAN.md</code>); the job finder first. Its plain search uses no model and is open to everyone; "Suggest titles" shows only to a viewer who may run the helper. The cards are built from Databook's records, never by the model.</p>
			<x-db.ai-helper key="job-finder" heading="Describe the work you're looking for" />
		</div>

		<x-db.eyebrow>Where this came from &lt;x-db.source-files&gt;</x-db.eyebrow>
		<div style="margin:0 0 32px;">
			<x-db.source-files :sources="['contracts' => ['fetched_at' => '2026-10-30T03:30:00Z', 'bytes' => 48200000, 'sha256' => str_repeat('3f9a', 16), 'source_url' => 'https://passport.cityofnewyork.us/', 'downloadable' => false]]" />
		</div>

		{{-- <x-db.workspace>: the signed-in Workspace shell. A STATIC copy of its
		     markup with fictional data: the real component reads the viewer's
		     grants and fetches live counts (App\Custom\WorkspaceNav). --}}
		<x-db.eyebrow>Workspace shell &lt;x-db.workspace&gt;</x-db.eyebrow>
		<p class="text-muted" style="margin:8px 0 12px;">
			Every /my, /review and /admin page, full width on its own layout (layouts/workspace). An app bar
			(menu button, brand, search, the person's own tools and the account menu: the one app bar, <code>&lt;x-db.appbar&gt;</code>) and the Workspace menu down the
			left: You, Data Tasks (first, because more people can do them), Moderation (checking what others
			contributed), Resources and Admin, with live counts; a count that cannot be read shows nothing, never 0.
			The menu button folds the menu to an icon rail; below 992px the menu is one drawer with 44px targets.
			Navy, never orange: orange means Analysis.
		</p>
		<div style="border:1px solid var(--db-border); border-radius:var(--db-radius); overflow:hidden; margin:0 0 32px;">
			<div class="db-appbar" style="position: static;">
				<span class="db-appbar-menu" aria-hidden="true"><i class="bi bi-list"></i></span>
				<x-db.brand extra="db-appbar-brand" />
				<span class="db-appbar-nav"><span class="db-appbar-link">Data <i class="bi bi-chevron-down"></i></span>
					<span class="db-appbar-link">Projects <i class="bi bi-chevron-down"></i></span>
					<span class="db-appbar-link is-active">Workspace <i class="bi bi-chevron-down"></i></span>
					<span class="db-appbar-link">About <i class="bi bi-chevron-down"></i></span></span>
				<span class="db-appbar-account" style="margin-left:auto;"><span class="db-appbar-account-toggle">
					<span class="db-appbar-avatar">R</span><span class="db-appbar-account-name">Riley Reviewer</span></span></span>
			</div>
			<div class="db-ws" style="min-height: 0;">
				<div class="db-ws-rail" style="position: static; height: auto; transform: none; visibility: visible; flex-basis: 200px; width: 200px;">
					<div class="db-ws-group"><div class="db-ws-group-label">You</div><ul>
						<li><span class="db-ws-link"><i class="bi bi-house"></i><span class="db-ws-link-label">Home</span></span></li>
						<li><span class="db-ws-link"><i class="bi bi-chat-dots"></i><span class="db-ws-link-label">Chat</span></span></li></ul></div>
					<div class="db-ws-group"><div class="db-ws-group-label">Data Tasks</div><ul>
						<li><span class="db-ws-link is-active"><i class="bi bi-check2-square"></i><span class="db-ws-link-label">Program names</span><span class="db-ws-count">122</span></span></li>
						<li><span class="db-ws-link"><i class="bi bi-check2-square"></i><span class="db-ws-link-label">Org vendors</span><span class="db-ws-count is-zero">0</span></span></li>
						<li><span class="db-ws-link"><i class="bi bi-shop"></i><span class="db-ws-link-label">Vendor HQ</span><span class="db-ws-count">31</span></span></li></ul></div>
					<div class="db-ws-group"><div class="db-ws-group-label">Moderation</div><ul>
						<li><span class="db-ws-link"><i class="bi bi-shield-check"></i><span class="db-ws-link-label">Contract notes</span><span class="db-ws-count">3</span></span></li></ul></div>
				</div>
				<div class="db-ws-main" style="padding: var(--db-space-3);"><h2 style="margin-top:0;">Program names</h2><p class="text-muted">The page's own content.</p></div>
			</div>
		</div>

	</div>
</div>
@endsection
