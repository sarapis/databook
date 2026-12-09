{{-- The Data answers queue: every pending volunteer answer on one data-queue
     item, side by side (docs/VOLUNTEER-TRUST-TIERS-PLAN.md decision 7), each
     accepted on its own row, so "accept" always names WHICH answer. Full width:
     in the item page's left column the Accept buttons were cut off. --}}
<div class="db-eyebrow mb-2">{{ $recordsLabel }}</div>
<div class="db-table-wrap mb-2">
    <table class="table db-table">
        <thead>
            <tr><th>Volunteer</th><th>Answer</th><th>Note</th><th>Source</th><th>Sent</th><th></th></tr>
        </thead>
        <tbody>
        @foreach ($records as $r)
            <tr>
                <td><strong>{{ $r['who'] }}</strong></td>
                <td>{{ $r['answer'] }}</td>
                <td>{{ $r['note'] }}</td>
                <td>
                    @if (($r['source'] ?? '') !== '')
                        {{-- http(s) only: the api refuses anything else at submit --}}
                        <a href="{{ $r['source'] }}" target="_blank" rel="noopener noreferrer" style="word-break: break-all;">{{ $r['source'] }}</a>
                    @else
                        <span class="text-muted">&mdash;</span>
                    @endif
                </td>
                <td style="white-space: nowrap; font-size: var(--db-text-2xs);">{{ $r['sent'] }}</td>
                <td class="text-end">
                    <form method="POST" action="{{ route('review.decide', [$qname, $item['item_id']]) }}">
                        @csrf
                        <input type="hidden" name="value" value="{{ $r['answer_id'] }}">
                        <input type="hidden" name="next" value="{{ $nextId }}">
                        <input type="hidden" name="proposal_sig" value="{{ $item['proposal_sig'] ?? '' }}">
                        <button class="db-btn db-btn-primary db-btn-sm" name="verb" value="accept" type="submit">{{ !empty($r['check']) ? 'Confirm' : 'Accept' }}</button>
                    </form>
                </td>
            </tr>
        @endforeach
        </tbody>
    </table>
</div>
@if ($recordsNote !== '')
    <p class="text-muted mb-4" style="font-size: var(--db-text-2xs);">{{ $recordsNote }}</p>
@endif
