@extends('layout')


@section('head')
	<meta name="description" content="A consolidated list of items being sold by city agencies" />
@endsection


@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
	<div class="inner_container">
		<div id="pos-header" class="org-header">
			<div class="row m-2">
				<div class="col-md-9 org_detailheader">
					<div class="db-eyebrow">Notices</div>
					<h1 class="main_hdr db-profile-title">{{ $details['title'] }}</h1>
					<p>{!! $details['description'] !!}</p>
				</div>
				<div class="col-md-3 mt-2" id="org_summary">
				</div>
			</div>
		</div>
	</div>



	<script type="text/javascript" language="javascript" src="https://cdn.datatables.net/buttons/1.6.5/js/dataTables.buttons.min.js"></script>
	<script type="text/javascript" language="javascript" src="https://cdn.datatables.net/buttons/1.6.5/js/buttons.colVis.min.js"></script>
	<link rel="stylesheet" type="text/css" href="https://cdn.datatables.net/buttons/1.6.5/css/buttons.dataTables.min.css"/>

	<script>
		function details(d) {
			return '<table cellpadding="5" cellspacing="0" border="0" style="padding-left:50px;">'+
			  @foreach ((array)$details['details'] as $h=>$f)
				(d["{{ $f }}"] ? '<tr><td>{{ $h }}:</td><td>'+escHtml(d["{{ $f }}"])+'</td></tr>' : '') +
			  @endforeach
			'</table>';
		}
		var datatable = null
		var dataurl = {{ Js::from($url) }}
		
		$(document).ready(function() {
			datatable = $('#myTable').DataTable({
				ajax: function (url, cb) {
					fapireq({{ Js::from($url) }}, cb);
			    },
					
				/*	
				ajax: {
					url: {{ Js::from($url) }},
					dataSrc: 'rows'
				},
				*/
				order: [],
				buttons: [{
					extend: 'colvis',
					className: 'btn_eyeicon',
					columnText: function ( dt, idx, title ) {
						return (idx+1)+': '+(title ? title : 'details');
					}
				}],
				deferRender: true,
				dom: '<"toolbar container-flex"<"row">>Blfrtip',
				columns: [
					@if ($details['detFlag'])
						{
							"className": 'details-control',
							"orderable": false,
							"data":  null,
							"defaultContent": ''
						},
					@endif
					@foreach ($details['flds'] as $i=>$f)
						@if ($i > 0)
							,
						@endif
						{
						data: {!! $f !!},
						@if ($details['visible'][$i])
							visible: true
						@else
							visible: false
						@endif
						}
					@endforeach
				],

				@if ($details['filters'])
					initComplete: function () {
						// Column filters come from the one builder, DBTable.columnFilters (db-tables.js).
						// Ids stay filter-<col>, so the presets below still find them by id.
						var flt = DBTable.columnFilters(this.api(), {
							columns: [{{ $details['fltsCols'] }}],
							delims: {{ Js::from($details['fltDelim']) }},
						});
						if (Object.keys(flt).length) { $('div.toolbar').insertAfter('#myTable_filter'); }

						@foreach ($details['filters'] as $i=>$v)
							@if ($v)
								setTimeout(function(){
									$('#filter-{{ $i }}').find({{ Js::from('[value*="' . $v . '"]') }}).prop('selected',true).trigger('change')
								}, 500 + 1000 * {{ $i }});
							@endif
						@endforeach

						@if ($details['script'] ?? null)
							{!! $details['script'] !!}
						@endif
					}
				@endif
			});

			$('a.toggle-vis').on('click', function (e) {
				e.preventDefault();
				var column = datatable.column($(this).attr('data-column'));
				column.visible(!column.visible());
			});

			$('#myTable tbody').on('click', 'td.details-control', function () {
				var tr = $(this).closest('tr');
				var row = datatable.row(tr);

				if (row.child.isShown()) {
					row.child.hide();
					tr.removeClass('shown');
					tr.next('tr').removeClass('child-row');
				}
				else {
					row.child(details(row.data())).show();
					tr.addClass('shown');
					tr.next('tr').addClass('child-row');
				}
			});

			$('#myTable_length label').html($('#myTable_length label').html().replace(' entries', ''));

		});
	</script>
	<div class="inner_container">
		<div class="container">
			<div class="row justify-content-center map_right">
				<div id="data_container" class="col-12">
					<div class="table-responsive">
						<div class="filter_icon">
							<i class="bi bi-funnel-fill"></i>
						</div>
						<table id="myTable" class="db-table display table-striped table-hover" style="width:100%;">
							<thead>
								<tr>
									@if ($details['detFlag'])
										<th></th>
									@endif
									@foreach ($details['hdrs'] as $name)
										<th>{{ $name }}</th>
									@endforeach
								</tr>
							</thead>
						</table>
					</div>
				</div>
			</div>
		</div>
		
	</div>
	
	<script>
		function changeToggle (e) {
			console.log($(e.target).next("label")[0].innerHTML)
			$('#change_district').html($(e.target).next("label")[0].innerHTML);
		}
		$('#toggle_boundries').click( function (e) {
			$(this).next('.dropdown-menu').toggleClass('show');
		})

		$(".filter_icon").click(function() {
			console.log($('.toolbar').is(':visible'))
			if(!$('.toolbar').is(':visible')) {
				$('.filter_icon').addClass('position_change');
			}else {
				$('.filter_icon').removeClass('position_change');
			}
			$(".toolbar").toggle();
		});
	</script>

@endsection
