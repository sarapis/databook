@extends('layouts.workspace')

@section('head')
@endsection

@section('content')
{{-- /my/places, Places (WORKSPACE-PLAN §3, owner 2026-12-01; was Where I Live, owner 2026-11-09): a person's
     saved places, one Home, each from a resident's point of view, in the owner's order: My home, Who
     represents me, What's happening near me, My services ("This place", "Who represents this place"… for a
     place that is not Home). MyPlaces passes the places, the one shown ($place), the api's GET /get/place/{bin}
     payload ($p; routers/place.py) and the recommended follows ($recs). Every figure and match is the api's.
     Each section says when its source could not be read, never zero. --}}
@php
    $num = fn ($v) => $v === null || $v === '' ? '—' : number_format((float) $v);
    $home = $p['home'] ?? null;
    $rep = $p['representatives'] ?? null;
    $near = $p['nearby'] ?? null;
    $svc = $p['services'] ?? null;
    $dist = $p['districts'] ?? [];
    $orgHref = fn ($o) => $o ? route('orgProfile', ['id' => $o['id'], 'orgslug' => \Illuminate\Support\Str::slug($o['name'] ?? '')]) : null;
    $cd = $place['cd'] ?? null;
    $cc = $place['cc'] ?? null;
    $sd = $place['sd'] ?? null;
    $isHome = (bool) ($place['is_home'] ?? false);
    $adding = $adding ?? false;
    // A capital project's forecast is MM/DD/YYYY text: written "March 2028", and marked once it has passed
    // (design review 2026-12-03, M13).
    $forecast = function ($v) {
        $t = trim((string) $v);
        if (preg_match('#^(\d{1,2})/(\d{1,2})/(\d{4})#', $t, $m)) $d = \Carbon\Carbon::create((int) $m[3], (int) $m[1], (int) $m[2]);
        elseif (preg_match('#^(\d{4})-(\d{2})-(\d{2})#', $t, $m)) $d = \Carbon\Carbon::create((int) $m[1], (int) $m[2], (int) $m[3]);
        else return $t !== '' ? $t : null;
        return \App\Custom\DateText::month($d->format('Y-m-d')) . ($d->isPast() ? ' (that date has passed)' : '');
    };
    // The building is named by its main address (BIN · BBL beneath); the address the person saved may be another of its entrances.
    $savedAs = trim((string) ($place['label'] ?? ''));
    $otherEntrance = $savedAs !== '' && $home && ($home['address'] ?? null)
        && stripos($savedAs, trim((string) $home['address'])) !== 0;
    if ($p) {
        $cd = $dist['cd'] ?? $cd;
        $cc = $dist['cc'] ?? $cc;
        $sd = $dist['sd'] ?? $sd;
    }
