{{-- One newsroom release (citynews.city_merge's item): its publisher (to the org's News tab), any other newsroom that
     posted it, its kind when not a plain release, the headline to the newsroom's own page, its own summary. The City's
     own words: no provenance mark. Pass `it`; `kindLabels` optional; `summary` false to leave the summary out. --}}
@php
    $orgHref = \App\Custom\NewsPage::orgHref($it['org_id'] ?? null, $it['org_name'] ?? $it['publisher']);
    $kindLabel = ($it['kind'] ?? 'release') !== 'release' ? ($kindLabels[$it['kind']] ?? null) : null;
    $showSummary = $summary ?? true;
@endphp
<article class="db-news-row @if (($it['kind'] ?? '') === 'digest') is-routine @endif" data-grp="{{ $it['group'] }}">
    <div>
        <div class="db-news-meta">
            @if ($orgHref)<a href="{{ $orgHref }}">{{ $it['publisher'] }}</a>@else{{ $it['publisher'] }}@endif
            @if (!empty($it['also']))<span class="db-citynews-also"> · also posted by {{ implode(', ', $it['also']) }}</span>@endif
            @if ($kindLabel)<span class="db-news-kind">{{ \Illuminate\Support\Str::singular($kindLabel) }}</span>@endif
        </div>
        <h3 class="db-news-title"><a href="{{ $it['url'] }}" rel="nofollow">{{ $it['title'] }}</a></h3>
        @if ($showSummary && !empty($it['summary']))<p class="db-news-summary db-citynews-summary">{{ $it['summary'] }}</p>@endif
    </div>
</article>
