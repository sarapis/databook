{{-- The recommendation band (WORKSPACE-PLAN §3; Following plan §10b): while any recommended follow for this place
     is not yet followed, those follows, ticked as MyPlaces::recommended says (the school district unticked), one
     "Follow these" and "Not now"; all followed, one line. Every follow goes to the daily email (§3b). --}}
@php
    $bandOpen = array_values(array_filter($recs, fn ($r) => !$r['following']));
    $bandDone = count($recs) - count($bandOpen);
@endphp
@if ($recs)
<section class="db-my-card db-place-band mt-3" id="follow-here" aria-labelledby="follow-here-title" data-place="{{ $place['id'] }}">
    @if (!$followsRead)
        <p class="db-my-muted mb-0" id="follow-here-title"><i class="bi bi-bell" aria-hidden="true"></i> What you follow could not be read just now, so Databook cannot suggest follows here. Please try again shortly.</p>
    @elseif (!$bandOpen)
        <p class="mb-0" id="follow-here-title"><i class="bi bi-bell-fill" aria-hidden="true"></i> You follow {{ $bandDone }} {{ $bandDone === 1 ? 'thing' : 'things' }} here · <a href="{{ route('my.following') }}">Manage</a></p>
    @else
        <h2 class="fs-6 mb-1" id="follow-here-title"><i class="bi bi-bell" aria-hidden="true"></i> Hear when things change here</h2>
        <p class="db-my-muted small mb-2">In your daily email and your Feed. Untick any you don't want; you can stop each one later.@if ($bandDone) You follow {{ $bandDone }} here already.@endif</p>
        <form method="post" action="{{ route('my.places.follow', ['place' => $place['id']]) }}">
            @csrf
            @foreach ($bandOpen as $r)
                <div class="form-check">
                    <input class="form-check-input" type="checkbox" name="follow[]" value="{{ $r['key'] }}" id="rec-{{ $r['key'] }}" @checked($r['ticked'])>
                    <label class="form-check-label" for="rec-{{ $r['key'] }}"><strong>{{ $r['label'] }}</strong> <span class="db-my-muted">· {{ $r['what'] }}</span></label>
                </div>
            @endforeach
            <div class="d-flex gap-2 mt-2">
                <button class="db-btn db-btn-primary db-btn-sm" type="submit">Follow these</button>
                <button class="db-btn db-btn-ghost db-btn-sm" type="button" data-band-later>Not now</button>
            </div>
        </form>
        <script>
        (function () {
            var band = document.getElementById('follow-here'), key = 'db-place-band-' + band.dataset.place;
            // Each follow is offered once at a time (design review 2026-12-04, N15): while the band lists a follow, that
            // section's own Follow chip (place-follow-chips, data-rec) steps aside; "Not now" hands it back to the chip.
            var offered = Array.prototype.map.call(band.querySelectorAll('input[name="follow[]"]'), function (i) { return i.value; });
            function chips(show) {
                document.querySelectorAll('.db-place-chips [data-rec]').forEach(function (f) {
                    if (offered.indexOf(f.dataset.rec) !== -1) { if (show) { f.style.removeProperty('display'); } else { f.style.setProperty('display', 'none', 'important'); } }
                });
            }
            var hide = function () { band.hidden = true; chips(true); };
            try { if (sessionStorage.getItem(key)) { hide(); } } catch (e) {}
            band.querySelector('[data-band-later]').addEventListener('click', function () {
                try { sessionStorage.setItem(key, '1'); } catch (e) {}
                hide();
            });
            if (!band.hidden) {
                if (document.readyState === 'loading') { document.addEventListener('DOMContentLoaded', function () { chips(false); }); } else { chips(false); }
            }
        })();
        </script>
    @endif
</section>
@endif
