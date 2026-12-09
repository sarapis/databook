{{-- <x-db.toc :items="$toc" /> — a page's contents: a sticky sidebar from `md` up, a closed
     "Contents" disclosure below it, and the section the reader is in highlighted as they scroll
     (js/db-toc.js, which also measures the pinned chrome so the sidebar and every in-page jump
     clear it). Living reference: /sites/ops/styleguide#toc.
     items: [id, label] pairs (extra elements are ignored), or ['id', 'label', 'badge', 'tone']
     for a count badge (tone: neutral | danger | info). Labels are TEXT, escaped here.
     :numbered prefixes 1., 2., … for a page whose headings are numbered.
     ⚠ Put it in the page's left column (`col-md-3`) WITHOUT `d-none`: that column holds the
     mobile disclosure. One per page — test_toc_component.py. --}}
@props(['items' => [], 'title' => 'Contents', 'numbered' => false])
@php
    $tocLinks = '';
    $tocCount = 0;
    foreach ($items as $it) {
        $tocId = $it['id'] ?? $it[0];
        $tocLabel = $it['label'] ?? $it[1];
        $tocCount++;
        $tocLinks .= '<a href="#' . e($tocId) . '">'
            . ($numbered ? '<span class="db-toc-num">' . $tocCount . '.</span>' : '')
            . '<span class="db-toc-label">' . e($tocLabel) . '</span>'
            . (isset($it['badge']) && $it['badge'] !== null && $it['badge'] !== ''
                ? '<span class="db-badge db-badge-' . e($it['tone'] ?? 'neutral') . '">' . e($it['badge']) . '</span>'
                : '')
            . '</a>';
    }
@endphp
@if($tocCount)
<nav {{ $attributes->merge(['class' => 'db-toc d-none d-md-block']) }} data-db-toc aria-label="{{ $title }}">
    <div class="db-toc-title">{{ $title }}</div>
    {!! $tocLinks !!}
</nav>
<details class="db-toc-mobile d-md-none" data-db-toc>
    <summary>{{ $title }} <span class="db-toc-count">{{ $tocCount }} sections</span></summary>
    <nav aria-label="{{ $title }}">{!! $tocLinks !!}</nav>
</details>
@once
<script src="{{ asset('js/db-toc.js') }}?v={{ filemtime(public_path('js/db-toc.js')) }}" defer></script>
@endonce
@endif
