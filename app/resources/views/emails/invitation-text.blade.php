{{-- App\Mail\InvitationMail, plain text. --}}
@php $who = trim($inviterName) !== '' ? trim($inviterName) : 'Someone at Databook'; @endphp
@if ($project)
@php $n = (int) ($project['waiting'] ?? count($project['questions'] ?? [])); @endphp
@if (!empty($project['reminder']))
{{ $n === 1 ? 'A question' : $n . ' questions' }} on {{ $project['site'] ?? 'a Databook project' }} (databook.nyc) {{ $n === 1 ? 'is' : 'are' }} still waiting on {{ trim((string) ($project['addressee'] ?? '')) !== '' ? $project['addressee'] : 'you' }}, and you have not answered {{ $n === 1 ? 'it' : 'them' }} yet.
@else
{{ $who }} asked {{ trim((string) ($project['addressee'] ?? '')) !== '' ? $project['addressee'] : 'you' }} {{ $n === 1 ? 'a question' : $n . ' questions' }} on {{ $project['site'] ?? 'a Databook project' }} (databook.nyc).
@endif

@foreach ($project['questions'] ?? [] as $q)
- Q{{ $q['number'] }} {{ $q['text'] }}
  {{ $q['url'] }}
@endforeach
@if ($n > count($project['questions'] ?? []))
and {{ $n - count($project['questions'] ?? []) }} more.
@endif

{{ $signedUp ? 'Sign in to answer' : 'Answer' }}:
{{ $link }}

{{ $signedUp ? 'You already have a Databook account: sign in with the way you used before, and the questions open.' : 'The link opens a short sign-up with your address already filled in: your name and the terms, once. No password, and no second email. Then the questions open.' }} Answers show on the project at once.
@else
{{ $who }} invited you to create an account on Databook (databook.nyc), the open data platform about New York City government.
@if (trim($note) !== '')

"{{ $note }}"
@endif

Create your account:
{{ $link }}

An account lets you save your work, ask Databook questions and, once approved, help research City contracts and services. You can sign up with Google, GitHub or your email address.

@endif

@if ($stopUrl)
You get this because a project editor listed your address for these questions.
Stop emails about {{ $project['site'] ?? 'this project' }}: {{ $stopUrl }}
@else
If you did not expect this invitation, you can ignore this email.
@endif
