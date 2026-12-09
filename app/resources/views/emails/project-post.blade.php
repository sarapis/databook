@if ($test)<p style="background:#fff4d6;padding:8px">A test: only you got this. Subscribers get it when you publish.</p>@endif
<p style="color:#595959;font-size:13px">An update from {{ $project }}</p>
<h1 style="font-size:22px">{{ $title }}</h1>
{!! $postHtml !!}
<p><a href="{{ $postUrl }}">Read on the site</a></p>
<hr>
<p style="color:#595959;font-size:13px">You get this because you asked for {{ $project }}'s updates.
@if ($stopUrl)<a href="{{ $stopUrl }}">Stop these emails</a>.@endif</p>
@include('emails._postal')
