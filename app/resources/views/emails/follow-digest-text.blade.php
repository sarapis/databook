{{-- Plain text: never HTML-escaped ({!! !!}), or an apostrophe prints as &#039; (found by FollowTest's whole run, 2026-11-25). --}}
{!! $mode === 'digest' ? 'Here is what changed on what you follow.' : 'Something you follow changed.' !!}
@if (!empty($notice) && isset(\App\Mail\FollowUpdateMail::NOTICES[$notice]))

{!! \App\Mail\FollowUpdateMail::NOTICES[$notice] !!} Change how often: {!! $manageUrl !!}
@endif

@foreach ($follows as $f)
{!! $f['label'] !!} ({!! $f['url'] !!})
@foreach (array_slice($f['events'], 0, 5) as $e)
@if (!empty($e['records']))
@if (!empty($e['intro'])){!! $e['intro'] !!}
@endif
- {!! $e['sentence'] !!}
@foreach (array_slice((array) ($e['records'] ?? []), 0, 5) as $rec)
  * {!! $rec['sentence'] !!}@if (!empty($rec['source_url'])) {!! $rec['source_url'] !!}@endif

@endforeach
@if (count((array) ($e['records'] ?? [])) > 5)
  And {!! count($e['records']) - 5 !!} more: {!! $e['record_url'] !!}
@endif
@if (!empty($e['links']['stop']))  Stop job postings: {!! $e['links']['stop'] !!}
@endif
@if (!empty($e['links']['daily']))  Get them daily: {!! $e['links']['daily'] !!}
@endif
  Change what I follow: {!! $e['links']['change'] ?? $manageUrl !!}

@else
- {!! $e['sentence'] !!}@if (!empty($e['personal'])) {!! $e['personal'] !!}@endif

  @if (!empty($e['record_url']))See it: {!! $e['record_url'] !!}@endif @if (!empty($e['source_url']))City source: {!! $e['source_url'] !!}@endif

@endif
@endforeach
@if (count($f['events']) > 5)
And {!! count($f['events']) - 5 !!} more on the page.
@endif
Stop following {!! $f['label'] !!}: {!! $f['stop_url'] !!}

@endforeach
@if (\App\Custom\FollowWording::hasCertification($follows))
A certification can skip people, so it says how far down a list it went, not who was called.
@endif
Change what you follow or how often: {!! $manageUrl !!}
Databook is a nonprofit project of Sarapis (sarapis.org) and is not affiliated with NYC government.
