{{-- Where ONE displayed value came from (docs/VOLUNTEER-ANNOTATION-PLAN.md §6.1).

     <x-db.provenance-mark tier="ai">
         <dl><dt>Model</dt><dd>gemini-3.5-flash-lite, 12 Aug 2026</dd></dl>
     </x-db.provenance-mark>

     tier     derived | ai | reviewed | volunteer   (City-published data takes NO mark)
     compact  icon only (the word stays for screen readers) — dense tables, with a
              <x-db.provenance-legend> once on the page
     label    override the tier word ("AI-identified", "Reviewed · curated")
     annotate an href for "Is this right?" — omit until annotation ships
     item     `kind:id` of the value it marks, for "Report a problem with this value" (the
              panel offers it on every mark; without an item the report names what the
              mark sits in: its row, stat or heading; js/db-report.js)

     The slot is the panel body. With an empty slot the mark is a plain label, not a
     disclosure: a control that opens onto nothing is worse than none.

     ⚠ The tier must come from the DATA (the payload's provenance), never be inferred
     by the view from which column it rendered (plan §6.1). --}}
@props(['tier' => 'ai', 'compact' => false, 'label' => null, 'annotate' => null, 'item' => null])
@php
    $tiers = [
        'derived'   => ['Calculated', 'bi-calculator',  'Calculated by Databook from City data'],
        'ai'        => ['AI',         'bi-stars',       'Model output, not reviewed by a person'],
        'reviewed'  => ['Reviewed',   'bi-patch-check', 'Checked by a Databook reviewer'],
        'volunteer' => ['Volunteer',  'bi-people',      'Contributed by a volunteer'],   // owner, 2026-10-02: not "and reviewed" (a trusted volunteer's answer may not be)
    ];
    $t = $tiers[$tier] ?? $tiers['ai'];
    $word = $label ?? $t[0];
    $cls = 'db-prov db-prov--' . (isset($tiers[$tier]) ? $tier : 'ai') . ($compact ? ' db-prov--compact' : '');
    $hasPanel = trim((string) $slot) !== '';
    // ⚠ Linked only once the explainer page exists — a label that links to a 404
    // teaches readers to ignore it.
    $aboutHref = \Illuminate\Support\Facades\Route::has('about.provenance') ? route('about.provenance') : null;
@endphp
@if ($hasPanel)
<details {{ $attributes->merge(['class' => $cls]) }} data-db-prov>
    <summary aria-label="{{ $word }}: {{ $t[2] }}. Show where this came from."><i class="bi {{ $t[1] }}" aria-hidden="true"></i><span class="db-prov-word">{{ $word }}</span></summary>
    <div class="db-prov-panel" role="dialog" aria-label="Where this value came from">
        <div class="db-prov-panel-head"><i class="bi {{ $t[1] }}" aria-hidden="true"></i><strong>{{ $word }}</strong><span>{{ $t[2] }}</span></div>
        {{ $slot }}
        <div class="db-prov-panel-foot">
            @if ($aboutHref)<a href="{{ $aboutHref }}">What these labels mean</a>@else<span></span>@endif
            @if ($annotate)
                <a class="db-btn db-btn-sm db-btn-outline" href="{{ $annotate }}"><i class="bi bi-chat-square-text" aria-hidden="true"></i> Is this right?</a>
            @elseif (config('identity.enabled'))
                <a href="#report" class="db-prov-report" @if ($item) data-db-report-item="{{ $item }}" @else data-db-report-near @endif><i class="bi bi-flag" aria-hidden="true"></i> Report a problem with this value</a>
            @endif
        </div>
    </div>
</details>
@else
<span {{ $attributes->merge(['class' => $cls]) }} title="{{ $t[2] }}"><span class="db-prov-label"><i class="bi {{ $t[1] }}" aria-hidden="true"></i><span class="db-prov-word">{{ $word }}</span></span></span>
@endif
@once
<script>
// One open provenance panel at a time; Escape or an outside click closes it.
document.addEventListener('toggle', function (e) {
    var d = e.target;
    if (!d.matches || !d.matches('[data-db-prov]') || !d.open) return;
    document.querySelectorAll('[data-db-prov][open]').forEach(function (o) { if (o !== d) o.open = false; });
    // A mark near the right edge opens its panel leftward rather than off-screen.
    d.classList.remove('db-prov--flip');
    var panel = d.querySelector('.db-prov-panel');
    if (panel && panel.getBoundingClientRect().right > window.innerWidth - 8) d.classList.add('db-prov--flip');
}, true);
document.addEventListener('click', function (e) {
    document.querySelectorAll('[data-db-prov][open]').forEach(function (o) { if (!o.contains(e.target)) o.open = false; });
});
document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape') return;
    document.querySelectorAll('[data-db-prov][open]').forEach(function (o) { o.open = false; o.querySelector('summary').focus(); });
});
</script>
@endonce
