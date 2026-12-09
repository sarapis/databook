{{-- App\Mail\ContributionNoticesMail, plain text. ⚠ Plain text is never HTML-escaped: every value
     prints with {!! !!} (the api's text is raw; {{ }} turned an apostrophe into &#039;). A Databook
     path in a line is written out as an absolute URL (MailText::plain). Same order as the HTML. --}}
@php $where = $s['site'] !== null ? ' on ' . $s['site'] : ''; @endphp
Hello{!! $first !== '' ? ' ' . $first : '' !!},

@if ($s['live'] > 0)
{!! $s['live'] === 1 ? 'One of your suggestions is' : $s['live'] . ' of your suggestions are' !!} now live{!! $where !!}. Thank you: {!! $s['live'] === 1 ? 'this changed' : 'these changed' !!} because of your answers.
@elseif ($s['planned'])
Your answers{!! $where !!} led to new work. Thank you.
@endif
@if ($s['moved'])

FOR YOUR TASKS
@foreach ($s['moved'] as $i)
- Q{!! (int) $i['question'] !!} {!! $i['move'] === 'resolved' ? 'was resolved' : 'has its first answer' !!}: {!! $i['ref'] !!} waits on it ({!! $i['title'] !!}).
  {!! $i['question_url'] !!}
@endforeach
@endif
@if ($s['questions'] > 0)

{!! $s['questions'] === 1 ? 'A new question needs' : $s['questions'] . ' new questions need' !!} your view:
@foreach ($waiting as $w)
@foreach ($w['questions'] as $q)
- {!! $q['short'] ?? $q['text'] ?? ('Q' . $q['number']) !!}
  {!! \App\Custom\MailText::absolute($q['url']) !!}
@endforeach
@endforeach
Answer {!! $s['questions'] === 1 ? 'it' : 'them' !!}: {!! \App\Custom\MailText::absolute($s['answerUrl']) !!}
@endif
@if ($s['suggested'])

@foreach ($s['suggested'] as $i)
Someone you suggested answered Q{!! (int) $i['question'] !!}. Thank you for bringing them in: {!! $i['url'] !!}
@endforeach
@endif
@if ($s['resolved'])

QUESTIONS YOU ANSWERED, RESOLVED
@foreach ($s['resolved'] as $i)
- Q{!! (int) $i['question'] !!}: {!! $i['text'] !!}
  {!! $i['url'] !!}
@endforeach
@endif
@if ($s['cards'])

WHAT CHANGED
@foreach ($s['cards'] as $i)

* {!! $i['title'] !!}@if (($i['kind'] ?? '') === 'kept') ({!! $i['label'] !!})@endif

@if (!empty($i['line']))
  {!! \App\Custom\MailText::plain($i['line']) !!}
@endif
  {!! !empty($i['see_url']) ? 'See it' : 'Read what was done' !!}: {!! $i['see_url'] ?? $i['url'] !!}
@endforeach
@endif
@if ($s['planned'])

PLANNED FROM YOUR ANSWERS
@foreach ($s['planned'] as $i)
- {!! $i['title'] !!} ({!! $i['label'] ?? $i['status_label'] ?? '' !!}@if (!empty($i['from']['label'])), from {!! $i['from']['label'] !!}@endif) {!! $i['url'] !!}
@endforeach
@endif
@if ($s['more'] > 0)

And {!! $s['more'] !!} more on your contributions page: {!! $contributions !!}
@endif

--
Choose what you hear about, and how often: {!! $settingsUrl !!}
Stop all of these emails: {!! $stopUrl !!}
@foreach ($waiting as $w)
Stop question reminders about {!! $w['site'] !!}: {!! $w['stop'] !!}
@endforeach
Databook is a nonprofit project of Sarapis (sarapis.org) and is not affiliated with NYC government.
