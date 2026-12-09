@extends('layout')


@section('head')
	<meta name="description" content="Every New York City agency, board, commission and office, with a profile of each from the City's open data." />
	<style>
		/* Organizations index — db-* design system. Page-specific glue only. */
		#orgsCards { display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: var(--db-space-2); }
		.org-card-head { display: flex; align-items: flex-start; gap: var(--db-space-15); }
		.org-card-icon { flex: 0 0 auto; width: 44px; height: 44px; border-radius: var(--db-radius-sm); background: var(--db-gray-100); color: var(--db-primary); display: flex; align-items: center; justify-content: center; font-size: 22px; overflow: hidden; }
			.org-card-icon img { max-width: 100%; max-height: 100%; }
		.org-card-name { font-size: var(--db-text-md); font-weight: var(--db-weight-bold); line-height: var(--db-leading-snug); margin: 0; color: var(--db-primary); }
		.org-card-code { font-family: var(--db-font-mono); font-size: var(--db-text-xs); color: var(--db-text-muted); margin-top: 2px; }
		.org-card-desc { font-size: var(--db-text-sm); color: var(--db-text-muted); margin: var(--db-space-15) 0 0; line-height: var(--db-leading-snug); }
		.org-card-foot { display: flex; gap: var(--db-space-2); margin-top: var(--db-space-15); padding-top: var(--db-space-15); border-top: 1px solid var(--db-border); flex-wrap: wrap; }
		.org-card-foot .stat-label { font-size: var(--db-text-2xs); text-transform: uppercase; letter-spacing: var(--db-tracking-caps); color: var(--db-text-muted); }
		.org-card-foot .stat-val { font-weight: var(--db-weight-bold); }
		.org-card-foot .stat-val.is-navy { color: var(--db-primary); }
		.db-card.is-hoverable a.org-card-link { color: inherit; text-decoration: none; display: block; }
		#viewToggle { margin-left: auto; }
	</style>
@endsection


@section('menubar')
	@include('sub.menubar', ['active' => 'orgs'])
@endsection

@section('content')

	<script type="text/javascript" language="javascript" src="https://cdn.datatables.net/buttons/1.6.5/js/dataTables.buttons.min.js"></script>
	<script type="text/javascript" language="javascript" src="https://cdn.datatables.net/buttons/1.6.5/js/buttons.colVis.min.js"></script>
	<link rel="stylesheet" type="text/css" href="https://cdn.datatables.net/buttons/1.6.5/css/buttons.dataTables.min.css"/>

