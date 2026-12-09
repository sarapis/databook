@extends('layouts.shared')
{{-- One artifact as others see it (design study 2026-11-21, phase C): drawn ONLY from
     App\Custom\SharedPage::fromApi($page), the api's public_page (routers/artifact_share.py),
     which never carries the artifact's chat, evidence, other versions or removed sentences.
     A table is drawn by js/db-artifact.js from its data; a document's text is escaped Markdown.
     Needs: $page; optional $bar (the Preview's or a preview link's notice), $report (C2: a shared
     page's report form, SharedArtifacts::show), $adminForm (the admin's takedown, C2). --}}

@if ($bar ?? null)
@section('bar')<i class="bi bi-eye" aria-hidden="true"></i> {{ $bar }}@if ($barLink ?? null) <a href="{{ $barLink['href'] }}">{{ $barLink['text'] }}</a>@endif @endsection
@endif

@section('content')
<article class="db-shared-artifact">
    <h1>{{ $page['title'] }}</h1>
    @php $made = 'Made by ' . $page['byline'] . ' with Ask Databook' . ($page['date'] ? ' · version of ' . $page['date'] : ''); @endphp
    <p class="db-shared-byline">{{ $made }}</p>

    @if ($page['kind'] === 'table')
        @include('shared.part', ['part' => $page['part']])
    @else
        @include('shared._doc', ['shown' => $page])
    @endif
</article>
@endsection

@section('foot')
<p class="db-shared-links"><a href="{{ route('ask') }}" rel="noreferrer">Ask your own question</a></p>
@if ($copyUrl ?? null)
    {{-- E4: a copy of what this page shows, into the viewer's own Artifacts (sign in first). --}}
    <form method="post" action="{{ $copyUrl }}" class="db-shared-copy" id="copy">
        @csrf
        <button type="submit" class="db-btn db-btn-outline db-btn-sm"><i class="bi bi-copy" aria-hidden="true"></i> Make a copy to change</button>
        <span class="db-shared-note">It goes into your own Artifacts{{ ($report['signedIn'] ?? false) ? '' : ' (sign in first; changing it needs Ask Databook)' }}. The person who shared it is not told.</span>
    </form>
@endif
@if (session('copyError'))
    {{-- U16: a failed copy says so beside the Copy button, never inside the report form. --}}
    <p class="db-shared-note" role="alert">{{ session('copyError') }}</p>
@endif
@if ($report ?? null)
    {{-- A report names this artifact, never the link (it is a key): SharedArtifacts::report. --}}
    <details class="db-shared-report" id="report"@if (session('reportOk') || session('reportError')) open @endif>
        <summary>Report a problem with this page</summary>
        @if (session('reportOk'))
            <p class="db-shared-note" role="status">{{ session('reportOk') }}</p>
        @elseif (session('reportError'))
            <p class="db-shared-note is-error" role="alert">{{ session('reportError') }}</p>
        @endif
        @if ($report['signedIn'])
            <form method="post" action="{{ $report['url'] }}" class="db-shared-report-form">
                @csrf
                <label for="repCat">What is wrong?</label>
                <select id="repCat" name="category">
                    <option value="wrong-figure">A figure is wrong</option>
                    <option value="wrong-name">A name or link is wrong</option>
                    <option value="missing">Something is missing</option>
                    <option value="broken">It is broken or confusing</option>
                    <option value="other" selected>Something else, such as private or harmful content</option>
                </select>
                <label for="repMsg">Tell us more</label>
                <textarea id="repMsg" name="message" rows="4" maxlength="2000" required>{{ old('message') }}</textarea>
                <button type="submit" class="db-btn db-btn-primary db-btn-sm">Send to Databook</button>
                <p class="db-shared-note">Databook's reviewers read every report. The person who shared this page is not told who sent it.</p>
            </form>
        @else
            <p><a href="{{ $report['signin'] }}" rel="noreferrer">Sign in</a> to report a problem. Databook's reviewers read every report.</p>
        @endif
    </details>
@endif
@if ($adminForm ?? null)
    @include('admin.partials.shared-artifact-takedown', $adminForm)
@endif
@endsection
