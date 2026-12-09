{{-- The release check (phase 4; EvalRuns::index, modules/evalreview.release_check). Every
     figure is the api's, after a person's check of the judge. A readout, not a gate. --}}
@php
    $statusTone = ['met' => 'success', 'not met' => 'danger', 'no baseline' => 'warning'];
    $statusText = ['met' => 'Met', 'not met' => 'Not met', 'no baseline' => 'No baseline to compare'];
    $pct = fn ($v) => $v === null ? '—' : number_format($v * 100, 1) . '%';
    $runName = fn ($r) => $r ? ($r['label'] . ' (' . ($r['run_on'] ?? 'undated') . ', ' . ($r['questions'] ?? 0) . ' questions)') : '';
@endphp
<section class="db-card p-3 mb-4" aria-labelledby="release-h">
    @if ($releaseError)
        <h2 id="release-h" class="h5">Release check</h2>
        <x-db.alert tone="warning">{{ $releaseError }}</x-db.alert>
    @elseif ($release && $release['run'])
        @php $r = $release; $runId = $r['run']['id']; @endphp
        <div class="d-flex flex-wrap align-items-center gap-2 mb-1">
            <h2 id="release-h" class="h5 mb-0 flex-grow-1">Release check</h2>
            <x-db.badge :tone="$statusTone[$r['status']] ?? 'neutral'">{{ $statusText[$r['status']] ?? $r['status'] }}</x-db.badge>
        </div>
        <p class="db-meta mb-3">Does <strong>{{ $runName($r['run']) }}</strong> meet the bar{{ $r['baseline'] ? ', and did anything get worse than ' . $runName($r['baseline']) . '?' : '? It has no earlier run in its series to compare with: pick a baseline.' }}
            Verdicts are after a person's check of the judge. The bars are the procurement plan's (0 wrong, 90% right, nothing regressed) and the weekly eval's (90% judged).</p>

        <form method="get" action="{{ route('review.evals') }}" class="d-flex flex-wrap gap-2 align-items-end mb-3">
            <div>
                <label for="rc-run" class="form-label mb-1">Run</label>
                <select id="rc-run" name="run" class="form-select form-select-sm">
                    @foreach ($r['runs'] as $o)
                        <option value="{{ $o['id'] }}" @selected($o['id'] === $runId)>{{ $runName($o) }}</option>
                    @endforeach
                </select>
            </div>
            <div>
                <label for="rc-base" class="form-label mb-1">Baseline</label>
                <select id="rc-base" name="baseline" class="form-select form-select-sm">
                    <option value="">none</option>
                    @foreach ($r['runs'] as $o)
                        @continue($o['id'] === $runId)
                        <option value="{{ $o['id'] }}" @selected($r['baseline'] && $o['id'] === $r['baseline']['id'])>{{ $runName($o) }}</option>
                    @endforeach
                </select>
            </div>
            <button type="submit" class="db-btn db-btn-outline">Check</button>
        </form>

        <div class="row g-3">
            @foreach ($r['bars'] as $b)
                @php
                    $tone = $b['met'] === null ? 'warning' : ($b['met'] ? 'success' : 'danger');
                    $value = match ($b['key']) {
                        'right_share' => $b['judged'] ? ($b['right'] . ' of ' . $b['judged'] . ' (' . $pct($b['value']) . ')') : 'none judged',
                        'judged' => $b['judged'] . ' of ' . $b['of'] . ' (' . $pct($b['value']) . ')',
                        default => $b['value'] === null ? 'no baseline' : (string) $b['value'],
                    };
                    $shown = array_slice($b['questions'], 0, 12);
                @endphp
                <div class="col-md-6 col-xl-3">
                    <div class="db-alert db-alert-{{ $tone }} h-100 d-block">
                        <div class="fw-semibold">{{ $b['label'] }}</div>
                        <div class="fs-4 fw-bold">{{ $value }}</div>
                        <div class="small">Needs {{ $b['need'] }}</div>
                        @if ($shown)
                            <div class="small mt-1">
                                @foreach ($shown as $qid)
                                    <a class="font-monospace" href="{{ $b['key'] === 'judged' ? route('review.evals.questions', ['q' => $qid]) : route('review.evals.judge', ['run' => $runId, 'q' => $qid]) }}">{{ $qid }}</a>
                                @endforeach
                                @if (count($b['questions']) > count($shown)) and {{ count($b['questions']) - count($shown) }} more @endif
                            </div>
                        @endif
                    </div>
                </div>
            @endforeach
        </div>

        <ul class="db-meta small mt-3 mb-0">
            @if ($r['unchecked'])
                <li>{{ count($r['unchecked']) }} failure{{ count($r['unchecked']) === 1 ? '' : 's' }} nobody has checked yet: the judge may be wrong about {{ count($r['unchecked']) === 1 ? 'it' : 'them' }}. <a href="{{ route('review.evals.judge', ['run' => $runId]) }}">Check the judge</a>.</li>
            @endif
            @php $reg = collect($r['bars'])->firstWhere('key', 'regressions'); @endphp
            @if ($reg && $reg['value'])
                <li>A regression here is one run's verdict. The chat's model varies from run to run, so the weekly eval asks a flipped question twice more before it alerts; read a single flip as a question to check, not yet a fault.</li>
            @endif
            @if ($r['overridden'])
                <li>Overridden by a reviewer ("judge wrong"): {{ implode(', ', $r['overridden']) }}.</li>
            @endif
            @if ($r['pending_change'])
                <li>A change to the question is waiting for approval: {{ implode(', ', $r['pending_change']) }}. It still counts as graded today. <a href="{{ route('review.evals.questions', ['show' => 'signoff']) }}">Test questions</a>.</li>
            @endif
            <li>A readout, not a gate: nothing switches on or off from it.</li>
        </ul>
    @endif
</section>
