{{-- App\Mail\InvitationMail, HTML. Inline styles only (mail clients drop <style>);
     the admin's message is escaped text, its line breaks kept with nl2br. --}}
@php $who = trim($inviterName) !== '' ? trim($inviterName) : 'Someone at Databook'; @endphp
<!doctype html>
<html lang="en">
<body style="margin:0; padding:24px; background:#f4f5f7; font-family:Helvetica, Arial, sans-serif; color:#1b1b1b;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px; margin:0 auto; background:#ffffff; border-radius:8px;">
<tr><td style="padding:28px 32px 8px;">
    <div style="font-weight:700; letter-spacing:.04em; color:#e5751f;">DATABOOK.NYC</div>
</td></tr>
<tr><td style="padding:8px 32px 0; font-size:16px; line-height:1.55;">
    @if ($project)
    {{-- An invitation to answer (decision 46). --}}
    @php $n = (int) ($project['waiting'] ?? count($project['questions'] ?? [])); @endphp
    @if (!empty($project['reminder']))
    <p style="margin:0 0 16px;">{{ $n === 1 ? 'A question' : $n . ' questions' }} on <strong>{{ $project['site'] ?? 'a Databook project' }}</strong> {{ $n === 1 ? 'is' : 'are' }} still waiting on {{ trim((string) ($project['addressee'] ?? '')) !== '' ? $project['addressee'] : 'you' }}, and you have not answered {{ $n === 1 ? 'it' : 'them' }} yet.</p>
    @else
    <p style="margin:0 0 16px;"><strong>{{ $who }}</strong> asked {{ trim((string) ($project['addressee'] ?? '')) !== '' ? $project['addressee'] : 'you' }} {{ $n === 1 ? 'a question' : $n . ' questions' }} on <strong>{{ $project['site'] ?? 'a Databook project' }}</strong>.</p>
    @endif
    @if (!empty($project['questions']))
        <ul style="margin:0 0 20px; padding-left:20px;">
            @foreach ($project['questions'] as $q)
                <li style="margin:0 0 8px;"><a href="{{ $q['url'] }}" style="color:#1a4480;">Q{{ $q['number'] }}</a> {{ $q['text'] }}</li>
            @endforeach
        </ul>
        @if ($n > count($project['questions']))<p style="margin:0 0 16px; color:#3d4551;">and {{ $n - count($project['questions']) }} more.</p>@endif
    @endif
    <p style="margin:0 0 24px;"><a href="{{ $link }}" style="display:inline-block; padding:12px 22px; background:#162e51; color:#ffffff; text-decoration:none; border-radius:6px; font-weight:600;">{{ $signedUp ? 'Sign in to answer' : 'Answer' }}</a></p>
    <p style="margin:0 0 16px; font-size:14px; color:#3d4551;">{{ $signedUp ? 'You already have a Databook account: sign in with the way you used before, and the questions open.' : 'The link opens a short sign-up with your address already filled in: your name and the terms, once. No password, and no second email. Then the questions open.' }} Answers show on the project at once.</p>
    @else
    <p style="margin:0 0 16px;"><strong>{{ $who }}</strong> invited you to create an account on Databook, the open data platform about New York City government.</p>
    @if (trim($note) !== '')
        <blockquote style="margin:0 0 20px; padding:12px 16px; border-left:3px solid #e5751f; background:#fdf6f0; color:#3d4551;">{!! nl2br(e($note)) !!}</blockquote>
    @endif
    <p style="margin:0 0 24px;"><a href="{{ $link }}" style="display:inline-block; padding:12px 22px; background:#162e51; color:#ffffff; text-decoration:none; border-radius:6px; font-weight:600;">Create your account</a></p>
    <p style="margin:0 0 16px; font-size:14px; color:#3d4551;">An account lets you save your work, ask Databook questions and, once approved, help research City contracts and services. You can sign up with Google, GitHub or your email address.</p>
    @endif
    <p style="margin:0 0 8px; font-size:13px; color:#71767a;">Or paste this link into your browser:<br><a href="{{ $link }}" style="color:#1a4480; word-break:break-all;">{{ $link }}</a></p>
</td></tr>
<tr><td style="padding:16px 32px 28px; font-size:12px; color:#71767a;">@if ($stopUrl)You get this because a project editor listed your address for these questions. <a href="{{ $stopUrl }}" style="color:#71767a;">Stop emails about {{ $project['site'] ?? 'this project' }}</a>.@else If you did not expect this invitation, you can ignore this email.@endif</td></tr>
</table>
</body>
</html>
