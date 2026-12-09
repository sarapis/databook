@extends('layout')

@section('head')
<style>
    /* Sources and methods (2026-10-27). Page-specific glue only; the dataset tables are .db-table. */
    .mt-section { margin-top: var(--db-space-5); }
    .mt-section h2 { font-size: var(--db-text-xl); margin-bottom: var(--db-space-2); }
    .mt-section h3 { font-size: var(--db-text-lg); margin-top: var(--db-space-4); margin-bottom: var(--db-space-1); }
    .mt-prose { max-width: 820px; }
    .mt-prose p, .mt-prose li { line-height: 1.6; }
    .mt-muted { color: var(--db-text-muted); font-size: var(--db-text-sm); }
    .mt-old { color: var(--db-warning-fg); }
    .mt-datasets td, .mt-datasets th { vertical-align: top; }
    .mt-datasets td:nth-child(n+2) { white-space: nowrap; }
    /* A phone stacks each dataset: three columns squeezed the dates off the screen (390px). */
    @media (max-width: 575.98px) {
        .mt-datasets thead { display: none; }
        .mt-datasets, .mt-datasets tbody, .mt-datasets tr, .mt-datasets td { display: block; width: 100%; }
        .mt-datasets tr { padding: var(--db-space-1) 0; border-bottom: 1px solid var(--db-border); }
        .mt-datasets td { border: 0; padding: 2px 0; white-space: normal !important; }
        .mt-datasets td:nth-child(2)::before { content: "City last updated: "; color: var(--db-text-muted); }
        .mt-datasets td:nth-child(3)::before { content: "Databook loaded: "; color: var(--db-text-muted); }
        .mt-datasets td:nth-child(2) div, .mt-datasets td:nth-child(2) .mt-muted { display: inline; margin-left: .25em; }
    }
