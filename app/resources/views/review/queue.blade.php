@extends('layouts.workspace')

@section('content')
<x-db.workspace section="review">


        @php
            $items    = $queue['items'] ?? [];
            $qname    = $queue['queue'] ?? '';
            $total    = count($items);
            // A volunteer ANSWERS (docs/VOLUNTEER-TRUST-TIERS-PLAN.md §3.2): their
            // progress is what THEY answered; a reviewer's is what is decided.
            $answerMode = ($queue['mode'] ?? 'decide') === 'answer';
            $settled  = 0;
            foreach ($items as $r) {
                if (!empty($r['decision']) || !empty($r['in_seed']) || !empty($r['my_answer'])) $settled++;
            }
            $remaining = $total - $settled;
            $firstOpen = null;
            foreach ($items as $r) {
                if (empty($r['decision']) && empty($r['in_seed']) && empty($r['my_answer'])) { $firstOpen = $r['item_id']; break; }
            }
            $recorded = session('recorded');
            $answered = session('answered');
            $doneWord = $answerMode ? 'answered by you' : 'decided';
            $goWord   = $answerMode ? 'Answer' : 'Review';
        @endphp

        @if (!empty($project))
            <div class="mb-2"><a href="{{ route('my.project.moderation', ['project' => $project]) }}">&larr; Moderation: {{ \App\Custom\WorkspaceProjects::labels()[$project] ?? $project }}</a></div>
        @elseif (!$answerMode)
            <div class="mb-2"><a href="{{ route('review') }}">&larr; All queues</a></div>
        @endif

        <div class="d-flex justify-content-between align-items-end flex-wrap gap-3 mb-4">
            <div>
                <div class="db-eyebrow">{{ ($queue['kind'] ?? 'data') === 'moderation' ? 'Moderation task' : 'Data task' }}</div>
                <h1 class="mb-1">{{ \App\Custom\WorkspaceNav::queueLabel($qname) }}</h1>
                <p class="db-page-lead mb-0">{{ $queue['question'] ?? '' }}</p>
                @if (!empty($project))
                    <p class="db-my-muted mb-0 mt-1">{{ \App\Custom\WorkspaceProjects::labels()[$project] ?? $project }}'s items only. <a href="{{ route('review.queue', ['queue' => $qname]) }}">Every project</a></p>
                @endif
            </div>
            <div class="d-flex align-items-center gap-3">
                <div class="text-end">
                    <div style="font-size: var(--db-text-xl); font-weight: var(--db-weight-bold); color: var(--db-primary); line-height: 1; font-variant-numeric: tabular-nums;">{{ number_format($settled) }} / {{ number_format($total) }}</div>
                    <div class="text-muted" style="font-size: var(--db-text-2xs);">{{ $doneWord }}</div>
                </div>
                @if ($firstOpen !== null)
                    <a class="db-btn db-btn-primary" href="{{ route('review.item', [$qname, $firstOpen]) }}">{{ $goWord }} {{ number_format($remaining) }} remaining</a>
                @endif
            </div>
        </div>

        @php
            // Where each decision is on its way into git (owner, 2026-10-08):
            // measured by the api (reviewqueue.export_status), never inferred here.
            $exportStatus = $exportStatus ?? null;
            $stageOf = [];
            foreach (($exportStatus['decisions'] ?? []) as $sd) $stageOf[$sd['item_id']] = $sd;
            $stageBadge = ['recorded' => 'db-badge-warning', 'applied' => 'db-badge-navy',
                           'in_pr' => 'db-badge-navy', 'in_main' => 'db-badge-neutral',
                           'deployed' => 'db-badge-success', 'conflict' => 'db-badge-danger'];
            $stageLabel = [];
            foreach (($exportStatus['stages'] ?? []) as $st) $stageLabel[$st['stage']] = $st['label'];
        @endphp

        @if ($recorded)
            <div class="db-alert db-alert-success mb-3">Recorded your decision on <strong>{{ $recorded }}</strong>.
                @if (!empty($exportStatus['live']))
                    It applies now; its seed row follows in the next daily seed PR.
                @endif
            </div>
        @endif

        @if ($exportStatus)
            <div class="db-card mb-3" style="padding: var(--db-space-3);">
                <div class="db-eyebrow mb-2">Where decisions are</div>
                <div class="d-flex flex-wrap gap-3">
                    @foreach (($exportStatus['stages'] ?? []) as $st)
                        @if ($st['count'] > 0 || in_array($st['stage'], ['applied', 'in_pr', 'in_main', 'deployed']))
                            <div>
                                <span class="db-badge {{ $stageBadge[$st['stage']] ?? 'db-badge-neutral' }}">{{ number_format($st['count']) }}</span>
                                <span style="font-size: var(--db-text-2xs);">{{ $st['label'] }}</span>
                            </div>
                        @endif
                    @endforeach
                </div>
                @php
                    $prs = [];
                    foreach (($exportStatus['decisions'] ?? []) as $sd)
                        if (($sd['stage'] ?? '') === 'in_pr' && !empty($sd['pr'])) $prs[$sd['pr']] = true;
                @endphp
                @if (count($prs))
                    <div class="text-muted mt-2" style="font-size: var(--db-text-2xs);">
                        Seed PR
                        @foreach (array_keys($prs) as $pr)
                            <a href="https://github.com/sarapis/databook-private/pull/{{ (int) $pr }}">#{{ (int) $pr }}</a>
                        @endforeach
                        is waiting for the owner to merge it.
                    </div>
                @endif
                <div class="text-muted mt-2" style="font-size: var(--db-text-3xs);">
                    {{ $exportStatus['schedule'] ?? '' }}
                    @foreach (($exportStatus['notes'] ?? []) as $note)
                        {{ $note }}
                    @endforeach
                </div>
            </div>
        @endif
        @if ($answered)
            <div class="db-alert db-alert-success mb-3">Thanks: your answer on <strong>{{ $answered }}</strong> is waiting for a moderator.</div>
        @endif

        @php
            // ⚠ Columns are the QUEUE's (owner audit, 2026-10-05). They were
            // program-names' for every queue: NYCHA vendors showed the PASSPort
            // vendor as a "Kind" badge beside four empty number columns. A
            // comparison queue names its two sides (pair_labels); a number column
            // shows only if some row of this queue has that evidence.
            $pairCols = $queue['pair_labels'] ?? [];
            $isPair = count($pairCols) === 2;
            $numCols = [];
            foreach (['contracts' => 'Contracts', 'vendors' => 'Vendors', 'agencies' => 'Agencies', 'value' => 'Committed'] as $nk => $nl)
                foreach ($items as $nr)
                    foreach (($nr['evidence'] ?? []) as $ne)
                        if (($ne['label'] ?? null) === $nk) { $numCols[$nk] = $nl; break 2; }
        @endphp
        @if (count($items) === 0)
            <div class="db-card" style="padding: var(--db-space-3);">
                {{-- The queue says WHICH empty when it can tell (group H: no classifier run
                     has written a case yet, or every case is decided). --}}
                @if (($queue['empty_note'] ?? '') !== '')
                    <p class="mb-0 text-muted">{{ $queue['empty_note'] }}</p>
                @else
                    <p class="mb-0 text-muted">Nothing to review in this queue right now.
                        New candidates appear here when the next build finds them.</p>
                @endif
            </div>
        @else
        <div class="db-table-wrap">
            <table class="table db-table">
                <thead>
                    <tr>
                        <th>{{ $isPair ? $pairCols[0] : 'Candidate' }}</th>
                        <th>{{ $isPair ? $pairCols[1] : 'Kind' }}</th>
                        <th>Confidence</th>
                        @foreach ($numCols as $nl)
                            <th class="text-end">{{ $nl }}</th>
                        @endforeach
                        <th>{{ $answerMode ? 'Your answer' : 'Decision' }}</th>
                    </tr>
                </thead>
                <tbody>
                @foreach ($items as $r)
                    @php
                        // ⚠ Evidence is an ordered list of labelled facts, so the
                        // columns are looked up by LABEL rather than by position —
                        // a queue may show different evidence and must not silently
                        // land its values under the wrong headings.
                        $ev = [];
                        foreach (($r['evidence'] ?? []) as $e) {
                            if (!isset($ev[$e['label']])) $ev[$e['label']] = $e['value'];
                        }
                        $decision = $r['decision'] ?? null;
                        $inSeed   = !empty($r['in_seed']);
                        $muted    = ($decision || $inSeed) ? 'color: var(--db-text-muted);' : '';
                        $conf     = $r['confidence'] ?? 'none';
                        $confClass = $conf === 'high' ? 'db-badge-success'
                                   : ($conf === 'medium' ? 'db-badge-warning' : 'db-badge-neutral');
                    @endphp
                    <tr>
                        <td style="{{ $muted }}">
                            <a href="{{ route('review.item', [$qname, $r['item_id']]) }}"><strong>{{ $r['subject'] }}</strong></a>
                        </td>
                        @if ($isPair)
                            <td style="{{ $muted }}">{{ $r['proposal'] ?? '' }}</td>
                        @else
                            <td><span class="db-badge db-badge-navy">{{ $r['proposal'] ?? '' }}</span></td>
                        @endif
                        <td><span class="db-badge {{ $confClass }}">{{ $conf }}</span></td>
                        @foreach ($numCols as $nk => $nl)
                            <td class="text-end" style="{{ $muted }}">{{ $ev[$nk] ?? '' }}</td>
                        @endforeach
                        <td>
                            {{-- ⚠ TWO DIFFERENT SETTLED STATES, never one flag. `in seed`
                                 was decided before this tool and is already published;
                                 a decision is yours and pending export. --}}
                            @if ($answerMode)
                                @if (!empty($r['my_answer']))
                                    <span class="db-badge db-badge-navy">{{ $r['my_answer']['verb'] }}</span>
                                    <span class="text-muted" style="font-size: var(--db-text-3xs);">{{ ['pending' => 'waiting for a moderator', 'counted' => 'counted (trusted)'][$r['my_answer']['status']] ?? $r['my_answer']['status'] }}</span>
                                @else
                                    <span class="text-muted">&mdash;</span>
                                @endif
                            @elseif ($decision)
                                <span class="db-badge db-badge-success">{{ $decision['verb'] }}</span>
                                <span class="text-muted" style="font-size: var(--db-text-3xs);">{{ $decision['actor'] }}</span>
                                @if (isset($stageOf[$r['item_id']]))
                                    @php
                                        $sd = $stageOf[$r['item_id']];
                                        $sdText = ($stageLabel[$sd['stage']] ?? $sd['stage'])
                                            . (($sd['stage'] === 'in_pr' && !empty($sd['pr'])) ? ' #' . (int) $sd['pr'] : '');
                                    @endphp
                                    <br><span class="db-badge {{ $stageBadge[$sd['stage']] ?? 'db-badge-neutral' }}" style="font-size: var(--db-text-3xs);">{{ $sdText }}</span>
                                @endif
                            @elseif ($inSeed)
                                <span class="db-badge db-badge-neutral">in seed</span>
                            @else
                                <span class="text-muted">&mdash;</span>
                            @endif
                        </td>
                    </tr>
                @endforeach
                </tbody>
            </table>
        </div>
        @endif

        <p class="text-muted mt-3" style="font-size: var(--db-text-2xs);">
            @if ($answerMode)
                Showing the {{ number_format($total) }} still open. A moderator checks every answer before it counts.
            @else
                Showing {{ number_format($total) }}. Decided rows stay listed so a decision can be revisited &mdash;
                nothing is hidden once it is answered.
            @endif
        </p>

</x-db.workspace>
@endsection
