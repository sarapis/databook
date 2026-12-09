{{-- Plain text: never HTML-escaped ({!! !!}), or an apostrophe prints as &#039; (found by FollowTest's whole run, 2026-11-25). --}}
@php $readable = \App\Mail\TitleFollowConfirmMail::readable($title); @endphp
You asked Databook to tell you when {!! $readable !!} changes. One click to start:

Confirm my updates: {!! $link !!}

@if ($chosen)
You chose to hear when:
@foreach ($chosen as $c)
- {!! $c !!}
@endforeach

@endif
How: {!! \App\Custom\FollowWording::delivery($delivery, $cadence) !!}@if ($kind === 'list_position') The City publishes certifications about once a week.@endif

@if ($kind === 'list_position')
Your list number stays private: we never ask for your name.

@endif
Every email has a one-click link to stop, and a link to change what you hear.

Didn't ask for this? Ignore this email and nothing more will be sent. The link works for 7 days.

Databook (databook.nyc) is a nonprofit project of Sarapis (sarapis.org) and is not affiliated with NYC government.