</style>
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
{{-- ⚠ SOURCES AND METHODS (owner, 2026-10-27; the launch on the new design waits for it). The
     words are App\Custom\MethodsCatalog; every date and dataset id below is the registry's or the
     source files', read live (App\Http\Controllers\Methods), so this page types no figure. --}}
@php
    $mtDate = function ($d) {
        if (!$d) return '';
        return \App\Custom\DateText::date($d) ?? '';
    };
    $toc = [['how', 'How Databook works'], ['marks', 'What the marks mean']];
    foreach ($sections as $s) $toc[] = [$s['key'], $s['title']];
    $toc[] = ['corrections', 'Corrections and questions'];
@endphp
<div class="inner_container">
    <div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">

        <div class="db-eyebrow">About</div>
        <h1>Sources and methods</h1>
        <p class="db-page-lead">
            Where each part of Databook gets its data, how often it is refreshed, how we check it, and what the
            City's data cannot tell you. Terms are defined in the <a href="{{ route('glossary') }}">glossary</a>.
        </p>

        <div class="row mt-4">
            <div class="col-md-3">
                <x-db.toc :items="$toc" />
            </div>
            <div class="col-md-9">

        <section class="mt-section mt-prose" id="how">
            <h2>How Databook works</h2>
            <p>Databook republishes data the City of New York already publishes, mostly on
                <a href="https://opendata.cityofnewyork.us" target="_blank" rel="noopener">NYC Open Data</a>, and
                connects records the City publishes separately: an agency's budget with its contracts, a job title with
                the people who hold it, a capital project with the district it is in.</p>
            <h3>Keeping it current</h3>
            <p>Every day Databook asks NYC Open Data when each dataset below last changed, and reloads the ones that
                changed. Sources outside Open Data (PASSPort, Checkbook NYC and a few others) are fetched on their own
                schedules, given for each section. Each table below shows the date the City last updated the data and
                the date Databook last loaded it. An old City date is not a fault in Databook: the City publishes some
                datasets once and does not update them, and the table marks those.</p>
            <h3>Keeping a record of what the City published</h3>
            <p>Each file Databook fetches from the City is fingerprinted (a SHA-256 hash of the exact bytes) and
                archived. Contract and vendor pages show it in a "Where this came from" panel, with the hash and a link
                to the City's original; <a href="{{ route('about.tables') }}">Database tables</a> lists every table's file.</p>
            <h3>What we add</h3>
            <p>Where a page shows something the City did not publish, such as a total, a match between two datasets
                or a classification, it carries a mark saying so (next section). Names are not identifiers: Databook
                groups agencies and vendors by the identity they belong to, not by how a dataset spells them.</p>
        </section>

        <section class="mt-section mt-prose" id="marks">
            <h2>What the marks mean</h2>
            {{-- Icons, not the provenance-mark component: a real AI mark here would make this page one that
                 carries AI content (test_a_page_that_can_render_an_ai_mark_carries_the_page_level_indicator). --}}
            <p>A value straight from the City carries no mark. Anything else carries one of four, each with a panel
                that says where the value came from:</p>
            <ul>
                <li><i class="bi bi-calculator" aria-hidden="true"></i> <strong>Calculated</strong>: worked out by Databook from City data (a sum, a match, a flag). Its panel says how.</li>
                <li><i class="bi bi-stars" aria-hidden="true"></i> <strong>AI</strong>: produced by an AI model and not yet checked by a person. Treat it as a lead, not a finding.</li>
                <li><i class="bi bi-patch-check" aria-hidden="true"></i> <strong>Reviewed</strong>: an AI or calculated value that a Databook reviewer confirmed or corrected.</li>
                <li><i class="bi bi-people" aria-hidden="true"></i> <strong>Volunteer</strong>: contributed by a volunteer and accepted by a reviewer.</li>
            </ul>
            <p>How each mark looks and what its panel shows: <a href="{{ route('maintenance.styleguide.provenance') }}">the provenance guide</a>.</p>
        </section>

        @foreach ($sections as $s)
        <section class="mt-section" id="{{ $s['key'] }}">
            <h2>{{ $s['title'] }}</h2>
            <div class="mt-prose">
                <p>{{ $s['summary'] }} @if (!empty($s['href']))<a href="{{ url($s['href']) }}">Go to {{ $s['title'] }}</a>.@endif</p>
                @if (!empty($s['refresh']))
                    <p><strong>How it is refreshed.</strong> {{ $s['refresh'] }}</p>
                @endif
                @if (!empty($s['method']))
                    <p><strong>How we use it.</strong> {{ $s['method'] }}</p>
                @endif
                @if (!empty($s['gaps']))
                    <p class="mb-1"><strong>What the data cannot tell you.</strong></p>
                    <ul>
                        @foreach ($s['gaps'] as $g)<li>{{ $g }}</li>@endforeach
                    </ul>
                @endif
                @if (!empty($s['more']))
                    <p><a href="{{ url($s['more'][1]) }}">{{ $s['more'][0] }}</a></p>
                @endif
            </div>
            @if ($s['datasets'])
                <div class="table-responsive">
                <table class="db-table mt-datasets mt-2">
                    <caption class="mt-muted">The data this section reads</caption>
                    <thead><tr><th scope="col">Dataset</th><th scope="col">City last updated</th><th scope="col">Databook loaded</th></tr></thead>
                    <tbody>
                    @foreach ($s['datasets'] as $d)
                        <tr>
                            <td>
                                @if ($d['url'])<a href="{{ $d['url'] }}" target="_blank" rel="noopener">{{ $d['name'] }}</a>@else{{ $d['name'] }}@endif
                                <div class="mt-muted">{{ $d['publisher'] }}@if ($d['id']) &middot; <code>{{ $d['id'] }}</code>@endif</div>
                                @if ($d['note'])<div class="mt-muted">{{ $d['note'] }}</div>@endif
                            </td>
                            <td>
                                @if ($d['source_updated'])
                                    <span @class(['mt-old' => $d['old']])>{{ $mtDate($d['source_updated']) }}</span>
                                    @if ($d['old'])<div class="mt-muted mt-old">not updated in over a year</div>@endif
                                @else
                                    <span class="mt-muted">no date given</span>
                                @endif
                            </td>
                            <td>{{ $d['loaded'] ? $mtDate($d['loaded']) : '' }}</td>
                        </tr>
                    @endforeach
                    </tbody>
                </table>
                </div>
            @elseif (!$available)
                <p class="mt-muted">The list of datasets is unavailable right now. <a href="{{ route('about.tables') }}">Database tables</a> has the full list.</p>
            @endif
        </section>
        @endforeach

        <section class="mt-section mt-prose" id="corrections">
            <h2>Corrections and questions</h2>
            <p>If a figure looks wrong, tell us at <a href="mailto:info@wegov.nyc">info@wegov.nyc</a> with the page's
                address. Where we know the City's data is wrong at source, the page says so.</p>
            <p class="mt-muted">For AI tools: <a href="{{ url('/llms.txt') }}">llms.txt</a> describes the site, and
                <a href="{{ route('mcp') }}">Databook's MCP server</a> answers questions from the same data.</p>
        </section>

            </div>
        </div>
    </div>
</div>
@endsection
