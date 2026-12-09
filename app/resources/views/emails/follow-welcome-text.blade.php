{{-- Plain text: never HTML-escaped ({!! !!}), or an apostrophe prints as &#039; (found by FollowTest's whole run, 2026-11-25). --}}
@php $W = \App\Custom\FollowWording::class; @endphp
You are following {!! $label !!} on Databook ({!! $url !!}). Here is what to expect.

@if ($chosen)
You will hear when:
@foreach ($chosen as $c)
- {!! $c !!}
@endforeach

@endif
How: {!! $W::delivery($delivery, $cadence) !!}
@if ($kind === 'list_position')

Your list number stays private: it is used only to decide what to tell you, and we never ask for your name.
@endif

@if ($lately)
Lately on {!! $label !!}:
@foreach ($lately as $e)
- {!! $W::day($e['on'] ?? null) !!}: {!! $e['sentence'] !!}
@if (!empty($e['record_url']))  See it: {!! $e['record_url'] !!}
@endif
@endforeach
These came before you followed, so they will not be emailed to you again.
@else
Nothing we track has changed on it in the past year. We will write when something does.
@endif

@if ($W::account($account))
{!! $W::account($account) !!}
@if ($signInUrl)
Sign in to Databook: {!! $signInUrl !!}
@endif

@endif
Change what you hear or how often: {!! $manageUrl !!}
Stop following {!! $label !!}: {!! $stopUrl !!}

Databook (databook.nyc) is a nonprofit project of Sarapis (sarapis.org) and is not affiliated with NYC government.
