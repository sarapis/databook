{{-- One link of the Workspace menu and its children (<x-db.workspace>; App\Custom\WorkspaceNav),
     shown when it is on the way to the current page. A parent's arrow is its own button
     (owner, 2026-10-30): it folds the children open or shut and opens no page; the name
     still opens the parent's page. Without JS a closed parent's children stay hidden
     and its link still leads there. Depth 0 is the top
     level (an icon, for the collapsed rail), 1 a section's page or a project, 2 a
     project's task. An @include renders in its own scope: everything it reads is
     passed (wsLink, wsDepth, wsTrail, wsCurrent). --}}
@php
    $kids = $wsLink['children'] ?? null;
    $isParent = $kids !== null;
    $isOpen = $isParent && in_array($wsLink['key'], $wsTrail, true);
    $isOn = $wsLink['key'] === $wsCurrent;
    $cls = 'db-ws-link' . ($wsDepth > 0 ? ' db-ws-child db-ws-depth-' . $wsDepth : '') . ($isOn ? ' is-active' : '') . ($isParent ? ' db-ws-parent' : '');
@endphp
<li class="db-ws-item{{ $isOpen ? ' is-open' : '' }}{{ $isParent && $kids ? ' has-toggle' : '' }}">
    <a class="{{ $cls }}" href="{{ $wsLink['href'] }}"@if ($isOn) aria-current="page"@endif data-label="{{ $wsLink['label'] }}"@if ($isParent) aria-expanded="{{ $isOpen ? 'true' : 'false' }}"@endif>
        @if ($wsDepth === 0)
            <i class="bi bi-{{ $wsLink['icon'] }}" aria-hidden="true"></i>
        @endif
        <span class="db-ws-link-label">{{ $wsLink['label'] }}</span>
        @if ($wsLink['count'] !== null)
            <span class="db-ws-count{{ $wsLink['count'] === 0 ? ' is-zero' : '' }}">{{ number_format($wsLink['count']) }}@if ($wsLink['unit']) {{ $wsLink['unit'] }}@endif</span>
        @endif
    </a>
    @if ($isParent && $kids)
        @php $kidsId = 'wsKids-' . preg_replace('/[^A-Za-z0-9_-]/', '-', $wsLink['key']); @endphp
        <button type="button" class="db-ws-toggle" aria-controls="{{ $kidsId }}" aria-label="{{ ($isOpen ? 'Hide' : 'Show') . ' pages under ' . $wsLink['label'] }}" data-label="{{ $wsLink['label'] }}">
            <i class="bi bi-chevron-{{ $isOpen ? 'down' : 'right' }} db-ws-chevron" aria-hidden="true"></i>
        </button>
        <ul class="db-ws-children" id="{{ $kidsId }}"{!! $isOpen ? '' : ' hidden' !!}>
            @foreach ($kids as $wsKid)
                @include('components.db.workspace-link', ['wsLink' => $wsKid, 'wsDepth' => $wsDepth + 1, 'wsTrail' => $wsTrail, 'wsCurrent' => $wsCurrent])
            @endforeach
        </ul>
    @endif
</li>
