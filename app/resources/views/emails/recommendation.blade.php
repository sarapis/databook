{{-- App\Mail\RecommendationMail, HTML (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §5; wording: owner, 2026-11-16).
     Inline styles only. The question is the site's own compiled HTML (as the page shows it); the
     note is the recommender's words, escaped. Tasks as its page shows them signed out. --}}
@php
    $q = $lead['question'];
    $btn = 'display:inline-block; padding:12px 22px; background:#162e51; color:#ffffff; text-decoration:none; border-radius:6px; font-weight:600;';
    $muted = 'color:#3d4551;';
    $tasks = $q['moves'] ?? [];
@endphp
<!doctype html>
<html lang="en">
<body style="margin:0; padding:24px; background:#f4f5f7; font-family:Helvetica, Arial, sans-serif; color:#1b1b1b;">
<div style="display:none; max-height:0; overflow:hidden;">{{ \Illuminate\Support\Str::limit(trim(strip_tags($q['html'] ?? '')), 90) }}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px; margin:0 auto; background:#ffffff; border-radius:8px;">
<tr><td style="padding:28px 32px 8px;">
    <div style="font-weight:700; letter-spacing:.04em; color:#162e51;">DATABOOK.NYC</div>
</td></tr>
@if (count($items) > 1)
<tr><td style="padding:8px 32px 0; font-size:16px; line-height:1.55;">
    {{-- Several questions (owner, 2026-11-16): no replying; each question with who sent it and its
         own link, and one button to the person's My Questions page. --}}
    <p style="margin:0 0 16px;">You've been asked to help answer {{ count($items) }} questions on Databook:</p>
    @foreach ($items as $i)
        @php $iq = $i['question']; @endphp
        <div style="margin:0 0 18px; padding:12px 16px; border-left:3px solid #162e51; background:#f3f6fa;">
            <div style="font-size:13px; {{ $muted }} margin-bottom:4px;"><strong>{{ \App\Mail\RecommendationMail::who($i) }}</strong> {{ !empty($i['passed_on']) ? 'passed this on to you' : 'referred you' }} · {{ $iq['site'] }}@if (!empty($iq['for'])) · for {{ implode(', ', $iq['for']) }}@endif</div>
            {!! $iq['html'] !!}
            @if (!empty($i['note']))<p style="margin:6px 0 0; font-size:14px; {{ $muted }}"><em>Their note:</em> {!! nl2br(e($i['note'])) !!}</p>@endif
            <p style="margin:8px 0 0; font-size:14px;"><a href="{{ $i['link'] }}" style="color:#1a4480;">Answer this one</a> · <a href="{{ $i['not_me_url'] }}" style="color:#595959;">Not for me</a></p>
        </div>
    @endforeach
    <p style="margin:0 0 6px;"><a href="{{ $lead['list_link'] ?? $lead['link'] }}" style="{{ $btn }}">See all your questions</a></p>
    <p style="margin:0 0 20px; font-size:14px; {{ $muted }}">They are all on your My Questions page, where you can answer each one.{{ !empty($lead['signed_up']) ? ' The button signs you in.' : ' No password needed.' }}</p>
@else
<tr><td style="padding:8px 32px 0; font-size:16px; line-height:1.55;">
    <p style="margin:0 0 16px;">{{ \App\Mail\RecommendationMail::opening($lead) }}</p>
    <blockquote style="margin:0 0 16px; padding:12px 16px; border-left:3px solid #162e51; background:#f3f6fa;">
        @if (!empty($q['for']))<div style="font-size:13px; {{ $muted }} margin-bottom:4px;">For {{ implode(', ', $q['for']) }}</div>@endif
        {!! $q['html'] !!}
    </blockquote>
    @if (!empty($lead['note']))
        <p style="margin:0 0 4px; font-size:14px; font-weight:600;">Their note to you:</p>
        <blockquote style="margin:0 0 16px; padding:10px 14px; border-left:3px solid #dfe1e2; {{ $muted }}">{!! nl2br(e($lead['note'])) !!}</blockquote>
    @endif
    @if (!empty($q['resolution']))
        <p style="margin:0 0 16px; font-size:15px;"><strong>Already resolved:</strong> {{ $q['resolution'] }} You can still add to it.</p>
    @endif
    @if ($tasks)
        <p style="margin:0 0 6px; font-size:14px; font-weight:600;">Your answer helps decide:</p>
        <ul style="margin:0 0 16px; padding-left:20px; font-size:15px;">
            @foreach ($tasks as $m)<li>{{ $m['ref'] }}{{ !empty($m['title']) ? ' · ' . $m['title'] : '' }} <span style="{{ $muted }}">({{ $m['status_label'] }})</span></li>@endforeach
        </ul>
    @endif
    <p style="margin:0 0 6px;"><a href="{{ $lead['link'] }}" style="{{ $btn }}">Answer on our website</a></p>
    <p style="margin:0 0 20px; font-size:14px; {{ $muted }}">Learn more about this question and answer it.{{ !empty($lead['signed_up']) ? ' The button signs you in.' : ' No password needed.' }}</p>
    @if (!empty($lead['reply_address']))
        {{-- §10.1 and §10.4: the address printed too, so a forward carries it. --}}
        <p style="margin:0 0 6px;"><strong>Or simply reply to this email.</strong> Your reply is posted publicly on the question's page as your answer. Whether it shows your name is up to you, on your Databook account.</p>
        <p style="margin:0 0 20px; font-size:13px; {{ $muted }}">Your reply goes to {{ $lead['reply_address'] }}</p>
    @endif
    @if (count($items) === 1)<p style="margin:0 0 16px; font-size:15px;"><strong>Not the right person?</strong> <a href="{{ $lead['not_me_url'] }}" style="color:#1a4480;">Tell us someone else we should ask</a>.</p>@endif
@endif
</td></tr>
<tr><td style="padding:16px 32px 28px; font-size:12px; line-height:1.5; color:#71767a; border-top:1px solid #dfe1e2;">
    {{-- The visible link opens the page (a GET records nothing): stop suggestions, or this project's emails. The List-Unsubscribe header posts $stopUrl. --}}
    @if (!empty($lead['signed_up']))<a href="{{ route('my.tasks', ['show' => 'referred']) }}" style="color:#71767a;">Every question you've been sent</a> · @endif
    <a href="{{ $lead['not_me_url'] }}" style="color:#71767a;">Control if and how Databook contacts you</a>@if ($projectStopUrl) · <a href="{{ $projectStopUrl }}" style="color:#71767a;">Stop emails about {{ $q['site'] }}</a>@endif<br>
    Databook does not share your address with the person who referred you.<br>
    Databook.NYC is a nonprofit project of <a href="https://sarapis.org" style="color:#71767a;">Sarapis</a> and is not affiliated with NYC government.
</td></tr>
</table>
</body>
</html>
