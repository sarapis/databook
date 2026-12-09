{{-- ONE project card (/sites, 2026-11-04; the home page's project cards are to be this one).
     <x-db.project-card :slug="$slug" :site="$s" />

     `site` is ProjectsIndex's row: name, tagline, figure, documents, open, updated, members.
     The figure is the project's Home's first one (projectsites.lead_figure: a value a
     document marks, checked by the figures gate when it was published), or, for a project
     whose Home is a page of its own, the figure that page shows (ProjectsIndex::homePageFigure):
     never typed here, and a project with neither has a card without one. Every value renders escaped;
     a figure, count or date the api did not send is left out, never shown as zero. --}}
@props(['slug', 'site'])
@php
    $pcFig = is_array($site['figure'] ?? null) && ($site['figure']['value'] ?? '') !== '' ? $site['figure'] : null;
    $pcMeta = array_filter([
        ($site['documents'] ?? null) !== null ? number_format($site['documents']) . ' ' . \Illuminate\Support\Str::plural('document', $site['documents']) : null,
        ($site['open'] ?? null) !== null ? number_format($site['open']) . ' open ' . \Illuminate\Support\Str::plural('question', $site['open']) : null,
        !empty($site['updated']) ? 'updated ' . \App\Custom\DateText::date($site['updated']) : null,
    ]);
@endphp
<x-db.card hoverable :href="route('project-site', ['project' => $slug])" {{ $attributes->merge(['class' => 'h-100 db-project-card']) }}>
    <x-db.eyebrow>@if (!empty($site['members']))<i class="bi bi-lock" aria-hidden="true"></i> Project · members only @else Project @endif</x-db.eyebrow>
    <div class="db-card-title">{{ $site['name'] }}</div>
    @if (($site['tagline'] ?? '') !== '')<p class="db-project-card-tagline">{{ $site['tagline'] }}</p>@endif
    @if ($pcFig)
        <div class="db-project-card-figure">
            <span class="db-project-card-value">{{ $pcFig['value'] }}{{ $pcFig['suffix'] ?? '' }}</span>
            @if (($pcFig['label'] ?? '') !== '')<span class="db-project-card-label">{{ $pcFig['label'] }}</span>@endif
        </div>
    @endif
    @if ($pcMeta)<p class="db-project-card-meta">{{ implode(' · ', $pcMeta) }}</p>@endif
</x-db.card>
