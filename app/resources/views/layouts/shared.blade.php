{{-- A page a person made, outside their workspace (design study 2026-11-21, phase C): the owner's
     Preview (C1), a shared page (C2), a preview link (C3). LEAN on purpose, so it can go out under
     App\Custom\SharedPage's strict Content-Security-Policy: no inline <script> or <style>, no
     Analytics, no jQuery or DataTables, only the design system's CSS and js/db-artifact.js (which
     <x-db.artifact> adds). Never extend `layout` here: sub/head.blade.php carries inline scripts.
     Tests\Feature\SharedPageTest renders it and fails on any inline script or style. --}}
<!doctype html>
<html lang="en"@if (!empty($me['viewing_as'])) class="db-viewing-as"@endif>
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta name="robots" content="noindex, nofollow">
    <meta name="referrer" content="no-referrer">
    <title>{{ \App\Custom\TabTitle::workspace($pagetitle ?? null) }}</title>
    <link rel="icon" href="{{ asset('favicon.svg') }}?v={{ filemtime(public_path('favicon.svg')) }}" type="image/svg+xml">
    <link rel="icon" href="{{ asset('favicon.ico') }}?v={{ filemtime(public_path('favicon.ico')) }}" sizes="16x16 32x32 48x48">
    <link rel="apple-touch-icon" href="{{ asset('apple-touch-icon.png') }}?v={{ filemtime(public_path('apple-touch-icon.png')) }}">
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&family=Public+Sans:wght@400;600;700&display=swap" rel="stylesheet">
    <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" integrity="sha384-QWTKZyjpPEjISv5WaRU9OFeRpok6YctnYmDr5pNlyT2bRjXh0JMhjY6hW+ALEwIH" crossorigin="anonymous">
    <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.min.css">
    <link href="{{ asset('css/databook-tokens.css') }}?v={{ filemtime(public_path('css/databook-tokens.css')) }}" rel="stylesheet">
    <link href="{{ asset('css/databook-components.css') }}?v={{ filemtime(public_path('css/databook-components.css')) }}" rel="stylesheet">
    <link href="{{ asset('css/shared-page.css') }}?v={{ filemtime(public_path('css/shared-page.css')) }}" rel="stylesheet">
</head>
<body class="db-shared">
    @include('sub.view-as-bar', ['leanPage' => true])
    @hasSection('bar')
        <div class="db-shared-bar" role="status">@yield('bar')</div>
    @endif
    <header class="db-shared-head">
        <a href="{{ url('/') }}" class="db-shared-brand" rel="noreferrer">DATABOOK.NYC</a>
    </header>
    <main class="db-shared-main">
        @yield('content')
    </main>
    <footer class="db-shared-foot">
        <p>Databook brings New York City's open data together. It is a nonprofit project of <a href="https://sarapis.org" rel="noopener">Sarapis</a> and is not affiliated with NYC government.</p>
        @yield('foot')
    </footer>
</body>
</html>
