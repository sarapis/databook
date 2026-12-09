@extends('layout')

@section('head')
<style>
    /* Digital Services Analysis: Overview - page glue over the db-* design system.
       ⚠ This block is emitted by @yield('head'), which the layout renders BEFORE
       the stylesheet links, so an equal-specificity rule here LOSES to
       databook-components.css. Every selector below is a name that file does not
       carry, which is why they take effect at all. */
    .ds-scope-note summary { cursor: pointer; }

    /* ⚠ THE COMPOSITION BAR'S CSS WAS DELETED WITH ITS MARKUP (2026-09-16).
       `.ds-bar`, `.ds-seg-*`, `.ds-legend`, `.ds-sib`, `.ds-cta` and `.ds-chip`
       styled the stacked bar and the numbered lens cards, both of which the
       band redesign replaced. Verified dead in BOTH directions before removal —
       nothing in the views, the partials or the JS emits them. Dead CSS that
       still reads as live is worse than duplicated CSS, because the next reader
       believes it. */

    /* Band, ranked-list, legend and chart-note rules: see the ds-styles partial,
       which the Contracts page shares. */
    /* A tile label that is also a way in. It keeps the label's own colour and
       weight — a blue link inside a stat label reads as body copy dropped into
       a figure — and shows its nature on hover and focus. */
    .ds-tile-link { color: inherit; text-decoration: none; }
    /* Home's opening: question and intro left, tiles right at >= 1200px (owner, 2026-10-13).
       Two-class selectors, so they hold against databook-components.css, which loads after. */
    .ds-home-hero .ds-home-tiles .db-stat-grid { margin: var(--db-space-3) 0 var(--db-space-4); }
    @media (min-width: 1200px) {
        .ds-home-hero { display: grid; grid-template-columns: minmax(0, 1fr) minmax(300px, 380px);
                        gap: var(--db-space-5); align-items: start; margin-bottom: var(--db-space-4); }
        .ds-home-hero .ds-home-tiles .db-stat-grid { grid-template-columns: 1fr; margin: 0; }
    }
    .ds-tile-link:hover, .ds-tile-link:focus { text-decoration: underline; }

</style>
@include('procurement.partials.ds-styles')
@endsection

@section('menubar')
@include('sub.menubar')
@endsection

@section('content')
@php
    $comp        = $composition ?? [];
    $segments    = $comp['segments'] ?? [];
    $bar         = $comp['bar'] ?? [];
    $compTotals  = $comp['totals'] ?? [];
    $segSel      = $contracts['segment'] ?? '';
    $segSelSlug  = $contracts['segment_slug'] ?? '';
    // The licence segment's own function mix, carried on its segment row.
    $licSeg      = null;
    foreach ($segments as $s) { if (!empty($s['functions'])) { $licSeg = $s; } }
    // Precomputed so no conditional phrase is glued to a directive: a Blade
    // directive touching a word character is not compiled at all and the page 500s.
    $barFloorPct = ($compTotals['bar_floor_share'] ?? 0.01) * 100;
@endphp

