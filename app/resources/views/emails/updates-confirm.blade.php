@if ($project)
<p>Someone asked to get email updates about <strong>{{ $project }}</strong>, a project on Databook, at this address.</p>
<p><a href="{{ $link }}">Confirm and keep me updated</a></p>
<p>Confirming also signs you in to Databook, and makes your account if you don't have one yet. You'll also get Databook's occasional newsletter; you can stop either one at any time.</p>
@else
<p>Someone asked to get Databook's occasional newsletter at this address.</p>
<p><a href="{{ $link }}">Confirm the newsletter</a></p>
@endif
<p style="color:#595959">If this was not you, ignore this email: nothing more will be sent. The link works for 7 days.</p>
@include('emails._postal')
