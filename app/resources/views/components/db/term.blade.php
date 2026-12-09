{{--
  A glossary term in running text (2026-10-18): links to its entry on /glossary and shows
  the one-sentence definition on hover. The wording lives ONLY in App\Custom\Glossary.
    <x-db.term slug="registered-amount">registered amount</x-db.term>
  An unknown slug renders the text unlinked (never a dead link).
--}}
@props(['slug'])
@php $t = \App\Custom\Glossary::get($slug); @endphp
@if ($t)<a href="{{ \App\Custom\Glossary::href($slug) }}" class="db-term" title="{{ $t['short'] }}">{{ $slot }}</a>@else{{ $slot }}@endif
