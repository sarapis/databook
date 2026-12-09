{{-- A rollup page's empty states. Pass `u`, `apiStatus`, `apiDetail`, `script`. --}}
@if ($u === null)
    <x-db.alert tone="danger" class="mb-3">
        These figures can't be read right now (api status {{ (int) $apiStatus }}).
        @if ($apiDetail && is_string($apiDetail))
            <div class="small mt-1">{{ $apiDetail }}</div>
        @endif
    </x-db.alert>
@elseif (($u['collected'] ?? true) === false)
    <x-db.alert tone="info" class="mb-3">Not collected on this server: <code>{{ $script }}</code> has never written its tables here.</x-db.alert>
@endif
