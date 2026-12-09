@extends('project-site.layout')
@section('ps-content')
{{-- A standalone page (decision 49): the project's own self-contained HTML, in a sandboxed
     frame. It runs with an opaque origin (ProjectSite::file's CSP `sandbox`), so it cannot
     read this site's cookies or act as you. Identified by the hash of its bytes. --}}
@php $f = $pageItem['file']; $src = route('project-site.file', ['project' => $site['slug'], 'sha' => $f['sha256']]); @endphp
@include('project-site._status-banner', ['status' => $pageItem['status'] ?? 'public', 'what' => 'page'])
<iframe class="ps-standalone" src="{{ $src }}" title="{{ $pageItem['title'] ?? $pageItem['slug'] }}"
        sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox allow-forms allow-modals"
        referrerpolicy="no-referrer" loading="lazy"></iframe>
<p class="ps-muted small mt-2">
    The project's own page, shown as it was made. <a href="{{ $src }}" target="_blank" rel="noopener">Open it on its own</a>
    · {{ $f['name'] ?? '' }} · {{ number_format(($f['size'] ?? 0) / 1024, 0) }} KB · SHA-256 <code>{{ substr($f['sha256'], 0, 12) }}…</code>
</p>
@endsection
