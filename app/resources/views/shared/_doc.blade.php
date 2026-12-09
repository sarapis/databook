{{-- A saved DOCUMENT's body as others see it: the AI mark, the author's-edit note, the text, its
     tables and its sources. THE one drawing of it, for the shared page, a site's artifact page
     and an artifact placed inside a site document (review 2026-11-22 C13, Q3). Needs: $shown
     (SharedPage::fromApi). Optional $anchor: a prefix for the source anchors, so two drawn on one
     page never share an id (the inline one); $sourcesHeading (h2 by default). --}}
@php
    $anchor = $anchor ?? '';
    $docHtml = $anchor === '' ? $shown['body'] : str_replace('href="#src-', 'href="#' . $anchor . 'src-', $shown['body']);
@endphp
<div class="db-art-tag">@include('sub.analysis-tag', ['tagBody' => 'Written by Ask Databook, an AI model, from Databook\'s data and the sources listed below. A sentence carrying a figure no source returned was removed before it was saved.'])</div>
@if ($shown['human_edited'])
    <p class="db-art-edited"><i class="bi bi-pencil" aria-hidden="true"></i> Edited by its author: figures typed in by hand are not checked against a source.</p>
@endif
<div class="db-art-doc">{!! $docHtml !!}</div>
@foreach ($shown['tables'] as $part)
    @include('shared.part', ['part' => $part])
@endforeach
@if ($shown['sources'])
    @if (($sourcesHeading ?? 'h2') === 'h2')<h2 class="h5 mt-4">Sources</h2>@else<p class="h6 mt-3 mb-1">Sources</p>@endif
    <ol class="db-art-sources">
        @foreach ($shown['sources'] as $s)
            <li id="{{ $anchor }}src-{{ $s['n'] }}" value="{{ $s['n'] }}">
                @if ($s['link'])<a href="{{ $s['link'] }}" rel="noopener noreferrer nofollow">{{ $s['title'] }}</a>@else{{ $s['title'] }}@endif
            </li>
        @endforeach
    </ol>
@endif
