{{-- The Usage section's menu (UsageAdmin::tabs): one segmented row of pills, a rule between groups.
     Pass `tab`, the page's key. --}}
@php $usagePrev = null; @endphp
<nav class="db-segmented is-nav mb-4" aria-label="Usage">
    @foreach (\App\Http\Controllers\UsageAdmin::tabs() as $key => [$label, $routeName, $icon, $group])
        @if ($usagePrev !== null && $usagePrev !== $group)<span class="db-segmented-sep" aria-hidden="true"></span>@endif
        @php $on = $tab === $key; @endphp
        <a href="{{ route($routeName) }}" class="db-segmented-item{{ $on ? ' is-active' : '' }}"{!! $on ? ' aria-current="page"' : '' !!}><i class="bi bi-{{ $icon }}" aria-hidden="true"></i>{{ $label }}</a>
        @php $usagePrev = $group; @endphp
    @endforeach
</nav>
