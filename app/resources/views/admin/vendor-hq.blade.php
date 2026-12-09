@extends('layouts.workspace')

@section('content')
{{-- /admin/vendor-hq: where a Digital Services vendor is headquartered, decided by
     a person with the vendor-review grant (VendorHqReview; the api's
     routers/vendor_hq_review.py owns the queue rule and every validation). A
     decision is stored in Postgres and the public map reads it on its next call.
     Every conditional phrase is precomputed here (a directive glued to a word
     character is not compiled). --}}
@php
    $queueCount = count($queue);
    $curatedCount = count($curated);
    $decidedCount = count($decided);
    $queueHeadline = $queueCount === 1 ? '1 vendor to review' : number_format($queueCount) . ' vendors to review';
    $curatedSummary = 'Corrected by the hand-edit CSV (' . number_format($curatedCount) . ')';
    $decidedSummary = 'Already decided (' . number_format($decidedCount) . ')';
@endphp
<x-db.workspace section="vendor-hq">


        <div class="mb-4">
            <div class="db-eyebrow">Admin · Digital Services vendors</div>
            <h1 class="mb-1">{{ $queueHeadline }}</h1>
            <p class="db-page-lead">
                Where is each vendor headquartered? The research job was unsure about these
                ({{ number_format($vendorCount) }} vendors on the Vendors page in all): its
                confidence was low or medium, or it named a different state or country than
                the address the vendor registered in PASSPort. States count the company the
                City pays; countries count its ultimate parent.
            </p>
        </div>

        <x-db.alert tone="info" class="mb-4">
            <strong>A decision is live.</strong> The Vendors page map uses it on its next
            load, and the public API within about 10 minutes (its responses are cached at
            the edge for 10 minutes). A decision wins over the hand-edit CSV, the research
            and PASSPort. &ldquo;Can&rsquo;t determine&rdquo; takes a vendor out of this
            queue and keeps the map&rsquo;s current answer. Every decision is logged with
            who made it.
        </x-db.alert>

        @if (!$available)
            <x-db.empty icon="hourglass-split" title="The Digital Services data is not loaded">
                The vendor list is empty in this environment, so there is nothing to review.
            </x-db.empty>
        @else
            <div class="mb-4">
                <input type="search" id="vhqFilter" class="form-control"
                       placeholder="Filter by vendor name, id or place…" autocomplete="off"
                       aria-label="Filter vendors">
            </div>

            @forelse ($queue as $it)
                @include('admin.vendor-hq-item', ['it' => $it, 'deciders' => $deciders])
            @empty
                <x-db.empty icon="check2-circle" title="Nothing waiting">
                    Every flagged vendor has a decision or a hand edit.
                </x-db.empty>
            @endforelse

            <details class="mt-4" id="vhqCurated">
                <summary class="h5">{{ $curatedSummary }}</summary>
                <p class="db-meta mt-2">These already have a correction in
                    <code>api/seed/vendor_hq_curated.csv</code>. A decision here wins over it.</p>
                @foreach ($curated as $it)
                    @include('admin.vendor-hq-item', ['it' => $it, 'deciders' => $deciders])
                @endforeach
            </details>

            <details class="mt-4" id="vhqDecided">
                <summary class="h5">{{ $decidedSummary }}</summary>
                <p class="db-meta mt-2">Newest first. A decision can be changed; the log keeps every version.</p>
                @foreach ($decided as $it)
                    @include('admin.vendor-hq-item', ['it' => $it, 'deciders' => $deciders])
                @endforeach
            </details>
        @endif

        <datalist id="vhqStates">
            @foreach (($vocab['states'] ?? []) as $s)
                <option value="{{ $s }}"></option>
            @endforeach
        </datalist>
        <datalist id="vhqCountries">
            @foreach (($vocab['countries'] ?? []) as $c)
                <option value="{{ $c }}"></option>
            @endforeach
        </datalist>
</x-db.workspace>

<script>
(function () {
    var filter = document.getElementById('vhqFilter');
    var items = Array.prototype.slice.call(document.querySelectorAll('.vhq-item'));
    if (filter) {
        filter.addEventListener('input', function () {
            var q = (filter.value || '').trim().toLowerCase();
            items.forEach(function (el) {
                el.style.display = !q || el.getAttribute('data-hay').indexOf(q) !== -1 ? '' : 'none';
            });
            // a match inside a collapsed section is useless unseen
            if (q) ['vhqCurated', 'vhqDecided'].forEach(function (id) {
                var d = document.getElementById(id);
                if (d) d.open = true;
            });
        });
    }

    var decideBase = @json(url('/admin/vendor-hq'));
    var csrf = @json(csrf_token());

    Array.prototype.forEach.call(document.querySelectorAll('.vhq-form'), function (form) {
        var custom = form.querySelector('.vhq-custom');
        function sync() {
            var d = form.querySelector('input[name="decision"]:checked');
            custom.hidden = !d || d.value !== 'custom';
        }
        Array.prototype.forEach.call(form.querySelectorAll('input[name="decision"]'), function (r) {
            r.addEventListener('change', sync);
        });

        form.addEventListener('submit', function (e) {
            e.preventDefault();
            var out = form.querySelector('.vhq-result');
            var d = form.querySelector('input[name="decision"]:checked');
            if (!d) { out.innerHTML = '<span class="text-danger">Choose a decision.</span>'; return; }
            var body = {
                decision: d.value,
                note: form.elements.note.value,
                source_url: form.elements.source_url.value
            };
            // Location fields only for a custom location: for research and
            // PASSPort the api freezes the values it resolved itself.
            if (d.value === 'custom') {
                ['company_city', 'company_state', 'company_country', 'parent_country'].forEach(function (k) {
                    body[k] = form.elements[k].value;
                });
            }
            out.textContent = 'Saving…';
            fetch(decideBase + '/' + encodeURIComponent(form.getAttribute('data-key')) + '/decision', {
                method: 'POST',
                headers: {'Content-Type': 'application/json', 'Accept': 'application/json',
                          'X-CSRF-TOKEN': csrf},
                body: JSON.stringify(body)
            }).then(function (r) {
                return r.json().catch(function () { return {}; })
                    .then(function (b) { return {status: r.status, body: b}; });
            }).then(function (res) {
                if (res.status === 200 && res.body.ok) {
                    var where = res.body.resolved || {};
                    var place = [where.city, where.state, where.country].filter(Boolean).join(', ') || 'not known';
                    out.innerHTML = '<span class="text-success"><i class="bi bi-check-circle"></i> Saved. The map now shows '
                        + escapeHtml(place) + '. Live on the public API within about 10 minutes.</span>';
                    return;
                }
                out.innerHTML = '<span class="text-danger">' + escapeHtml(detailOf(res)) + '</span>';
            }).catch(function (err) {
                out.innerHTML = '<span class="text-danger">' + escapeHtml(String(err)) + '</span>';
            });
        });
    });

    function detailOf(res) {
        var b = res.body || {};
        var d = b.detail !== undefined ? b.detail : (b.message || ('The server answered ' + res.status + '.'));
        return typeof d === 'string' ? d : JSON.stringify(d);
    }
    function escapeHtml(s) {
        return String(s).replace(/[&<>"']/g, function (c) {
            return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c];
        });
    }
})();
</script>
@endsection
