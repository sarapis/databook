@extends('layouts.workspace')

@section('content')
{{-- /review/opinions — moderating volunteer opinions (docs/VOLUNTEER-ANNOTATION-PLAN.md
     §5.3). Opinions count without per-item review and are public only as counts from
     3 people, so the safeguard is here, after the fact: void one person's opinions
     (a brigade), everywhere or on one contract. Nothing is deleted; restore undoes it.
     Reasons are shown only here, never publicly. Every value renders escaped. --}}
@php
    $opinionRows = is_array($opinions) ? $opinions : [];
    $peopleRows = is_array($people) ? $people : [];
@endphp
<x-db.workspace section="opinions">


        <div class="mb-4">
            <div class="db-eyebrow">Volunteer contributions</div>
            <h1 class="mb-1">Opinions</h1>
            <p class="db-page-lead">
                Volunteers&rsquo; views of the AI&rsquo;s build-vs-buy calls. They count at once and
                are public only as a count, once 3 people have weighed in on a contract. If one
                person is skewing them (a vendor&rsquo;s own staff, say), void their opinions: they
                stop counting immediately, and you can restore them.
            </p>
        </div>

        @if (session('recorded'))
            <div class="db-alert db-alert-success mb-3" role="status"><i class="bi bi-check2-circle" aria-hidden="true"></i> {{ session('recorded') }}</div>
        @elseif (session('error'))
            <div class="db-alert db-alert-danger mb-3" role="alert"><i class="bi bi-exclamation-triangle" aria-hidden="true"></i> {{ session('error') }}</div>
        @endif

        @if (!$opinionRows)
            <div class="db-card"><p class="mb-0 text-muted">No opinions yet.</p></div>
        @else
            <h2 class="mb-2" style="font-size: var(--db-text-xl);">By person</h2>
            <p class="text-muted small">Most opinions first: a brigade shows up as one person with many.</p>
            <div class="table-responsive mb-4">
                <table class="db-table">
                    <thead><tr><th>Person</th><th class="text-end">Counting</th><th class="text-end">Voided</th><th class="text-end">Contracts</th><th></th></tr></thead>
                    <tbody>
                    @foreach ($peopleRows as $p)
                        <tr>
                            <td>{{ $p['name'] }}</td>
                            <td class="text-end">{{ $p['counted'] }}</td>
                            <td class="text-end">{{ $p['voided'] }}</td>
                            <td class="text-end">{{ $p['contracts'] }}</td>
                            <td class="text-end">
                                @if ($p['counted'] > 0)
                                <form method="post" action="{{ route('review.opinions.moderate', ['action' => 'void']) }}" class="d-inline">
                                    @csrf
                                    <input type="hidden" name="person_id" value="{{ $p['person_id'] }}">
                                    <button type="submit" class="db-btn db-btn-sm db-btn-outline">Void all of theirs</button>
                                </form>
                                @endif
                                @if ($p['voided'] > 0)
                                <form method="post" action="{{ route('review.opinions.moderate', ['action' => 'restore']) }}" class="d-inline">
                                    @csrf
                                    <input type="hidden" name="person_id" value="{{ $p['person_id'] }}">
                                    <button type="submit" class="db-btn db-btn-sm db-btn-ghost">Restore all</button>
                                </form>
                                @endif
                            </td>
                        </tr>
                    @endforeach
                    </tbody>
                </table>
            </div>

            <h2 class="mb-2" style="font-size: var(--db-text-xl);">Every opinion</h2>
            <div class="table-responsive">
                <table class="db-table">
                    <thead><tr><th>Sent</th><th>Contract</th><th>Person</th><th>Opinion</th><th>Their reason</th><th>Status</th><th></th></tr></thead>
                    <tbody>
                    @foreach ($opinionRows as $o)
                        @php $oVoided = $o['status'] === 'voided'; @endphp
                        <tr>
                            <td class="text-nowrap">{{ substr((string) $o['created_at'], 0, 10) }}</td>
                            <td><a class="db-mono" href="/procurement/contract/{{ rawurlencode($o['contract_id']) }}">{{ $o['contract_id'] }}</a>
                                @if ($o['vendor_name'])<div class="text-muted small">{{ $o['vendor_name'] }}</div>@endif</td>
                            <td>{{ $o['name'] }}</td>
                            <td>{{ ucfirst((string) $o['opinion']) }}</td>
                            <td style="white-space: pre-line;">{{ $o['reason'] ?? '' }}</td>
                            <td>
                                @if ($oVoided)
                                    <span class="db-badge db-badge-warning">Voided</span>
                                    @if ($o['voided_by'])<div class="text-muted small">by {{ $o['voided_by'] }}</div>@endif
                                @else
                                    <span class="db-badge db-badge-info">Counting</span>
                                @endif
                            </td>
                            <td class="text-end">
                                <form method="post" action="{{ route('review.opinions.moderate', ['action' => $oVoided ? 'restore' : 'void']) }}">
                                    @csrf
                                    <input type="hidden" name="person_id" value="{{ $o['person_id'] }}">
                                    <input type="hidden" name="contract_id" value="{{ $o['contract_id'] }}">
                                    <button type="submit" class="db-btn db-btn-sm db-btn-ghost">{{ $oVoided ? 'Restore' : 'Void' }}</button>
                                </form>
                            </td>
                        </tr>
                    @endforeach
                    </tbody>
                </table>
            </div>
        @endif
</x-db.workspace>
@endsection
