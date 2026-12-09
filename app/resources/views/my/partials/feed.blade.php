{{-- The Feed (docs/WORKSPACE-PLAN.md §2; FOLLOWING-EXPANSION-PLAN §11 Phase 1 step 5; canvas boards 0, 0b, 1, 8 and 9),
     which took in /my/updates on 2026-12-03 (owner). Left: Show (all · new since your last visit), From (the groups the
     person has: Work follow by follow, Places place by place (each saved place by name and main address, owner 2026-12-04;
     the rest by kind), More follows by kind; ONE filter, it was /my/updates' kind buttons
     too), "Manage what you follow". On a phone the left rail is a sheet behind one compact row, "All · New · Filter"
     (Boards 8 and 9; design review 2026-12-03 M7). Middle: one line with the count and the Kinds menu (only the kinds
     present), then the updates grouped Today · Yesterday · This week · a week's counts rolled up · Older by the event's
     own date (M2, M4), each drawn as Board 0/1 has it: icon and name, the kind, the date, New; the sentence; a verb link,
     "Show on map", "City source" (M3). Then Newer/Older when there are more than a page. An update with a place lights
     its pin on the small map (dashboard.blade.php). App\Custom\Feed builds $feed from the api's updates; nothing is
     counted here. A GET form: every filter is in the address, so a filtered feed can be bookmarked.
     Re-review 2026-12-04: below 1200px there is no small map, so "Map" opens /my/map (N1: beside Filter on a phone, beside
     Kinds up to 1200px); a week rolled up names its week and says its link in the plural (N5); the From kinds named like
     an update kind say "you follow" and the menu is "Kinds of update" (N6); the phone's sheet is all of Board 9: Show,
     From, Kinds, and Reset · "Show N updates" stuck to its foot, applied only on Show (N7; a wide screen applies each tick).
     $feed (null when the updates could not be read), $follows, $popular, $map. --}}
@php
	$fHref = fn (array $over) => route('my.dashboard', array_filter(array_merge(['show' => $feed['show'] ?? 'all', 'from' => $feed['fromValues'] ?? [],
		'kinds' => $feed['kinds'] ?? []], $over), fn ($v) => $v !== [] && $v !== 'all' && $v !== null && $v !== 1));
	$fMap = $map ?? null;
	$fFiltered = $feed && ($feed['fromValues'] || $feed['kinds']);
	$fActive = $feed ? count($feed['fromValues']) + count($feed['kinds']) : 0;
	$fMapHref = $fMap ? route('my.map', ['from' => $mapFeedUrl ?? '/my', 'fromt' => 'your feed']) : null;