@endphp
<x-db.workspace section="place" width="1120px">
    <h1 class="db-my-welcome">Places</h1>
    @if (session('my_ok'))
        <x-db.alert tone="success" class="mb-3">{{ session('my_ok') }}</x-db.alert>
    @endif
    @if (session('my_error'))
        <x-db.alert tone="warning" class="mb-3">{{ session('my_error') }}</x-db.alert>
    @endif

    @if (!empty($placeHidden))
        <div class="db-my-card"><p class="mb-0 db-my-muted"><i class="bi bi-eye-slash" aria-hidden="true"></i> Not shown while you view as someone: a saved address is private to the person.</p></div>
    @else
    <div class="db-places">
        {{-- ── The sidebar: Your places, then the page's sections (WORKSPACE-PLAN §3) ── --}}
        <aside class="db-places-side">
            <nav aria-label="Your places">
                <h2 class="db-places-side-title">Your places</h2>
                <ul class="db-places-list">
                    @foreach ($places as $pl)
                        <li>
                            <a href="{{ route('my.places.show', ['place' => $pl['id']]) }}" @if ($place && $pl['id'] === $place['id'] && !$adding) aria-current="page" @endif>
                                <span class="db-places-name">{{ $pl['name'] }}@if ($pl['is_home'] && strcasecmp(trim($pl['name']), 'Home') !== 0)<span class="db-badge db-badge-info ms-1">Home</span>@endif</span>
                                <span class="db-places-addr">{{ $pl['label'] }}</span>
                            </a>
                        </li>
                    @endforeach
                </ul>
                @if (count($places) < \App\Identity\Places::MAX)
                    <a class="db-btn db-btn-outline db-btn-sm mt-2" href="{{ route('my.places', ['add' => 1]) }}"><i class="bi bi-plus-lg" aria-hidden="true"></i> Add a place</a>
                @endif
            </nav>
            @if ($place && $p && !$adding)
                <nav aria-label="On this page" class="db-places-toc">
                    <h2 class="db-places-side-title">On this page</h2>
                    <a href="#home">{{ $isHome ? 'My home' : 'This place' }}</a><a href="#represent">{{ $isHome ? 'Who represents me' : 'Who represents this place' }}</a><a href="#nearby">{!! $isHome ? "What's happening near me" : "What's happening near here" !!}</a><a href="#services">{{ $isHome ? 'My services' : 'Services here' }}</a>
                </nav>
            @endif
        </aside>
        {{-- On a phone the places list and "On this page" are rows that scroll: each fades the side that has more, by the
             workspace row's classes (components/db/workspace-row; design review 2026-12-04, N16). --}}
        <script>
        (function () {
            document.querySelectorAll('.db-places-list, .db-places-toc').forEach(function (row) {
                function edges() {
                    var max = row.scrollWidth - row.clientWidth;
                    row.classList.toggle('has-more-left', max > 2 && row.scrollLeft > 2);
                    row.classList.toggle('has-more-right', max - row.scrollLeft > 2);
                }
                edges();
                row.addEventListener('scroll', edges, { passive: true });
                window.addEventListener('resize', edges);
            });
        })();
        </script>

        <div class="db-places-main">
        @if ($adding)
            <section class="db-my-card" aria-labelledby="add-place">
                <h2 class="fs-6" id="add-place">{{ $places ? 'Add a place' : 'Add your first place' }}</h2>
                <p class="db-my-muted">{{ $places ? 'Give it a name and its address.' : 'Your first place is your Home: the address "Who represents me" uses.' }} Each place gathers its building, who represents it, what is happening nearby and its local services. Only you see your places.</p>
                @include('my.partials.place-address-form', ['af' => 'add', 'action' => route('my.places.store'), 'withName' => true, 'button' => 'Save this place', 'afError' => session('place_address_error')])
            </section>
        @elseif ($place)
        <div class="db-place-head">
            <p class="db-place-address mb-0"><i class="bi {{ $isHome ? 'bi-house' : 'bi-geo-alt' }}" aria-hidden="true"></i> <strong>{{ $place['name'] }}</strong> · {{ $place['label'] }}
                @if ($isHome && strcasecmp(trim($place['name']), 'Home') !== 0)<span class="db-badge db-badge-info ms-1">Home</span>@endif</p>
            @php $placeIds = \App\Custom\PlaceLabel::ids($place['bin'] ?? null, $place['bbl'] ?? null); @endphp
            @if ($placeIds !== '')<p class="db-place-ids mb-1">{{ $placeIds }}</p>@endif
            {{-- Its actions in view (design review 2026-12-03, m5; Board 5): each opens its own small form. --}}
            <div class="db-place-actions">
            <details class="db-place-manage" name="place-manage">
                <summary>Rename</summary>
                <div class="db-my-card mt-2">
                    <form method="post" action="{{ route('my.places.update', ['place' => $place['id']]) }}" class="d-flex flex-wrap gap-2 align-items-end">
                        @csrf
                        <input type="hidden" name="action" value="rename">
                        <div><label for="placeRename" class="form-label small mb-1">Name</label>
                            <input id="placeRename" name="name" type="text" class="db-input" maxlength="40" value="{{ $place['name'] }}" required></div>
                        <button class="db-btn db-btn-outline db-btn-sm" type="submit">Rename</button>
                    </form>
                </div>
            </details>
            <details class="db-place-manage" name="place-manage" @if (session('place_manage_open') === 'address') open @endif>
                <summary>Change address</summary>
                <div class="db-my-card mt-2">
                    @include('my.partials.place-address-form', ['af' => 'move', 'action' => route('my.places.update', ['place' => $place['id']]), 'extra' => ['action' => 'address'], 'button' => 'Change the address', 'afError' => session('place_address_error')])
                </div>
            </details>
            @if (!$isHome)
                <form method="post" action="{{ route('my.places.update', ['place' => $place['id']]) }}" class="db-place-action-form">@csrf<input type="hidden" name="action" value="home">
                    <button class="db-place-action-link" type="submit">Make this my home</button></form>
            @endif
            <details class="db-place-manage" name="place-manage">
                <summary>Remove</summary>
                <div class="db-my-card mt-2">
                    <p class="small mb-2">Remove {{ $place['name'] }} from your places? Your follow of what happens near it stops; your other follows stay.</p>
                    <form method="post" action="{{ route('my.places.update', ['place' => $place['id']]) }}">@csrf<input type="hidden" name="action" value="remove">
                        <button class="db-btn db-btn-outline db-btn-sm" type="submit">Remove {{ $place['name'] }}</button></form>
                </div>
            </details>
            </div>
        </div>

        @include('my.partials.place-follow-band')

        @if (!$p)
            <x-db.alert tone="warning" class="mt-3">
                @if (empty($place['bin']))
                    We could not find a building for this address, so only its districts are shown. Try saving it again by picking it from the list as you type.
                @else
                    The details for your address could not be loaded just now. Its building and districts are linked below; please try again shortly.
                @endif
            </x-db.alert>
            <div class="db-my-card db-my-list mt-3">
                @foreach ($placeLinks as [$plLabel, $plUrl, $plWhat])
                    <div class="db-my-row"><div class="db-my-row-main"><a href="{{ $plUrl }}">{{ $plLabel }}</a><span class="db-my-muted">{{ $plWhat }}</span></div></div>
                @endforeach
            </div>
        @else

        {{-- ── The map: the building and its community and council district outlines (the api's
             `map`; NYC Open Data's boundary files). No point, no map; an outline that could not be
             read is left off and the legend says so. --}}
        @php $mp = $p['map'] ?? null; $outl = collect($mp['outlines'] ?? [])->keyBy('type'); @endphp
        @if ($mp && $mp['point'])
            <figure class="db-my-card db-place-figure mt-3">
                <div id="placeMap" class="db-place-map" role="img" aria-label="Map of {{ $place['label'] }} with its community and council districts"></div>
                <figcaption class="db-place-legend">
                    <span><i class="bi bi-geo-alt-fill" aria-hidden="true"></i> Your building</span>
                    @foreach (['cd' => $cd ? \App\Custom\DistrictName::name('cd', $cd) : null, 'cc' => $cc ? 'Council District ' . $cc : null] as $t => $lab)
                        @if ($lab)
                            @if ($outl->has($t))
                                <span><span class="db-place-swatch db-place-swatch-{{ $t }}" aria-hidden="true"></span> {{ $lab }}</span>
                            @else
                                <span class="db-my-muted">{{ $lab }}: outline could not be read just now</span>
                            @endif
                        @endif
                    @endforeach
                </figcaption>
            </figure>
        @endif

        {{-- ── 1. My home ─────────────────────────────────────────────────────── --}}
        <h2 class="db-my-section" id="home">{{ $isHome ? 'My home' : 'This place' }}</h2>
        @include('my.partials.place-follow-chips', ['chipSection' => 'home'])
        <section class="db-my-card" aria-labelledby="home">
            @if (!($home['available'] ?? false))
                <p class="db-my-muted mb-2">Your building's record could not be read just now.</p>
            @elseif (!($home['found'] ?? false))
                <p class="db-my-muted mb-2">Databook has no building record for this address yet.</p>
            @else
                @php $homeFacts = implode(' · ', array_filter([$home['year_built'] ? 'Built ' . $home['year_built'] : null, $home['units'] !== null ? $num($home['units']) . ' homes' : null])); @endphp
                <p class="mb-1"><x-db.place :address="$home['address']" :bin="$p['bin'] ?? ($place['bin'] ?? null)" :bbl="$home['bbl'] ?? ($place['bbl'] ?? null)" /></p>
                <p class="mb-2">@if ($homeFacts !== '')<span class="db-my-muted">{{ $homeFacts }}</span>@endif
                    @if ($home['housing']['rent_stabilized'] ?? false)<span class="db-badge db-badge-info ms-1">Likely rent stabilized</span>@endif
                    @if ($home['housing']['is_nycha'] ?? false)<span class="db-badge db-badge-info ms-1">NYCHA public housing</span>@endif
                </p>
                @if ($otherEntrance)
                    <p class="db-my-muted small mb-2">This is the building's main address. You saved it as {{ $savedAs }}.</p>
                @endif
                @if ($home['housing'])
                    <x-db.stat-grid class="mb-2">
                        <x-db.stat label="Open HPD violations" :sub="$num($home['housing']['total_violations']) . ' recorded in total'">{{ $num($home['housing']['open_violations']) }}</x-db.stat>
                        <x-db.stat label="HPD complaints" sub="on record">{{ $num($home['housing']['complaints']) }}</x-db.stat>
                        <x-db.stat label="Evictions" sub="Executed by City marshals">{{ $num($home['housing']['evictions']) }}</x-db.stat>
                    </x-db.stat-grid>
                @else
                    <p class="db-my-muted">Housing records (violations, complaints, evictions) could not be read just now.</p>
                @endif
                @if ($home['owner'])
                    <div class="db-my-row">
                        <div class="db-my-row-main">
                            <span class="db-my-muted">Registered owner (HPD)</span>
                            <span class="db-my-row-title">{{ $home['owner']['registered'] ?: ($home['owner']['on_tax_roll'] ?: '—') }}</span>
                            @if ($home['owner']['head_officer'])<span class="db-my-muted">Head officer: {{ $home['owner']['head_officer'] }}</span>@endif
                        </div>
                        @if (!empty($home['bbl']))
                            <a href="{{ route('owner', ['bbl' => $home['bbl']]) }}">{{ $home['owner']['buildings'] ? $num($home['owner']['buildings']) . ' ' . \Illuminate\Support\Str::plural('building', (int) $home['owner']['buildings']) . ' in this owner portfolio' : 'Who owns this lot' }} <span aria-hidden="true">&rarr;</span></a>
                        @endif
                    </div>
                @endif
            @endif
            <p class="db-my-footer"><a href="{{ route('building', ['bin' => $p['bin']]) }}">Your building's full record: violations, complaints, permits and sales <span aria-hidden="true">&rarr;</span></a></p>
        </section>

        {{-- ── 2. Who represents me ────────────────────────────────────────────── --}}
        <h2 class="db-my-section" id="represent">{{ $isHome ? 'Who represents me' : 'Who represents this place' }}</h2>
        @include('my.partials.place-follow-chips', ['chipSection' => 'represent'])
        <section class="db-my-card db-my-list" aria-labelledby="represent">
            @php $council = $rep['council'] ?? []; $cb = $rep['community_board'] ?? []; @endphp
            <div class="db-my-row">
                <div class="db-my-row-main">
                    <span class="db-my-muted">{{ ($council['district'] ?? null) ? 'City Council, District ' . $council['district'] : 'City Council' }}</span>
                    @if ($council['member'] ?? null)
                        <span class="db-my-row-title">{{ $council['member']['name'] }}</span>
                    @elseif (!($council['member_read'] ?? true))
                        <span class="db-my-muted">The Council's member list could not be read just now.</span>
                    @elseif ($council['district'] ?? null)
                        <span class="db-my-muted">No member on record for this district today.</span>
                    @else
                        <span class="db-my-muted">Your council district could not be read.</span>
                    @endif
                </div>
                <span class="db-place-links">
                    @if ($council['url'] ?? null)<a href="{{ $council['url'] }}" rel="noopener">Council office <i class="bi bi-box-arrow-up-right" aria-hidden="true"></i></a>@endif
                    @if ($council['district'] ?? null)<a href="{{ \App\Http\Controllers\MyPlace::districtUrl('cc', $council['district']) }}">District data</a>@endif
                </span>
            </div>
            <div class="db-my-row">
                <div class="db-my-row-main">
                    <span class="db-my-muted">{{ ($cb['name_parts'] ?? null) ? 'Community board, ' . $cb['name_parts'][0] . ' ' . $cb['name_parts'][1] : 'Community board' }}</span>
                    @if ($cb['org'] ?? null)
                        <a class="db-my-row-title" href="{{ $orgHref($cb['org']) }}">{{ $cb['org']['name'] }}</a>
                        @if ($cb['org']['meeting'])<span class="db-my-muted">Board meeting: {{ $cb['org']['meeting'] }}</span>@endif
                    @elseif ($cb['district'] ?? null)
                        <span class="db-my-muted">The board's record could not be read just now.</span>
                    @else
                        <span class="db-my-muted">Your community district could not be read.</span>
                    @endif
                </div>
                <span class="db-place-links">
                    @if ($cb['org']['url'] ?? null)<a href="{{ $cb['org']['url'] }}" rel="noopener">Board's website <i class="bi bi-box-arrow-up-right" aria-hidden="true"></i></a>@endif
                    @if ($cb['district'] ?? null)<a href="{{ \App\Http\Controllers\MyPlace::districtUrl('cd', $cb['district']) }}">District data</a>@endif
                </span>
            </div>
            @foreach ($rep['state_federal'] ?? [] as $sf)
                <div class="db-my-row">
                    <div class="db-my-row-main">
                        <span class="db-my-muted">{{ $sf['office'] }}</span>
                        @if ($sf['district'])
                            <span class="db-my-row-title">District {{ $sf['district'] }}</span>
                        @else
                            <span class="db-my-muted">This district could not be read just now (NYC Open Data).</span>
                        @endif
                    </div>
                    @if ($sf['url'])<span class="db-place-links"><a href="{{ $sf['url'] }}" rel="noopener">Who represents you <i class="bi bi-box-arrow-up-right" aria-hidden="true"></i></a></span>@endif
                </div>
            @endforeach
        </section>

        {{-- ── 3. What's happening near me ─────────────────────────────────────── --}}
        <h2 class="db-my-section" id="nearby">{!! $isHome ? "What's happening near me" : "What's happening near here" !!}</h2>
        @include('my.partials.place-follow-chips', ['chipSection' => 'nearby'])
        @php $cap = $near['capital'] ?? []; $hear = $near['hearings'] ?? null; $disc = $near['discretionary'] ?? null; @endphp

        <section class="db-my-card mb-3" aria-labelledby="nearby-hearings">
            <h3 class="db-my-card-title" id="nearby-hearings">Council hearings about your district</h3>
            @if (!$hear)
                <p class="db-my-muted mb-0">Your council district could not be read.</p>
            @elseif (!$hear['available'])
                <p class="db-my-muted mb-0">The Council's hearing calendar could not be read just now.</p>
            @else
                <p class="db-my-muted mb-1">Upcoming hearings, in the next {{ $hear['days'] }} days, with an agenda item that names Council District {{ $cc }}
                    <x-db.provenance-mark tier="derived"><p class="mb-0">Found by Databook in the Council's own agenda text: an item about a place names its Council district ("… Council District {{ $cc }}"). An item that names only a street or a community board is not found this way.</p></x-db.provenance-mark></p>
                <div class="db-my-list">
                    @forelse ($hear['events'] as $e)
                        <div class="db-my-row">
                            <div class="db-my-row-main">
                                <span class="db-my-row-title">{{ $e['when'] ?? $e['date'] }} · {{ $e['committee'] }}</span>
                                @foreach ($e['items'] as $it)<span>{{ $it }}</span>@endforeach
                                @if ($e['more_items'])<span class="db-my-muted">and {{ $e['more_items'] }} more</span>@endif
                                @if ($e['location'])<span class="db-my-muted">{{ $e['location'] }}</span>@endif
                            </div>
                            @if ($e['url'])<a href="{{ $e['url'] }}" rel="noopener">Agenda <i class="bi bi-box-arrow-up-right" aria-hidden="true"></i></a>@endif
                        </div>
                    @empty
                        <p class="db-my-muted mb-0">None on the calendar now.</p>
                    @endforelse
                </div>
                <p class="db-my-footer"><a href="{{ route('council') }}">Every Council hearing <span aria-hidden="true">&rarr;</span></a></p>
            @endif
        </section>

        <section class="db-my-card mb-3" aria-labelledby="nearby-capital">
            <h3 class="db-my-card-title" id="nearby-capital">Capital projects</h3>
            @php $cdc = $cap['cd'] ?? null; $ccc = $cap['cc'] ?? null; $act = $cap['active'] ?? null; @endphp
            @if (!$cdc && !$ccc)
                <p class="db-my-muted mb-0">Your districts could not be read.</p>
            @else
                <x-db.stat-grid class="my-2">
                    @foreach ([['cd', \App\Custom\DistrictName::name('cd', $cd), $cdc], ['cc', 'Council District ' . $cc, $ccc]] as [$t, $lab, $c])
                        @if ($c)
                            <x-db.stat :label="$lab" :sub="($c['available'] ?? false) ? $num($c['in_construction']) . ' in construction · ' . $num($c['completed']) . ' completed' : 'could not be read just now'">
                                @if ($c['available'] ?? false)<a href="{{ \App\Http\Controllers\MyPlace::districtUrl($t, $t === 'cd' ? $cd : $cc, 'projects') }}">{{ $num($c['projects']) }} projects</a>@else — @endif
                            </x-db.stat>
                        @endif
                    @endforeach
                </x-db.stat-grid>
                @if ($act && ($act['available'] ?? false) && $act['rows'])
                    <p class="db-my-muted mb-1">Largest in construction or being procured in {{ \App\Custom\DistrictName::name('cd', $cd) }}</p>
                    <div class="db-my-list">
                        @foreach ($act['rows'] as $pr)
                            <div class="db-my-row">
                                <div class="db-my-row-main">
                                    <a class="db-my-row-title" href="{{ url('/p/' . rawurlencode($pr['id']) . '_' . \Illuminate\Support\Str::slug($pr['description'] ?? '')) }}">{{ $pr['description'] }}</a>
                                    <span class="db-my-muted">{{ $pr['agency'] }} · {{ $pr['phase'] }}{{ $pr['forecast_completion'] ? ' · forecast to finish ' . $forecast($pr['forecast_completion']) : '' }}</span>
                                </div>
                                <span class="db-my-muted text-nowrap">{{ \App\Custom\Money::short($pr['planned_total_usd'], '—') }} planned</span>
                            </div>
                        @endforeach
                    </div>
                @elseif ($act && !($act['available'] ?? false))
                    <p class="db-my-muted mb-0">The district's project list could not be read just now.</p>
                @endif
            @endif
        </section>

        <section class="db-my-card mb-3" aria-labelledby="nearby-discretionary">
            <h3 class="db-my-card-title" id="nearby-discretionary">Council discretionary funding</h3>
            @if (!$disc)
                <p class="db-my-muted mb-0">Your council district could not be read.</p>
            @elseif (!$disc['available'])
                <p class="db-my-muted mb-0">The Council's funding records could not be read just now.</p>
            @elseif (!$disc['awards'])
                <p class="db-my-muted mb-0">No award on record to an organization in Council District {{ $cc }}.</p>
            @else
                <p class="mb-1">Fiscal year {{ $disc['fiscal_year'] }}: {{ $num($disc['awards']) }} awards to {{ $num($disc['organizations']) }} organizations located in Council District {{ $cc }}, {{ \App\Custom\Money::short($disc['amount'], '—') }} in all
                    <x-db.provenance-mark tier="derived"><p class="mb-0">Added up by Databook from the Council's discretionary funding disclosure, every award as published (cleared and pending). An award is placed by the address of the organization that receives it, whichever Council member funded it.</p></x-db.provenance-mark></p>
                <div class="db-my-list">
                    @foreach ($disc['top'] as $t)
                        <div class="db-my-row">
                            <div class="db-my-row-main">
                                <span class="db-my-row-title">{{ $t['organization'] }}</span>
                                <span class="db-my-muted">{{ $t['sources'] }}</span>
                            </div>
                            <span class="db-my-muted text-nowrap">{{ \App\Custom\Money::short($t['amount'], '—') }}</span>
                        </div>
                    @endforeach
                </div>
                <p class="db-my-footer"><a href="{{ \App\Http\Controllers\MyPlace::districtUrl('cc', $cc, 'city-council-discretionary') }}">Every award in the district <span aria-hidden="true">&rarr;</span></a></p>
            @endif
        </section>

        {{-- ── 4. My services ──────────────────────────────────────────────────── --}}
        <h2 class="db-my-section" id="services">{{ $isHome ? 'My services' : 'Services here' }}</h2>
        @include('my.partials.place-follow-chips', ['chipSection' => 'services'])
        <section class="db-my-card db-my-list" aria-labelledby="services">
            @php $schools = $svc['schools'] ?? []; @endphp
            <div class="db-my-row">
                <div class="db-my-row-main">
                    <span class="db-my-muted">{{ $sd ? 'Zoned schools, School District ' . $sd : 'Zoned schools' }}</span>
                    @forelse ($schools as $s)
                        @if ($s['school_code'])
                            <a class="db-my-row-title" href="{{ url('/s/' . $s['school_code'] . '-' . ($s['school_slug'] ?: strtolower($s['school_code'])) . '/enrollment') }}">{{ $s['label'] }}</a><span class="db-my-muted">{{ $s['name'] }}</span>
                        @else
                            <span class="db-my-row-title">{{ $s['label'] }}</span><span class="db-my-muted">{{ $s['name'] }}</span>
                        @endif
                    @empty
                        <span class="db-my-muted">No zoned school was found for this address (the City's school-zone lookup may be unavailable, or the address may have no zone).</span>
                    @endforelse
                </div>
                @if ($sd)<span class="db-place-links"><a href="{{ \App\Http\Controllers\MyPlace::districtUrl('sd', $sd) }}">District's schools</a></span>@endif
            </div>
            <div class="db-my-row">
                <div class="db-my-row-main"><span class="db-my-muted">Police precinct</span>
                    <span class="db-my-row-title">{{ $svc['police']['precinct'] ?? null ? 'Precinct ' . $svc['police']['precinct'] : '—' }}</span></div>
                @if ($svc['police']['url'] ?? null)<span class="db-place-links"><a href="{{ $svc['police']['url'] }}" rel="noopener">Precinct page <i class="bi bi-box-arrow-up-right" aria-hidden="true"></i></a></span>@endif
            </div>
            <div class="db-my-row">
                <div class="db-my-row-main"><span class="db-my-muted">Fire company</span><span class="db-my-row-title">{{ $svc['fire_company'] ?? '—' }}</span></div>
            </div>
            <div class="db-my-row">
                <div class="db-my-row-main"><span class="db-my-muted">Sanitation district</span><span class="db-my-row-title">{{ $svc['sanitation']['name'] ?? ($svc['sanitation']['district'] ?? '—') }}</span></div>
            </div>
            <div class="db-my-row">
                <div class="db-my-row-main"><span class="db-my-muted">Health center district</span><span class="db-my-row-title">{{ $svc['health'] ?? '—' }}</span></div>
            </div>
            <div class="db-my-row">
                <div class="db-my-row-main"><span class="db-my-muted">ZIP code</span><span class="db-my-row-title">{{ $svc['zipcode'] ?? '—' }}</span></div>
            </div>
        </section>
        {{-- Board 5's close (design review 2026-12-03, m5): this place's changes in the Feed, and where how you hear is set. --}}
        <p class="mb-1 mt-3"><a href="{{ route('my.dashboard', ['from' => ['places']]) }}">Recent changes at your places, in your feed <i class="bi bi-arrow-right" aria-hidden="true"></i></a></p>
        <p class="db-my-muted small mb-2">How you hear about each of these, in your email or only in your feed, is set on <a href="{{ route('my.following') }}">Following</a>.</p>
        <p class="db-my-footer">The districts come from the City's lot records (PLUTO); the State and Congressional ones from NYC Open Data's district maps.</p>
        @endif
        @endif
        </div>
    </div>
    @endif
</x-db.workspace>
@endsection

@section('scripts')
@if (!empty($p['map']['point']))
@include('sub.maplibre')
<script>
document.addEventListener('DOMContentLoaded', function () {
    var el = document.getElementById('placeMap'), m = @json($p['map']);
    if (!window.DBBasemap || !el) { return; }
    // Colours are the design tokens, read from the page, never typed here.
    var css = getComputedStyle(document.documentElement);
    var tok = function (n) { return css.getPropertyValue(n).trim(); };
    // The view fits the community district, the neighbourhood (a council district can run into the
    // harbour); the council outline alone when there is no community one.
    var outlines = m.outlines || [], fit = null, T = DBMapTheme;
    // The key above the map draws each outline as the map does: the type's colour on every map (DBMapTheme).
    document.querySelectorAll('.db-place-swatch-cd, .db-place-swatch-cc').forEach(function (sw) {
        sw.style.borderTopColor = T.colour(sw.classList.contains('db-place-swatch-cc') ? 'cc' : 'cd');
    });
    outlines.forEach(function (o) { if (!fit || o.type === 'cd') { fit = DBBasemap.bounds(o.geometry); } });
    var view = fit ? { bounds: fit, fitBoundsOptions: { padding: 12 } } : { center: [m.point.lng, m.point.lat], zoom: 15 };
    var map = DBBasemap.small(el, view, function (map) {
        var under = DBBasemap.beneathLabels(map);
        outlines.forEach(function (o, i) {
            map.addSource('db-outline' + i, { type: 'geojson', data: { type: 'Feature', geometry: o.geometry, properties: {} } });
            if (o.type === 'cd') {
                map.addLayer({ id: 'db-outline' + i + '-fill', type: 'fill', source: 'db-outline' + i,
                    paint: { 'fill-color': T.colour('cd'), 'fill-opacity': T.shape.fill } }, under);
                map.addLayer({ id: 'db-outline' + i, type: 'line', source: 'db-outline' + i,
                    paint: { 'line-color': T.colour('cd'), 'line-width': T.shape.line } }, under);
            } else {
                map.addLayer({ id: 'db-outline' + i, type: 'line', source: 'db-outline' + i,
                    paint: { 'line-color': T.colour(o.type), 'line-width': T.shape.line, 'line-dasharray': T.dash } }, under);
            }
        });
    });
    var pin = new maplibregl.Marker({ color: tok('--db-primary') }).setLngLat([m.point.lng, m.point.lat]).addTo(map);
    pin.getElement().setAttribute('title', 'Your building');
    pin.getElement().setAttribute('aria-label', 'Your building');
});
</script>
@endif
@endsection
