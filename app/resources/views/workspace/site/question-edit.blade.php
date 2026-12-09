@extends('layouts.workspace')

@section('content')
{{-- One question (decision 40): its text and why it is asked, who may answer, its topic,
     where it sits (a page and a section: it shows beside that passage), and the one publish
     box (docs/MANAGE-SITE-REDESIGN-PLAN.md §3). A new question takes the next number, which
     never changes. --}}
@php
    $new = $q === null;
    $v = fn ($k, $d = '') => old($k, $new ? $d : ($q[$k] ?? $d));
    $groups = collect($c['config']['project']['groups'] ?? [])->filter(fn ($g) => is_array($g));
    $rounds = collect($c['config']['asked_rounds'] ?? []);
    $audiences = collect($c['config']['audiences'] ?? []);
    $addressees = collect($c['config']['addressees'] ?? []);
    $toNow = old('to', $new ? [] : array_values(array_filter(preg_split('/[\s,]+/', (string) ($q['to'] ?? '')))));
    $docs = collect($c['documents'])->reject(fn ($d) => $d['status'] === 'draft' && !$new && ($q['doc_slug'] ?? null) !== $d['slug']);
    $sections = $c['sections'] ?? [];
    // A document not yet published has no compiled sections: read its headings from its text.
    foreach ($c['documents'] as $d) {
        if (empty($sections[$d['slug']])) {
            preg_match_all('/^(#{1,6})\s+(.*?)\s*(?:\{#([A-Za-z0-9_-]+)\})?\s*$/m', $d['body_md'], $m, PREG_SET_ORDER);
            $sections[$d['slug']] = array_values(array_filter(array_map(fn ($h) => ['id' => $h[3] ?? '', 'text' => $h[2], 'level' => strlen($h[1])], $m), fn ($h) => $h['id'] !== ''));
        }
    }
    $wasDoc = $new ? '' : ($q['doc_slug'] ?? '');
    $wasSection = '';
    if (!$new && $wasDoc) {
        $body = collect($c['documents'])->firstWhere('slug', $wasDoc)['body_md'] ?? '';
        $cur = '';
        foreach (explode("\n", $body) as $line) {
            if (preg_match('/^#{1,6}\s+.*?\{#([A-Za-z0-9_-]+)\}\s*$/', $line, $mm)) $cur = $mm[1];
            if ($line === '{' . '{question:' . $q['slug'] . '}' . '}') { $wasSection = $cur; break; }
        }
    }
    $statuses = ['open' => 'Open', 'resolved' => 'Resolved', 'hidden' => 'Hidden', 'draft' => 'Back to draft'];
