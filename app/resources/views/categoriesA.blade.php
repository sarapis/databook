@extends('layout')


@section('head')
	<meta name="description" content="NYC Capital Projects categories." />
@endsection


@section('menubar')
	@include('sub.menubar', ['active' => 'orgs'])
@endsection

@section('content')

	{{-- ⚠ PINNED TO THE VERSION THIS SECTION ALREADY USES (3.8.0), with its
	     integrity hash. Two Chart.js majors on one site is how two charts come
	     to render differently. --}}
	<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/3.8.0/chart.min.js" integrity="sha512-sW/w8s4RWTdFFSduOTGtk4isV1+190E/GghVffMA9XczdJ2MDzSzLEubKAs5h0wzgSJOQTRYyaz73L3d6RtJSg==" crossorigin="anonymous" referrerpolicy="no-referrer"></script>
	<script type="text/javascript" language="javascript" src="https://cdn.datatables.net/buttons/1.6.5/js/dataTables.buttons.min.js"></script>
	<script type="text/javascript" language="javascript" src="https://cdn.datatables.net/buttons/1.6.5/js/buttons.colVis.min.js"></script>
	<link rel="stylesheet" type="text/css" href="https://cdn.datatables.net/buttons/1.6.5/css/buttons.dataTables.min.css"/>
	<style>
		.toolbar {float: right; width: 25%;}
		select.filter-top {width: 100%;}
	</style>
	<script>
		var table = null
		
		var data = {{ Js::from($data) }}


		$(document).ready(function() {
			table = $('#prjsCats').DataTable( {
				pageLength: 20,
				deferRender: true,
				order: [[1, 'asc']],
				//dom: '<"toolbar"<"row">>frtip',
				dom: '<"toolbar"<"row">>frtip',
				data: data,
				
				columns: [
					{data: 'pubdate', visible: false},
					{data: function (r) {
							return '<a href="/capital/categories/' + r['category-slug'] + '">' + r['category'] + '</a>'
						},
						type: 'html'
					},
					{data: 'fundingsource'},
					{data: function (r) { return toFin(r['year1amount'] * 1000) }, type: 'html'},
					{data: function (r) { return toFin(r['year10total'] * 1000) }, type: 'html'},
					{data: 'prjnum'},
					{data: function (r) { return toFin(r['plannedcost'] * 1000) }, type: 'html'},
					{data: function (r) { return toFin(r['currcost'] * 1000) }, type: 'html', visible: false},
                ],
				@if ($defSearch ?? null)
					search: {
						'search': '{{ $defSearch }}'
				    },
				@endif	

				initComplete: function () {
					// Column filters come from the one builder, DBTable.columnFilters (db-tables.js).
					// The publication date sits in its own cell (#pub_date_filter) beside a visible
					// "Publication Date" heading, so the builder's label is for screen readers only.
					var pub = DBTable.columnFilters(this.api(), {
						columns: [0],
						into: '#pub_date_filter',
						labels: {0: 'Publication date'},
						format: {0: toDashDate},
					})[0];
					pub.css('width', '100%').siblings('label').addClass('visually-hidden');
					// Open on the LATEST publication, as the page always has.
					setTimeout(function(){
						pub.val(pub.find('option').last().val()).trigger('change');
					}, 700);

					// Funding source: a cell can list several ("City, Federal"), split on ", ".
					var fund = DBTable.columnFilters(this.api(), {columns: [2], delims: {2: ', '}})[2];
					// Opens on City money, as the page always has (see the charts note below).
					setTimeout(function(){
						fund.val('City').trigger('change');
					}, 800);
				}
			});

			{{-- ⚠⚠ THE FUNDING-SOURCE FILTER ON THIS PAGE DEFAULTS TO `City`, so
			     these charts show City money unless the reader changes it — which is
			     exactly why they are bound to the TABLE'S rows rather than the
			     payload: whatever the control says, the charts and the table are
			     answering one question.
			     ⚠ ×1000 on the money cuts and not on the count, matching the columns
			     above. This payload is denominated in THOUSANDS (invariant 2). --}}
			DBTableCharts.bind(table, [
				{canvas: 'caByTen', type: 'bar', horizontal: true, top: 10,
				 restLabel: 'All other categories',
				 label: function (r) { return r['category'] },
				 value: function (r) { return (Number(r['year10total']) || 0) * 1000 }},
				{canvas: 'caByYr1', type: 'bar', horizontal: true, top: 10,
				 restLabel: 'All other categories',
				 label: function (r) { return r['category'] },
				 value: function (r) { return (Number(r['year1amount']) || 0) * 1000 }},
				{canvas: 'caByPrj', type: 'bar', horizontal: true, top: 10, money: false,
				 restLabel: 'All other categories',
				 label: function (r) { return r['category'] },
				 value: function (r) { return Number(r['prjnum']) || 0 }},
			])
		});
	</script>