@endphp
<div class="db-feed">
	@if ($feed !== null)
		{{-- A phone's one row (Board 8): All · New · Filter, the rail behind Filter as a sheet (Board 9). --}}
		<div class="db-feed-phonebar d-md-none" role="group" aria-label="What the feed shows">
			<a class="db-feed-phonetab{{ $feed['show'] === 'all' ? ' is-active' : '' }}" href="{{ $fHref(['show' => 'all', 'page' => null]) }}" @if ($feed['show'] === 'all') aria-current="true" @endif>All <span class="db-my-muted">{{ number_format($feed['total']) }}</span></a>
			<a class="db-feed-phonetab{{ $feed['show'] === 'new' ? ' is-active' : '' }}" href="{{ $fHref(['show' => 'new', 'page' => null]) }}" @if ($feed['show'] === 'new') aria-current="true" @endif>New <span class="db-my-muted">{{ number_format($feed['unseen']) }}</span></a>
			<button type="button" class="db-feed-phonetab db-feed-filterbtn" data-bs-toggle="offcanvas" data-bs-target="#feedSide" aria-controls="feedSide">
				<i class="bi bi-funnel" aria-hidden="true"></i> Filter @if ($fActive)<span class="db-badge db-badge-info">{{ $fActive }}</span>@endif
			</button>
			@if ($fMapHref)<a class="db-feed-phonetab" href="{{ $fMapHref }}" data-feed-maplink><i class="bi bi-map" aria-hidden="true"></i> Map</a>@endif
		</div>
	@endif
	<aside class="db-feed-side offcanvas-md offcanvas-bottom" tabindex="-1" id="feedSide" aria-label="What the feed shows">
		<div class="offcanvas-header">
			<h2 class="h5 mb-0">Filter your feed</h2>
			<button type="button" class="btn-close" data-bs-dismiss="offcanvas" data-bs-target="#feedSide" aria-label="Close"></button>
		</div>
		<div class="offcanvas-body">
		<div class="db-feed-sidebody">
		<form method="get" action="{{ route('my.dashboard') }}" id="feedFilters">
			<fieldset class="mb-3">
				<legend class="db-feed-legend">Show</legend>
				<div class="form-check"><input class="form-check-input" type="radio" name="show" value="all" id="feedShowAll" @if (($feed['show'] ?? 'all') === 'all') checked @endif><label class="form-check-label" for="feedShowAll">All updates</label></div>
				<div class="form-check"><input class="form-check-input" type="radio" name="show" value="new" id="feedShowNew" @if (($feed['show'] ?? '') === 'new') checked @endif><label class="form-check-label" for="feedShowNew">New since your last visit @if (!empty($feed['unseen']))<span class="db-my-muted">{{ number_format($feed['unseen']) }}</span>@endif</label></div>
			</fieldset>
			@if (!empty($feed['sources']))
				{{-- A group's box stands for all it holds; unticking one of them unticks the group (the script on the page).
				     Work lists each follow (Board 1, M1); Places and More follows list their kinds. --}}
				<fieldset class="mb-3">
					<legend class="db-feed-legend">From</legend>
					@foreach ($feed['sources'] as $g => $s)
						@php
							$subs = $g === 'work' && !empty($s['follows']) ? $s['follows'] : (($s['places'] ?? []) + $s['kinds']);
							$gAll = $feed['fromValues'] && !array_diff(array_keys($subs), $feed['fromValues'])
								|| ($feed['from'] && !array_diff($s['has'], $feed['from']));
						@endphp
						<div class="form-check"><input class="form-check-input" type="checkbox" name="from[]" value="{{ $g }}" id="feedFrom{{ $g }}" data-feed-group="{{ $g }}"
							@if ($gAll) checked @endif>
							<label class="form-check-label fw-semibold" for="feedFrom{{ $g }}">{{ $s['label'] }} <span class="db-my-muted">{{ number_format($s['count']) }}</span></label></div>
						<div class="db-feed-subkinds">
							@foreach ($subs as $k => $ks)
								<div class="form-check"><input class="form-check-input" type="checkbox" name="from[]" value="{{ $k }}" id="feedFrom{{ $k }}" data-feed-in="{{ $g }}"
									@if (in_array($k, $feed['fromValues'], true) || (isset($ks['kind']) && in_array($ks['kind'], $feed['from'], true))
										|| (isset($ks['address']) && $feed['from'] && !array_diff($ks['kinds'], $feed['from']))) checked @endif>
									<label class="form-check-label" for="feedFrom{{ $k }}">{{ $ks['label'] }}@if (($ks['address'] ?? '') !== '') <span class="db-feed-placeaddr">· {{ $ks['address'] }}</span>@endif <span class="db-my-muted">{{ number_format($ks['count']) }}</span></label></div>
							@endforeach
						</div>
					@endforeach
				</fieldset>
			@endif
			{{-- Kinds, in the phone's sheet only (Board 9); a wide screen has the Kinds menu above the feed. Its boxes carry the
			     Kinds filter when From reloads the page on a wide screen, so they are in the form there too, unseen. --}}
			@if (!empty($feed['kindsPresent']))
				<fieldset class="mb-3 d-md-none">
					<legend class="db-feed-legend d-flex justify-content-between align-items-baseline">Kinds of update
						<button type="button" class="db-feed-linkbtn" data-feed-clear="kinds">Clear</button></legend>
					@foreach ($feed['kindsPresent'] as $k => $kp)
						<div class="form-check"><input class="form-check-input" type="checkbox" name="kinds[]" value="{{ $k }}" id="feedSheetKind{{ $k }}"
							@if (in_array($k, $feed['kinds'], true)) checked @endif>
							<label class="form-check-label" for="feedSheetKind{{ $k }}"><i class="bi {{ \App\Custom\Feed::KIND_LOOK[$k][0] ?? 'bi-bell' }}" aria-hidden="true"></i> {{ $kp['label'] }} <span class="db-my-muted">{{ number_format($kp['count']) }}</span></label></div>
					@endforeach
				</fieldset>
			@endif
			@foreach (array_diff($feed['kinds'] ?? [], array_keys($feed['kindsPresent'] ?? [])) as $k)<input type="hidden" name="kinds[]" value="{{ $k }}">@endforeach
			<noscript><button type="submit" class="db-btn db-btn-outline db-btn-sm mb-3 d-none d-md-inline-flex">Show</button></noscript>
			<a class="db-feed-manage" href="{{ route('my.following') }}"><i class="bi bi-sliders" aria-hidden="true"></i> Manage what you follow</a>
			@if ($feed !== null)
				{{-- The sheet's foot (Board 9): Reset clears every filter, Show applies the ticks; the count follows them. --}}
				<div class="db-feed-sheetfoot d-md-none">
					<a class="db-btn db-btn-ghost" href="{{ route('my.dashboard') }}" data-feed-clear="all">Reset</a>
					<button type="submit" class="db-btn db-btn-primary" id="feedSheetShow">Show {{ number_format($feed['shown']) }} {{ $feed['shown'] === 1 ? 'update' : 'updates' }}</button>
				</div>
			@endif
		</form>
		</div>
		</div>
	</aside>

	<div class="db-feed-main">
		@if ($feed === null)
			<p class="db-my-muted">Your updates could not be loaded just now.</p>
		@elseif ($follows === [] && !$feed['total'])
			<div class="db-my-card">
				<p class="mb-2">Follow a civil service title, a job search, an organization, a vendor or a contract, and what changes shows up here.</p>
				<form method="get" action="{{ url('/titles') }}" class="d-flex gap-2 mb-2" role="search">
					<label for="myTitleSearch" class="visually-hidden">Find a title</label>
					<input id="myTitleSearch" type="search" name="q" class="db-input" placeholder="Find a civil service title, like Police Officer">
					<button type="submit" class="db-btn db-btn-primary">Find</button>
				</form>
				@if ($popular)
					<p class="db-my-muted mb-1">Most followed:</p>
					<ul class="mb-0">
						@foreach ($popular as $t)<li><a href="{{ url('/t/' . $t['title_code']) }}">{{ $t['title'] }}</a></li>@endforeach
					</ul>
				@endif
			</div>
		@else
			<div class="db-feed-head">
				<span><strong>{{ number_format($feed['shown']) }}</strong> {{ $feed['shown'] === 1 ? 'update' : 'updates' }}
					· {{ ($fFiltered || $feed['show'] === 'new') ? 'filtered' : 'from everything you follow' }}@if ($feed['pages'] > 1) · page {{ $feed['page'] }} of {{ $feed['pages'] }}@endif</span>
				@if ($feed['kindsPresent'])
					<span class="d-none d-md-flex gap-2 align-items-center">
					@if ($fMapHref)<a class="db-btn db-btn-outline db-btn-sm d-xl-none" href="{{ $fMapHref }}" data-feed-maplink><i class="bi bi-map" aria-hidden="true"></i> Map</a>@endif
					<div class="dropdown db-feed-kindsmenu">
						<button class="db-btn db-btn-outline db-btn-sm dropdown-toggle" type="button" data-bs-toggle="dropdown" data-bs-auto-close="outside" aria-expanded="false">
							Kinds of update @if ($feed['kinds'])<span class="db-my-muted">{{ count($feed['kinds']) }}</span>@endif
						</button>
						<form method="get" action="{{ route('my.dashboard') }}" class="dropdown-menu dropdown-menu-end p-3 db-feed-kinds">
							<input type="hidden" name="show" value="{{ $feed['show'] }}">
							@foreach ($feed['fromValues'] as $g)<input type="hidden" name="from[]" value="{{ $g }}">@endforeach
							@if ($feed['page'] > 1)<input type="hidden" name="page" value="{{ $feed['page'] }}">@endif
							@foreach ($feed['kindsPresent'] as $k => $kp)
								<div class="form-check"><input class="form-check-input" type="checkbox" name="kinds[]" value="{{ $k }}" id="feedKind{{ $k }}"
									@if (in_array($k, $feed['kinds'], true)) checked @endif>
									<label class="form-check-label" for="feedKind{{ $k }}"><i class="bi {{ \App\Custom\Feed::KIND_LOOK[$k][0] ?? 'bi-bell' }}" aria-hidden="true"></i> {{ $kp['label'] }} <span class="db-my-muted">{{ number_format($kp['count']) }}</span></label></div>
							@endforeach
							<div class="d-flex gap-2 mt-2">
								<button type="submit" class="db-btn db-btn-primary db-btn-sm">Show</button>
								<a class="db-btn db-btn-ghost db-btn-sm" href="{{ $fHref(['kinds' => []]) }}">Select all</a>
							</div>
						</form>
					</div>
					</span>
				@elseif ($fMapHref)
					<a class="db-btn db-btn-outline db-btn-sm d-none d-md-inline-flex d-xl-none" href="{{ $fMapHref }}" data-feed-maplink><i class="bi bi-map" aria-hidden="true"></i> Map</a>
				@endif
			</div>
			@if (!$feed['shown'] && ($fFiltered || $feed['show'] === 'new'))
				<p class="db-my-muted">Nothing matches these filters. <a href="{{ route('my.dashboard') }}">Show everything</a>.</p>
			@elseif (!$feed['shown'])
				{{-- No filter and nothing yet (fixed 2026-12-03: it said "Nothing matches these filters"). Titles, lists, districts,
				     the Council and the like bring their last 30 days with them; a contract, vendor, agency, school, facility or
				     building is checked only once followed, and its first check only notes where it stands. --}}
				<p class="db-my-muted">Nothing has changed in the last 30 days in what you follow. Databook checks each morning. A
					contract, vendor, agency, school, facility or building is checked only once you follow it, and its first check
					only notes where it stands, so its updates start the day after. <a href="{{ route('my.following') }}">See what you follow</a>.</p>
			@endif
			@foreach ($feed['buckets'] as $bucket => $us)
				<h2 class="db-my-section">{{ $bucket }}</h2>
				<div class="db-my-card db-my-list">
					@foreach ($us as $u)
						@php
							$uPin = $fMap && is_array($u['point'] ?? null);
							$uDay = !empty($u['day']) ? \App\Custom\FollowWording::day($u['day']->toDateString()) : null;
						@endphp
						<div class="db-my-row db-feed-item" data-feed-kind="{{ $u['feed_kind'] }}" @if ($uPin) id="u{{ (int) $u['id'] }}" data-feed-update="{{ (int) $u['id'] }}" tabindex="-1" @endif>
							<div class="db-my-row-main">
								<span class="db-feed-itemhead"><i class="bi {{ $u['icon'] }} db-feed-icon" aria-hidden="true"></i><strong>{{ $u['label'] }}</strong>
									<span class="db-my-muted">@if (!empty($u['week_label']))· {{ $u['week_label'] }}@else· {{ $u['noun'] }} · {{ $uDay ?? 'date not published' }}@endif</span>
									@if ($u['new'] ?? false)<span class="db-badge db-badge-info">New</span>@elseif ($u['before'] ?? false)<span class="db-badge db-badge-neutral">Before you followed</span>@endif</span>
								@if (!empty($u['week']))
									<ul class="db-feed-lines">
										@foreach ($u['lines'] as $line)<li>{{ $line }}</li>@endforeach
									</ul>
								@else
									<span>{{ $u['text'] }}@if (!empty($u['personal'])) <strong>{{ $u['personal'] }}</strong>@endif</span>
								@endif
								@if ($u['href'] || $uPin || !empty($u['source_url']))
									<span class="db-feed-links">
										@if ($u['href'])<a href="{{ $u['href'] }}">{{ $u['verb'] }} <span aria-hidden="true">&rarr;</span></a>@endif
										@if ($uPin)<a class="db-feed-linkbtn" href="{{ $fMapHref }}" data-feed-show="{{ (int) $u['id'] }}"><span class="db-feed-pin db-feed-pin-sm" aria-hidden="true">{{ $u['n'] }}</span> Show on map</a>@endif
										@if (!empty($u['source_url']) && $u['source_url'] !== $u['href'])<a class="db-my-muted" href="{{ $u['source_url'] }}">City source</a>@endif
									</span>
								@endif
							</div>
						</div>
					@endforeach
				</div>
			@endforeach
			@if ($feed['pages'] > 1)
				<nav class="d-flex gap-2 mt-3" aria-label="Pages of your feed">
					@if ($feed['page'] > 1)<a class="db-btn db-btn-outline db-btn-sm" href="{{ $fHref(['page' => $feed['page'] - 1]) }}">Newer</a>@endif
					<span class="db-my-muted align-self-center">Page {{ $feed['page'] }} of {{ $feed['pages'] }}</span>
					@if ($feed['page'] < $feed['pages'])<a class="db-btn db-btn-outline db-btn-sm" href="{{ $fHref(['page' => $feed['page'] + 1]) }}">Older</a>@endif
				</nav>
			@endif
		@endif
	</div>
</div>
