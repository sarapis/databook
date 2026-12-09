{{-- What a master agreement's figure is (2026-10-18, owner): shown wherever the figure is.
     The wording is the glossary's (App\Custom\Glossary, one owner); this note only links it. --}}
<p class="db-term-note small text-muted {{ $noteClass ?? 'mb-3' }}">
    <i class="bi bi-info-circle" aria-hidden="true"></i>
    <x-db.term slug="registered-amount">Registered amount</x-db.term>: {{ \App\Custom\Glossary::get('registered-amount')['short'] }}
    It is never money spent. <a href="{{ \App\Custom\Glossary::href('registered-amount') }}">More in the glossary</a>.
</p>
