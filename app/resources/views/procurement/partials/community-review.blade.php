{{-- The community review of a contract, on its PUBLIC page (docs/RENEWAL-REVIEW-RESEARCH-PLAN.md
     PR 5; owner, 2026-10-07). Needs $community (api /oce/digital-reform/review/{id}/community) and
     $contractId. Only ACCEPTED reviews reach it; totals only from MIN_RATERS people; individual
     reviews only where their author chose to publish. A distribution, never a verdict (Typed
     Standards spec §5.1), with its note. Everything a person wrote renders escaped.
     ⚠ A PUBLIC page: the review page is linked only through RenewalQueue::contractHref. --}}
@php
    $sm = $community['summary'] ?? null;
    $recs = $community['recommendations'] ?? [];
    $rec = $community['record'] ?? null;
    $reviewHref = \App\Custom\RenewalQueue::contractHref($contractId);
    $verify = $rec ? 'https://typedstandards.org/verify?url=' . rawurlencode('https://databook.nyc/typed/bundles/' . $rec['name'] . '.bundle.json') : null;
    $max = $sm ? max(1, max($sm['recommendations'] ?: [0])) : 1;
@endphp
<div id="community-review" class="db-anchor mb-5">
    <div class="d-flex align-items-center flex-wrap mb-3" style="gap: var(--db-space-15);">
        <h4 class="mb-0">Community review</h4>
        <x-db.provenance-mark tier="volunteer" compact label="Databook Users" />
        @if ($reviewHref) <a class="db-btn db-btn-sm db-btn-outline ms-auto" href="{{ $reviewHref }}">Review this contract</a> @endif
    </div>
    <p class="text-muted" style="font-size: var(--db-text-sm);">Agreement among reviewers is not proof, and disagreement is
        not error. These are volunteers' judgments, each resting on evidence they researched. Weigh them yourself.</p>

    @if ($sm)
        <p class="mb-2"><strong>{{ $sm['reviews'] }} reviews</strong> count. What reviewers recommend:</p>
        <dl class="mb-3" style="display: grid; grid-template-columns: minmax(10rem, max-content) 1fr 2.5rem; gap: 4px 12px; align-items: center; max-width: 40rem;">
            @foreach ($recs as $code => $label)
                @php $n = (int) ($sm['recommendations'][$code] ?? 0); @endphp
                <dt style="font-weight: normal;">{{ $label }}</dt>
                <dd class="mb-0" aria-hidden="true"><span style="display:block; height: 10px; border-radius: 3px; background: var(--db-volunteer); width: {{ round(100 * $n / $max) }}%; min-width: {{ $n ? '4px' : '0' }};"></span></dd>
                <dd class="mb-0 text-end">{{ $n }}</dd>
            @endforeach
        </dl>
        <p class="mb-2">Median value for money: <strong>{{ $sm['value_for_money']['median'] }} of 5</strong> &middot;
            median open-source opportunity: <strong>{{ $sm['oss_opportunity']['median'] }} of 5</strong>.</p>
    @else
        <p class="text-muted">Totals appear once {{ $community['min_raters'] ?? 3 }} people's reviews count.</p>
    @endif

    @foreach (($community['published'] ?? []) as $p)
        <div class="border rounded p-2 mb-2">
            <strong>{{ $p['credit'] }}</strong>: {{ $recs[$p['recommendation']] ?? $p['recommendation'] }};
            value for money {{ $p['value_for_money'] }}/5; open-source opportunity {{ $p['oss_opportunity'] }}/5.
            <div class="small">{{ $p['rationale'] }}</div>
            @if (!empty($p['oss_alternative']))
                <div class="small text-muted">Open-source alternative:
                    @if (!empty($p['oss_link'])) <a href="{{ $p['oss_link'] }}" rel="nofollow ugc noopener">{{ $p['oss_alternative'] }}</a>
                    @else {{ $p['oss_alternative'] }} @endif</div>
            @endif
        </div>
    @endforeach

    @if ($verify)
        <p class="small text-muted mb-0"><i class="bi bi-shield-check" aria-hidden="true"></i> Signed summary of
            {{ \App\Custom\DateText::date($rec['signed_at']) }}, computed from the signed reviews it lists. <a href="{{ $verify }}" rel="noopener">Verify it</a>.</p>
    @endif
</div>