<div class="inner_container">
	<div class="container">
		<x-db.page-head title="Categories">Projects grouped by the thematic categories of the Mayor's <a target="_blank" href="https://data.cityofnewyork.us/dataset/Ten-Year-Capital-Strategy/b37a-3faw">Ten-Year Capital Strategy</a>, updated every two years; see also <a href="{{ route('prjTypes') }}">project types</a>.</x-db.page-head>
	</div>
	<div class="container organization_data pt-0 pb-0">
		<div class="row justify-content-center">
			<div class="col-md-7">
			</div>
			<div class="col-md-5 mt-2" id="org_summary">
				<table class="table-sm stats-table" width="100%">
				<thead>
					<tr>
						<th scope="col" width="50%" class="text-center px-0" data-content="See the project info published on specific dates.">Publication Date&nbsp;<small><i class="bi bi-question-circle-fill ml-1" style="top:-1px;position:relative;"></i></small></th>
						<th scope="col" width="50%" id="pub_date_filter"></th>
					</tr>
					<tr>
						<td></td><td style="min-width: 350px;">* <i>If calculations don’t appear change the publication date.</i></td>
					</tr>
				</thead>
				</table>
			</div>
		</div>
	</div>

	<div class="container">
		{{-- ⚠⚠ DERIVED FROM THE TABLE'S FILTERED ROWS, NOT THE PAYLOAD. This page
		     serves EIGHT publication vintages (1,617 rows) and the Publication Date
		     control picks one; charting the payload whole would add every vintage
		     together, and two of them are the vintages this repo records as
		     ingested wrong. --}}
		<div class="row justify-content-center mb-4">
			<div class="col-md-4">
				<x-db.chart-card title="Largest categories by Ten-Year value">
					<canvas id="caByTen"></canvas>
				</x-db.chart-card>
			</div>
			<div class="col-md-4">
				<x-db.chart-card title="Largest categories by first-year value">
					<canvas id="caByYr1"></canvas>
				</x-db.chart-card>
			</div>
			<div class="col-md-4">
				<x-db.chart-card title="Projects per category">
					<canvas id="caByPrj"></canvas>
				</x-db.chart-card>
			</div>
		</div>
	</div>

	<div class="container">
		<div class="row justify-content-center">
			<div class="col-md-12 organization_data">
                <div class="table-responsive">
                    <table id="prjsCats" class="db-table display table" style="width:100%;padding-top: 30px;">
                        <thead>
                            <tr>
								<th scope="col">Published Date</th>
								<th scope="col">Category</th>
								<th scope="col">Funding Sources</th>
								<th scope="col">Fiscal Year 1 Amount</th>
								<th scope="col">Ten Year Total</th>
								<th scope="col">Amount of Projects</th>
								<th scope="col">Planned Project Cost</th>
								<th scope="col">Current Project Cost</th>
                            </tr>
                        </thead>
                    </table>
                </div>
			</div>
		</div>
		<div class="row justify-content-center">
			<div class="col-md-12">
				<div class="bottom_lastupdate">
		@if ($dataset)
					<p class="lead"><img src="/img/info.png" alt=""> This data comes from <a href="{{ $dataset['Citation URL'] }}" target="_blank" rel="nofollow">{{ $dataset['Name'] ?? '' }}</a><span class="float-right" style="font-weight: 300;"><i>Last updated {{ \App\Custom\CapitalDate::label($dataset['Last Updated'] ?? '') }}</i></span></p>
				</div>
			</div>
		</div>
		@endif

    </div>
</div>
@endsection
