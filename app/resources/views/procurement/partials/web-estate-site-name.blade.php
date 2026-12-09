{{-- A web-estate host's NAME, with where it came from. One partial for the index and the
     host page. The name is set at load by api modules/webestate.site_name (never a block
     page's <title>); which mark it carries is the payload's `name_tier`
     (webestate.NAME_SOURCE_TIER), never chosen here from the column. Each branch names
     its tier literally, so this partial can never render an AI mark.
     $h: a host row; $compact: icon-only mark (the index table). --}}
@php
    $wsName = trim((string) ($h['name'] ?? ''));
    $wsTier = $h['name_tier'] ?? null;
    $wsWhen = !empty($h['name_captured']) ? ' from ' . $h['name_captured'] : '';
@endphp
@if($wsName !== '')
    {{ \Illuminate\Support\Str::limit($wsName, 80) }}
    @if($wsTier === 'reviewed')
        <x-db.provenance-mark tier="reviewed" label="Curated name" :compact="$compact ?? false">
            <p class="mb-0">The site's own pages did not name it in a form a scan could read, so this name is
                from Databook's reviewed list of site names.</p>
        </x-db.provenance-mark>
    @elseif($wsTier === 'derived')
        <x-db.provenance-mark tier="derived" label="Archived name" :compact="$compact ?? false">
            <p class="mb-1">The scan did not get a usable name from the site, so this is the name on the Internet
                Archive's capture of its homepage{{ $wsWhen }}.
                It may have changed since.</p>
            @if(!empty($h['name_url']))<p class="mb-0"><a href="{{ $h['name_url'] }}" rel="nofollow noopener external" target="_blank">See the archived page</a></p>@endif
        </x-db.provenance-mark>
    @endif
@endif
