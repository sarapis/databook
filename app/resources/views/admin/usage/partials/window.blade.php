{{-- The window a rollup page shows (UsageAdmin::WINDOWS). Pass `days` and `routeName`. --}}
<div class="d-flex flex-wrap align-items-center gap-2 mb-3 small">
    <span class="text-muted">Last</span>
    @foreach (\App\Http\Controllers\UsageAdmin::WINDOWS as $w)
        @if ($w === $days)
            <strong aria-current="true">{{ $w }} days</strong>
        @else
            <a href="{{ route($routeName, ['days' => $w]) }}">{{ $w }} days</a>
        @endif
    @endforeach
</div>
