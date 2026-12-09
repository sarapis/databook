{{-- App\Mail\ContributionNoticesMail, HTML (owner, 2026-11-03). Inline styles and a 600px
     table only: Gmail and Outlook drop <style> and ignore most layout. Order: the summary and
     the ask, the questions waiting with ONE button, the biggest changes as cards, "and N more".
     Every text is the api's, escaped here (\App\Custom\MailText::html links a Databook path in it); every
     URL is absolute. $s is ContributionNoticesMail::summary(). --}}
@php
    $font = 'font-family:Helvetica, Arial, sans-serif;';
    $muted = 'color:#595959;';
    $link = 'color:#005ea2;';
    $where = $s['site'] !== null ? ' on ' . $s['site'] : '';
@endphp
<!doctype html>
<html lang="en">
<body style="margin:0; padding:24px 12px; background:#f0f2f4; {{ $font }} color:#1b1b1b;">
{{-- The preview line an inbox shows beside the subject; never on the page. --}}
<div style="display:none; max-height:0; overflow:hidden; mso-hide:all;">{{ $preheader }}&#8199;&#65279;&#847;&#8199;&#65279;&#847;&#8199;&#65279;&#847;</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px; margin:0 auto; background:#ffffff; border-radius:8px; border-collapse:separate;">
<tr><td style="padding:18px 28px; background:#162e51; border-radius:8px 8px 0 0;">
    <span style="font-weight:700; letter-spacing:.04em; color:#e5751f; font-size:15px;">DATABOOK.NYC</span>
    @if ($s['site'] !== null)<span style="color:#aebfd4; font-size:15px;">&nbsp;/&nbsp;</span><span style="color:#eef3f9; font-size:15px;">{{ $s['site'] }}</span>@endif
</td></tr>
<tr><td style="padding:24px 28px 4px; font-size:16px; line-height:1.55;">
    <p style="margin:0 0 12px;">Hello{{ $first !== '' ? ' ' . $first : '' }},</p>
    @if ($s['live'] > 0)
        <p style="margin:0 0 12px; font-size:18px; line-height:1.4;"><strong>{{ $s['live'] === 1 ? 'One of your suggestions is' : $s['live'] . ' of your suggestions are' }} now live{{ $where }}.</strong></p>
        <p style="margin:0 0 16px;">Thank you: {{ $s['live'] === 1 ? 'this changed' : 'these changed' }} because of your answers.</p>
    @elseif ($s['planned'])
        <p style="margin:0 0 16px;">Your answers{{ $where }} led to new work. Thank you.</p>
    @endif
</td></tr>

{{-- A question a task they manage or have waits on moved (QUESTIONS-ANSWER-FLOW-PLAN §4.6): first, theirs to act on. --}}
@if ($s['moved'])
<tr><td style="padding:4px 28px 8px; font-size:16px; line-height:1.5;">
    <p style="margin:0 0 6px; font-size:13px; letter-spacing:.06em; text-transform:uppercase; {{ $muted }}">For your tasks</p>
    <ul style="margin:0; padding-left:20px;">
    @foreach ($s['moved'] as $i)
        <li style="margin:0 0 6px;"><a href="{{ $i['question_url'] }}" style="{{ $link }}">Q{{ (int) $i['question'] }}</a> {{ $i['move'] === 'resolved' ? 'was resolved' : 'has its first answer' }}:
            <a href="{{ $i['url'] }}" style="{{ $link }}">{{ $i['ref'] }}</a> waits on it. <span style="{{ $muted }}">{{ $i['title'] }}</span></li>
    @endforeach
    </ul>
</td></tr>
@endif

@if ($s['questions'] > 0)
<tr><td style="padding:4px 28px 8px; font-size:16px; line-height:1.5;">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f3f6fa; border-radius:6px;">
    <tr><td style="padding:16px 18px;">
        <p style="margin:0 0 8px;"><strong>{{ $s['questions'] === 1 ? 'A new question needs' : $s['questions'] . ' new questions need' }} your view.</strong></p>
        @foreach ($waiting as $w)
            @if (count($waiting) > 1)<p style="margin:8px 0 4px; {{ $muted }} font-size:14px;">{{ $w['site'] }}</p>@endif
            <ul style="margin:0 0 4px; padding-left:20px;">
            @foreach ($w['questions'] as $q)
                <li style="margin:0 0 6px;"><a href="{{ \App\Custom\MailText::absolute($q['url']) }}" style="{{ $link }}">{{ $q['short'] ?? $q['text'] ?? ('Q' . $q['number']) }}</a></li>
            @endforeach
            </ul>
            @if ((int) $w['waiting'] > count($w['questions']))<p style="margin:0 0 4px; {{ $muted }} font-size:14px;">and {{ (int) $w['waiting'] - count($w['questions']) }} more.</p>@endif
        @endforeach
        <p style="margin:14px 0 2px;"><a href="{{ \App\Custom\MailText::absolute($s['answerUrl']) }}" style="display:inline-block; padding:12px 22px; background:#162e51; color:#ffffff; text-decoration:none; border-radius:6px; font-weight:600;">Answer {{ $s['questions'] === 1 ? 'the question' : $s['questions'] . ' questions' }}</a></p>
    </td></tr>
    </table>
