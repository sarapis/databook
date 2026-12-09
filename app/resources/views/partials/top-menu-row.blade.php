{{-- One top-menu item's ROW (<x-db.top-menu>): its children side by side, a child with pages
     dropping them down. Drawn twice from this one file, so the two never differ: under the app
     bar for the area the page is in, and over it while another item is hovered (owner,
     2026-11-13: "an overlay of the same horizontal menu that is used when a user clicks").
     An @include renders in its own scope: it reads $tmRowItem (the top item) and $tmTrail. --}}
<ul class="db-subnav-list">
    @foreach (App\Custom\SiteNav::topRow($tmRowItem) as $tmItem)
        @php $tmOn = in_array($tmItem['key'], $tmTrail, true); @endphp
        <li class="db-subnav-item{{ $tmOn ? ' is-current' : '' }}{{ !empty($tmItem['children']) ? ' has-pages' : '' }}">
            <a href="{{ $tmItem['href'] }}"@if ($tmOn && end($tmTrail) === $tmItem['key']) aria-current="page"@endif>
                {{ $tmItem['label'] }}@if (!empty($tmItem['children'])) <i class="bi bi-chevron-down" aria-hidden="true"></i>@endif
            </a>
            @if (!empty($tmItem['children']))
                <ul class="db-subnav-pages">
                    @foreach ($tmItem['children'] as $tmPage)
                        @php $tmPageOn = in_array($tmPage['key'], $tmTrail, true); @endphp
                        <li class="{{ $tmPageOn ? 'is-current' : '' }}"><a href="{{ $tmPage['href'] }}"@if ($tmPageOn) aria-current="page"@endif>{{ $tmPage['label'] }}</a></li>
                    @endforeach
                </ul>
            @endif
        </li>
    @endforeach
</ul>
