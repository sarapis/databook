{{-- One header for every page the left menu's Data section links to (owner, 2026-10-30:
     "a pattern for its header (title, description) and breadcrumbs. It shouldn't take too much
     height"): the trail (SiteNav::dataTrail: Data › the section), the title, one short
     description; anything the page keeps beside its title (a year picker) in `actions`.
     Opened from a project site (?from=), the chrome's own trail leads back to it and this one
     is not drawn; otherwise the chrome's own trail is hidden while this one shows
     (databook-components.css, `body:has(.db-page-head)`: a CSS rule, because a view's
     `menubar` section, which draws the chrome's trail, renders BEFORE its content).

     <x-db.page-head title="Events" description="All notices with an event date.">
         <x-slot:actions>…</x-slot:actions>
     </x-db.page-head>
     A description with links goes in the default slot instead of `description`.
     `tab`: the page's name in its browser tab and search result when the short heading needs its
     subject there ("Titles" → tab="Civil service titles"; SEO review 2026-12-03). Defaults to the title. --}}
@props(['title', 'description' => null, 'trail' => null, 'tab' => null])
@php
    $phTrail = \App\Custom\ProjectReturn::project() ? [] : ($trail ?? \App\Custom\SiteNav::dataTrail());
    $phDesc = trim((string) $slot) !== '' ? $slot : $description;
    // The tab says what the head says: a Data page's first head names its tab (sub.head
    // reads it; the content renders before the layout's head). A given trail is not Data's.
    if ($trail === null && !request()->attributes->has('db.tab_title')
            && ($phTab = \App\Custom\SiteNav::dataTabTitle((string) ($tab ?? $title))) !== null)
        request()->attributes->set('db.tab_title', $phTab);
    // ...and its description is the page's meta description when the view declares none (sub/head;
    // SEO review 2026-12-03: 27 Data pages, the districts and finances among them, had none).
    if (!request()->attributes->has('db.page_desc')
            && ($phPlain = trim((string) preg_replace('/\s+/u', ' ', strip_tags(html_entity_decode((string) $phDesc, ENT_QUOTES | ENT_HTML5, 'UTF-8'))))) !== '')
        request()->attributes->set('db.page_desc', $phPlain);
@endphp
<header {{ $attributes->merge(['class' => 'db-page-head']) }}>
    <div class="db-page-head-main">
        @if ($phTrail)
            <nav class="db-breadcrumb db-page-head-trail" aria-label="breadcrumb">
                @foreach ($phTrail as [$href, $label])
                    @if (!$loop->first)<span class="db-breadcrumb-sep" aria-hidden="true">/</span>@endif
                    <a href="{{ $href }}">{{ $label }}</a>
                @endforeach
            </nav>
        @endif
        <h1 class="db-page-head-title">{{ $title }}@isset($titleExtra){{ $titleExtra }}@endisset</h1>
        @if ($phDesc !== null && trim((string) $phDesc) !== '')
            <p class="db-page-head-desc">{{ $phDesc }}</p>
        @endif
    </div>
    @isset($actions)
        <div class="db-page-head-actions">{{ $actions }}</div>
    @endisset
</header>