</td></tr>
@endif

@if ($s['suggested'])
<tr><td style="padding:12px 28px 0; font-size:16px; line-height:1.5;">
    @foreach ($s['suggested'] as $i)
        <p style="margin:0 0 8px;">Someone you suggested answered <a href="{{ $i['url'] }}" style="{{ $link }} font-weight:700;">Q{{ (int) $i['question'] }}</a>{{ $s['site'] === null ? ' on ' . $i['site'] : '' }}. Thank you for bringing them in.</p>
    @endforeach
</td></tr>
@endif

@if ($s['resolved'])
<tr><td style="padding:12px 28px 0; font-size:16px; line-height:1.5;">
    <p style="margin:0 0 6px; font-size:13px; letter-spacing:.06em; text-transform:uppercase; {{ $muted }}">Questions you answered, resolved</p>
    @foreach ($s['resolved'] as $i)
        <p style="margin:0 0 10px;"><a href="{{ $i['url'] }}" style="{{ $link }} font-weight:700;">Q{{ (int) $i['question'] }}</a>: {{ $i['text'] }}</p>
    @endforeach
</td></tr>
@endif

@if ($s['cards'])
<tr><td style="padding:16px 28px 0; font-size:16px; line-height:1.5;">
    <p style="margin:0 0 10px; font-size:13px; letter-spacing:.06em; text-transform:uppercase; {{ $muted }}">What changed</p>
    @foreach ($s['cards'] as $i)
        @php $go = $i['see_url'] ?? $i['url']; @endphp
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:0 0 10px; border:1px solid #dfe1e2; border-radius:6px;">
        <tr><td style="padding:14px 16px;">
            <p style="margin:0 0 4px;"><a href="{{ $go }}" style="{{ $link }} font-weight:700; text-decoration:none;">{{ $i['title'] }}</a>
                @if (($i['kind'] ?? '') === 'kept')<span style="{{ $muted }} font-size:14px;"> · {{ $i['label'] }}</span>@endif</p>
            @if (!empty($i['line']))<p style="margin:0 0 6px; font-size:15px;">{!! \App\Custom\MailText::html($i['line']) !!}</p>@endif
            <p style="margin:0; font-size:14px;"><a href="{{ $go }}" style="{{ $link }}">{{ !empty($i['see_url']) ? 'See it' : 'Read what was done' }} &rarr;</a></p>
        </td></tr>
        </table>
    @endforeach
</td></tr>
@endif

@if ($s['planned'])
<tr><td style="padding:12px 28px 0; font-size:15px; line-height:1.5;">
    <p style="margin:0 0 6px; font-size:13px; letter-spacing:.06em; text-transform:uppercase; {{ $muted }}">Planned from your answers</p>
    <ul style="margin:0; padding-left:20px;">
    @foreach ($s['planned'] as $i)
        <li style="margin:0 0 6px;"><a href="{{ $i['url'] }}" style="{{ $link }}">{{ $i['title'] }}</a>
            <span style="{{ $muted }}">· {{ $i['label'] ?? $i['status_label'] ?? '' }}@if (!empty($i['from']['label'])), from @if (!empty($i['from']['url']))<a href="{{ $i['from']['url'] }}" style="color:#595959;">{{ $i['from']['label'] }}</a>@else{{ $i['from']['label'] }}@endif @endif</span></li>
    @endforeach
    </ul>
</td></tr>
@endif

@if ($s['more'] > 0)
<tr><td style="padding:12px 28px 0; font-size:15px;">
    <p style="margin:0;"><a href="{{ $contributions }}" style="{{ $link }}">And {{ $s['more'] }} more on your contributions page &rarr;</a></p>
</td></tr>
@endif

<tr><td style="padding:24px 28px 26px; font-size:12px; line-height:1.5; {{ $muted }}">
    <p style="margin:0 0 6px;">You get this because you answered questions on Databook's projects. Choose what you hear about, and how often, on <a href="{{ $settingsUrl }}" style="color:#595959;">your Notifications page</a>, or <a href="{{ $stopUrl }}" style="color:#595959;">stop all of these emails</a>.@foreach ($waiting as $w) <a href="{{ $w['stop'] }}" style="color:#595959;">Stop question reminders about {{ $w['site'] }}</a>.@endforeach</p>
    <p style="margin:0;">Databook is a nonprofit project of <a href="https://sarapis.org" style="color:#595959;">Sarapis</a> and is not affiliated with NYC government.</p>
</td></tr>
</table>
</body>
</html>
