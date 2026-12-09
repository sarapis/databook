@extends('layout')


@section('head')
	<meta name="description" content="Search New York City's employees and officials: their civil service titles, agencies and pay, from the City's payroll and Civil List." />
	<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/orgchart/3.1.1/css/jquery.orgchart.min.css" integrity="sha512-bCaZ8dJsDR+slK3QXmhjnPDREpFaClf3mihutFGH+RxkAcquLyd9iwewxWQuWuP5rumVRl7iGbSDuiTvjH1kLw==" crossorigin="anonymous" referrerpolicy="no-referrer" />
	<link rel="stylesheet" type="text/css" href="https://cdn.datatables.net/buttons/1.6.5/css/buttons.dataTables.min.css"/>
	{{-- Org chart skin (reviewer feedback, 2026-10-22). The library's look was a pink
	     title bar (rgba(217,83,79,.8)), the name on one 130px ellipsised line with the
	     person icon drawn over it, and an empty 20px content box under every name: the
	     data has names only, no `title` field. Now: the name wraps in one box, the icon
	     sits inline, and only a box that links to a profile has a hover and click state.
	     The boxes take the brand orange from its one owner, --db-brand (the reviewer
	     asked for #F59630; the token's #ff941f is the design system's, pinned to
	     sarapis/wegovnyc-design-tokens). White text fails on it (2.21:1), so the text
	     is --db-primary navy (6.16:1). --}}
	<style>
		.oc-stage { position: relative; }
		/* ⚠ `.oc-stage` in front on purpose: style.css's `#chart-container { height: 1720px }`
		   loads AFTER this block, so at equal specificity it won and the box rendered
		   1,720px tall, taller than the screen (measured 2026-10-22). */
		.oc-stage #chart-container { --oc-box: var(--db-brand); --oc-line: var(--db-border-strong); height: 1200px; border: 1px solid var(--db-border); border-radius: var(--db-radius); background: var(--db-white); overflow: hidden; }
		#chart-container .orgchart { background: none; padding: 20px; transform-origin: 0 0; cursor: grab; }
		#chart-container .orgchart .node { width: 150px; cursor: default; }
		#chart-container .orgchart .node:hover { background-color: transparent; }
		#chart-container .orgchart .node .title { width: auto; height: auto; min-height: 24px; padding: 5px 7px; white-space: normal; overflow: visible; text-overflow: clip; line-height: 1.3; font-size: 12px; font-weight: 600; background: var(--oc-box); color: var(--db-primary); border-radius: 4px; }
		#chart-container .orgchart .node .title .symbol { position: static; float: none; margin: 0 4px 0 0; color: var(--db-primary); }
		#chart-container .orgchart .node .title .symbol::before { background-color: var(--oc-box); border-color: var(--db-primary); }
		#chart-container .orgchart .node .title a { color: var(--db-primary); text-decoration: none; }
		#chart-container .orgchart .node .content { display: none; }
		#chart-container .orgchart .node:has(a[href]) { cursor: pointer; }
		#chart-container .orgchart .node:has(a[href]):hover .title { box-shadow: 0 0 0 2px var(--db-primary); }
		#chart-container .orgchart .node:has(a[href]):hover .title a { text-decoration: underline; }
		#chart-container .orgchart .hierarchy::before { border-top-color: var(--oc-line); }
		#chart-container .orgchart .node:not(:only-child)::after,
		#chart-container .orgchart > ul > li > ul li > .node::before,
		#chart-container .orgchart .nodes.vertical::before { background-color: var(--oc-line); }
		#chart-container .orgchart .nodes.vertical .hierarchy::before,
		#chart-container .orgchart .nodes.vertical .hierarchy::after { border-color: var(--oc-line); }
		/* The top two levels are drawn large so they stay readable with the whole tree
		   fitted on load. Measured at 1400px wide: the tree fits at about 0.24, so 52px
		   names show at about 12px; every lower level needs a zoom. */
		#chart-container .orgchart > ul.nodes > li.hierarchy > .node,
		#chart-container .orgchart > ul.nodes > li.hierarchy > ul.nodes > li.hierarchy > .node { width: 420px; }
		#chart-container .orgchart > ul.nodes > li.hierarchy > .node .title,
		#chart-container .orgchart > ul.nodes > li.hierarchy > ul.nodes > li.hierarchy > .node .title { font-size: 52px; font-weight: 700; padding: 16px 20px; line-height: 1.2; border-radius: 8px; }
		.oc-stage .db-map-zoom { top: var(--db-space-15); right: var(--db-space-15); }
		@media (max-width: 767.98px) { .oc-stage #chart-container { height: 70vh; } }
	</style>
@endsection


@section('menubar')
	@include('sub.menubar', ['active' => 'orgs'])
@endsection

@section('content')

	<script type="text/javascript" language="javascript" src="https://cdn.datatables.net/buttons/1.6.5/js/dataTables.buttons.min.js"></script>
	<script type="text/javascript" language="javascript" src="https://cdn.datatables.net/buttons/1.6.5/js/buttons.colVis.min.js"></script>
	
	<script src="https://cdnjs.cloudflare.com/ajax/libs/orgchart/3.1.1/js/jquery.orgchart.min.js" integrity="sha512-alnBKIRc2t6LkXj07dy2CLCByKoMYf2eQ5hLpDmjoqO44d3JF8LSM4PptrgvohTQT0LzKdRasI/wgLN0ONNgmA==" crossorigin="anonymous" referrerpolicy="no-referrer"></script>
	<script src="https://cdnjs.cloudflare.com/ajax/libs/html2canvas/0.5.0-beta4/html2canvas.min.js" crossorigin="anonymous" referrerpolicy="no-referrer"></script>
	
	<script>
		var table = null
		var tblCode = {'civillist': 'cl', 'civillistactive': 'cla', 'nycgreenbook': 'gb', 'payrolldata': 'pr'}
		var tblNames = {'civillist': 'Civil List', 'civillistactive': 'Civil List Active', 'nycgreenbook': 'Greenbook', 'payrolldata': 'Payroll Data'}

		$(document).ready(function() {
			table = $('#titlesTable').DataTable( {
				pageLength: 5,
				deferRender: true,
				order: [[5, 'desc']],
				dom: '<"toolbar"<"row">>frtip',
				ajax: function (url, cb) {
					fapireq({{ Js::from($url) }}, cb);
			    },
					
				columns: [
					{data: function (r) { return `<a href="/t/${r["Title Code"]}">${r["Title Code"]}</a>` }},
					{data: 'Title Description'},
					{data: 'Standard Hours'},
					{data: 'Assignment Level'},
					{data: function (r) { return r["wegov-org-id"] 
									? `<a href="/o/${r["wegov-org-id"]}-${slug(r["wegov-org-name"])}">${r["wegov-org-name"]}</a>` 
									: `<a disabled>${r["Bargaining Unit Description"]}</a>` 
								}},
					{data: 'positions'},
					{data: 'Union Description'},
					{data: function (r) { return toFin(r['Minimum Salary Rate']) }},
					{data: function (r) { return toFin(r['Maximum Salary Rate']) }}
                ],
				@if ($defSearch ?? null)
					search: {
						'search': '{{ $defSearch }}'
				    },
				@endif	

				initComplete: function () {
					this.api().columns([4]).every(function () {
						var column = this;
						var select = $('<select class="filter-top" id="filter-' + column[0][0] + '"><option value="">- Select positions by Bargaining Unit -</option></select>')
							.appendTo($('div.toolbar'))
							.on('change', function () {
								var val = $(this).val()
								column
									.search(val ? val : '', false, false)
									.draw();
							});
						var tt = []

						rg = />([^<]+)</g;
						column.data().each(function (d, j) {
							while ((t = rg.exec(d)) !== null) {
								tt.push(t[1])
							}
						})
						tt = [...new Set(tt)]

						tt.sort().forEach(function (d, j) {
							select.append( '<option value="'+d+'">'+d+'</option>' )
						});
						@if($defUnion ?? null)
							setTimeout(function(){
								select.val({{ Js::from($defUnion) }})
								select.trigger('change')
							}, 700);
						@endif
					});
				}
			});
		});
		
		function peopleFormSubmit() {
			var url = {{ Js::from(route('peopleSearchTbl', ['req'=>'RRRR', 'tbl'=>'TTTT'])) }}
			var req = $('#peopleSearch').val().toLowerCase()
			var tbl = 'all'
			url = url.replace('RRRR', encodeURIComponent(req).replaceAll('%20', '+')).replace('TTTT', tbl)
			//console.log(url)
			window.location.href = url
		}
	</script>
<div class="inner_container">
	<div class="mb-4 mx-3">
		<x-db.page-head title="People"
			description="The people who work for New York City government, from the City's payroll and Civil List, and the civil service titles they hold." />

		<div class="row">
			<!-- Search for Individuals -->
			<div class="col-md-6 mb-4">
				<div class="db-card h-100">
					<div class="db-card-body">
						<h5 class="db-card-title">Search for Individuals</h5>
						<p class="card-text">Find people who work in New York City government or have applied to work in it.</p>
						<div class="db-filter-bar mt-3">
							<div class="db-search" style="flex: 1 1 auto;">
								<i class="bi bi-search"></i>
								<input type="search" id="peopleSearch" placeholder="Search people…" aria-label="Search people" @if($req ?? null ) value="{{ $req }}" @endif>
							</div>
							<button type="button" class="db-btn db-btn-primary" onclick="peopleFormSubmit();">Search</button>
						</div>
					</div>
				</div>
			</div>

			<!-- Search for Titles -->
			<div class="col-md-6 mb-4">
				<div class="db-card h-100">
					<div class="db-card-body">
						<h5 class="db-card-title">Search for Titles</h5>
						<p class="card-text">Titles are the official descriptions of the work that city employees perform.</p>
						<a href="{{ route('titles') }}" class="db-btn db-btn-outline mt-3">View Titles</a>
					</div>
				</div>
			</div>
		</div>
	</div>


	<div class="container mb-5">
		<h5 class="mt-5">Organizational Chart</h5>
		<p>New York City has the largest municipal government in the USA, employing over 300,000 people in over 160 different organizations.</p>
		<p>This interactive chart is modeled after the city’s <a href="https://www1.nyc.gov/assets/home/downloads/pdf/office-of-the-mayor/misc/NYC-Organizational-Chart.pdf" target="_blank">official organization chart</a>. It documents the relationship between city officials and agencies. The whole chart opens zoomed out: use the + and − buttons, or hold Ctrl (⌘ on a Mac) and scroll over it, to zoom in, and drag to move around. Click a box that outlines on hover to open that organization's profile.</p>

		<div class="oc-stage mb-4">
			<div id="chart-container"></div>
			<div class="db-map-zoom" role="group" aria-label="Chart zoom">
				<button type="button" id="ocZoomIn" aria-label="Zoom in"><i class="bi bi-plus-lg"></i></button>
				<button type="button" id="ocZoomOut" aria-label="Zoom out"><i class="bi bi-dash-lg"></i></button>
				<button type="button" id="ocFit" aria-label="Show the whole chart"><i class="bi bi-arrows-angle-contract"></i></button>
			</div>
		</div>

		<a href="{{ route('orgs') }}" class="db-btn db-btn-outline db-btn-sm" role="button">More Organizations</a>
	</div>
</div>

<script>
		// ⚠ The old pan "clamp" (a mousedown handler that rewrote the transform as
		// matrix(1, 0, 0, 1, …)) is gone: it reset the scale to 1 a second after every
		// drag, so a fitted or zoomed chart snapped back to full size. The library's own
		// pan keeps the scale (it only rewrites the translate).
		var ocBox = document.getElementById('chart-container');

		function ocMatrix() {
			var m = (document.querySelector('#chart-container .orgchart').style.transform.match(/matrix\(([^)]+)\)/) || [null, '1,0,0,1,0,0'])[1].split(',').map(parseFloat);
			return {s: m[0], x: m[4], y: m[5]};
		}
		function ocSet(s, x, y) {
			document.querySelector('#chart-container .orgchart').style.transform = 'matrix(' + s + ',0,0,' + s + ',' + x + ',' + y + ')';
		}
		// The whole tree, centred in the box (transform-origin is 0 0, so the maths is plain).
		function ocFit() {
			var chart = document.querySelector('#chart-container .orgchart');
			var w = chart.scrollWidth, h = chart.scrollHeight;
			var s = Math.min(ocBox.clientWidth / w, ocBox.clientHeight / h);
			ocSet(s, (ocBox.clientWidth - w * s) / 2, (ocBox.clientHeight - h * s) / 2);
		}
		// Zoom by f about a point in the box (its centre for the buttons, the pointer for the wheel).
		function ocZoom(f, px, py) {
			var m = ocMatrix();
			var s = Math.min(Math.max(m.s * f, 0.05), 3);
			f = s / m.s;
			ocSet(s, px - (px - m.x) * f, py - (py - m.y) * f);
		}

		// The opening view: the whole tree, or on a /people/{id} link that organization at
		// full size, centred.
		function ocOpeningView() {
			ocFit();
			@if ($defId ?? null)
				var node = $('#chart-container a[href*="{{ $defId }}"]').closest('.node').addClass('node_focused')[0];
				if (node) {
					var m = ocMatrix(), r = node.getBoundingClientRect(), b = ocBox.getBoundingClientRect();
					var nx = (r.left - b.left - m.x) / m.s, ny = (r.top - b.top - m.y) / m.s;
					ocSet(1, ocBox.clientWidth / 2 - nx - node.offsetWidth / 2, ocBox.clientHeight / 3 - ny);
				}
			@endif
		}
		// ⚠ `init.orgchart` fires before the tree is built: measured at that moment (and a
		// tick later) the chart is 140x144, the root alone, so a fit there scaled it to
		// 8.3. The tree grows to full size later, and again when the web font lands. So
		// the opening view is re-applied whenever the tree changes size, until the
		// person first zooms or drags.
		var ocTouched = false;
		$('#chart-container').on('init.orgchart', function () {
			var tree = document.querySelector('#chart-container .orgchart > ul.nodes');
			new ResizeObserver(function () { if (!ocTouched) ocOpeningView(); }).observe(tree);
		});
		$(ocBox).on('mousedown', function () { ocTouched = true; });
		$('.oc-stage .db-map-zoom').on('click', function () { ocTouched = true; });

		var oc = $('#chart-container').orgchart({
		  'data' : '/data/orgChart.json',
		  nodeContent: 'title',
		  pan: true,
		  verticalLevel: 4,
		  visibleLevel: 20
		});

		// ⚠ Zoom only with Ctrl/⌘ held (a trackpad pinch arrives as ctrl+wheel). A plain
		// wheel scrolls the PAGE: the box is 1,200px, taller than most screens, and a
		// wheel that always zoomed left a mouse user unable to scroll past it.
		ocBox.addEventListener('wheel', function (e) {
			if (!e.ctrlKey && !e.metaKey) return;
			e.preventDefault();
			ocTouched = true;
			var b = ocBox.getBoundingClientRect();
			ocZoom(e.deltaY < 0 ? 1.15 : 1 / 1.15, e.clientX - b.left, e.clientY - b.top);
		}, {passive: false});
		$('#ocZoomIn').on('click', function () { ocZoom(1.4, ocBox.clientWidth / 2, ocBox.clientHeight / 2); });
		$('#ocZoomOut').on('click', function () { ocZoom(1 / 1.4, ocBox.clientWidth / 2, ocBox.clientHeight / 2); });
		$('#ocFit').on('click', ocFit);

		// A linked box opens its profile from anywhere on the box, not only its text,
		// unless the press was the start of a drag.
		var ocDown = null;
		$(ocBox).on('mousedown', function (e) { ocDown = [e.clientX, e.clientY]; });
		$(ocBox).on('click', '.node', function (e) {
			var a = this.querySelector('a[href]');
			if (!a || e.target.closest('a')) return;
			if (ocDown && Math.abs(e.clientX - ocDown[0]) + Math.abs(e.clientY - ocDown[1]) > 5) return;
			window.location.href = a.href;
		});
</script>

	
@endsection
