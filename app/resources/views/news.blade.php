@extends('layout')
{{-- The News front page (/news; owner, 2026-12-07, design B of docs/PROJECT-NEWS-PLAN.md §8): the lead story, the
     top stories beside it, a column per group (each heading opens All news with that group chosen), this week's
     hearings and board meetings (each day opens the Calendar on it), "In the data" (citywide, the last 7 days; each
     card opens the page its figure is counted on), and on the record: everything the Notices dashboard showed (the
     City Record's newest notices and events, their RSS and iCal feeds, the 30-day chart, each notice type's list).
     Every pick, group and count comes from /oce/city-news/all (citynews.front_page, newscalendar.calendar) and
     /oce/city-news/data-week (datanews.payload); App\Custom\NewsPage only slices them. Newsroom items are the City's
     own words linked to its pages: no provenance mark; the "In the data" figures are Databook's count, marked. --}}

@section('head')
	<meta name="description" content="News from NYC government: every City newsroom's releases, Council hearings, community board meetings, what changed in the data, and the City Record's official notices" />
    <script src="https://cdn.plot.ly/plotly-2.27.0.min.js"></script>
    <style>
        .chart-container { background: var(--db-bg); padding: 20px; border-radius: var(--db-radius); box-shadow: var(--db-shadow-sm); margin-bottom: 30px; }
    </style>
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
	<div class="inner_container">
		<div class="container">
			<x-db.page-head title="News" />

			@if ($followingLine)
				<p class="db-news-following"><i class="bi bi-star-fill" aria-hidden="true"></i>
					From what you follow: {{ number_format($followingLine['news']) }} {{ $followingLine['news'] === 1 ? 'release' : 'releases' }} this week, {{ number_format($followingLine['events']) }} {{ $followingLine['events'] === 1 ? 'hearing or meeting' : 'hearings and meetings' }} ahead.
					<a href="{{ route('news.all', ['following' => 1]) }}">See them</a> · <a href="/my">Your feed</a></p>
			@endif

			@if ($cityNews === null)
				@include('news.partials.unavailable')
			@else
			@php
				$front = $cityNews['front'] ?? ['lead' => null, 'top' => [], 'columns' => []];
				$kindLabels = array_column($cityNews['kinds'] ?? [], 'label', 'key');
				$council = $cityNews['calendar']['counts']['council'] ?? null;
			@endphp
			<section class="db-news-front mb-4" aria-label="Top stories">
				<div class="db-news-lead">
					@if ($front['lead'])
						@php $lead = $front['lead']; $leadHref = \App\Custom\NewsPage::orgHref($lead['org_id'] ?? null, $lead['org_name'] ?? $lead['publisher']); @endphp
						<div class="db-news-meta">@if ($leadHref)<a href="{{ $leadHref }}">{{ $lead['publisher'] }}</a>@else{{ $lead['publisher'] }}@endif · {{ \App\Custom\DateText::date($lead['date']) }}@if (!empty($lead['also']))<span class="db-citynews-also"> · also posted by {{ implode(', ', $lead['also']) }}</span>@endif</div>
						<h2 class="db-news-lead-title"><a href="{{ $lead['url'] }}" rel="nofollow">{{ $lead['title'] }}</a></h2>
						@if (!empty($lead['summary']))<p class="db-news-summary">{{ $lead['summary'] }}</p>@endif
					@else
						<div class="db-news-empty">No newsroom has posted in the last {{ $cityNews['days'] }} days.</div>
					@endif
				</div>
				<div class="db-news-top">
					@foreach ($front['top'] as $it)
						@include('news.partials.release', ['it' => $it, 'summary' => false])
					@endforeach
				</div>
			</section>

			<section class="db-news-cols mb-2" aria-label="By who published">
				@foreach ($cityNews['groups'] as $g)
					<div class="db-news-col">
						<h3><a href="{{ route('news.all', ['group' => $g['key']]) }}">{{ $g['label'] }} <span class="db-news-count">{{ number_format($g['count']) }}</span> <i class="bi bi-arrow-right" aria-hidden="true"></i></a></h3>
						@forelse ($front['columns'][$g['key']] ?? [] as $it)
							<div class="db-news-col-item"><a href="{{ $it['url'] }}" rel="nofollow">{{ $it['title'] }}</a><div class="db-news-meta">{{ $it['publisher'] }} · {{ \App\Custom\DateText::date($it['date']) }}</div></div>
						@empty
							<div class="db-news-col-item db-news-muted">Nothing in the last {{ $cityNews['days'] }} days.</div>
						@endforelse
					</div>
				@endforeach
			</section>
			<p class="db-news-foot mb-4">{{ number_format(count($cityNews['items'])) }} releases from the {{ $cityNews['newsrooms'] }} City newsrooms Databook reads, the last {{ $cityNews['days'] }} days. Each heading opens All news with that group chosen. <a href="{{ route('news.all') }}">All news</a></p>

			<section class="mb-4" aria-labelledby="this-week">
				<x-db.section-head title="This week" icon="calendar-event" id="this-week" :more="route('news.calendar')" more-label="Full calendar" />
				@php
					$councilNote = $council ? number_format($council['hearings']) . ' Council hearings (' . number_format($council['listings']) . ' committee listings, joint hearings shown once'
						. ($council['deferred'] ? ', ' . number_format($council['deferred']) . ' deferred' : '') . '), ' : '';
				@endphp
				<p class="db-news-foot mt-0">Each hearing once: {{ $councilNote }}{{ number_format($cityNews['calendar']['counts']['boards'] ?? 0) }} board meetings and the City Record&rsquo;s hearings in the next {{ $cityNews['calendar']['days'] ?? 14 }} days.</p>
				@include('news.partials.calendar-gaps', ['gaps' => \App\Custom\NewsPage::calendarGaps($cityNews)])
				<div class="db-news-week">
					@foreach ($week as $day => $w)
						<div class="db-news-day">
							<a class="db-news-day-head" href="{{ route('news.calendar', ['day' => $day]) }}" title="{{ \App\Custom\DateText::date($day) }}">{{ date('D', strtotime($day)) }} {{ date('j', strtotime($day)) }} <span class="db-news-count">{{ $w['count'] }}</span></a>
							@forelse ($w['events'] as $e)
								<div class="db-news-day-ev">@if ($e['url'])<a href="{{ $e['url'] }}" rel="nofollow">{{ $e['title'] }}</a>@else{{ $e['title'] }}@endif<span class="k">{{ $e['who'] }}{{ $e['time'] ? ' · ' . $e['time'] : '' }}</span></div>
							@empty
								<div class="db-news-day-ev db-news-muted">Nothing posted</div>
							@endforelse
							@if ($w['more'])<a class="db-news-day-more" href="{{ route('news.calendar', ['day' => $day]) }}">+{{ $w['more'] }} more</a>@endif
						</div>
					@endforeach
				</div>
			</section>
			@endif

			@if ($dataWeek)
			@php
				// One statement per figure: the committed count and its agencies cover the money's set (audit H7);
				// a master agreement's registered amount is said apart, never added.
				$c = $dataWeek['contracts'];

				$contractsNote = 'registered, ' . \App\Custom\Money::short($c['committed']) . ' committed, by '
					. number_format($c['committed_agencies']) . ' ' . ($c['committed_agencies'] === 1 ? 'agency' : 'agencies');

				if ($c['masters'])
					$contractsNote .= '; ' . number_format($c['masters']) . ' master ' . ($c['masters'] === 1 ? 'agreement' : 'agreements')
						. ' registered for ' . \App\Custom\Money::short($c['masters_registered_amount']);
				if ($c['amended'])
					$contractsNote .= '; ' . number_format($c['amended']) . ' amended';
				$big = $dataWeek['lists']['largest'][0] ?? null;
				$listsNote = 'established, ' . number_format($dataWeek['lists']['names']) . ' names' . ($big ? '; the largest ' . $big['title'] : '');
				$first = $dataWeek['exams']['closing_first'][0] ?? null;
				$examsNote = 'taking applications today' . ($first ? '; ' . $first['title'] . ' closes first, ' . \App\Custom\DateText::date($first['closes']) : '');
				$newest = $dataWeek['bills']['newest'][0] ?? null;
				$billsNote = 'introduced in the Council' . ($newest ? '; newest ' . $newest['file'] : '');
			@endphp
			<section class="mb-4" aria-labelledby="in-the-data">
				<x-db.section-head title="In the data" icon="bar-chart" id="in-the-data" />
				<p class="db-news-foot mt-0">Citywide, {{ \App\Custom\DateText::date($dataWeek['from']) }} to {{ \App\Custom\DateText::date($dataWeek['to']) }}, counted by Databook from the City&rsquo;s own tables <x-db.provenance-mark tier="derived" compact><p class="mb-0">Counted by Databook over the whole City from the table each figure&rsquo;s own page reads: contracts first registered in these days (one row per contract, never its amendments), civil service lists established, exams whose application window is open today, and Council bills introduced. Each card opens that page.</p></x-db.provenance-mark></p>
				<div class="db-news-data">
					<a class="db-news-card is-link" href="{{ route('procurement.contracts') }}">
						<h3>Contracts</h3>
						<div class="db-news-num">{{ number_format($c['committed_count']) }}</div>
						<div class="db-news-muted">{{ $contractsNote }}</div>
					</a>
					<a class="db-news-card is-link" href="{{ url('/jobs-exams') }}">
						<h3>Civil service lists</h3>
						<div class="db-news-num">{{ number_format($dataWeek['lists']['established']) }}</div>
						<div class="db-news-muted">{{ $listsNote }}</div>
					</a>
					<a class="db-news-card is-link" href="{{ url('/jobs-exams') }}">
						<h3>Exams open</h3>
						<div class="db-news-num">{{ number_format($dataWeek['exams']['open']) }}</div>
						<div class="db-news-muted">{{ $examsNote }}</div>
					</a>
					<a class="db-news-card is-link" href="{{ route('news.council') }}">
						<h3>Bills</h3>
						<div class="db-news-num">{{ number_format($dataWeek['bills']['introduced']) }}</div>
						<div class="db-news-muted">{{ $billsNote }}</div>
					</a>
				</div>
			</section>
			@endif

			<div id="city-record" class="mb-2">
				<x-db.section-head title="On the record: City Record notices" icon="megaphone" :more="route('noticesSection', ['section' => 'all'])" more-label="All notices" />
				<p class="db-news-foot mt-0">The City&rsquo;s official notices, the legal record of what government does, from <a href="https://a856-cityrecord.nyc.gov/" target="_blank">The City Record</a>&rsquo;s <a href="https://data.cityofnewyork.us/City-Government/City-Record-Online/dg92-zbpx/data" target="_blank">open data</a>, updated daily.</p>
				<div class="db-news-chips" aria-label="Notices by type">
					@foreach ($slist as $sect => $label)
						<a class="db-chip-link" href="{{ route('noticesSection', ['section' => $sect]) }}">{{ $sect === 'all' ? 'All notices' : $label }}</a>
					@endforeach
				</div>
			</div>

			<div class="row justify-content-center">
				<div class="col-md-6 organization_data">
					<h4 class="mb-3  p-0">Newest notices&nbsp;<a title="Copy the notices RSS feed link" onclick="copyLinkM(this, 'noticesRSSNews');"><i class="bi bi-rss share_icon_container" data-bs-toggle="popover" data-content="News RSS feed link copied to clipboard" placement="left" trigger="manual" style="cursor: pointer; top:-3px;"></i></a></h4>
					<textarea id="noticesRSSNews" class="details">{!! route('noticesRSSNews') !!}</textarea>
	
					@foreach (array_slice($news ?? [], 0, 10) as $n)
					  <div class="db-card is-hoverable mb-1">
					    <a href="https://a856-cityrecord.nyc.gov/RequestDetail/{{ $n['RequestID'] }}" class="hoveronly" target="_blank">
						  <div class="card-body py-2">
							<div class="d-flex justify-content-between mb-1">
								<div><span class="db-badge db-badge-navy">{{ $n['SectionName'] }}</span></div>
								<small class="text-muted">{{ $n['StartDate'] }}</small>
							</div>
							<h5 class="card-title mb-1">{{ $n['TypeOfNoticeDescription'] }}</h5>
							<p class="card-text mb-1 small">{{ $n['ShortTitle'] }}</p>
							@if ($n['wegov-org-name'])
							  <p class="card-text mb-0 small text-muted">{{ $n['wegov-org-name'] }}</p>
							@endif
						  </div>
					    </a>
					  </div>
					@endforeach
					{{-- ⚠ A plain centred div, NOT a `.row` + `.col-md-12`. Measured
					     2026-09-18: a nested row inside `.organization_data` overhangs
					     its parent by 12px each side at <=1024, because
					     `responsive.css`'s `@media (max-width: 1024px)` sets
					     `.organization_data { padding: 20px 0px 20px }` and the row's
					     -12px gutters have nothing left to cancel against. At exactly
					     1024 that put a 12px sideways scroll on this page — the only
					     one of 13 page families that showed it — and below 1024 it was
					     silently clipped by the nav drawer's `overflow-x: clip`. The
					     row/col pair did nothing here that `text-center` does not. --}}
					<div class="text-center">
						<a type="button" class="db-btn db-btn-outline" href="{{ route('noticesSection', ['section' => 'all']) }}">See all notices</a>
					</div>
					
				</div>
				
				<div class="col-md-6 organization_data">
					<h4 class="mb-3  p-0">Events on notice&nbsp;<a title="Copy the events iCal feed link" onclick="copyLinkM(this, 'noticesIcalEvents');"><i class="bi bi-calendar-event share_icon_container" data-bs-toggle="popover" data-content="Events iCal feed link copied to clipboard" placement="left" trigger="manual" style="cursor: pointer; top:-3px;"></i></a></h4>
					<textarea id="noticesIcalEvents" class="details">{!! route('noticesIcalEvents') !!}</textarea>
					@foreach ($events ?? [] as $e)
					  <div class="db-card is-hoverable mb-1">
					    <a href="https://a856-cityrecord.nyc.gov/RequestDetail/{{ $e['RequestID'] }}" class="hoveronly" target="_blank">
						  <div class="card-body py-2">
							<div class="d-flex justify-content-between mb-1">
								<div><span class="db-badge db-badge-navy">{{ $e['SectionName'] }}</span></div>
								<small class="text-muted">{{ $e['EventDate'] }}</small>
							</div>
							<h5 class="card-title mb-1">{{ $e['TypeOfNoticeDescription'] }}</h5>
							<p class="card-text mb-1 small">{{ $e['ShortTitle'] }}</p>
							@if ($e['wegov-org-name'])
							  <p class="card-text mb-0 small text-muted">{{ $e['wegov-org-name'] }}</p>
							@endif
						  </div>
					    </a>
					  </div>
					@endforeach
					{{-- Same as the News button above — see the note there. This is the
					     instance that actually showed, because it is the RIGHT-hand
					     column and its 12px overhang had no page padding left to eat. --}}
					<div class="text-center">
						<a type="button" class="db-btn db-btn-outline" href="{{ route('noticesSection', ['section' => 'events']) }}">See all events</a>
					</div>
				</div>
			</div>
			
			
			<div class="row justify-content-center mb-4">
				<div class="col-12">
					<div class="chart-container">
						<div id="noticesChart"></div>
					</div>
				</div>
			</div>
			
				
		</div>

		@if($dataset)
		<div class="col-md-12">
			<div class="bottom_lastupdate">
		@if ($dataset)
				<p class="lead"><img src="/img/info.png" alt=""> This data comes from <a href="{{ $dataset['Citation URL'] }}" target="_blank">{{ $dataset['Name'] ?? '' }}</a><span class="float-right" style="font-weight: 300;"><i>Last updated {{ \App\Custom\DateText::date($crolLastUpdated ?? explode(' ', $dataset['Last Updated'] ?? '')[0]) }}</i></span></p>
			</div>
		</div>
		@endif
		@endif
	</div>
@endsection


@section('scripts')
	<script>
		function changeToggle (e) {
			console.log($(e.target).next("label")[0].innerHTML)
			$('#change_district').html($(e.target).next("label")[0].innerHTML);
		}
		
		$('.clickable').click(function(e) {
			var url = $(this).attr('onclick_url');
			console.log(e, url)
			window.location.href = url;
			e.stopPropagation();
		})
		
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
		
	    $(document).ready(function() {
			globStatView({{ Js::from($globStats) }})
			
			// Notices Chart (Stacked Line)
			var stats = {{ Js::from($stats) }};
            if (stats && stats.length > 0) {
                // 1. Get unique sections
                var sections = [...new Set(stats.map(i => i['SectionName']))];
                
                // 2. Generate last 30 days array (0 to 30)
                // User wants X axis = "number of days ago". 
                // Let's create an array [30, 29, ..., 0]
                var daysAgo = Array.from({length: 31}, (_, i) => 30 - i);
                
                // Helper to get date string for X days ago to match backend data
                function getDateString(daysAgo) {
                    var d = new Date();
                    d.setDate(d.getDate() - daysAgo);
					// Use local YYYY-MM-DD to match backend and avoid UTC offsets
					var year = d.getFullYear();
					var month = String(d.getMonth() + 1).padStart(2, '0');
					var day = String(d.getDate()).padStart(2, '0');
					return year + '-' + month + '-' + day;
                }
                
                // 3. Build Traces
                var traces = [];
                // The design system's series colours (js/db-charts.js), not Plotly's own palette.
                var pal = (window.DBChart && DBChart.palette) || [];
                sections.forEach(function(section, si) {
                    var sectionData = stats.filter(i => i['SectionName'] === section);
                    var yValues = daysAgo.map(d => {
                         // Find matching record for this date
                         // Note: Backend StartDate format needs to match. 
                         // Assuming Backend returns 'YYYY-MM-DD'.
                         // We iterate days ago [30..0]. 
                         // For each day, we calculate the date string, and look for it in sectionData.
                         var dateStr = getDateString(d);
                         var record = sectionData.find(r => r['StartDate'] === dateStr);
                         return record ? parseInt(record['count']) : 0;
                    });

                    traces.push({
                        x: daysAgo, 
                        y: yValues,
                        name: section,
                        type: 'scatter',
                        mode: 'lines',
                        stackgroup: 'one',
                        line: pal.length ? {color: pal[si % pal.length], width: 1.5} : undefined
                    });
                });

                Plotly.newPlot('noticesChart', traces, {
                    title: 'Notices by Type (Last 30 Days)',
                    xaxis: {title: 'Days Ago', automargin: true, autorange: 'reversed'}, // Reverse so 30 is left, 0 is right? Or standard: 0 left?
                    // "x axis being the number of days ago a notice ... was published"
                    // Usually time series: Left (Past) -> Right (Present).
                    // So Left=30 days ago, Right=0 days ago.
                    // If X is "Days Ago", values are 30, 29, ... 0.
                    // Plotly plots X numerically. 0, 1, ... 30.
                    // If we want Left=Past(30), Right=Present(0), we should set X axis to be reversed if X is "Days Ago".
                    // Or we plot X=[30, 29...0] and let Plotly handle it. Plotly usually puts smaller numbers left.
                    // If X=30 (Left), X=0 (Right), then X-axis needs to be reversed (range: [30, 0]).
                    
                    yaxis: {title: 'Number of Notices'},
                    margin: {t: 40, r: 20, l: 40, b: 40},
                    legend: {orientation: 'h', y: -0.2},
                    // Ink from the token (Plotly needs a resolved value, not var()).
                    font: {color: getComputedStyle(document.documentElement).getPropertyValue('--db-text').trim() || undefined},
                    paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: 'rgba(0,0,0,0)'
                }, {responsive: true});
            }
		})
	</script>
@endsection
