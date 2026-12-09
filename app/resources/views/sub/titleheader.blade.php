<div class="db-profile-header" id="pos-header">
	<div class="inner_container">
		<div class="container">
			@php
				// The compact header (2026-10-26, the title page redesign): the rates as one block
				// whatever shape they take (App\Custom\TitleRates), who holds the title, and each
				// tab's count from the rollup (App\Custom\TitleTabCounts).
				$cityListed = $cityListed ?? true;
				$rates = \App\Custom\TitleRates::of($cityListed ? $titles : []);
				$hdrSum = is_array($profile ?? null) ? ($profile['summary'] ?? null) : null;
				$usd = fn ($v) => '$' . number_format($v, $v < \App\Custom\TitleRates::YEARLY_MIN ? 2 : 0);
				// Each bargaining unit's organisation once: a title may list several (Staff Nurse: UFT and NYSNA).
				$units = collect($titles)->filter(fn ($t) => !empty($t['wegov-org-name']))->unique('wegov-org-id')->values();
				$hoursText = \App\Custom\TitleRates::hoursText($rates['hours']);
				$heldAt = ($hdrSum['held_at'] ?? null) ?: ($titles[0]['held_at'] ?? null);
				// Agencies where people HOLD it (the strip's and Who does it's count), never `agencies`,
				// which also counts agencies that only budget a position (10251: 59 vs 54).
				$heldBy = (int)($hdrSum['people_agencies'] ?? 0);
			@endphp
			<div class="db-profile-header-top db-title-head">
				<div class="db-profile-main">
					<div class="db-profile-kicker">
						<span class="db-type-label">Civil Service Title</span>
						<span class="db-tag">Code {{ $titles[0]['Title Code'] }}</span>
					</div>
					<h1 class="db-profile-title" data-db-item="title:{{ $titles[0]['Title Code'] }}" data-db-item-label="Code {{ $titles[0]['Title Code'] }} · {{ $titles[0]['Title Description'] }}">{{ $titles[0]['Title Description'] }}</h1>
					@if ($heldAt || $units->count() || $hoursText)
						<p class="db-profile-subtitle">
							@if ($heldAt){{ $heldBy > 1 ? 'Held at ' . number_format($heldBy) . ' agencies, most at ' . $heldAt : $heldAt }}@endif
							@if ($units->count())@if ($heldAt) · @endif{{ $units->count() > 1 ? 'Bargaining units:' : 'Bargaining unit:' }}
								@foreach ($units as $u)<a href="/o/{{ $u['wegov-org-id'] }}-{{ Str::slug($u['wegov-org-name'], '-') }}">{{ $u['wegov-org-name'] }}</a>@if (!$loop->last), @endif @endforeach
							@endif
							@if ($hoursText)@if ($heldAt || $units->count()) · @endif{{ $hoursText }} hours a week @endif
						</p>
					@endif
					{{-- A code the City's titles dataset omits renders from the rollup
					     (Titles::rollupRow): no rate, hours or union to show, and it says so. --}}
					@if (!$cityListed)
						<p class="db-profile-subtitle">Not in the City’s civil service titles dataset, so it publishes no salary rate, hours or union for this code.</p>
					@endif
					@include('sub.title-follow', ['followCode' => $titles[0]['Title Code']])
				</div>
				@if ($rates['shape'] !== 'none')
					<div class="db-title-rate">
						<div class="db-title-rate-label">{{ 'Salary rate' . (count($rates['ranges']) > 1 ? ' · ' . count($rates['ranges']) . ($rates['shape'] == 'fixed' ? ' fixed rates' : ' ranges') : '') }}</div>
						@if (in_array($rates['shape'], ['range', 'levels']))
							<div class="db-title-rate-bars" aria-hidden="true">
								@foreach ($rates['ranges'] as $r)<span style="margin-left: {{ $r['left'] }}%; width: {{ $r['width'] }}%"></span>@endforeach
							</div>
						@elseif ($rates['shape'] == 'fixed' && count($rates['ranges']) > 1)
							<div class="db-title-rate-points" aria-hidden="true">
								@foreach ($rates['ranges'] as $r)<span style="left: {{ $r['left'] }}%"></span>@endforeach
							</div>
						@endif
						@if ($rates['low'] !== null)
							<div class="db-title-rate-span">
								@if ($rates['low'] == $rates['high'])<span>{{ $usd($rates['high']) }} a year</span>
								@else<span>{{ $usd($rates['low']) }}</span><span>{{ $usd($rates['high']) }} a year</span>@endif
							</div>
						@endif
						@if ($rates['other'])
							<p class="db-title-rate-note">{{ $rates['shape'] == 'other' ? '' : 'Also ' }}{{ $usd($rates['other']['low']) }}@if ($rates['other']['high'] != $rates['other']['low'])–{{ $usd($rates['other']['high']) }}@endif an hour or a day: the City’s data doesn’t say which.</p>
						@endif
						@if ($rates['unpublished'])
							<p class="db-title-rate-note">{{ $rates['unpublished'] }} {{ $rates['unpublished'] == 1 ? 'line publishes' : 'lines publish' }} no rate.</p>
						@endif
						<details class="db-title-rate-lines">
							<summary>{{ $rates['lines'] == 1 ? 'The rate line' : 'All ' . $rates['lines'] . ' rate lines' }}</summary>
							<table class="db-table">
								<thead><tr><th scope="col">Minimum</th><th scope="col">Maximum</th><th scope="col">Hours</th><th scope="col">Level</th></tr></thead>
								<tbody>
									@foreach ($titles as $t)
										<tr>
											<td>{{ ($t['Minimum Salary Rate'] ?? '') !== '' && (float)$t['Minimum Salary Rate'] > 0 ? $usd((float)$t['Minimum Salary Rate']) : '—' }}</td>
											<td>{{ ($t['Maximum Salary Rate'] ?? '') !== '' && (float)$t['Maximum Salary Rate'] > 0 ? $usd((float)$t['Maximum Salary Rate']) : '—' }}</td>
											<td>{{ $t['Standard Hours'] ?? '' }}</td>
											<td>{{ $t['Assignment Level'] ?? '' }}</td>
										</tr>
									@endforeach
								</tbody>
							</table>
						</details>
					</div>
				@endif
			</div>

			@php $tabCounts = \App\Custom\TitleTabCounts::of($profile ?? null); @endphp
			{{-- One scrolling row (is-scroll, as the Notices tabs): eight tabs with counts
			     wrapped to two lines in the new design's narrower column (launch audit, 2026-10-27). --}}
			<div class="db-tabs-wrap is-scroll org_headermenu">
				<nav class="db-tabs submenu_org" aria-label="Title sections">
					@foreach ($menu as $h=>$sect)
						@if (is_string($sect))
							<a class="db-tab @if ($active == $sect) is-active @endif @if ($tabCounts[$sect]['empty'] ?? false) is-empty @endif" @if ($active == $sect) aria-current="page" @endif @if ($tabCounts[$sect]['hint'] ?? null) title="{{ $tabCounts[$sect]['hint'] }}" @endif href="{{ route('titleSection', ['id' => $id, 'tslug' => Str::slug($titles[0]['Title Description'], '-'), 'section' => $sect]) }}">{{ $slist[$sect] }}@if (isset($tabCounts[$sect]))<span class="db-tab-count">{{ $tabCounts[$sect]['text'] }}</span>@endif</a>
						@else
							<div class="db-tab-dd">
								<button type="button" class="db-tab @if (($activeDropDown ?? '') == $h) is-active @endif" data-dd aria-haspopup="true" aria-expanded="false" aria-controls="titledd-{{ $loop->index }}">
									{{ $h }} <i class="bi bi-chevron-down db-caret"></i>
								</button>
								<div class="db-tab-menu" id="titledd-{{ $loop->index }}" role="menu">
									@foreach ($sect as $subsect)
										<a role="menuitem" class="@if ($active == $subsect) is-active @endif" href="{{ route('titleSection', ['id' => $id, 'tslug' => Str::slug($titles[0]['Title Description'], '-'), 'section' => $subsect]) }}">{{ $slist[$subsect] }}@if (isset($tabCounts[$subsect]))<span class="db-tab-count">{{ $tabCounts[$subsect]['text'] }}</span>@endif</a>
									@endforeach
								</div>
							</div>
						@endif
					@endforeach
				</nav>
			</div>
			{{-- The open tab may sit past the strip's edge: bring it into view (the strip only, never the page). --}}
			<script>(function(){ var w=document.querySelector('.db-tabs-wrap.is-scroll.org_headermenu'), a=w&&w.querySelector('.db-tab.is-active');
				if(a&&a.offsetLeft+a.offsetWidth>w.clientWidth) w.scrollLeft=a.offsetLeft-(w.clientWidth-a.offsetWidth)/2;
				/* Say there is more: the edge a tab hides behind fades (owner, 2026-11-17: on a phone the row
				   ended mid-tab with no sign it scrolls). The classes follow the scroll and the width. */
				if(!w) return;
				function edges(){ var m=w.scrollWidth-w.clientWidth; w.classList.toggle('has-more-right', w.scrollLeft<m-2); w.classList.toggle('has-more-left', w.scrollLeft>2); }
				edges(); w.addEventListener('scroll', edges, {passive:true}); window.addEventListener('resize', edges); })();</script>
		</div>
	</div>
</div>