{{-- The storyboard that opened this page is its own page since 2026-10-12, the site's
     "Story" (procurement.digital-reform-story, the same view data): Home leads with the
     project's question and goes straight to the figures. --}}
<div class="inner_container">
    <div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">

        {{-- No "Digital Services" eyebrow: the site's band names the project right above. --}}
        {{-- The opening (owner, 2026-10-13): at 1200px and wider the question and its intro on the
             left, the headline tiles stacked on the right, so the top of the page is used. Narrower,
             one column in this order. --}}
        <div class="ds-home-hero">
            <div class="ds-home-intro">
                <h1 class="ds-home-question">What does the City actually get when it buys technology?</h1>
                @include('project-site._citing')
                {{-- ⚠ THE SECTION'S FRAMING, owner 2026-09-16, near-verbatim. Plainer and
                     more first-person than the copy it replaces: it names WHERE the data
                     comes from and admits the limits of the method in the same breath,
                     which is the register the rest of the section should follow. --}}
                <p class="db-page-lead">
                    New York City spends huge amounts of time and money on technologies for its various
                    agencies. By combining disparate datasets from
                    <a href="https://opendata.cityofnewyork.us/" target="_blank" rel="noopener">NYC Open Data</a>,
                    the Mayor's Office of Contract Services and
                    <a href="https://www.checkbooknyc.com/" target="_blank" rel="noopener">CheckbookNYC</a>,
                    some insider knowledge and some AI analysis, we're doing our best to better
                    understand the city's technology ecosystem.
                </p>
                <p class="mb-3">
                    <x-db.button :href="route('research.digital-reform.story')"><i class="bi bi-book me-1" aria-hidden="true"></i>Read the story</x-db.button>
                    <span class="ps-muted ms-2">Ten short sections: what the City buys, what its records leave out, and where it has leverage.</span>
                </p>
                @include('sub.analysis-tag')
                @include('sub.registered-amount-note')
            </div>
            <div class="ds-home-tiles">
                {{-- Headline tiles. ⚠ Each carries its active/ended split, because the totals
                     are all-time and a bare figure reads as current exposure: measured, most
                     of these contracts have already ended. --}}
                <div class="db-stat-grid">
                    <div class="db-stat">
                        <div class="db-stat-label"><a href="{{ route('research.digital-reform.contracts') }}" class="ds-tile-link">Technology contracts</a></div>
                        <div class="db-stat-value">{{ number_format($stats['count'] ?? 0) }}</div>
                        <div class="db-stat-sub">
                            {{ number_format($stats['active_count'] ?? 0) }} not known to have ended &middot;
                            {{ number_format($stats['ended_count'] ?? 0) }} ended
                            @if(($stats['no_figure_count'] ?? 0) > 0)
                            &middot; {{ number_format($stats['no_figure_count']) }} with no registered figure yet
                            @endif
                        </div>
                    </div>
                    {{-- ⚠⚠ COMMITTED MONEY, NOT THE BLENDED TOTAL — owner decision 2026-09-15.
                         This read "Total value, all time" over `total`, which sums master-agreement
                         CEILINGS into money the City has agreed to pay, while the by-start-year
                         chart below states in its own copy that ceilings are "not money committed,
                         so it is not in these bars". One sum, two claims, one page — #294.
                         ⚠ The CONTRACT COUNT beside it still includes masters, deliberately: #261
                         settled that masters stay in the queue and only the SUMMING stops.
                         ⚠ The running/ended split is COMMITTED-SCOPED, not the all-contracts one —
                         a headline over one population with a sub-line over another is
                         /procurement's "no two of the four tiles shared a denominator". --}}
                    <div class="db-stat is-accent">
                        <div class="db-stat-label">Committed value, all time</div>
                        <div class="db-stat-value">${{ number_format(($stats['committed_total'] ?? 0) / 1000000, 0) }}M</div>
                        <div class="db-stat-sub">
                            ${{ number_format(($stats['committed_active_total'] ?? 0) / 1000000, 0) }}M still running &middot;
                            ${{ number_format(($stats['committed_ended_total'] ?? 0) / 1000000, 0) }}M ended
                        </div>
                    </div>
                    <div class="db-stat">
                        <div class="db-stat-label"><a href="{{ route('research.digital-reform.vendors') }}" class="ds-tile-link">Vendors</a></div>
                        <div class="db-stat-value">{{ number_format($stats['vendor_count'] ?? 0) }}</div>
                        <div class="db-stat-sub">Hold at least one contract classified as technology</div>
                    </div>
                </div>
            </div>
        </div>
        @include('sub.digital-scope-note', ['scope' => $scope ?? []])

        {{-- ============ SECTION SEARCH (Phase 6). Scoped to this section: the
             site-wide box returns notices, people and schools, none of which this
             section is about. ============ --}}
        <div class="db-search mb-4" style="position: relative; max-width: 640px;">
            <i class="bi bi-search"></i>
            <input type="search" id="dsSearch" autocomplete="off"
                   placeholder="Search products, vendors, agencies and contracts&hellip;"
                   aria-label="Search the Digital Services section"
                   aria-controls="dsSearchResults" role="combobox" aria-expanded="false">
            <div id="dsSearchResults" role="listbox"
                 style="display:none; position:absolute; z-index:40; left:0; right:0; top:100%;
                        background:var(--db-bg); border:1px solid var(--db-border);
                        border-radius:var(--db-radius-sm); box-shadow:var(--db-shadow-md);
                        max-height:420px; overflow-y:auto;"></div>
        </div>


        {{-- ⚠⚠ THE CEILING DISCLOSURE, AND IT SITS OUTSIDE `.db-stat-grid` ON
             PURPOSE. A <p> inside that grid becomes a GRID ITEM: #400 measured
             exactly that at 186x110px against 1376x21 for the same sentence
             placed outside. Same reason `schoolStatsNote` lives outside its grid.
             ⚠ And this exists because the page CONTRADICTED ITSELF: the
             by-start-year chart below states that master ceilings are "headroom
             ... not money committed, so it is not in these bars", while the tile
             above summed that same money into "Total value". Measured
             2026-09-15 while reviewing the Staffing/consulting segment, whose
             largest cluster is DoITT's SI panel — thirteen contracts at exactly
             $50.00M apiece, every one of them a per-vendor cap.
             ⚠ The two figures are shown SEPARATELY and never added, which is the
             #261/#294 rule; the headline stays `total` so no published figure
             moves without the owner deciding it should. --}}
        @php
            $stCeil = (float) ($stats['ceiling_total'] ?? 0);
            $stComm = (float) ($stats['committed_total'] ?? 0);
            $stMast = (int) ($stats['master_count'] ?? 0);
        @endphp
        @if($stCeil > 0)
        <p class="text-muted mb-4" style="font-size: var(--db-text-2xs);" id="ceilingNote">
            <strong>That counts the {{ number_format(($stats['count'] ?? 0) - $stMast) }}
            ordinary contracts only.</strong>
            A further <strong>${{ number_format($stCeil / 1000000, 0) }}M</strong> is the registered amount on
            {{ number_format($stMast) }} master agreements in PASSPort &mdash; amounts registered for agencies to order against,
            drawn down under other contract ids, so it is not money the City has agreed to pay.
            Those agreements are still counted in the contract total beside it. The two figures
            answer different questions and are not added anywhere on this page.
            <a href="{{ route('research.digital-reform.agreements') }}">See the agreements</a>.
        </p>
        @endif

        {{-- ============ THE COMPOSITION: this page's argument ============ --}}

        {{-- ============================================================
             ONE BAND PER SUBMENU ITEM (owner, 2026-09-16). Each band says what
             its page answers, shows a few figures drawn from THAT PAGE'S OWN
             endpoint, and links in.

             ⚠⚠ THE OVERVIEW STILL COMPUTES NOTHING. Every figure below is a key
             the linked page serves; the only thing done here is the
             presentational fold to five slices plus a NAMED remainder
             (ProcurementController::_slices). Two independent computations of
             one number is what produced the 243-vs-242 and 1,195-vs-690 defects
             this section has already paid for.
             ============================================================ --}}
        @php
            // ⚠ ONE formatter for every figure in these bands, byte-identical to
            // the Products page's own, so a number formatted here reads exactly
            // as it does on the page it links to.
            $fmtM = \App\Custom\Money::short(...);
            $pb = $prodBlocks ?? null;
        @endphp

        {{-- ============ 1. CONTRACTS ============ --}}
        <section class="ds-band" id="s-contracts" aria-labelledby="s-contracts-h">
            <div class="ds-band-head">
                <div>
                    <h2 id="s-contracts-h" class="ds-band-title">Contracts</h2>
                    <p class="ds-band-lead">
                        Every technology contract we can identify &mdash; which agency signed it,
                        what kind of thing it buys, and when the money was committed.
                        {{-- ⚠ THE RENEWAL FIGURE SURVIVED THE REDESIGN. It was the whole
                             point of the lens card these bands replaced, and it is the one
                             number on this page a reader can act on. Served by the
                             Contracts page's own summary, never recomputed. --}}
                        {{-- ⚠ The count and the money are ONE set (audit H7): committed
                             contracts and their committed money. The count used to
                             include 71 master agreements the money left out. --}}
                        @php $expSum = \App\Custom\CommittedCount::split($expiring['summary'] ?? []); @endphp
                        @if($expSum)
                            <strong>{{ number_format($expSum['count']) }}</strong>
                            of them ({{ $fmtM($expSum['committed']) }} committed) expire before 2030{{ $expSum['masters'] > 0 ? ', as do ' . number_format($expSum['masters']) . ' master ' . ($expSum['masters'] === 1 ? 'agreement' : 'agreements') : '' }}.
                        @endif
                    </p>
                </div>
                <a href="{{ route('research.digital-reform.contracts') }}" class="db-btn db-btn-primary ds-band-cta">
                    All contracts <i class="bi bi-arrow-right"></i>
                </a>
            </div>
            @include('procurement.partials.contracts-book')
        </section>

        {{-- ============ 2. PRODUCTS ============ --}}
        <section class="ds-band" id="s-products" aria-labelledby="s-products-h">
            <div class="ds-band-head">
                <div>
                    <h2 id="s-products-h" class="ds-band-title">Products</h2>
                    <p class="ds-band-lead">
                        The software and subscriptions underneath those contracts, grouped into
                        publishers so the same thing bought ten times reads as one thing.
                    </p>
                </div>
                <a href="{{ route('research.digital-reform.products') }}" class="db-btn db-btn-primary ds-band-cta">
                    All products <i class="bi bi-arrow-right"></i>
                </a>
            </div>
            @include('procurement.partials.products-book')
        </section>

        {{-- ============ 3. DATA ============ --}}
        <section class="ds-band" id="s-data" aria-labelledby="s-data-h">
            <div class="ds-band-head">
                <div>
                    <h2 id="s-data-h" class="ds-band-title">Data</h2>
                    <p class="ds-band-lead">
                        What the City buys <em>as</em> data &mdash; somebody else's imagery, records or
                        content, rented by subscription.
                    </p>
                </div>
                <a href="{{ route('research.digital-reform.data') }}" class="db-btn db-btn-primary ds-band-cta">
                    The data lens <i class="bi bi-arrow-right"></i>
                </a>
            </div>
            @include('procurement.partials.data-book')
        </section>

        {{-- ============ 4. AGREEMENTS ============ --}}
        <section class="ds-band" id="s-agreements" aria-labelledby="s-agreements-h">
            <div class="ds-band-head">
                <div>
                    <h2 id="s-agreements-h" class="ds-band-title">Master agreements</h2>
                    <p class="ds-band-lead">
                        Citywide agreements agencies buy against. Each figure is a
                        <strong>registered amount</strong> &mdash; not money committed &mdash; so it is
                        never added to the totals above.
                    </p>
                </div>
                <a href="{{ route('research.digital-reform.agreements') }}" class="db-btn db-btn-primary ds-band-cta">
                    All agreements <i class="bi bi-arrow-right"></i>
                </a>
            </div>
            @include('procurement.partials.agreements-book')
        </section>

        {{-- ============ 5. VENDORS ============ --}}
        <section class="ds-band" id="s-vendors" aria-labelledby="s-vendors-h">
            <div class="ds-band-head">
                <div>
                    <h2 id="s-vendors-h" class="ds-band-title">Vendors</h2>
                    <p class="ds-band-lead">
                        Who the City buys technology from, ranked by what it has been awarded.
                    </p>
                </div>
                <a href="{{ route('research.digital-reform.vendors') }}" class="db-btn db-btn-primary ds-band-cta">
                    All vendors <i class="bi bi-arrow-right"></i>
                </a>
            </div>
            @include('procurement.partials.vendors-book')
        </section>

        {{-- The research and methodology note, with its credit to nyc-tech-spending, is in
             the site's About page since 2026-10-12 (one place for how the analysis works). --}}

    </div> <!-- /.container -->
</div> <!-- /.inner_container -->

@include('sub.chartjs')
<script>
document.addEventListener('DOMContentLoaded', function() {
    DBChart.apply(Chart);
    const currencyFmt = (val) => '$' + val.toLocaleString(undefined, { maximumFractionDigits: 0 });
    const chartData = @json($charts ?? []);

    {{-- ⚠ The start-year chart comes BEFORE the pie factory, as it always did:
         the band's two ovPie() calls in it resolve through function hoisting. --}}
    @include('procurement.partials.contracts-book-js')
    @include('procurement.partials.slice-pies-js')
    @include('procurement.partials.products-book-js')
    @include('procurement.partials.data-book-js')
    @include('procurement.partials.vendors-book-js')

    @include('procurement.partials.agreements-book-js')

    // ⚠ AFTER the pies, so a chart that failed to build cannot leave its legend
    // unpainted while the others are fine — they share one resolver and one pass.
    paintLegends();

    // ---- Section search (Phase 6) --------------------------------------
    // ⚠ EVERY GROUP IS RENDERED, including empty ones, because the API returns
    // them all. "Nothing matched" and "that arm is broken" were byte-identical
    // for eight weeks in the site-wide search (#256); here they are not.
    (function () {
        const box = document.getElementById('dsSearch');
        const out = document.getElementById('dsSearchResults');
        if (!box || !out) { return; }
        let timer = null, lastQ = '';

        const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g,
            (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

        function close() { out.style.display = 'none'; box.setAttribute('aria-expanded', 'false'); }

        function render(data) {
            const groups = (data.groups || []).filter(g => (g.count || 0) > 0);
            if (data.unavailable) {
                out.innerHTML = '<div class="p-3 text-muted small">Search is unavailable right now.</div>';
            } else if (!groups.length) {
                out.innerHTML = '<div class="p-3 text-muted small">No matches in this section for &ldquo;'
                    + esc(data.query) + '&rdquo;.</div>';
            } else {
                out.innerHTML = groups.map(g =>
                    '<div class="px-3 pt-2 pb-1 text-muted" style="font-size:var(--db-text-2xs);'
                    + 'text-transform:uppercase;letter-spacing:.04em;">' + esc(g.label) + '</div>'
                    + g.rows.map(r => {
                        const meta = r.meta ? '<span class="text-muted small"> &middot; ' + esc(r.meta) + '</span>' : '';
                        const body = esc(r.label) + meta;
                        return r.url
                            ? '<a class="d-block px-3 py-1 text-decoration-none" role="option" href="' + esc(r.url) + '">' + body + '</a>'
                            // ⚠ No link: an ambiguous vendor name resolves to more
                            // than one supplier id, so we show it rather than guess.
                            : '<div class="px-3 py-1" role="option">' + body + '</div>';
                    }).join('')
                ).join('');
            }
            out.style.display = 'block';
            box.setAttribute('aria-expanded', 'true');
        }

        box.addEventListener('input', function () {
            const q = box.value.trim();
            if (q === lastQ) { return; }
            lastQ = q;
            clearTimeout(timer);
            if (q.length < 2) { close(); return; }
            timer = setTimeout(function () {
                fetch('{{ route('research.digital-reform.search') }}?q=' + encodeURIComponent(q))
                    .then(r => r.json()).then(render)
                    .catch(() => { out.innerHTML =
                        '<div class="p-3 text-muted small">Search is unavailable right now.</div>';
                        out.style.display = 'block'; });
            }, 200);
        });
        box.addEventListener('keydown', (e) => { if (e.key === 'Escape') { close(); } });
        document.addEventListener('click', (e) => {
            if (!e.target.closest || !e.target.closest('.db-search')) { close(); }
        });
    })();
});
</script>
@endsection
