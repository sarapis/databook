{!! '<' . '?xml version="1.0" encoding="utf-8"?' . '>' !!}
{{-- A title's or one list's updates as Atom (App\Http\Controllers\Follow::feed; FOLLOWING-PLAN
     §5.4a): public facts from follow_event, each with its record and its City source. --}}
<feed xmlns="http://www.w3.org/2005/Atom">
	<title>{{ $name }}: updates on Databook</title>
	<id>{{ $self }}</id>
	<link rel="self" href="{{ $self }}"/>
	<link rel="alternate" type="text/html" href="{{ $page }}"/>
	<updated>{{ ($feed['events'][0]['created_at'] ?? null) ?: now()->toAtomString() }}</updated>
	<author><name>Databook (databook.nyc)</name></author>
	<subtitle>Exams, eligible lists, certifications and job postings, from the City's own data. Databook is a nonprofit project of Sarapis (sarapis.org) and is not affiliated with NYC government.</subtitle>
@foreach ($feed['events'] as $e)
	<entry>
		<title>{{ $e['sentence'] }}</title>
		<id>tag:databook.nyc,2026:follow-event-{{ $e['id'] }}</id>
		<link rel="alternate" type="text/html" href="{{ $e['record_url'] ?: $page }}"/>
		@if (!empty($e['source_url']))<link rel="related" href="{{ $e['source_url'] }}" title="City source"/>@endif
		<updated>{{ $e['created_at'] }}</updated>
		@if (!empty($e['occurred_on']))<published>{{ $e['occurred_on'] }}T00:00:00Z</published>@endif
		<summary>{{ $e['sentence'] }}</summary>
	</entry>
@endforeach
</feed>