<div class="inner_container">
	<div class="container" style="padding-bottom: var(--db-space-5);">

		<x-db.page-head title="All Organizations">Every organization in our research into NYC government: agencies, authorities, vendors and civic groups. Or view the <a href="/organizations/chart">org chart</a>.</x-db.page-head>

		{{-- Filter bar --}}
		<div class="db-filter-bar mb-3">
			<div class="db-search">
				<i class="bi bi-search"></i>
				<input type="search" id="orgsSearch" placeholder="Search organizations…" aria-label="Search organizations">
			</div>
			{{-- DBTable.columnFilters puts each labelled field here once the table loads. --}}
			<div id="filter-type-wrap"></div>
			<a href="{{ route('orgsAll') }}" class="db-btn db-btn-ghost db-btn-sm">Reset</a>
		</div>

		{{-- View toggle + count --}}
		<div class="d-flex align-items-center flex-wrap" style="gap: var(--db-space-2); margin-bottom: var(--db-space-2);">
			<span class="db-table-count"><strong id="orgs-result-count">…</strong> organizations</span>
			<div class="db-filter-pills" id="viewToggle">
				<button class="db-filter-pill is-active" data-view="cards"><i class="bi bi-grid-3x3-gap"></i> Cards</button>
				<button class="db-filter-pill" data-view="table"><i class="bi bi-table"></i> Table</button>
			</div>
		</div>

		{{-- Cards view (default) — built client-side from the SAME DataTable data --}}
		<div id="orgsCards"></div>

		{{-- Table view — the existing #orgsTableAll DataTable, skinned db-table --}}
		<div class="db-table-wrap" id="orgsTableWrap" style="display:none;">
			<div class="table-responsive">
				<table id="orgsTableAll" class="db-table db-table-striped display" style="width:100%;">
					<thead>
						<tr>
							<th>Name</th>
							<th>Type</th>
							<th>Description</th>
							<th class="db-num">Datasets</th>
						</tr>
					</thead>
				</table>
			</div>
		</div>

		<div class="db-alert db-alert-info mt-4">
			<div class="db-alert-body">
				<i class="bi bi-info-circle"></i> These organizations were documented as part of our research into New York City government — agencies plus organizations that contract with the city, engage in its political processes, or seemed relevant. If you notice inaccuracies, please <a href="{{ \App\Custom\SiteLinks::CONTACT_URL }}" rel="nofollow">let us know</a>.
			</div>
		</div>

	</div>
</div>

	<script>
		var table = null

		function orgTypeBadge(type) {
			var map = {'City Agency':'navy','City Fund':'success','Community Board':'info','Economic Development Organization':'info','Elected Office':'success','State Agency':'info',
				// OTI's vocabulary, adopted 2026-07-30 — without these, every
				// retyped agency falls through to the neutral badge.
				'Mayoral Agency':'navy','Mayoral Office':'navy','Division':'navy',
				'Advisory or Regulatory Organization':'info','Pension Fund':'success',
				'Public Benefit or Development Organization':'info',
				'State Government Agency':'info','Nonprofit Organization':'neutral'};
			return map[type] || 'neutral';
		}
		function orgTypeIcon(type) {
			if (type === 'Elected Office') return 'bi-person-badge';
			if (type === 'City Fund' || (type || '').indexOf('Authority') >= 0) return 'bi-bank';
			return 'bi-building';
		}

		function copyShareLink()
		{
			const url = $('#details-permalink').text()
			const params = new URLSearchParams({
			  search: $('input[type="search"]').val(),
			  type: $('#filter-4').val()
			});
			$('#details-permalink').text(`${url}?${params.toString()}`)
			copyLink()
			$('#details-permalink').text(url)
		}

		function loadShareLink()
		{
			const params = {{ Js::from($_GET ?: '') }}
			if (params) {
				if (params['q']) {
					table({
					  'search': {
						'search': params['q']
					  }
					})
				}
				if (params['type']) {
					$('#filter-4').val(params['type'])
					$('#filter-4').trigger('change')
				}
			}
		}

		// Render the cards grid from the currently-filtered DataTable rows (raw row objects)
		function renderOrgCards() {
			if (!table) return;
			var rows = table.rows({search: 'applied'}).data();
			var html = '';
			rows.each(function (r) {
				var type = r['type'] || '';
				var badge = orgTypeBadge(type);
				var icon = orgTypeIcon(type);
				var logo = r['logo_file'] ? '<img src="/img/logo/' + r['logo_file'] + '">' : '<i class="bi ' + icon + '"></i>';
				var descr = (r['description'] || '');
				descr = descr.substr(0,90) + (descr.length > 90 ? '…' : '');
				var datasets = r['datasets_count'] || 0;
				html += '<div class="db-card is-hoverable">' +
					'<a class="org-card-link" href="/organization/' + r['id'] + '">' +
						'<div class="db-card-body">' +
							'<div class="org-card-head">' +
								'<div class="org-card-icon">' + logo + '</div>' +
								'<div>' +
									'<h3 class="org-card-name">' + (r['shown_name'] || r['name'] || 'Unknown') + '</h3>' +
									'<div class="org-card-code">#' + r['id'] + '</div>' +
								'</div>' +
							'</div>' +
							'<div style="margin-top:var(--db-space-1)"><span class="db-badge db-badge-' + badge + '">' + (type || 'Organization') + '</span></div>' +
							(descr ? '<p class="org-card-desc">' + descr + '</p>' : '') +
							'<div class="org-card-foot">' +
								'<div><div class="stat-label">Data sources</div><div class="stat-val is-navy db-num">' + datasets + '</div></div>' +
							'</div>' +
						'</div>' +
					'</a>' +
				'</div>';
			});
			$('#orgsCards').html(html || '<div class="db-empty"><div class="db-empty-title">No organizations found</div><div class="db-empty-text">Try widening your filters or clearing the search.</div></div>');
			$('#orgs-result-count').text(rows.length);
		}

		$(document).ready(function() {
			table = $('#orgsTableAll').DataTable( {
				pageLength: 20,
				deferRender: true,
				order: [[3, 'desc']],
				dom: '<"toolbar"<"row">>frtip',
				ajax: function (url, cb) {
					fapireq(@json($url), cb);
			    },

				columns: [
                    {data: function (r) {
						return '<a href="/organization/' + r['id'] + '">' + (r['shown_name'] || r['name']) + '</a>'
					}},
                    {data: function (r) {
						// Design-system badge (owner, 2026-10-30): the type navy. It was a hand-picked hex
						// colour per value, off the palette, and an unmapped value (OTI's vocabulary since
						// the registry adoption) rendered with no background.
						return '<span class="db-badge db-badge-navy">' + (r['type'] || 'Organization') + '</span>'
					}},
                    // No Tags column: the subject tags are legacy values nobody reviewed, hidden
                    // until they are (owner, 2026-11-14; the api drops them, orgprivate.UNREVIEWED_COLUMNS).
                    {data: function (r) {
                        // ⚠ An org with no description is served null. Unguarded, this threw on
                        // every draw (measured on prod 2026-10-22, 1,239 rows), so initComplete
                        // never ran: no Type filter, and the count stayed "…". The cards
                        // above already guard the same field.
                        var d = r['description'] || '';
                        return d.substr(0,100) + (d.length > 100 ? '...' : '')
                    }},
                    {data: function (r) {
                        return r['datasets_count'] || 0;
                    }}
                ],
				@if ($defSearch)
					search: {
						'search': @json((string) $defSearch)
				    },
				@endif

				initComplete: function () {
					// A cell holds one link per type: each link's text is its own option.
					var linkTexts = function (d) { return [...String(d).matchAll(/>([^<]+)</g)].map(function (m) { return m[1]; }); };
					// Column filters come from the one builder, DBTable.columnFilters (db-tables.js), into
					// the page's filter bar.
					var orgType = DBTable.columnFilters(this.api(), {columns: [1], into: '#filter-type-wrap', labels: {1: 'Type'}, all: 'All types', extract: {1: linkTexts}})[1];
					setTimeout(function(){
						orgType.val(@json((string) $defType))
						orgType.trigger('change')
					}, 700);



					// share button
					$('<span class="share_icon_container" data-bs-toggle="popover" data-content="Link copied to clipboard" placement="left" trigger="manual" style="top: 0;font-size: 22px;"><textarea id="details-permalink" class="details">{{ preg_replace('~\?.*~', '', route("orgs")) }}</textarea><span id="details-addr"></span><a title="Share direct link" onclick="copyShareLink();"><i class="bi bi-share"></i></a></span>').appendTo($('div.toolbar'));

					loadShareLink()
				}
			});

			// Re-render cards on each draw so search/filters stay in sync
			table.on('draw', function () {
				renderOrgCards();
			});

			// View toggle: Cards (default) vs Table
			$('#viewToggle .db-filter-pill').on('click', function () {
				var v = $(this).data('view');
				if (!v) return;
				$('#viewToggle .db-filter-pill').removeClass('is-active');
				$(this).addClass('is-active');
				if (v === 'table') {
					$('#orgsCards').hide();
					$('#orgsTableWrap').show();
				} else if (v === 'cards') {
					$('#orgsTableWrap').hide();
					$('#orgsCards').show();
				}
			});

			// Search filters both views
			$('#orgsSearch').on('keyup', function () {
				if (table) table.search($(this).val()).draw();
			});
		});
	</script>

@endsection
