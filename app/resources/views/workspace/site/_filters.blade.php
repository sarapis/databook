{{-- A list's filter links, WordPress's "All (12) | Published (8) | Drafts (3)"
     (docs/MANAGE-SITE-REDESIGN-PLAN.md §3). $filters: [key => [label, count]]; $show the
     current key; $route and $params where each link goes (with `show`). A filter with
     nothing in it is left out, but All always shows. --}}
<nav class="db-list-filters" aria-label="Filter">
    @php $first = true; @endphp
    @foreach ($filters as $key => [$label, $count])
        @continue($key !== 'all' && $count === 0)
        @unless ($first)<span class="db-list-filters-sep" aria-hidden="true">|</span>@endunless
        @php $first = false; @endphp
        <a href="{{ route($route, $params + ($key === 'all' ? [] : ['show' => $key])) }}"@if ($show === $key) aria-current="true" class="is-active"@endif>{{ $label }} <span class="db-list-filters-n">({{ $count }})</span></a>
    @endforeach
</nav>
