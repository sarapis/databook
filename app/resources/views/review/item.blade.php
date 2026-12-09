@extends('layouts.workspace')

@section('content')
{{-- One item of a review queue. Laid out for every queue alike (owner design
     audit, 2026-10-05; program-names' page was the template):
       the question (h1) · what is being judged, full width (one subject, or two
       sides of equal weight) · evidence (numbers as tiles, everything else as a
       facts list) beside the decision (sticky on a laptop, right after the
       subject on a phone) · Previous / Skip / Next.
     Nothing here is typed per queue: labels, the comparison question, amend
     values and table columns are all the queue's, served by the api. --}}
<x-db.workspace section="review">

        @php
            $qname    = $queue['queue'] ?? '';
            $qLabel   = \App\Custom\WorkspaceNav::queueLabel($qname);
            $verbs    = $queue['verbs'] ?? [];
            $vl       = $queue['verb_labels'] ?? [];
            $decision = $item['decision'] ?? null;
            $inSeed   = !empty($item['in_seed']);
            $conf     = $item['confidence'] ?? 'none';
            $confClass = $conf === 'high' ? 'db-badge-success'
                       : ($conf === 'medium' ? 'db-badge-warning' : 'db-badge-neutral');
            $links       = $item['links'] ?? [];
            $sourceCount = 0;
            foreach ($links as $l) { if (!empty($l['is_source'])) $sourceCount++; }
            $records     = $item['records'] ?? [];
            $cols        = $item['record_columns'] ?? [];
            $recordsNote = $item['records_note'] ?? '';
            $pct = $total > 0 ? round(($position / $total) * 100, 1) : 0;
            // Amend only where the queue serves the values it may carry.
            $kinds = $kinds ?? [];
            // A queue whose amend names one of MANY values (org-names: any org in the
            // register) serves this item's candidates plus a lookup list: a search
            // box with suggestions, not a select. [value, label] pairs, item's first.
            // Two groups for the picker: this item's own candidates, then every value.
            $pickCandidates = [];
            foreach ((array) ($item['amend_options'] ?? []) as $o)
                if (is_array($o) && isset($o[0], $o[1]) && !isset($pickCandidates[(string) $o[0]]))
                    $pickCandidates[(string) $o[0]] = (string) $o[1];
            $pickAll = [];
            foreach ((array) ($queue['amend_lookup'] ?? []) as $o)
                if (is_array($o) && isset($o[0], $o[1]) && !isset($pickAll[(string) $o[0]]))
                    $pickAll[(string) $o[0]] = (string) $o[1];
            $pickOptions = $pickCandidates + $pickAll;
            // ⚠ A proposal value may be an OBJECT (site-comments, page-reports, contract-reviews,
            // contract-annotations: {status, project, …}). Casting one to a string was a 500 on
            // every such item page (2026-10-30): only a scalar can be the picker's current value.
            $pickCurrent = is_scalar($item['proposal_value'] ?? null) ? (string) $item['proposal_value'] : '';
            // A queue may also take a TYPED value (publisher-cases: a publisher no list holds yet).
            $amendText = (array) ($queue['amend_text'] ?? []);
            $canAmend = in_array('amend', $verbs, true) && (count($kinds) > 0 || count($pickOptions) > 0 || count($amendText) > 0);
            $amendLabel = ($queue['amend_label'] ?? '') !== '' ? $queue['amend_label'] : 'Value';
            // Preselect the item's current value: its proposal (program names'
            // kind), else the evidence showing one of the values (a licence
            // replacement's catalogue confidence).
            $amendCurrent = in_array($item['proposal_value'] ?? null, $kinds, true) ? $item['proposal_value'] : null;
            if ($amendCurrent === null)
                foreach (($item['evidence'] ?? []) as $ev)
                    if (in_array($ev['value'] ?? null, $kinds, true)) { $amendCurrent = $ev['value']; break; }
            $pair = $queue['pair_labels'] ?? [];
            $isPair = count($pair) === 2;
            $pairQuestion = $queue['pair_question'] ?? '';
            $error = session('error');
            // A volunteer ANSWERS a data task; a reviewer DECIDES it
            // (docs/VOLUNTEER-TRUST-TIERS-PLAN.md §3.2). The api says which.
            $answerMode = ($queue['mode'] ?? 'decide') === 'answer';
            $myAnswer = $item['my_answer'] ?? null;
            // Data answers: each volunteer's answer is accepted on its own row.
            $isAnswers = $qname === 'data-answers';
            $recordsLabel = $queue['records_label'] ?? 'Contracts it matched';
            $answered = session('answered');
            $counted = session('counted');
            // Trusted for this queue: the answer counts at once (§3.3).
            $trusted = $answerMode && !empty($queue['trusted']);
            // A spot check of a trusted answer (Data answers, item "check:N").
            $isCheck = $isAnswers && str_starts_with((string)($item['item_id'] ?? ''), 'check:');
            $checkRow = $isCheck ? ($records[0] ?? []) : [];
            $history = $item['history'] ?? [];
            // The current decision, in the queue's own words (it showed the raw
            // verb, "accept", above buttons that say "Yes — same firm").
            $decisionVerb = $decision['verb'] ?? null;
            $decisionLabel = $decisionVerb !== null ? ($vl[$decisionVerb] ?? ucfirst($decisionVerb)) : null;
            if ($decisionVerb === 'amend' && ($decision['value'] ?? null) !== null)
                $decisionLabel = $amendLabel . ': ' . $decision['value'];

            // ⚠ EVIDENCE, SORTED BY WHAT IT IS (owner audit): a number is a
            // tile; a name, a word or a link is a row in a facts list. Names
            // rendered as 30px tiles broke mid-word ("MAGNUS / SON"), and the
            // ones repeating the subject or the proposal said nothing new.
            $norm = fn ($v) => strtolower(preg_replace('/[^a-z0-9]+/i', '', (string) $v));
            $seen = [$norm($item['subject'] ?? ''), $norm($item['proposal'] ?? '')];
            $tiles = [];
            $facts = [];
            foreach (($item['evidence'] ?? []) as $ev) {
                $v = trim((string) ($ev['value'] ?? ''));
                if ($v !== '' && in_array($norm($v), $seen, true))
                    continue;
                $label = ucfirst((string) ($ev['label'] ?? ''));
                // A number is a tile; an identifier is not a quantity ("Supplier ID",
                // or a bare digit string of 6+ digits, which no count here reaches).
                $isId = preg_match('/\bid\b/i', $label) || preg_match('/^[0-9]{6,}$/', $v);
                if (!$isId && preg_match('/^[$]?[0-9][0-9,]*(\.[0-9]+)?[%KMB]?$/', $v))
                    $tiles[] = ['label' => $label, 'value' => $v];
                else
                    $facts[] = ['label' => $label, 'value' => $v === '' ? '—' : $v,
                                'href' => $ev['href'] ?? (preg_match('#^https?://#', $v) ? $v : null)];
            }
            $fieldLabel = 'font-size: var(--db-text-2xs); font-weight: var(--db-weight-semibold);';
        @endphp

        {{-- ── Where you are ─────────────────────────────────────────────── --}}
        <nav class="d-flex justify-content-between align-items-center flex-wrap gap-2 mb-1" aria-label="Queue position">
            <a href="{{ route('review.queue', [$qname]) }}">&larr; {{ $qLabel }}</a>
            <div class="d-flex align-items-center gap-2 flex-wrap">
                <span class="text-muted" style="font-size: var(--db-text-2xs); font-variant-numeric: tabular-nums;">
                    Item {{ number_format($position) }} of {{ number_format($total) }}@if (is_int($openCount ?? null)) &middot; {{ number_format($openCount) }} open @endif
                </span>
                @if ($prevId ?? null)
                    <a class="db-btn db-btn-sm db-btn-ghost" href="{{ route('review.item', [$qname, $prevId]) }}">&larr; Previous</a>
                @endif
                @if ($nextId)
                    <a class="db-btn db-btn-sm db-btn-ghost" href="{{ route('review.item', [$qname, $nextId]) }}">Skip to next open &rarr;</a>
                @elseif ($nextItemId ?? null)
                    <a class="db-btn db-btn-sm db-btn-ghost" href="{{ route('review.item', [$qname, $nextItemId]) }}">Next &rarr;</a>
                @endif
            </div>
        </nav>
        <div style="height: 3px; background: var(--db-navy-100); border-radius: var(--db-radius-pill); overflow: hidden;" class="mb-3" aria-hidden="true">
            <div style="width: {{ $pct }}%; height: 100%; background: var(--db-primary);"></div>
        </div>

        <h1 class="mb-3" style="font-size: var(--db-text-xl); line-height: 1.3;">{{ $queue['question'] ?? '' }}</h1>

        @if ($error)
            <div class="db-alert db-alert-danger mb-3">{{ $error }}</div>
        @endif
        @if ($answered)
            <div class="db-alert db-alert-success mb-3">Thanks: your answer on <strong>{{ $answered }}</strong> is waiting for a moderator.</div>
        @endif
        @if ($counted)
            <div class="db-alert db-alert-success mb-3">Recorded: your answer on <strong>{{ $counted }}</strong> is now its decision.</div>
        @endif
        @if ($answerMode && $myAnswer)
            <div class="db-alert db-alert-info mb-3">
                Your answer: <strong>{{ $vl[$myAnswer['verb']] ?? $myAnswer['verb'] }}</strong>@if (($myAnswer['value'] ?? null) !== null) &rarr; {{ $myAnswer['value'] }}@endif
                ({{ $myAnswer['status'] === 'pending' ? 'waiting for a moderator' : $myAnswer['status'] }}).
                Answering again replaces it.
            </div>
        @endif

        {{-- ⚠ An already-settled item is shown, never hidden — but it says WHICH
             kind of settled, because "the project already published this" and
             "I answered this a minute ago" are different things to a reviewer. --}}
        @if ($inSeed)
            <div class="db-alert db-alert-info mb-3">
                Already published before this tool existed. Deciding again here will not change
                what is published &mdash; ask a maintainer if it is wrong.
            </div>
        @elseif ($decision)
            <div class="db-alert db-alert-success mb-3">
                <span>Decided: <strong>{{ $decisionLabel }}</strong>, by {{ $decision['actor'] }}.
                {{ count($history) > 1 ? 'Deciding again replaces it; earlier decisions are kept in the history below.' : 'Deciding again replaces it.' }}</span>
            </div>
        @endif

        @if ($isAnswers && count($records) > 0)
            @include('review.partials.answers-table', ['records' => $records, 'recordsLabel' => $isCheck ? 'Spot check of a trusted answer' : $recordsLabel, 'recordsNote' => $recordsNote, 'qname' => $qname, 'item' => $item, 'nextId' => $nextId])
        @endif

        {{-- ── What is being judged, full width ──────────────────────────── --}}
        @if ($isPair)
            {{-- ⚠⚠ A MATCH QUEUE ASKS "IS A THE SAME AS B", SO A AND B CARRY THE
                 SAME WEIGHT: two equal cards, the queue's own question between. --}}
            <div class="row g-3 align-items-stretch mb-2">
                <div class="col-md-5">
                    <div class="db-card h-100"><div class="db-card-body">
                        <div class="db-eyebrow mb-1">{{ $pair[0] }}</div>
                        <h2 class="mb-0" style="font-size: var(--db-text-lg); font-weight: var(--db-weight-semibold); overflow-wrap: break-word;">{{ $item['subject'] }}</h2>
                    </div></div>
                </div>
                <div class="col-md-2 d-flex align-items-center justify-content-center">
                    <span class="db-text-muted" style="font-size: var(--db-text-sm);">{{ $pairQuestion }}</span>
                </div>
                <div class="col-md-5">
                    <div class="db-card h-100"><div class="db-card-body">
                        <div class="db-eyebrow mb-1">{{ $pair[1] }}</div>
                        <h2 class="mb-0" style="font-size: var(--db-text-lg); font-weight: var(--db-weight-semibold); overflow-wrap: break-word;">{{ $item['proposal'] ?? '' }}</h2>
                    </div></div>
                </div>
            </div>
            <div class="mb-4"><span class="db-badge {{ $confClass }}">{{ $conf }} confidence</span></div>
        @else
            <div class="d-flex align-items-center gap-3 flex-wrap mb-4">
                <h2 class="mb-0" style="font-size: var(--db-text-3xl); overflow-wrap: anywhere;">{{ $item['subject'] }}</h2>
                <div class="d-flex gap-2">
                    @if (($item['proposal'] ?? '') !== '')
                        <span class="db-badge db-badge-navy">{{ $item['proposal'] }}</span>
                    @endif
                    <span class="db-badge {{ $confClass }}">{{ $conf }} confidence</span>
                </div>
            </div>
        @endif

        {{-- Three areas (databook-components.css, .db-review-grid): on a phone the
             decision comes first, then the evidence, then links and what happens
             next; on a laptop the evidence is on the left, the rest on the right. --}}
        <div class="db-review-grid">
            <div class="db-review-evidence">
                @if (!empty($item['why']))
                    <div style="border-left: 3px solid var(--db-navy-100); padding-left: var(--db-space-2);" class="mb-4">
                        <div class="db-eyebrow mb-1">Why it was suggested</div>
                        <p class="mb-0">{{ $item['why'] }}</p>
                    </div>
                @endif

                @if ($tiles)
                    <div class="db-stat-grid mb-3">
                        @foreach ($tiles as $s)
                            <div class="db-stat">
                                <div class="db-stat-label">{{ $s['label'] }}</div>
                                <div class="db-stat-value">{{ $s['value'] }}</div>
                            </div>
                        @endforeach
                    </div>
                @endif
                @if ($facts)
                    <dl class="db-card mb-4" style="padding: var(--db-space-2) var(--db-space-3); display: grid; grid-template-columns: minmax(8rem, max-content) 1fr; column-gap: var(--db-space-3); row-gap: var(--db-space-1);">
                        @foreach ($facts as $f)
                            <dt class="text-muted" style="font-size: var(--db-text-2xs); font-weight: var(--db-weight-semibold); text-transform: uppercase; letter-spacing: var(--db-tracking-caps); padding-top: 2px;">{{ $f['label'] }}</dt>
                            <dd class="mb-0" style="overflow-wrap: anywhere;">
                                @if ($f['href'])
                                    <a href="{{ $f['href'] }}" target="_blank" rel="noopener noreferrer">{{ $f['value'] }}</a>
                                @else
                                    {{ $f['value'] }}
                                @endif
                            </dd>
                        @endforeach
                    </dl>
                @endif

                @if (count($records) > 0 && !$isAnswers)
                    <h3 class="db-eyebrow mb-2">{{ $recordsLabel }}</h3>
                    <div class="db-table-wrap">
                        <table class="table db-table">
                            <thead>
                                <tr>
                                    {{-- ⚠ Columns come from the QUEUE, not from this view. --}}
                                    @foreach ($cols as $c)
                                        <th @if (($c[2] ?? 'left') === 'right') class="text-end" @endif>{{ $c[1] }}</th>
                                    @endforeach
                                </tr>
                            </thead>
                            <tbody>
                            @foreach ($records as $r)
                                <tr>
                                    @foreach ($cols as $c)
                                        @php
                                            $key   = $c[0];
                                            $align = ($c[2] ?? 'left') === 'right' ? 'text-end' : '';
                                            $val   = $r[$key] ?? '';
                                            $isAmt = ($key === 'amount');
                                            // ⚠⚠ A CEILING IS NOT SPEND (#261/#294/#301): labelled,
                                            // never silently summed into a column of amounts.
                                            $ceiling = !empty($r['is_ceiling']);
                                            $amtTxt = $isAmt && $val !== ''
                                                ? '$' . number_format((float)$val)
                                                : $val;
                                        @endphp
                                        <td class="{{ $align }}" style="{{ $isAmt ? 'font-variant-numeric: tabular-nums;' : '' }}">
                                            @if ($key === 'title' && !empty($r['href']))
                                                <a href="{{ $r['href'] }}" target="_blank" rel="noopener">{{ $val }}</a>
                                            @elseif ($isAmt && $ceiling)
                                                {{ $amtTxt }}
                                                <span class="db-badge db-badge-warning">registered amount</span>
                                            @else
                                                {{ $amtTxt }}
                                            @endif
                                        </td>
                                    @endforeach
                                </tr>
                            @endforeach
                            </tbody>
                        </table>
                    </div>
                    @if ($recordsNote !== '')
                        <p class="text-muted mt-2" style="font-size: var(--db-text-2xs);">{{ $recordsNote }}</p>
                    @endif
                @endif

                @if (count($history) > 1)
                    {{-- Earlier decisions, never overwritten: history[0] is the current one. --}}
                    <details class="mt-4">
                        <summary class="db-eyebrow">Decision history ({{ count($history) }})</summary>
                        <table class="db-table mt-2">
                            <thead><tr><th>When</th><th>Decision</th><th>By</th><th>Note</th></tr></thead>
                            <tbody>
                            @foreach ($history as $h)
                                <tr>
                                    <td>{{ str_replace('T', ' ', substr($h['decided_at'] ?? '', 0, 16)) }} UTC</td>
                                    <td><strong>{{ $vl[$h['verb']] ?? $h['verb'] }}</strong>@if (($h['value'] ?? null) !== null) &rarr; {{ $h['value'] }}@endif</td>
                                    <td>{{ $h['actor'] }}</td>
                                    <td>{{ $h['note'] }}</td>
                                </tr>
                            @endforeach
                            </tbody>
                        </table>
                    </details>
                @endif
            </div>

            <div class="db-review-decide">
            @if ($answerMode)
                <div class="db-card">
                    <div class="db-card-body">
                        <h2 class="db-eyebrow mb-3">Your answer</h2>
                        <form method="POST" action="{{ route('review.answer', [$qname, $item['item_id']]) }}">
                            @csrf
                            <input type="hidden" name="next" value="{{ $nextId }}">
                            <input type="hidden" name="proposal_sig" value="{{ $item['proposal_sig'] ?? '' }}">
                            @if ($canAmend && count($kinds) > 0)
                                <label class="form-label" for="amend-value" style="{{ $fieldLabel }}">{{ $amendLabel }}</label>
                                <select name="value" id="amend-value" class="form-select mb-3">
                                    @foreach ($kinds as $k)
                                        <option value="{{ $k }}" @if ($amendCurrent === $k) selected @endif>{{ $k }}</option>
                                    @endforeach
                                </select>
                            @endif
                            @if ($canAmend && count($amendText) > 0)
                                <label class="form-label" for="amend-text" style="{{ $fieldLabel }}">{{ $amendLabel }}</label>
                                <input type="text" name="value_text" id="amend-text" class="form-control mb-1"
                                    maxlength="360" autocomplete="off" placeholder="{{ $amendText['placeholder'] ?? '' }}">
                                @if (($amendText['hint'] ?? '') !== '')
                                    <p class="text-muted small mb-3">{{ $amendText['hint'] }}</p>
                                @endif
                            @endif
                            <label class="form-label" for="answer-note" style="{{ $fieldLabel }}">Note</label>
                            <textarea name="note" id="answer-note" class="form-control mb-3" rows="3"
                                placeholder="What you checked, so a moderator can follow it"></textarea>
                            <label class="form-label" for="answer-source" style="{{ $fieldLabel }}">Source (optional)</label>
                            <input type="url" name="source_url" id="answer-source" class="form-control mb-3" placeholder="https://">
                            @include('review.partials.verb-buttons', ['verbs' => $verbs, 'vl' => $vl, 'canAmend' => $canAmend,
                                'current' => $myAnswer['verb'] ?? null, 'skipAccept' => false])
                        </form>
                    </div>
                </div>
            @elseif ($isCheck)
                <div class="db-card">
                    <div class="db-card-body">
                        <h2 class="db-eyebrow mb-2">Overturn it</h2>
                        <p style="font-size: var(--db-text-2xs);">
                            The answer already counts. To correct it, decide the item yourself on its own
                            queue: that records the right decision and marks this check failed.
                        </p>
                        <a class="db-btn db-btn-outline" href="{{ route('review.item', [$checkRow['of_queue'] ?? '', $checkRow['of_item'] ?? '']) }}">Decide it on {{ $checkRow['of_queue'] ?? '' }} &rarr;</a>
                    </div>
                </div>
            @else
                @include('review.partials.decision-card', ['isAnswers' => $isAnswers, 'qname' => $qname, 'item' => $item,
                    'nextId' => $nextId, 'canAmend' => $canAmend, 'amendLabel' => $amendLabel, 'kinds' => $kinds,
                    'amendText' => $amendText,
                    'pickOptions' => $pickOptions, 'pickCurrent' => $pickCurrent,
                    'pickCandidates' => $pickCandidates, 'pickAll' => $pickAll,
                    'amendCurrent' => $amendCurrent, 'fieldLabel' => $fieldLabel, 'verbs' => $verbs, 'vl' => $vl,
                    'decisionVerb' => $decisionVerb])
            @endif
            </div>

            <div class="db-review-extras">
            @if ($answerMode)
                <div class="db-card" style="background: var(--db-bg-band);">
                    <div class="db-card-body">
                        <h2 class="db-eyebrow mb-2">What happens next</h2>
                        @if ($trusted)
                        <p class="mb-0" style="font-size: var(--db-text-2xs);">
                            You are trusted for this queue, so your answer becomes this item&rsquo;s decision
                            straight away, credited to you. About 1 in 10 trusted answers is spot-checked by a
                            moderator.
                        </p>
                        @else
                        <p class="mb-0" style="font-size: var(--db-text-2xs);">
                            A moderator checks your answer. If it is accepted it becomes this item&rsquo;s
                            decision, credited to you; other volunteers&rsquo; answers are shown side by side.
                        </p>
                        @endif
                    </div>
                </div>
            @elseif (!$isCheck)
                @if (!$isAnswers)
                <div class="db-card">
                    <div class="db-card-body">
                        <h2 class="db-eyebrow mb-1">Related links</h2>
                        {{-- ⚠ "Related links", not "Citations": most links are leads.
                             Only the flagged ones are published as sources. --}}
                        <p class="text-muted mb-3" style="font-size: var(--db-text-2xs);">
                            Anything worth keeping against this item. Mark the ones you stand behind
                            as sources and they are published with the decision; the rest stay here as research.
                        </p>

                        @foreach ($links as $l)
                            @php
                                // ⚠ The URL was scheme-checked server-side before storage:
                                // Blade escaping alone does NOT make a javascript: href safe.
                                $lnote  = trim((string)($l['note'] ?? ''));
                                $isSrc  = !empty($l['is_source']);
                                $flagTo = $isSrc ? '0' : '1';
                                $flagLabel = $isSrc ? 'Unflag' : 'Use as source';
                            @endphp
                            <div class="mb-3 pb-3" style="border-bottom: 1px solid var(--db-gray-200);">
                                <div class="d-flex align-items-start gap-2">
                                    @if ($isSrc)
                                        <span class="db-badge db-badge-success">source</span>
                                    @endif
                                    <a href="{{ $l['url'] }}" target="_blank" rel="noopener noreferrer"
                                       style="font-size: var(--db-text-2xs); word-break: break-all;">{{ $l['url'] }}</a>
                                </div>
                                @if ($lnote !== '')
                                    <div style="font-size: var(--db-text-2xs); color: var(--db-text);" class="mt-1">{{ $lnote }}</div>
                                @endif
                                <div class="d-flex justify-content-between align-items-center mt-1">
                                    <span class="text-muted" style="font-size: var(--db-text-3xs);">{{ $l['actor'] ?? '' }}</span>
                                    <div class="d-flex gap-1">
                                        <form method="POST" action="{{ route('review.linksource', [$qname, $item['item_id'], $l['id']]) }}">
                                            @csrf
                                            <input type="hidden" name="is_source" value="{{ $flagTo }}">
                                            <button type="submit" class="db-btn db-btn-ghost db-btn-sm">{{ $flagLabel }}</button>
                                        </form>
                                        <form method="POST" action="{{ route('review.unlink', [$qname, $item['item_id'], $l['id']]) }}">
                                            @csrf
                                            <button type="submit" class="db-btn db-btn-ghost db-btn-sm">Remove</button>
                                        </form>
                                    </div>
                                </div>
                            </div>
                        @endforeach

                        {{-- ⚠ A separate form from the decision, deliberately: a link is
                             research and accumulates BEFORE an answer. --}}
                        <form method="POST" action="{{ route('review.link', [$qname, $item['item_id']]) }}">
                            @csrf
                            <label class="visually-hidden" for="link-url">Link address</label>
                            <input type="url" name="url" id="link-url" class="form-control mb-2"
                                   placeholder="https://" required>
                            <label class="visually-hidden" for="link-note">What this link shows</label>
                            <input type="text" name="note" id="link-note" class="form-control mb-2"
                                   placeholder="What this link shows">
                            <div class="d-flex justify-content-between align-items-center">
                                <label style="font-size: var(--db-text-2xs); color: var(--db-text-muted);">
                                    <input type="checkbox" name="is_source" value="1"> use as source
                                </label>
                                <button type="submit" class="db-btn db-btn-outline db-btn-sm">Add link</button>
                            </div>
                        </form>

                        @if ($sourceCount > 0)
                            <p class="text-muted mt-3 mb-0" style="font-size: var(--db-text-3xs);">
                                {{ $sourceCount }} of {{ count($links) }} will be published as sources with the decision.
                            </p>
                        @endif
                    </div>
                </div>
                @endif

                <div class="db-card" style="background: var(--db-bg-band);">
                    <div class="db-card-body">
                        <h2 class="db-eyebrow mb-2">What happens next</h2>
                        @if ($isAnswers)
                        <p class="mb-0" style="font-size: var(--db-text-2xs);">
                            Accepting an answer records it as the decision on its own queue, credited to the
                            volunteer, and moderated by <strong>{{ $editor ? $editor : 'you' }}</strong>. It is published
                            with that queue&rsquo;s other decisions, after a maintainer reviews them.
                        </p>
                        @else
                        <p class="mb-0" style="font-size: var(--db-text-2xs);">
                            Your decision is recorded now, credited to <strong>{{ $editor ? $editor : 'you' }}</strong>.
                            Decisions reach the public site after a maintainer reviews and publishes them.
                        </p>
                        <details class="mt-2">
                            <summary class="text-muted" style="font-size: var(--db-text-3xs);">For maintainers</summary>
                            <p class="text-muted mb-0 mt-1" style="font-size: var(--db-text-3xs);">
                                Exported to <span style="font-family: var(--db-font-mono);">{{ $queue['seed'] ?? '' }}</span>
                                through a pull request.
                            </p>
                        </details>
                        @endif
                    </div>
                </div>
            @endif
            </div>
        </div>

</x-db.workspace>
@endsection
