{{-- A shared artifact embedded on another site (design study 2026-11-21, E2;
     SharedArtifacts::embed): the content alone, its byline and a way to the full page. No
     inline script or style (the shared page's CSP, framed only by the owner's listed sites). --}}
<!doctype html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="robots" content="noindex, nofollow">
    <meta name="referrer" content="no-referrer">
    {{-- U21: every link leaves the frame (databook.nyc refuses to be framed elsewhere). --}}
    <base target="_blank">
    <title>{{ \App\Custom\TabTitle::workspace($pagetitle ?? null) }}</title>
    <link rel="icon" href="{{ asset('favicon.svg') }}?v={{ filemtime(public_path('favicon.svg')) }}" type="image/svg+xml">
    <link rel="icon" href="{{ asset('favicon.ico') }}?v={{ filemtime(public_path('favicon.ico')) }}" sizes="16x16 32x32 48x48">
    <link rel="apple-touch-icon" href="{{ asset('apple-touch-icon.png') }}?v={{ filemtime(public_path('apple-touch-icon.png')) }}">
    <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" integrity="sha384-QWTKZyjpPEjISv5WaRU9OFeRpok6YctnYmDr5pNlyT2bRjXh0JMhjY6hW+ALEwIH" crossorigin="anonymous">
    <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.min.css">
    <link href="{{ asset('css/databook-tokens.css') }}?v={{ filemtime(public_path('css/databook-tokens.css')) }}" rel="stylesheet">
    <link href="{{ asset('css/databook-components.css') }}?v={{ filemtime(public_path('css/databook-components.css')) }}" rel="stylesheet">
    <link href="{{ asset('css/shared-page.css') }}?v={{ filemtime(public_path('css/shared-page.css')) }}" rel="stylesheet">
</head>
<body class="db-shared db-shared-embed">
@include('sub.view-as-bar', ['leanPage' => true])
<main>
<article class="db-shared-artifact">
    <h1>{{ $page['title'] }}</h1>
    @php $made = 'Made by ' . $page['byline'] . ' with Ask Databook' . ($page['date'] ? ' · version of ' . $page['date'] : ''); @endphp
    <p class="db-shared-byline">{{ $made }}</p>
    @if ($page['kind'] === 'table')
        @include('shared.part', ['part' => $page['part']])
    @else
        <p class="db-art-edited"><i class="bi bi-stars" aria-hidden="true"></i> Written by Ask Databook, an AI model, from Databook's data.@if ($page['human_edited']) Edited by its author.@endif</p>
        {{-- U6 (re-review 2026-11-23): the embed lists no sources, so a mark is plain text, never a link
             that opens a second copy of the embed in a new tab. --}}
        <div class="db-art-doc">{!! \App\Custom\SharedPage::plainCites($page['body']) !!}</div>
        @foreach ($page['tables'] as $part)
            @include('shared.part', ['part' => $part])
        @endforeach
    @endif
    <p class="db-shared-note"><a href="{{ $full }}" target="_blank" rel="noopener noreferrer">Open on Databook.nyc</a> · Databook is a nonprofit project of <a href="https://sarapis.org" target="_blank" rel="noopener noreferrer">Sarapis</a> and is not affiliated with NYC government.</p>
</article>
</main>
</body>
</html>
