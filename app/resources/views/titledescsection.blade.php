@extends('layout')


@section('head')
	<meta name="description" content="{{ $snippet }}" />
@endsection


@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
	@include('sub.titleheader', ['active' => $section])

	<script type="text/javascript" language="javascript" src="https://cdn.datatables.net/buttons/1.6.5/js/dataTables.buttons.min.js"></script>
	<script type="text/javascript" language="javascript" src="https://cdn.datatables.net/buttons/1.6.5/js/buttons.colVis.min.js"></script>
	<link rel="stylesheet" type="text/css" href="https://cdn.datatables.net/buttons/1.6.5/css/buttons.dataTables.min.css"/>

	{{-- The Specification tab (2026-10-26, the title page redesign): the spec's sections as
	     text a reader can search and copy, then the document itself in the title viewer. The
	     text is build_title_specs' extraction of the PDFs DCAS released under FOIL; the
	     document is the authority. Most titles have none on record (1,950 of 2,645). --}}
	@php
		$sp = is_array($profile ?? null) && array_key_exists('available', $profile) ? $profile : null;
		$spec = $sp['spec'] ?? null;
		$specUp = $sp['promotes_to'] ?? [];
		$specFrom = $sp['promotes_from'] ?? [];
		$specDay = fn ($d) => $d ? \App\Custom\DateText::date($d) : null;
		// "1. A diploma. 2. Medical requirements." (702 of 902 specs number them): a list.
		$quals = $spec ? preg_split('/\s+(?=\d{1,2}\.\s)/', trim((string)$spec['qualifications'])) : [];
		$numbered = count($quals) > 1 && preg_match('/^1\.\s/', $quals[0]);
		// A spec with several assignment levels (82 of 922) describes each in turn: one
		// paragraph per level, the level as its heading; the general statement first. A level
		// starts a section only after a full stop and before a capital or "(" ("Assignment
		// Level I Under supervision"), never mid-sentence ("duties of Assignment Level I at").
		$levels = $spec ? preg_split('/(?<=\.)\s(?=Assignment Level [IVX]+A?\s+(?:\(|[A-Z]))/', (string)$spec['duties']) : [];
		$byLevel = count($levels) > 2;
	@endphp
	<div class="inner_container">
		<div class="container mb-5" style="padding-top: var(--db-space-3);">
			@if ($spec)
				<section class="mb-4" id="spec-text">
					<h2 class="h4 mb-1">Title specification</h2>
					{{-- A div: the mark's panel holds a paragraph, and a p inside a p ends it. --}}
					<div class="title-ov-note db-muted mb-3">DCAS{{ $spec['effective_date'] ? ' · effective ' . $specDay($spec['effective_date']) : '' }}{{ $spec['pages'] ? ' · ' . $spec['pages'] . ' ' . ((int)$spec['pages'] == 1 ? 'page' : 'pages') : '' }}{{ $spec['managerial'] ? ' · Managerial Service' : '' }} · released under FOIL.
						@if (!empty($spec['read_by']))
							{{-- One of the 11 scans with no text layer: read by OCR (scripts/title-specs/ocr_scanned_specs.py). --}}
							The PDF is a scan, so this text was read by machine <x-db.provenance-mark tier="derived"><p class="mb-0">Read by optical character recognition with pdf-ocr (Symbiosis Lab, MIT licence), built by Databook from its source.</p></x-db.provenance-mark> and a word can be misread; <a href="#spec-document">the document</a> below is the authority.
						@else
						The text is extracted from DCAS’s PDF, so a word can come out split; <a href="#spec-document">the document</a> below is the authority.
						@endif
					</div>
					<div class="row g-4">
						<div class="col-lg-7">
							@if ($spec['duties'])
								<h3 class="h6 mb-1">Duties and responsibilities</h3>
								@if ($byLevel)
									@foreach ($levels as $chunk)
										@if (preg_match('/^(Assignment Level [IVX]+A?)\b\s*(.*)$/s', $chunk, $lv))
											<h4 class="h6 mt-3 mb-1 db-muted">{{ $lv[1] }}</h4><p>{{ $lv[2] }}</p>
										@else
											<p>{{ $chunk }}</p>
										@endif
									@endforeach
								@else
									<p>{{ $spec['duties'] }}</p>
								@endif
							@endif
							@if ($spec['typical_tasks'])<h3 class="h6 mb-1">Examples of typical tasks</h3><p>{{ $spec['typical_tasks'] }}</p>@endif
						</div>
						<div class="col-lg-5">
							@if ($spec['qualifications'])
								<h3 class="h6 mb-1">Qualification requirements</h3>
								@if ($numbered)
									<ol class="ps-3">@foreach ($quals as $q)<li>{{ preg_replace('/^\d{1,2}\.\s*/', '', $q) }}</li>@endforeach</ol>
								@else
									<p>{{ $spec['qualifications'] }}</p>
								@endif
							@endif
							@if ($spec['lines_of_promotion'])
								<h3 class="h6 mb-1">Lines of promotion</h3>
								<p class="mb-1">{{ $spec['lines_of_promotion'] }}</p>
								@if ($specUp || $specFrom)
									{{-- A div: the mark's panel holds a paragraph, and a p inside a p ends it. --}}
									<div class="small">Linked titles <x-db.provenance-mark tier="derived"><p class="mb-0">Read by Databook from the lines above, only where the reading is unambiguous; the specification is the authority.</p></x-db.provenance-mark>:
										@foreach (array_merge($specFrom, $specUp) as $e)<a href="{{ route('titleSection', ['id' => $e['title_code'], 'section' => 'overview']) }}">{{ $e['title'] }}</a>@if (!$loop->last), @endif @endforeach</div>
								@endif
							@endif
						</div>
					</div>
				</section>
			@elseif ($sp)
				<p class="db-tab-lead" id="no-spec">{{ \App\Custom\TitleTabCounts::NO_SPEC }} DCAS hasn’t released it to us, so Databook has no text for it. The title viewer below shows any specification it holds for this code.</p>
			@endif
			<h2 class="h4 mb-2" id="spec-document">The document</h2>
			<div class="db-card" style="padding: var(--db-space-2);">
				<iframe title="DCAS’s title specification for {{ $titles[0]['Title Code'] }}" src="https://title-viewer.wegov.nyc/no-menu/?code={{ $titles[0]['Title Code'] }}" frameborder="0" style="overflow:hidden;height:80vh;width:100%;border:0;display:block;" height="100%" width="100%"></iframe>
			</div>
		</div>
		@if (($dataset['Public Note'] ?? null))
			<div class="container mb-3">
				<p class="note_bottom db-page-lead">{{ nl2br($dataset['Public Note']) }}</p>
			</div>
		@endif
		@if ($dataset)
			<div class="container mb-4">
				<p class="bottom_lastupdate db-page-lead"><i class="bi bi-info-circle"></i> This data comes from <a href="{{ $dataset['Citation URL'] }}" target="_blank" rel="nofollow">{{ $dataset['Name'] ?? '' }}</a><span class="float-end" style="font-weight: 300;"><i>Last updated {{ \App\Custom\DateText::date($dataset['Last Updated'] ?? null) }}</i></span></p>
			</div>
		@endif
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
