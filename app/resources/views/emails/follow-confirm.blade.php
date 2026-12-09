{{-- The confirmation for a follow by email (TitleFollowConfirmMail): a title, a place on a list, a
     contract or a search ($kind). Rewritten 2026-11-08 (the first version, "Someone asked Databook to
     email this address…", was delivered 19 times and never opened): the button first. 2026-11-25:
     then what THEY chose and how they will hear, never every change or "a few emails a year". --}}
@php
	$readable = \App\Mail\TitleFollowConfirmMail::readable($title);
	$how = \App\Custom\FollowWording::delivery($delivery, $cadence);
@endphp
<p style="font-size:16px">You asked Databook to tell you when <strong>{{ $readable }}</strong> changes. One click to start:</p>
<p style="margin:24px 0"><a href="{{ $link }}" style="background:#162e51;color:#ffffff;padding:12px 20px;border-radius:6px;text-decoration:none;font-weight:bold;display:inline-block">Confirm my updates</a></p>
@if ($chosen)
	<p style="margin:0 0 4px"><strong>You chose to hear when:</strong></p>
	<ul style="margin:0 0 12px;padding-left:20px">
	@foreach ($chosen as $c)
		<li>{{ $c }}</li>
	@endforeach
	</ul>
@endif
<p><strong>How:</strong> {{ $how }}@if ($kind === 'list_position') The City publishes certifications about once a week.@endif</p>
@if ($kind === 'list_position')
<p>Your list number stays private: we never ask for your name.</p>
@endif
<p>Every email has a one-click link to stop, and a link to change what you hear.</p>
<p style="color:#595959">Didn't ask for this? Ignore this email and nothing more will be sent. The link works for 7 days.</p>
<p style="color:#595959">Databook (databook.nyc) is a nonprofit project of <a href="https://sarapis.org" style="color:#595959;">Sarapis</a> and is not affiliated with NYC government.</p>
