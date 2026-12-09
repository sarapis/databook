{{-- This contract on the review list (owner, 2026-10-19): its rating and why, context people
     added (accepted by a reviewer, with the role they wrote as and no name), and reports or
     press that discuss it. Payload: /oce/review-priority/contract/{id}. It points to what is
     worth reviewing and never calls or implies wrongdoing (test_review_priority.py). --}}
<div id="review" class="db-anchor mb-5">
    @if (($review['score'] ?? 0) > 0)
        <h4 class="mb-2">Worth a closer look</h4>
        <div class="db-card"><div class="db-card-body">
            <p class="mb-2"><strong>Review priority {{ $review['score'] }}</strong> of 100
                <x-db.provenance-mark tier="derived" :compact="true">
                    <dl><dt>Rating</dt><dd>Calculated by Databook from the City's procurement records. It is not a finding about anyone.</dd></dl>
                </x-db.provenance-mark>
                &middot; <a href="{{ route('procurement.review-priority') }}#method">How the rating works</a></p>
            <ul class="mb-2">
                @foreach (($review['flags'] ?? []) as $f)
                    <li><strong>{{ $f['label'] }}.</strong> {{ $f['reason'] }}</li>
                @endforeach
            </ul>
            @foreach (($review['context'] ?? []) as $c)
                <p class="small mb-1"><strong>Context added ({{ $c['role'] }}):</strong> {{ $c['body'] }}
                    @if (!empty($c['source_url']))<a href="{{ $c['source_url'] }}" rel="nofollow noopener" target="_blank">source</a>@endif</p>
            @endforeach
            <a class="small" href="{{ route('procurement.review-priority.context', ['id' => $review['contract_id']]) }}">Add context</a>
        </div></div>
    @else
        <h4 class="mb-2">Reports</h4>
    @endif
    @if ($reviewMentions)
        <h5 class="mt-3 mb-2">Reports and coverage that discuss it</h5>
        <ul class="mb-0">
            @foreach ($reviewMentions as $m)
                <li><a href="{{ $m['url'] }}" rel="noopener" target="_blank">{{ $m['title'] }}</a>
                    <span class="text-muted small">{{ $m['publisher'] }}, {{ \App\Custom\DateText::date($m['date']) }}.
                        {{ ['cites' => 'Cites this contract by number.', 'named' => 'Names this contract.', 'covers' => 'Covers contracts like this one.'][$m['match']] ?? '' }}</span>
                    @if (!empty($m['summary']))<div class="small">{{ $m['summary'] }}</div>@endif</li>
            @endforeach
        </ul>
    @endif
</div>
