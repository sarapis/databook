{{-- A page's or document's status, said at the top of it (decision 38). Public and
     published say nothing. --}}
@if(($status ?? 'public') === 'archived')
    <x-db.alert tone="info" icon="archive" class="mb-3"><strong>Archived.</strong> This {{ $what }} is kept for reference and is no longer updated.</x-db.alert>
@elseif(($status ?? '') === 'members')
    <x-db.alert tone="info" icon="lock" class="mb-3"><strong>Members only.</strong> Only the project's members can see this {{ $what }}.</x-db.alert>
@elseif(($status ?? '') === 'draft')
    <x-db.alert tone="warning" icon="pencil" class="mb-3"><strong>Draft.</strong> Only the project's editors can see this {{ $what }}.</x-db.alert>
@endif
