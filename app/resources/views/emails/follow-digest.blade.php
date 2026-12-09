{{-- Follow updates (FollowUpdateMail): right away or in the digest. Each line is a public fact with
     its record and its City source; a list position's own line says how far a certification went,
     never that the reader was reached (FOLLOWING-PLAN §5.3). UTM tags measure returns (§5 Measures). --}}
@php $utm = fn ($u) => $u . (str_contains($u, '?') ? '&' : '?') . 'utm_source=databook&utm_medium=email&utm_campaign=follow-' . $mode; @endphp
<p style="font-size:16px">{{ $mode === 'digest' ? 'Here is what changed on what you follow.' : 'Something you follow changed.' }}</p>
@if (!empty($notice) && isset(\App\Mail\FollowUpdateMail::NOTICES[$notice]))
	<p style="background:#eef3fb;padding:10px 12px;border-radius:6px">{{ \App\Mail\FollowUpdateMail::NOTICES[$notice] }} <a href="{{ $manageUrl }}">Change how often</a></p>
@endif
{{-- Grouped by where it comes from (§3b): Your work · Your places · More follows, only the groups present. --}}
@php
	$fdGroups = ['work' => 'Your work', 'places' => 'Your places', 'more' => 'More follows'];
	$fdShown = array_values(array_unique(array_map(fn ($f) => $f['group'] ?? 'more', $follows)));
	usort($follows, fn ($a, $b) => array_search($a['group'] ?? 'more', array_keys($fdGroups)) <=> array_search($b['group'] ?? 'more', array_keys($fdGroups)));
	$fdAt = null;
@endphp
@foreach ($follows as $f)
	@if (count($fdShown) > 1 && ($f['group'] ?? 'more') !== $fdAt)
		@php $fdAt = $f['group'] ?? 'more'; @endphp
		<h2 style="font-size:13px;text-transform:uppercase;letter-spacing:.04em;color:#595959;margin:24px 0 0">{{ $fdGroups[$fdAt] ?? 'More follows' }}</h2>
	@endif
	<h3 style="font-size:16px;margin:20px 0 6px"><a href="{{ $utm($f['url']) }}" style="color:#162e51">{{ $f['label'] }}</a></h3>
	<ul style="margin:0 0 6px;padding-left:20px">
	@foreach (array_slice($f['events'], 0, 5) as $e)
		@if (!empty($e['records']))
			{{-- Many postings in one line (the weekly postings summary, board 0d; a busy job search): at most 5 (G3), and its links. --}}
			<li style="margin-bottom:6px">@if (!empty($e['intro']))<span style="display:block;color:#595959;margin-bottom:4px">{{ $e['intro'] }}</span>@endif
				<strong>{{ $e['sentence'] }}</strong>
				<ul style="margin:4px 0;padding-left:18px">
				@foreach (array_slice((array) ($e['records'] ?? []), 0, 5) as $rec)
					<li style="margin-bottom:4px">{{ $rec['sentence'] }}@if (!empty($rec['source_url'])) <a href="{{ $rec['source_url'] }}" style="font-size:13px">See the posting</a>@endif</li>
				@endforeach
				</ul>
				@if (count((array) ($e['records'] ?? [])) > 5)<span style="color:#595959;font-size:13px">And {{ count($e['records']) - 5 }} more on <a href="{{ $utm($e['record_url']) }}">the title's page</a>.</span><br>@endif
				<span style="color:#595959;font-size:13px">@if (!empty($e['links']['stop']))<a href="{{ $e['links']['stop'] }}">Stop job postings</a> · @endif @if (!empty($e['links']['daily']))<a href="{{ $e['links']['daily'] }}">Get them daily</a> · @endif<a href="{{ $e['links']['change'] ?? $manageUrl }}">Change what I follow</a></span></li>
		@else
		<li style="margin-bottom:6px">{{ $e['sentence'] }}@if (!empty($e['personal'])) <strong>{{ $e['personal'] }}</strong>@endif
			<br><span style="color:#595959;font-size:13px">@if (!empty($e['record_url']))<a href="{{ $utm($e['record_url']) }}">See it on Databook</a>@endif @if (!empty($e['source_url'])) · <a href="{{ $e['source_url'] }}">City source</a>@endif</span></li>
		@endif
	@endforeach
	</ul>
	{{-- At most 5 lines per follow (G3); the rest are counted and on the page. --}}
	@if (count($f['events']) > 5)<p style="color:#595959;font-size:13px">And {{ count($f['events']) - 5 }} more on <a href="{{ $utm($f['url']) }}">the page</a>.</p>@endif
	<p style="color:#595959;font-size:13px;margin:0"><a href="{{ $f['stop_url'] }}">Stop following {{ $f['label'] }}</a></p>
@endforeach
<p style="color:#595959;margin-top:24px">@if (\App\Custom\FollowWording::hasCertification($follows))A certification can skip people, so it says how far down a list it went, not who was called. @endif<a href="{{ $manageUrl }}">Change what you follow or how often</a> · Databook is a nonprofit project of <a href="https://sarapis.org" style="color:#595959;">Sarapis</a> and is not affiliated with NYC government.</p>
