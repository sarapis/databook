{{-- The decision (or answer) buttons for one item, in the queue's own words.
     ⚠ EQUAL WEIGHT (owner design audit, 2026-10-05): "Yes" was a solid primary
     button and "No" a red outline, which nudges every reviewer towards yes. Both
     are now the same outline button with an icon; the CURRENT answer is the one
     filled in, and says so (aria-pressed), so a reviewer can see what stands.
     ⚠ Labels come from the queue, never from here: a hardcoded label put
     program-names' "Not a program" on the reject button of every queue.
     Expects: $verbs, $vl (verb labels), $canAmend, $current (verb or null),
     $skipAccept (Data answers: accept is on each answer's own row). --}}
@php
    $vbtn = function (string $verb) use ($current) {
        return 'db-btn ' . ($current === $verb ? 'db-btn-primary' : 'db-btn-outline');
    };
@endphp
<div class="d-grid gap-2">
    @if (in_array('accept', $verbs, true) && !$skipAccept)
        <button class="{{ $vbtn('accept') }}" name="verb" value="accept" type="submit" aria-pressed="{{ $current === 'accept' ? 'true' : 'false' }}">
            <i class="bi bi-check-lg" aria-hidden="true"></i> {{ $vl['accept'] ?? 'Accept' }}@if ($current === 'accept') <span class="visually-hidden">(current)</span>@endif
        </button>
    @endif
    @if (in_array('reject', $verbs, true))
        <button class="{{ $vbtn('reject') }}" name="verb" value="reject" type="submit" aria-pressed="{{ $current === 'reject' ? 'true' : 'false' }}">
            <i class="bi bi-x-lg" aria-hidden="true"></i> {{ $vl['reject'] ?? 'Reject' }}@if ($current === 'reject') <span class="visually-hidden">(current)</span>@endif
        </button>
    @endif
    @if ($canAmend)
        <button class="{{ $vbtn('amend') }}" name="verb" value="amend" type="submit" aria-pressed="{{ $current === 'amend' ? 'true' : 'false' }}">
            <i class="bi bi-pencil" aria-hidden="true"></i> {{ $vl['amend'] ?? 'Amend' }}@if ($current === 'amend') <span class="visually-hidden">(current)</span>@endif
        </button>
    @endif
    @if (in_array('dismiss', $verbs, true))
        <button class="db-btn db-btn-ghost" name="verb" value="dismiss" type="submit">{{ $vl['dismiss'] ?? 'Dismiss' }}</button>
    @endif
</div>
@if ($current !== null)
    <p class="text-muted small mt-2 mb-0">The filled-in button is the current answer.</p>
@endif
