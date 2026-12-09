@extends('layout')


@section('head')
	<meta name="description" content="New York City's minor capital projects: smaller capital work by agency, with budget and spending from City capital records." />
@endsection


@section('menubar')
	@include('sub.menubar', ['active' => 'projects'])
@endsection

@section('content')

	<script type="text/javascript" language="javascript" src="https://cdn.datatables.net/buttons/1.6.5/js/dataTables.buttons.min.js"></script>
	<script type="text/javascript" language="javascript" src="https://cdn.datatables.net/buttons/1.6.5/js/buttons.colVis.min.js"></script>
	<link rel="stylesheet" type="text/css" href="https://cdn.datatables.net/buttons/1.6.5/css/buttons.dataTables.min.css"/>
	<style>
		.toolbar {float: right; width: 25%;}
		select.filter-top {width: 100%;}
	</style>
<div class="inner_container">
	<div class="container organization_data pb-4">
		<div class="row justify-content-center">
			<div class="col-md-12 md-4">
				<div class="db-eyebrow">Projects</div>
				<h2>Minor Projects</h2>
				<p class="lead">These projects have received financial commitments from the city but aren’t documented in the main city capital project datasets that show details, milestones and locations.
				</p>
			</div>
		</div>
	</div>

	<div class="container" style="margin-top: -10px;">
		<div class="row justify-content-center">
			<div class="col-md-12 organization_data pt-0">
                <div class="table-responsive">
                    <table id="mProjects" class="db-table display table" style="width:100%;padding-top: 30px;">
                        <thead>
                            <tr>
                                <th>Project ID</th>
                                <th>Name</th>
                                <th>Planned Commitment</th>
                                <th>Min Date</th>
                                <th>Max Date</th>
                                <th>Agency</th>
                                <th>CCP Version</th>
                                <th>Commitments</th>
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
		
		{{--
			<div class="container">
				<div class="row mb-4">
					{{-- One shell, from the shared provenance component. This markup was
					     hand-rolled on fifteen views, each with its own per-page fetch. --}}
					<x-db.data-provenance mode="page" :datasets="$datasets" id="mProjectsDs" />
				</div>
			</div>
		--}}

    </div>
</div>
@endsection


@section('scripts')

	<script>
		var table = null
		var data = {{ Js::from($data) }}
		
		{{--var datasets = {{ Js::from(array_values($datasets)) }}
		--}}

		$(document).ready(function() {
			table = $('#mProjects').DataTable( {
				pageLength: 20,
				deferRender: true,
				order: [[1, 'asc']],
				dom: '<"toolbar"<"row">>frtip',
				data: data,
				
				columns: [
                    {data: function (r) {
							return `<a href="{{ route('mProjects') }}/${r['maprojid']}">${r['maprojid']}</a>`
						},
						type: 'html'
					},
                    {data: 'description'},
                    {data: function (r) { return toFin(r['totalplannedcommit']) }, type: 'html'},
                    {data: 'mindate', render: function (v, t) { return t === 'sort' || t === 'type' ? DBDate.order(v) : (DBDate.date(v) || ''); }},
                    {data: 'maxdate', render: function (v, t) { return t === 'sort' || t === 'type' ? DBDate.order(v) : (DBDate.date(v) || ''); }},
                    {data: 'wegov-org-name'},
                    {data: 'ccpversion'},
                    {data: 'commitments_no'},
                ],

				initComplete: function () {
					// Column filters come from the one builder, DBTable.columnFilters (db-tables.js).
					DBTable.columnFilters(this.api(), {columns: [5]});

					
				}
			});

			{{--
			--}}
		});
	</script>

@endsection