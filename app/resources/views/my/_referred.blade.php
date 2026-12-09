{{-- Tasks › Questions referred to you (was /my/questions, "My Questions", owner 2026-11-16; App\Http\Controllers\MyTasks):
     every question someone suggested this person answer by email, newest first. Each: the project, who referred
     them and their notes, the question, the tasks it helps decide, where it stands, and a link to answer it on its
     page. Notes are other people's words: escaped. Below, the people this person suggested. --}}
@php $part = $part ?? 'referred'; @endphp
@if ($part === 'referred')
<p class="db-my-muted mb-3">The questions people have asked you to help answer, newest first. The people you suggested are under <a href="{{ route('my.tasks', ['show' => 'sent']) }}">Questions you referred</a>.</p>
@if (!is_array($questions))
    <p class="db-my-muted">Your questions could not be loaded just now. Please try again shortly.</p>
@elseif (!count($questions))
    <p class="db-my-muted">No one has sent you a question yet. When someone suggests you for one, it shows here too.</p>
@else
    @foreach ($questions as $q)
        @php
            $status = $q['status'] ?? 'open';
            [$tone, $label] = !empty($q['resolution']) ? ['success', 'Resolved']
                : ($status === 'answered' ? ['info', 'You answered'] : ($status === 'declined' ? ['neutral', 'You said not for you'] : ['warning', 'Waiting for your answer']));
        @endphp
        <section class="db-my-card mb-3" aria-labelledby="mq{{ $loop->index }}">
            <div class="d-flex flex-wrap justify-content-between align-items-baseline gap-2">
                <h2 class="db-my-card-title h6 mb-1" id="mq{{ $loop->index }}"><a href="{{ $q['url'] }}">Q{{ (int) $q['number'] }}</a> · {{ $q['site'] ?? '' }}</h2>
                <x-db.badge :tone="$tone">{{ $label }}</x-db.badge>
            </div>
            @foreach ($q['referrers'] as $r)
                @php $who = ($r['by'] ?? '') !== '' && ($r['by'] ?? '') !== 'a Databook User' ? $r['by'] : 'A Databook user'; @endphp
                <p class="small mb-1"><strong>{{ $who }}</strong> {{ !empty($r['passed_on']) ? 'passed it on to you' : 'referred you' }}@if (!empty($q['sent_at']) && $loop->first), {{ \App\Custom\DateText::date($q['sent_at']) }}@endif.</p>
                @if (!empty($r['note']))<blockquote class="db-my-muted small border-start ps-2 mb-2">{{ $r['note'] }}</blockquote>@endif
            @endforeach
            @if (!empty($q['for']))<p class="db-my-muted small mb-1">Directed at: {{ implode(', ', (array) $q['for']) }}</p>@endif
            <div class="mb-2">{!! $q['html'] ?? '' !!}</div>
            @if (!empty($q['resolution']))<p class="small mb-2"><strong>Resolved:</strong> {{ $q['resolution'] }}</p>@endif
            @if ($q['moves'])
                <p class="small mb-1">Your answer helps decide:</p>
                <ul class="small mb-2">
                    @foreach ($q['moves'] as $m)<li>{{ $m['ref'] ?? '' }}@if (!empty($m['title'])) · {{ $m['title'] }}@endif <span class="db-my-muted">({{ $m['status_label'] ?? '' }})</span></li>@endforeach
                </ul>
            @endif
            <div class="d-flex flex-wrap gap-3 align-items-center">
                <a class="db-btn db-btn-primary db-btn-sm" href="{{ $q['url'] }}">{{ $status === 'answered' || !empty($q['resolution']) ? 'See the question' : 'Answer this question' }}</a>
                <span class="db-my-muted small">{{ (int) ($q['answers'] ?? 0) === 1 ? '1 answer so far' : (int) ($q['answers'] ?? 0) . ' answers so far' }}</span>
            </div>
        </section>
    @endforeach
@endif

@else
{{-- The people this person suggested (owner, 2026-11-16). As the suggest form promises: nothing
     about whether a referral was emailed, declined or opted out; only a published answer. --}}
<p class="db-my-muted mb-3" id="referrals">The people you suggested to answer a question, newest first.</p>
@if (!is_array($referrals ?? null))
    <p class="db-my-muted">Your referrals could not be loaded just now. Please try again shortly.</p>
@elseif (!count($referrals))
    <p class="db-my-muted">You haven't suggested anyone yet. On any public question, use "Refer someone to answer".</p>
@else
    <p class="db-my-muted small mb-2">We tell you when someone you suggested answers. We don't say whether they opened the email or turned it down.</p>
    <div class="db-table-wrap">
        <table class="db-table">
            <thead><tr><th>Person</th><th>Question</th><th>Suggested</th><th>Answer</th></tr></thead>
            <tbody>
            @foreach ($referrals as $r)
                <tr>
                    <td>{{ ($r['name'] ?? '') !== '' ? $r['name'] : (($r['email'] ?? '') !== '' ? $r['email'] : 'Address removed after 90 days') }}@if (($r['name'] ?? '') !== '' && ($r['email'] ?? '') !== '')<br><span class="db-my-muted small">{{ $r['email'] }}</span>@endif</td>
                    <td><a href="{{ $r['url'] }}">{{ !empty($r['question']) ? \App\Http\Controllers\MyTasks::questionText(['html' => $r['question'], 'number' => $r['number']]) : 'Q' . (int) $r['number'] }}</a><span class="db-my-muted small d-block">Q{{ (int) $r['number'] }}@if (!empty($r['site'])) · {{ $r['site'] }}@endif</span></td>
                    <td>{{ !empty($r['created_at']) ? \App\Custom\DateText::date($r['created_at']) : '' }}</td>
                    <td>@if (!empty($r['answered']))<a href="{{ $r['url'] }}"><x-db.badge tone="success">Answered</x-db.badge></a>@else<span class="db-my-muted">Not yet</span>@endif</td>
                </tr>
            @endforeach
            </tbody>
        </table>
    </div>
@endif
@endif