@endphp
<x-db.workspace :section="$project" width="1180px">
    @include('workspace.site._head')
    <form method="post" action="{{ $new ? route('my.project.site.question.create', ['project' => $project]) : route('my.project.site.question.save', ['project' => $project, 'slug' => $q['slug']]) }}">
        @csrf
        <div class="db-editor-layout">
        <div class="db-editor-main">
        <h2 class="h4">{{ $new ? 'New question' : 'Q' . $q['number'] }}</h2>
        @unless ($new)
            <input type="hidden" name="if_updated_at" value="{{ $q['updated_at'] ?? '' }}">
            <input type="hidden" name="was_doc" value="{{ $wasDoc }}">
            <input type="hidden" name="was_section" value="{{ $wasSection }}">
        @endunless
        @if ($new)
        <div class="mb-3">
            <label for="slug" class="form-label fw-semibold">Key</label>
            <input id="slug" name="slug" class="form-control font-monospace" required pattern="[a-z0-9][a-z0-9\-]{0,62}" value="{{ old('slug') }}" aria-describedby="slug-help">
            <div id="slug-help" class="form-text">A short name, e.g. <code>who-for</code>. It and the question's number never change.</div>
        </div>
        @endif
        <div class="mb-3">
            <label for="body_md" class="form-label fw-semibold">The question</label>
            <textarea id="body_md" name="body_md" rows="3" class="form-control" required>{{ $v('body_md') }}</textarea>
        </div>
        <div class="mb-3">
            <label for="why_md" class="form-label fw-semibold">Why it is asked</label>
            <textarea id="why_md" name="why_md" rows="2" class="form-control" aria-describedby="why-help">{{ $v('why_md') }}</textarea>
            <div id="why-help" class="form-text">One sentence on what the answer would change.</div>
        </div>
        <div class="row g-3 mb-3">
            <div class="col-md-4">
                <label for="audience" class="form-label fw-semibold">Who can answer</label>
                <select id="audience" name="audience" class="form-select">
                    @foreach ($audiences as $k => $a)<option value="{{ $k }}"@selected($v('audience', 'public') === $k)>{{ $a['name'] ?? $k }}</option>@endforeach
                </select>
            </div>
            <div class="col-md-4">
                <label for="group" class="form-label fw-semibold">Topic</label>
                <select id="group" name="group" class="form-select">
                    @foreach ($groups as $g)<option value="{{ $g['key'] }}"@selected($v('group') === $g['key'])>{{ $g['label'] }}</option>@endforeach
                    @if ($groups->isEmpty())<option value="general">General</option>@endif
                </select>
            </div>
            <div class="col-md-4">
                <label for="asked" class="form-label fw-semibold">Round</label>
                <select id="asked" name="asked" class="form-select">
                    @foreach ($rounds as $k => $r)<option value="{{ $k }}"@selected($v('asked', $rounds->keys()->last()) === $k)>{{ $r['label'] ?? $k }}</option>@endforeach
                </select>
            </div>
        </div>
        <fieldset class="mb-3" aria-describedby="to-help">
            <legend class="form-label fw-semibold mb-1">Asked of</legend>
            <input type="hidden" name="to_sent" value="1">
            @forelse ($addressees as $k => $a)
                <div class="form-check form-check-inline">
                    <input class="form-check-input" type="checkbox" name="to[]" value="{{ $k }}" id="to-{{ $k }}"@checked(in_array($k, (array) $toNow, true))>
                    <label class="form-check-label" for="to-{{ $k }}" title="{{ $a['describes'] ?? '' }}">{{ $a['name'] ?? $k }}</label>
                </div>
            @empty
                <p class="ps-muted mb-0">No one yet: a Project admin names them in Settings › Questions.</p>
            @endforelse
            <div id="to-help" class="form-text">Who this question is asked of: the site shows it as "For …". It does not change who can read or answer it: that is "Who can answer".</div>
        </fieldset>
        <fieldset class="row g-3 mb-3">
            <legend class="form-label fw-semibold mb-0">Where it shows</legend>
            <div class="col-md-6">
                <label for="doc_slug" class="form-label">Document</label>
                <select id="doc_slug" name="doc_slug" class="form-select">
                    <option value="">Not placed (drafts only)</option>
                    @foreach ($docs as $d)<option value="{{ $d['slug'] }}"@selected(old('doc_slug', $wasDoc) === $d['slug'])>{{ $d['title'] ?? $d['slug'] }}{{ $d['status'] !== 'published' ? ' (' . $d['status'] . ')' : '' }}</option>@endforeach
                </select>
            </div>
            <div class="col-md-6">
                <label for="section" class="form-label">Section</label>
                <select id="section" name="section" class="form-select" data-current="{{ old('section', $wasSection) }}"></select>
                <div class="form-text">It goes at the end of the section.</div>
            </div>
        </fieldset>
        <div class="row g-3 mb-3">
            <div class="col-md-8">
                <label for="see" class="form-label">Context links <span class="ps-muted">(optional)</span></label>
                <input id="see" name="see" class="form-control font-monospace" value="{{ $v('see') }}" aria-describedby="see-help">
                <div id="see-help" class="form-text">A section (<code>#method</code> or <code>doc#section</code>) or a named reference, comma-separated.</div>
            </div>
        </div>
        </div>
        <x-site.publish-box :status="$new ? null : $q['status']" :statuses="$statuses" :publish-as="['open' => 'Open']"
                            :view-url="$new ? null : route('project-site.questions', ['project' => $project]) . '#q' . $q['number']"
                            :row="$q" :names="$c['names'] ?? []"
                            :history-url="$new ? null : route('my.project.site.history', ['project' => $project, 'kind' => 'question', 'key' => $q['slug']])">
            @unless ($new)
                <button type="submit" name="action" value="retire" class="db-btn db-btn-ghost db-btn-sm db-publish-box-danger" formnovalidate
                        onclick="return confirm('Retire Q{{ $q['number'] }}? It leaves the site for good; its number is never reused.');">Retire</button>
            @endunless
        </x-site.publish-box>
        </div>
    </form>
    <script>
    (function () {
        var sections = @json($sections), doc = document.getElementById('doc_slug'), sec = document.getElementById('section');
        function fill() {
            var cur = sec.getAttribute('data-current') || '', list = sections[doc.value] || [];
            sec.innerHTML = '';
            sec.disabled = !doc.value;
            list.forEach(function (h) {
                var o = document.createElement('option');
                o.value = h.id; o.textContent = ' '.repeat(Math.max(0, (h.level || 2) - 2)) + h.text;
                if (h.id === cur) o.selected = true;
                sec.appendChild(o);
            });
        }
        doc.addEventListener('change', function () { sec.setAttribute('data-current', ''); fill(); });
        fill();
    })();
    </script>
</x-db.workspace>
@endsection
