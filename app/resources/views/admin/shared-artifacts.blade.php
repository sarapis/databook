@extends('layouts.workspace')

@section('content')
{{-- /admin/shared-artifacts (SharedArtifactsAdmin): every artifact shared by link, and those
     taken down. A report about one names it as artifact/<id> in the page-reports queue. --}}
<x-db.workspace section="shared-artifacts">
    <div class="mb-4">
        <div class="db-eyebrow">Admin · Shared artifacts</div>
        <h1 class="mb-1">Shared artifacts</h1>
        <p class="db-page-lead">Tables and documents people shared from Ask Databook by link, newest first. Open one to see it as its viewers do, and take it down if it must go.</p>
    </div>
    @if (session('takedownOk'))
        <div class="db-alert db-alert-success" role="status"><div class="db-alert-body">{{ session('takedownOk') }}</div></div>
    @elseif (session('takedownError'))
        <div class="db-alert db-alert-danger" role="alert"><div class="db-alert-body">{{ session('takedownError') }}</div></div>
    @endif
    @if ($artifacts === null)
        <div class="db-ask-notice" role="alert"><p>The list can't be read right now.</p></div>
    @elseif (!$artifacts)
        <p>Nothing is shared.</p>
    @else
        {{-- U8 (re-review 2026-11-23): find one by its title, its id or its owner's number. --}}
        <div class="mb-2" style="max-width:360px"><label for="saSearch" class="form-label small">Search</label>
            <input id="saSearch" type="search" class="form-control form-control-sm" placeholder="Title, artifact/ id or person number" autocomplete="off"></div>
        <p class="small text-muted" id="saNone" role="status" aria-live="polite"></p>
        <div class="table-responsive">
        <table class="table db-table" id="saTable">
            <thead><tr><th>Artifact</th><th>Who sees it</th><th>Shared</th><th>Version</th><th>Owner</th><th>State</th></tr></thead>
            <tbody>
            @foreach ($artifacts as $a)
                @php
                    $who = ($a['share'] ?? '') === 'public' ? 'Anyone with the link' : (($a['share'] ?? '') === 'link' ? 'Signed-in users with the link' : '—');
                    $shared = \App\Custom\SharedPage::date($a['shared_at'] ?? null) ?? '—';
                    $ver = isset($a['shared_version']) ? $a['shared_version'] . ' of ' . ($a['head_version'] ?? '?') : '—';
                    $state = !empty($a['taken_down_at']) ? 'Taken down: ' . ($a['taken_down_reason'] ?? '') : 'Live';
                @endphp
                <tr data-search="{{ mb_strtolower($a['title'] . ' artifact/' . $a['id'] . ' person ' . (int) ($a['owner_person_id'] ?? 0)) }}">
                    <td><a href="{{ route('admin.shared-artifacts.show', ['id' => $a['id']]) }}">{{ $a['title'] }}</a>
                        <div class="small text-muted">{{ ($a['kind'] ?? '') === 'doc' ? 'Document' : 'Table' }} · artifact/{{ $a['id'] }}</div></td>
                    <td>{{ $who }}</td>
                    <td>{{ $shared }}</td>
                    <td>{{ $ver }}</td>
                    <td><a href="{{ route('admin.people') }}#person-{{ (int) ($a['owner_person_id'] ?? 0) }}">Person {{ (int) ($a['owner_person_id'] ?? 0) }}</a></td>
                    <td>{{ $state }}</td>
                </tr>
            @endforeach
            </tbody>
        </table>
        </div>
    @endif
</x-db.workspace>
@endsection

@section('scripts')
<script>
(function () {
    var q = document.getElementById('saSearch'), none = document.getElementById('saNone');
    if (!q) return;
    q.addEventListener('input', function () {
        var v = q.value.trim().toLowerCase(), shown = 0;
        document.querySelectorAll('#saTable tbody tr').forEach(function (tr) {
            var hit = !v || (tr.dataset.search || '').indexOf(v) !== -1;
            tr.hidden = !hit;
            if (hit) shown++;
        });
        none.textContent = shown ? '' : 'No shared artifact matches.';
    });
})();
</script>
@endsection
