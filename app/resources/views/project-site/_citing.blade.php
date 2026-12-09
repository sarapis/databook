{{-- Decision 22: the PUBLIC questions whose `see` names this artifact page, under its h1
     (2026-10-13: above the page, it pushed the title down on the pages it appeared on).
     Included by each Digital Services view; renders only on an artifact's own page inside
     its site (the `site-artifact` middleware shares $siteFrame). --}}
@php
    $citing = (isset($siteFrame) && ($siteFrame['exact'] ?? false)) ? ($siteFrame['citing'] ?? []) : [];
    $citingSite = $siteFrame['slug'] ?? null;
@endphp
@if($citing)
    <aside class="ps-citing" aria-label="Open questions about this page">
        <div class="ps-citing-head"><i class="bi bi-question-circle" aria-hidden="true"></i>
            {{ count($citing) === 1 ? 'An open question about this page' : count($citing) . ' open questions about this page' }}</div>
        <ul class="ps-citing-list">
            @foreach($citing as $q)
                <li><a class="ps-q-num" href="{{ route('project-site.questions', ['project' => $citingSite]) }}#q{{ $q['number'] }}">Q{{ $q['number'] }}</a>
                    {{ \Illuminate\Support\Str::limit(trim(html_entity_decode(strip_tags((string) ($q['body'] ?? '')))), 160) }}</li>
            @endforeach
        </ul>
    </aside>
@endif
