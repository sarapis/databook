{{-- Settings › Data figures (docs/MANAGE-SITE-REDESIGN-PLAN.md; was the Figures tab): the
     figures gate's source (decision 50), the project's measurements. A number in a document
     marked <i data-figure="key">…</i> must equal its measurement, or the document cannot be saved. --}}
@php
    $f = $c['figures'] ?? null;
    $figs = $f['figures'] ?? [];
    $used = collect($c['figures_used'] ?? [])->groupBy('key');
    $builtin = ['counts.documents', 'counts.questions', 'counts.visible', 'counts.open', 'counts.resolved'];
@endphp
<p class="db-ws-hub-intro">Never type a count: mark a number in a document as
    <code>&lt;i data-figure="key"&gt;689&lt;/i&gt;</code> and it must equal this project's measurement of <code>key</code>,
    or the document is not saved. The site’s own counts ({!! collect($builtin)->map(fn ($k) => '<code>' . e($k) . '</code>')->join(', ') !!}) are always measured.</p>
@if ($f)
    @php
        $from = $f['generated_from'] ? ', measured from <code>' . e($f['generated_from']) . '</code>' : '';
        $at = $f['generated_at'] ? ' on ' . e($f['generated_at']) : '';
    @endphp
    <p class="ps-muted small">{{ count($figs) }} {{ \Illuminate\Support\Str::plural('figure', count($figs)) }}{!! $from . $at !!}; saved {{ substr((string) $f['updated_at'], 0, 16) }}.</p>
    <x-db.table-wrap>
        <table class="table db-table">
            <thead><tr><th scope="col">Key</th><th scope="col">Measurement</th><th scope="col">Stated in</th></tr></thead>
            <tbody>
            @foreach ($figs as $k => $v)
                <tr><td><code>{{ $k }}</code></td><td>{{ $v }}</td>
                    <td>{{ $used->has($k) ? $used[$k]->pluck('doc')->unique()->join(', ') : '—' }}</td></tr>
            @endforeach
            </tbody>
        </table>
    </x-db.table-wrap>
@else
    <p class="db-ws-hub-intro">No measurements yet: only the site's own counts can be stated.</p>
@endif
@php $unmeasured = $used->keys()->reject(fn ($k) => array_key_exists($k, $figs) || in_array($k, $builtin, true)); @endphp
@if ($unmeasured->isNotEmpty())
    <x-db.alert tone="warning">Stated but not measured: {!! $unmeasured->map(fn ($k) => '<code>' . e($k) . '</code>')->join(', ') !!}. A document stating one cannot be saved until it is measured.</x-db.alert>
@endif
<section class="mt-3" aria-labelledby="fig-up">
    <h3 class="h6" id="fig-up">Replace the measurements</h3>
    <p class="ps-muted">A figures export: <code>{"generated_from": "…", "generated_at": "2026-10-16", "figures": {"key": 689, …}}</code>
        (a collab site's <code>content/figures.export.json</code> as it is). It replaces every figure.</p>
    <form method="post" action="{{ route('my.project.site.figures', ['project' => $project]) }}" enctype="multipart/form-data">
        @csrf
        <div class="mb-2"><label class="form-label small" for="fig-json">Paste it</label>
            <textarea id="fig-json" name="json" rows="6" class="form-control font-monospace small">{{ old('json') }}</textarea></div>
        <div class="mb-2"><label class="form-label small" for="fig-file">or upload the file</label>
            <input id="fig-file" type="file" name="file" accept=".json,application/json" class="form-control form-control-sm"></div>
        <button type="submit" class="db-btn db-btn-primary">Save the measurements</button>
    </form>
</section>
