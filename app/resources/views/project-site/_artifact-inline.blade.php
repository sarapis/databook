{{-- E1: an artifact placed inside a document (`{{artifact:<slug>}}`; ProjectSite::inlineArtifacts).
     Drawn from its page's body by the shared page's parts, with a line saying what it is and a
     link to its own page. Needs: $shown (SharedPage::fromApi), $pageItem, $site. --}}
@php
    $inlineHref = \App\Http\Controllers\ProjectSite::docUrl($site, $pageItem['slug']);
    $inlineMade = ($shown['kind'] === 'table' ? 'Table' : 'Document') . ' from Ask Databook · ' . $shown['byline']
        . ($shown['date'] ? ' · version of ' . $shown['date'] : '');
@endphp
<figure class="ps-artifact-inline">
    @if ($shown['kind'] === 'table')
        @include('shared.part', ['part' => $shown['part']])
    @else
        {{-- C13: its AI mark and its own sources, anchored apart from the document's. --}}
        @include('shared._doc', ['shown' => $shown, 'anchor' => 'art-' . $pageItem['slug'] . '-', 'sourcesHeading' => 'p'])
    @endif
    <figcaption class="ps-muted small">{{ $inlineMade }} · <a href="{{ $inlineHref }}">{{ $pageItem['title'] ?? $shown['title'] }}</a></figcaption>
</figure>
