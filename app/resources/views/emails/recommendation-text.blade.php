{{-- App\Mail\RecommendationMail, plain text. ⚠ Never HTML-escaped: every value prints with {!! !!};
     the question is the site's HTML, so it is stripped to its text. Same order as the HTML. --}}
@php $q = $lead['question']; $tasks = $q['moves'] ?? []; @endphp
@if (count($items) > 1)
You’ve been asked to help answer {!! count($items) !!} questions on Databook:
@foreach ($items as $i)

{!! \App\Mail\RecommendationMail::who($i) !!} {!! !empty($i['passed_on']) ? 'passed this on to you' : 'referred you' !!} ({!! $i['question']['site'] !!}):
  {!! trim(preg_replace('/\s+/', ' ', html_entity_decode(strip_tags($i['question']['html']), ENT_QUOTES))) !!}
@if (!empty($i['note']))
  Their note: {!! $i['note'] !!}
@endif
  Answer this one: {!! $i['link'] !!}
  Not for me: {!! $i['not_me_url'] !!}
@endforeach

See all your questions: {!! $lead['list_link'] ?? $lead['link'] !!}
They are all on your My Questions page, where you can answer each one.
@else
{!! \App\Mail\RecommendationMail::opening($lead) !!}

@if (!empty($q['for']))
  For {!! implode(', ', $q['for']) !!}
@endif
  {!! trim(preg_replace('/\s+/', ' ', html_entity_decode(strip_tags($q['html']), ENT_QUOTES))) !!}
@if (!empty($lead['note']))

Their note to you:
{!! $lead['note'] !!}
@endif
@if (!empty($q['resolution']))

Already resolved: {!! $q['resolution'] !!} You can still add to it.
@endif
@if ($tasks)

Your answer helps decide:
@foreach ($tasks as $m)
- {!! $m['ref'] !!}{!! !empty($m['title']) ? ' · ' . $m['title'] : '' !!} ({!! $m['status_label'] !!})
@endforeach
@endif

Answer on our website: {!! $lead['link'] !!}
@if (!empty($lead['reply_address']))

Or simply reply to this email. Your reply is posted publicly on the question's page as your answer. Whether it shows your name is up to you, on your Databook account.
Your reply goes to {!! $lead['reply_address'] !!}
@endif

Not the right person? Tell us someone else we should ask: {!! $lead['not_me_url'] !!}
@endif
--
@if (!empty($lead['signed_up']))
Every question you have been sent: {!! route('my.tasks', ['show' => 'referred']) !!}
@endif
Control if and how Databook contacts you: {!! $lead['not_me_url'] !!}
@if ($projectStopUrl)
Stop emails about {!! $q['site'] !!}: {!! $projectStopUrl !!}
@endif
Databook.NYC is a nonprofit project of Sarapis (sarapis.org) and is not affiliated with NYC government.
