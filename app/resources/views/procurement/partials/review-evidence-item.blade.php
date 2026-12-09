{{-- One saved piece of evidence on a contract's review page (docs/RENEWAL-REVIEW-RESEARCH-PLAN.md, PR 2).
     Needs $e (an evidence row from the api) and $cid; $withQuestion shows the question it answered. --}}
<li>
    <i class="bi bi-bookmark-check" aria-hidden="true"></i>
    <span>Evidence:
        <a href="{{ url('/answers/' . (int) $e['record_id']) }}">{{ \Illuminate\Support\Str::limit($e['answer_question'] ?? ('Answer #' . (int) $e['record_id']), 110) }}</a>
        @if (!empty($withQuestion)) <span class="text-muted">(for: {{ $e['question_text'] }})</span> @endif
    </span>
    <form method="post" action="{{ route('review.renewals.evidence.remove', ['contract' => $cid, 'evidence' => (int) $e['id']]) }}">
        @csrf
        <button type="submit">Remove</button>
    </form>
</li>
