{{-- THE ONE VIEW OF AN AI-CODING ASSESSMENT (docs/OPPORTUNITIES-PLAN.md rulings 1, 2, 5).

     Pass `$assessments`: the payload's `ai_coding` rows (one per unit: a product line of
     a publisher with several, '' = the publisher), and `$publisher`.
     ⚠ Every value here carries its provenance mark, from the row's `tier` (DATA, never
     inferred): 'ai' -> AI (the classifier's proposal, not reviewed), 'curated' ->
     Reviewed. No other view may render an AI-coding value: test_assessment_units.py.

     Optional (the Opportunities pages, plan step 3):
       `compact`    true: one inline line per row (a list's table cell), no heading;
       `points`     the rating's AI-coding points (shown beside the mark);
       `customise`  the entry's "customise an open-source alternative" case
                    ({base, provenance, base_source}), shown under the table. --}}
@php
    $aiRows = $assessments ?? [];
    $verdictWord = ['strong' => 'Strong opportunity', 'possible' => 'Possible opportunity', 'no' => 'Not an opportunity'];
    $verdictBadge = ['strong' => 'db-badge-success', 'possible' => 'db-badge-warning', 'no' => 'db-badge-neutral'];
    $kindWord = ['build-fresh' => 'build it fresh', 'customise-open-source' => 'customise an open-source base'];
@endphp
@if(!empty($compact))
    @forelse($aiRows as $ac)
        @php
            $acTier = ($ac['tier'] ?? 'ai') === 'curated' ? 'reviewed' : 'ai';
            $acV = $ac['verdict'] ?? 'no';
        @endphp
        <span class="db-badge {{ $verdictBadge[$acV] ?? 'db-badge-neutral' }}">{{ $verdictWord[$acV] ?? $acV }}</span>
        <x-db.provenance-mark :tier="$acTier" compact>
            <dl>
                @if($acTier === 'ai')<dt>Model</dt><dd>{{ $ac['model'] ?? '' }}, {{ substr((string) ($ac['assessed_at'] ?? ''), 0, 10) }}</dd>@endif
                <dt>How</dt><dd>{{ $kindWord[$ac['kind'] ?? ''] ?? 'not stated' }}{{ !empty($ac['oss_base']) ? ': ' . $ac['oss_base'] : '' }}</dd>
                <dt>Evidence</dt><dd>{{ $ac['evidence'] ?? '' }}</dd>
            </dl>
        </x-db.provenance-mark>
        @if(isset($points) && $points !== null)
            <span class="small text-muted">({{ \App\Custom\OpportunityPage::points($points) }} of 3.5 rating points)</span>
        @endif
    @empty
        <span class="text-muted small">Not assessed yet</span>
    @endforelse
@elseif(count($aiRows))
<div class="db-table-wrap mb-3" id="section-ai-coding">
    <div class="px-3 pt-3">
        <h2 class="lic-h2">Could a small City team build it with AI coding?</h2>
        @include('sub.analysis-tag', ['tagBody' => 'These assessments are proposed by an AI classifier against the definition below, and stay marked AI until a person confirms or corrects them. Treat them as prompts to investigate, not determinations.'])
        <p class="lic-sub mb-0">
            Well-scoped software (forms, case tracking, dashboards, simple workflows) that a small City
            team could build and maintain with AI coding tools, including by customising a good
            open-source alternative. Platforms and regulated systems of record are not. Each answer is
            marked: <strong>AI</strong> is our classifier's proposal, which a reviewer has not checked;
            <strong>Reviewed</strong> was confirmed or corrected by a person.
        </p>
    </div>
    <table class="db-table">
        <thead><tr><th>Product line</th><th>Assessment</th><th>How</th><th>Scope</th></tr></thead>
        <tbody>
        @foreach($aiRows as $ac)
            @php
                $acTier = ($ac['tier'] ?? 'ai') === 'curated' ? 'reviewed' : 'ai';
                $acV = $ac['verdict'] ?? 'no';
            @endphp
            <tr>
                <td>{{ ($ac['product_line'] ?? '') !== '' ? $ac['product_line'] : ($publisher ?? '') }}</td>
                <td>
                    <span class="db-badge {{ $verdictBadge[$acV] ?? 'db-badge-neutral' }}">{{ $verdictWord[$acV] ?? $acV }}</span>
                    <x-db.provenance-mark :tier="$acTier">
                        <dl>
                            @if($acTier === 'ai')<dt>Model</dt><dd>{{ $ac['model'] ?? '' }}, {{ substr((string) ($ac['assessed_at'] ?? ''), 0, 10) }}</dd>@endif
                            <dt>Evidence</dt><dd>{{ $ac['evidence'] ?? '' }}</dd>
                        </dl>
                    </x-db.provenance-mark>
                </td>
                <td class="lic-sub">
                    {{ $kindWord[$ac['kind'] ?? ''] ?? '' }}@if(!empty($ac['oss_base'])): <strong>{{ $ac['oss_base'] }}</strong>@endif
                </td>
                <td class="lic-sub" style="white-space: normal;">{{ $ac['scope_notes'] ?? '' }}</td>
            </tr>
        @endforeach
        </tbody>
    </table>
    @if(!empty($customise) && !empty($customise['base']))
        @php $cuTier = ($customise['provenance'] ?? 'ai') === 'reviewed' ? 'reviewed' : 'ai'; @endphp
        <p class="lic-sub px-3 pb-3 mb-0">
            <strong>Customise an open-source alternative:</strong> start from <strong>{{ $customise['base'] }}</strong>
            and adapt it to the City's use with AI coding tools
            ({{ ($customise['base_source'] ?? '') === 'assessment' ? 'the base the assessment names' : 'the reviewed open-source candidate for this product' }}).
            <x-db.provenance-mark :tier="$cuTier" />
        </p>
    @endif
</div>
@elseif(!empty($emptyText))
<p class="text-muted">{{ $emptyText }}</p>
@endif
