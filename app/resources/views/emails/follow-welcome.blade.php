{{-- The welcome email (FollowWelcomeMail), sent once when a follow by email is confirmed, or a signed-in
     follow that sends email (owner, 2026-11-25). What they follow, what they chose, how they will hear, what happened lately (dated,
     and said to be from before the follow), then change and stop. --}}
@php
	$W = \App\Custom\FollowWording::class;
	$utm = fn ($u) => $u . (str_contains($u, '?') ? '&' : '?') . 'utm_source=databook&utm_medium=email&utm_campaign=follow-welcome';
@endphp
<p style="font-size:16px">You are following <a href="{{ $utm($url) }}" style="color:#162e51;font-weight:bold">{{ $label }}</a> on Databook. Here is what to expect.</p>
@if ($chosen)
	<p style="margin:16px 0 4px"><strong>You will hear when:</strong></p>
	<ul style="margin:0 0 12px;padding-left:20px">
	@foreach ($chosen as $c)
		<li>{{ $c }}</li>
	@endforeach
	</ul>
@endif
<p><strong>How:</strong> {{ $W::delivery($delivery, $cadence) }}</p>
@if ($kind === 'list_position')
	<p>Your list number stays private: it is used only to decide what to tell you, and we never ask for your name.</p>
@endif
@if ($lately)
	<h3 style="font-size:16px;margin:20px 0 6px">Lately on {{ $label }}</h3>
	<ul style="margin:0 0 6px;padding-left:20px">
	@foreach ($lately as $e)
		<li style="margin-bottom:6px"><span style="color:#595959">{{ $W::day($e['on'] ?? null) }}:</span> {{ $e['sentence'] }}
			@if (!empty($e['record_url']) || !empty($e['source_url']))<br><span style="color:#595959;font-size:13px">@if (!empty($e['record_url']))<a href="{{ $utm($e['record_url']) }}">See it on Databook</a>@endif @if (!empty($e['source_url'])) · <a href="{{ $e['source_url'] }}">City source</a>@endif</span>@endif</li>
	@endforeach
	</ul>
	<p style="color:#595959;font-size:13px">These came before you followed, so they will not be emailed to you again.</p>
@else
	<p style="color:#595959">Nothing we track has changed on it in the past year. We will write when something does.</p>
@endif
@if ($W::account($account))
	<p style="margin-top:20px">{{ $W::account($account) }}@if ($signInUrl) <a href="{{ $signInUrl }}">Sign in to Databook</a>@endif</p>
@endif
<p style="margin-top:20px"><a href="{{ $manageUrl }}">Change what you hear or how often</a> · <a href="{{ $stopUrl }}">Stop following {{ $label }}</a></p>
<p style="color:#595959;margin-top:24px">Databook (databook.nyc) is a nonprofit project of <a href="https://sarapis.org" style="color:#595959;">Sarapis</a> and is not affiliated with NYC government.</p>
