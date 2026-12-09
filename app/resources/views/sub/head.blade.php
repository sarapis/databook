{{-- The page <head>: every stylesheet, script and font the site loads. ONE copy,
     shared by the public layout (layout.blade.php) and the Workspace's full-width
     shell (layouts/workspace.blade.php), so a script added for one reaches both. --}}
	<meta http-equiv="Content-Type" content="text/html; charset=utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1, shrink-to-fit=no">
	{{-- The ONE canonical (App\Custom\Canonical; no view declares its own). --}}
	<link rel="canonical" href="{{ \App\Custom\Canonical::url($canonicalUrl ?? null) }}">

    <!-- Scripts -->
	{{-- No js/app.js (removed 2026-11-18, #1331): a 2026-02 dev build of lodash and axios, 610 KB
	     unminified (116 KB brotli), loaded synchronously first on every page while nothing in a
	     view or script used either. test_head_assets.py keeps it out. --}}
	{{-- ⚠ jQuery ONCE, pinned, then a DataTables bundle WITHOUT its own jQuery (no `jq-` in
	     the builder path). The site ran jQuery 3.3.1 for years without anyone choosing it:
	     the old bundle (`jq-3.3.1/...`) carried it and replaced the jquery-3.5.1.js loaded
	     before it (measured on databook.nyc, 2026-10-23). 3.3.1 predates 3.5.0's
	     htmlPrefilter fix (CVE-2020-11022/11023). This bundle is byte-identical to the old
	     one's DataTables 1.10.23, Responsive, SearchPanes and Select apart from its build
	     name. jQuery 3.5+ no longer expands a self-closing non-void tag (`<div/>`) in an
	     HTML string: none in views or public/js is followed by more markup (2026-10-23).
	     FrontendLibrariesTest pins all of this. --}}
	<script src="https://code.jquery.com/jquery-3.7.1.min.js" integrity="sha384-1H217gwSVyLSIfaLxHbE7dRb3v4mYCKbpQvzx0cegeju1MVsGrX5xXxAvs/HgeFs" crossorigin="anonymous"></script>
	<script type="text/javascript" src="https://cdn.datatables.net/v/dt/dt-1.10.23/r-2.2.7/sp-1.2.2/sl-1.3.1/datatables.min.js"></script>
	<script src="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/js/bootstrap.bundle.min.js" integrity="sha384-YvpcrYf0tY3lHB60NNkmXc5s9fDVZLESaAA55NDzOxhy9GkcIdslK1eN7N6jIeHz" crossorigin="anonymous"></script>
	{{-- ⚠ filemtime, not a hardcoded version. This was `?v=2`, so an edit to
	     script.js never reached a browser that had already cached it — the file
	     changes, the URL does not, and the fix silently does not ship. Every
	     other first-party asset here already busts on filemtime. --}}
	<script type="text/javascript" src="{{ asset('js/script.js') }}?v={{ filemtime(public_path('js/script.js')) }}"></script>
	<script type="text/javascript" src="{{ asset('js/db-charts.js') }}?v={{ filemtime(public_path('js/db-charts.js')) }}"></script>
	{{-- ⚠ Charts derived from a DataTable's FILTERED rows — one owner, so a
	     chart and the table beside it cannot answer the same question
	     differently. Loaded beside db-charts.js, which it uses for the palette
	     and the money formatter; neither needs Chart.js at load time. --}}
	<script type="text/javascript" src="{{ asset('js/db-table-charts.js') }}?v={{ filemtime(public_path('js/db-table-charts.js')) }}"></script>
	{{-- The Digital Services table standard (10 a page, click-sort, a money sort
	     that understands $1.04B / $587K). Opt in per table with class `db-dt`;
	     inert on every page that uses none. --}}
	<script type="text/javascript" src="{{ asset('js/db-tables.js') }}?v={{ filemtime(public_path('js/db-tables.js')) }}"></script>
	<script type="text/javascript" src="{{ asset('js/db-help.js') }}?v={{ filemtime(public_path('js/db-help.js')) }}"></script>
	{{-- A name or a building's address in normal case (owner, 2026-12-04): the maps' and the address search's ONE
	     rule, the twin of App\Custom\DisplayCase and the api's modules/displaycase.py. Small; no work at load. --}}
	<script type="text/javascript" src="{{ asset('js/db-display-case.js') }}?v={{ filemtime(public_path('js/db-display-case.js')) }}"></script>
	<script type="text/javascript" src="{{ asset('js/db-date.js') }}?v={{ filemtime(public_path('js/db-date.js')) }}"></script>

    <!-- Fonts -->
    <link rel="dns-prefetch" href="//fonts.gstatic.com">
    <link rel="preconnect" href="https://fonts.gstatic.com">
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&family=Public+Sans:wght@200;300;400;500;600;700;800&family=Roboto+Mono:wght@400;500&display=swap" rel="stylesheet">

    <!-- Styles -->
	<link rel="stylesheet" type="text/css" href="https://cdn.datatables.net/v/dt/dt-1.10.23/r-2.2.7/sp-1.2.2/sl-1.3.1/datatables.min.css"/>
	<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" integrity="sha384-QWTKZyjpPEjISv5WaRU9OFeRpok6YctnYmDr5pNlyT2bRjXh0JMhjY6hW+ALEwIH" crossorigin="anonymous">
	
    {{-- The page's <title>, from ONE owner (App\Custom\TabTitle::page, SEO review 2026-12-03):
         "<Entity> · <page type> · Databook NYC". Controllers and views pass only the page part;
         TitleOwnerTest fails on one that types the site's name. A Data page's tab comes from its
         page head (SiteNav::dataTabTitle), whatever its controller passed. --}}
    @php
        // The Workspace layout passes its own, finished form ("Page · Databook", TabTitle::workspace).
        $dbTitle = $dbWorkspaceTitle ?? \App\Custom\TabTitle::page((string) (request()->attributes->get('db.tab_title') ?? $pagetitle ?? ''));
        // The view's own <head> block, read once: the description it declares is the one the share
        // tags repeat, and a controller's metaDescription is printed only when the view has none
        // (two description tags was the old state on every page that had both).
        $dbHeadBlock = trim($__env->yieldContent('head'));
        // An EMPTY one (`content="{{ $snippet }}"` with no snippet: 56 org tabs, the districts) is taken out,
        // so the fallbacks below get their turn instead of a blank tag.
        $dbHeadBlock = (string) preg_replace('/<meta\s+name="description"\s+content="\s*"\s*\/?>/i', '', $dbHeadBlock);
        $dbDesc = preg_match('/<meta\s+name="description"\s+content="([^"]*)"/i', $dbHeadBlock, $dbM)
            ? html_entity_decode($dbM[1], ENT_QUOTES | ENT_HTML5, 'UTF-8') : null;
        if ($dbDesc === null && !empty($metaDescription) && is_string($metaDescription))
            $dbDesc = \Illuminate\Support\Str::limit($metaDescription, 300);
        // The `snippet` many controllers pass for a view that never printed it (the NYCHA tabs).
        if ($dbDesc === null && !empty($snippet) && is_string($snippet))
            $dbDesc = \Illuminate\Support\Str::limit(trim((string) preg_replace('/\s+/u', ' ', $snippet)), 300);
        // A Data page's head description (<x-db.page-head>), when neither the view nor the controller gave one.
        if ($dbDesc === null && is_string($dbPd = request()->attributes->get('db.page_desc')) && $dbPd !== '')
            $dbDesc = \Illuminate\Support\Str::limit($dbPd, 300);
        $dbOwnDesc = $dbDesc !== null && !preg_match('/<meta\s+name="description"/i', $dbHeadBlock);
    @endphp
    @if ($dbOwnDesc)
    <meta name="description" content="{{ $dbDesc }}">
    @endif
    <title>{{ $dbTitle }}</title>
    @if (!isset($dbWorkspaceTitle) && request()->path() === '/')
    {{-- The site's name for search results (Google reads it from the Home page only): titles past
         TabTitle::MAX_BRANDED leave the brand off and rely on it. --}}
    @php
        $dbSiteLd = ['@context' => 'https://schema.org', '@type' => 'WebSite', 'name' => \App\Custom\TabTitle::BRAND,
                     'alternateName' => ['Databook', 'NYC Databook', 'databook.nyc'], 'url' => url('/') . '/'];
    @endphp
    <script type="application/ld+json">@json($dbSiteLd)</script>
    @endif
    {{-- Share cards (Slack, LinkedIn, X, iMessage): the same title, description and canonical address
         as the page, so a shared link and a search result say one thing. --}}
    <meta property="og:site_name" content="{{ \App\Custom\TabTitle::BRAND }}">
    <meta property="og:type" content="website">
    {{-- ONE og:title and og:description per page, from the title and the description above. A
         view that still writes its own in @section('head') keeps it and the default is skipped,
         as for og:image below (review 2026-12-04: the article printed both). --}}
    @if (!preg_match('/property="og:title"/i', $dbHeadBlock))
    <meta property="og:title" content="{{ $dbTitle }}">
    @endif
    <meta property="og:url" content="{{ \App\Custom\Canonical::url($canonicalUrl ?? null) }}">
    {{-- The card (scripts/brand/make-share-card.py) names the SITE; the page's title and
         description travel beside it. ?v= is its mtime, so a redrawn card is fetched again. A page
         that sets its own og:image in @section('head') (an article's cover) keeps it: scrapers take the first. --}}
    @if (!preg_match('/property="og:image"/i', $dbHeadBlock))
    @php $dbCard = asset('brand/share-card.png') . '?v=' . filemtime(public_path('brand/share-card.png')); @endphp
    <meta property="og:image" content="{{ $dbCard }}">
    <meta property="og:image:width" content="1200">
    <meta property="og:image:height" content="630">
    <meta property="og:image:alt" content="Databook NYC: the D-in-a-skyline mark and the address databook.nyc">
    <meta name="twitter:image" content="{{ $dbCard }}">
    @endif
    <meta name="twitter:card" content="summary_large_image">
    <meta name="twitter:title" content="{{ $dbTitle }}">
    @if ($dbDesc !== null && trim($dbDesc) !== '')
    @if (!preg_match('/property="og:description"/i', $dbHeadBlock))
    <meta property="og:description" content="{{ $dbDesc }}">
    @endif
    <meta name="twitter:description" content="{{ $dbDesc }}">
    @endif
    {{-- Databook's icon (owner, 2026-10-17): an orange D (--db-brand) on the header's navy
         (--db-primary), built by scripts/make-favicons.py. DECLARED, not left to /favicon.ico:
         with no declared icon a browser shows whatever it once cached for that page's
         address (a red ghost on /procurement), so every page names its icon. The ?v= is the
         file's mtime, as style.css's, so a changed icon is fetched again. --}}
    <link rel="icon" href="{{ asset('favicon.svg') }}?v={{ filemtime(public_path('favicon.svg')) }}" type="image/svg+xml">
    <link rel="icon" href="{{ asset('favicon.ico') }}?v={{ filemtime(public_path('favicon.ico')) }}" sizes="16x16 32x32 48x48">
    <link rel="apple-touch-icon" href="{{ asset('apple-touch-icon.png') }}?v={{ filemtime(public_path('apple-touch-icon.png')) }}">
	{!! $dbHeadBlock !!}
	
    <link href="{{ asset('css/style.css') }}?v={{ filemtime(public_path('css/style.css')) }}" rel="stylesheet">
    <link href="{{ asset('css/loader.css') }}" rel="stylesheet">
    <link href="{{ asset('css/responsive.css') }}" rel="stylesheet">
    <link href="{{ asset('css/app.css') }}" rel="stylesheet">
	<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.min.css">
	{{-- Databook design system — token + component layer (loads AFTER Bootstrap & style.css so it wins) --}}
	<link href="{{ asset('css/databook-tokens.css') }}?v={{ filemtime(public_path('css/databook-tokens.css')) }}" rel="stylesheet">
	<link href="{{ asset('css/databook-components.css') }}?v={{ filemtime(public_path('css/databook-components.css')) }}" rel="stylesheet">
	<style>
		.bi-tags, .bi-funnel {padding-right: .5rem;}
		.tag-label, .tag-label a {color:#777777; font-weight:600; padding-left:.1em;margin-right:-2px;}
		.tag-label:hover {color:#171717;cursor:pointer;text-decoration:none;}
		.no-underline:hover {text-decoration:none;}
		.tag-label+.tag-label::before {
			padding-right: .2rem;
			color: #6c757d;
			content: ", ";
		}
		.type-label{background: #162E51;border-radius: 4px;color:#fff;padding: 8px 9px;font-weight: normal;font-size: 16px;line-height: 19px;margin-right: 10px;margin-bottom: 10px;}
		[title] {cursor: help;}

	</style>	
	@if ($map ?? null)
		@include('sub.maplibre')
	@endif

	{{-- A page whose address IS a key (a one-click sign-in link, an email's "Not the right person?"
	     link, a takedown key, an invitation, every /follow/* page: each is a follower's confirm, stop
	     or manage link) sends that address nowhere: no Analytics (below) and no Referer. Review
	     2026-11-20 M1; Tests\Feature\IdentityTest pins it. --}}
	@php $dbKeyPage = request()->is('a/*', 'r/*', 'reply/*', 'invite/*', 'artifact/*', 'preview/*', 'updates/confirm/*', 'follow/*'); @endphp
	@if ($dbKeyPage)
	<meta name="referrer" content="no-referrer">
	@endif
	{{-- Google Analytics, never on the signed-in workspace pages (the privacy note
	     promises it; Tests\Feature\IdentityTest pins it) nor on a key's page (above). --}}
	@unless (request()->is('my', 'my/*', 'review', 'review/*', 'admin', 'admin/*', 'ask', 'ask/*', 'chat', 'chat/*', 'sites/ops/data-health') || $dbKeyPage)
	{{-- The databook.nyc stream (property 285203392; until 2026-10-27 the old databook.wegov.nyc
	     stream's id). content_group is the page's section, so reports group by section. --}}
	@php $gaId = \App\Custom\SiteNav::GA_MEASUREMENT_ID; $gaGroup = \App\Custom\SiteNav::contentGroup(); @endphp
	<!-- Global site tag (gtag.js) - Google Analytics -->
	<script async src="https://www.googletagmanager.com/gtag/js?id={{ $gaId }}"></script>
	<script>
	  window.dataLayer = window.dataLayer || [];
	  function gtag(){dataLayer.push(arguments);}
	  gtag('js', new Date());
	  gtag('config', @json($gaId), {content_group: @json($gaGroup)});
	</script>
	{{-- An account made since the last page that loaded GA: sign_up, once (App\Custom\AccountEvent). --}}
	@php $dbSignUp = \App\Custom\AccountEvent::pull(); @endphp
	@if ($dbSignUp)
	<script>gtag('event', 'sign_up', {method: @json($dbSignUp)});</script>
	@endif
	{{-- Readers' own load times (performance, 2026-10-31): Core Web Vitals plus TTFB and FCP,
	     one GA4 event each, named by the metric. The server-side timings miss Cloudflare and the
	     reader's network; these include them. CLS is sent x1000 so `value` is an integer.
	     Only where GA loads (above), so never on the Workspace pages. test_web_vitals.py. --}}
	<script>
	  function dbVital(m) {
	    gtag('event', m.name, {value: Math.round(m.name === 'CLS' ? m.value * 1000 : m.value),
	      metric_id: m.id, metric_value: m.value, metric_delta: m.delta, metric_rating: m.rating,
	      non_interaction: true});
	  }
	</script>
	<script defer src="https://cdn.jsdelivr.net/npm/web-vitals@4.2.4/dist/web-vitals.iife.js" integrity="sha384-mfknU/5RXdvBJDftA9q3VBj6BImlZ7kqzvO30nq+H3CQLXcV7d+MaWniRPhLaT4h" crossorigin="anonymous"
	  onload="['onTTFB','onFCP','onLCP','onINP','onCLS'].forEach(function (f) { webVitals[f](dbVital); })"></script>
	@endunless

