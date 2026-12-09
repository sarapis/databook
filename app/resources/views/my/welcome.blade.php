@extends('layouts.workspace')

@section('content')
{{-- /my/welcome, the optional step after sign-up (docs/WORKSPACE-PLAN.md §7; MyWelcome). Work is asked
     first; the home address is an OPTIONAL part (owner, 2026-12-01), never needed to finish; Skip goes
     to the Feed. Answers fill the Work tab's situation and Where I live, nothing else. --}}
{{-- SignupWelcome board (design review 2026-12-03, m17): a signup step, so no Workspace row (section "welcome"),
     "Your account is ready", two numbered questions, the job fields open where "I work for the City" is ticked. --}}
<x-db.workspace section="welcome" width="720px">
    <h1 class="db-my-welcome">Your account is ready</h1>
    @if (!empty($welcomeHidden))
        <div class="db-my-card"><p class="mb-0 db-my-muted"><i class="bi bi-eye-slash" aria-hidden="true"></i> Not shown while you view as someone: these answers are private to the person.</p></div>
    @else
    <p class="mb-3">Two optional questions, so Databook can show you what matters to you and suggest what to follow. Only you see your answers, and you can change them any time.</p>
    <form method="post" action="{{ route('my.welcome.save') }}" id="welcomeForm" autocomplete="off">
        @csrf
        <section class="db-my-card mb-3" aria-labelledby="welcome-work">
            <h2 class="fs-5" id="welcome-work">1. You and the City</h2>
            <p class="mb-1">Do you work at, want to work at, or do business with the City?</p>
            <p class="db-my-muted small mb-2">Tick any that fit, or none.</p>
            @foreach ([['staff', 'I work for the City', 'See your job, your pay, your career and your agency.'],
                       ['prospective', 'I want to work for the City', 'Follow titles, exams and job postings.'],
                       ['vendor', 'I do business with the City', 'Follow your company\'s contracts, payments and open solicitations.']] as [$k, $label, $what])
                <div class="form-check mb-2">
                    <input class="form-check-input" type="checkbox" name="{{ $k }}" value="1" id="welcome-{{ $k }}" @checked($sit[$k] ?? false)>
                    <label class="form-check-label" for="welcome-{{ $k }}"><strong>{{ $label }}</strong> <span class="db-my-muted d-block small">{{ $what }}</span></label>
                </div>
                @if ($k === 'staff')
                    <div class="db-welcome-job mb-2" id="welcome-job">
                        <div class="row g-2">
                            <div class="col-sm-6"><label for="welcome-job-title" class="form-label small mb-1">Your title <span class="db-my-muted">(its name or code)</span></label>
                                <input id="welcome-job-title" name="job_title" type="text" class="db-input w-100" maxlength="120" placeholder="Highways and Sewers Inspector"></div>
                            <div class="col-sm-6"><label for="welcome-job-org" class="form-label small mb-1">Your agency</label>
                                <select id="welcome-job-org" name="job_org" class="form-select">
                                    <option value="">Choose…</option>
                                    @foreach ($agencies as $a)<option value="{{ $a['org_id'] }}">{{ $a['agency'] }}</option>@endforeach
                                </select></div>
                        </div>
                        <p class="db-my-muted small mt-1 mb-0">Optional. You can find your job on Work instead, by your name on the Civil List.</p>
                    </div>
                @endif
            @endforeach
        </section>
        <section class="db-my-card mb-3" aria-labelledby="welcome-place">
            <h2 class="fs-5" id="welcome-place">2. Where you live <span class="db-my-muted fs-6 fw-normal">(optional)</span></h2>
            @if ($place)
                <p class="mb-0"><i class="bi bi-house" aria-hidden="true"></i> <strong>{{ $place['label'] }}</strong> is saved. Change it under <a href="{{ route('my.places') }}">Places</a>.</p>
            @else
                <p class="db-my-muted small mb-2">Your building and your community, council and school districts. Leave it blank if you like.</p>
                <div class="db-place-field">
                    <label for="placeAddress" class="visually-hidden">Address</label>
                    <input id="placeAddress" type="text" class="db-input w-100" placeholder="Start typing your address" maxlength="200" autocomplete="off"
                        role="combobox" aria-autocomplete="list" aria-expanded="false" aria-controls="placeSuggest">
                    <div class="db-place-suggest" id="placeSuggest" role="listbox" aria-label="Matching addresses" hidden></div>
                </div>
                @foreach (['label', 'bin', 'bbl', 'cd', 'cc', 'sd'] as $pf)<input type="hidden" name="{{ $pf }}" id="place_{{ $pf }}">@endforeach
                <p class="small text-danger mt-2 mb-0" id="placeError" role="alert" hidden></p>
            @endif
        </section>
        <div class="d-flex flex-wrap gap-2 align-items-center">
            <button type="submit" class="db-btn db-btn-primary" id="welcomeSave">Save and see suggestions</button>
            <a class="db-btn db-btn-ghost" href="{{ route('my.dashboard') }}">Skip</a>
        </div>
        <p class="db-my-muted small mt-2 mb-0">Skip takes you to your Feed. You can answer these later on Work and Places.</p>
    </form>
    <script>
        (function () {
            // The job fields show while "I work for the City" is ticked; without JS they always show.
            var tick = document.getElementById('welcome-staff'), job = document.getElementById('welcome-job');
            if (!tick || !job) return;
            var sync = function () { job.hidden = !tick.checked; };
            tick.addEventListener('change', sync); sync();
        })();
    </script>
    @if (!$place)
        <script src="{{ asset('js/db-address.js') }}?v={{ filemtime(public_path('js/db-address.js')) }}"></script>
        <script>
            (function () {
                // The address search is the one Where I Live uses (js/db-address.js). Blank: nothing is sent.
                var form = document.getElementById('welcomeForm'), err = document.getElementById('placeError'), btn = document.getElementById('welcomeSave');
                var input = document.getElementById('placeAddress'), dd = document.getElementById('placeSuggest');
                var set = function (k, v) { document.getElementById('place_' + k).value = v || ''; };
                var box = DBAddress.attach(input, dd, { onPick: function () { err.hidden = true; btn.focus(); } });
                function fill(m) { set('label', m.label); set('bin', m.bin); set('bbl', m.bbl); }
                form.addEventListener('submit', function (e) {
                    var addr = input.value.trim();
                    if (!addr || document.getElementById('place_label').value) return;
                    e.preventDefault();
                    if (box.picked()) { fill(box.picked()); form.submit(); return; }
                    if (addr.length < 6) { err.textContent = 'Please give a street address, or leave it blank.'; err.hidden = false; return; }
                    btn.disabled = true; btn.textContent = 'Saving…'; err.hidden = true;
                    DBAddress.search(addr)
                        .then(function (m) { if (!m || !(m.bin || m.bbl)) throw new Error('not found'); fill(m); form.submit(); })
                        .catch(function () {
                            btn.disabled = false; btn.textContent = 'Save and see suggestions';
                            err.textContent = 'We could not find that address in New York City. Pick it from the list, or leave it blank.'; err.hidden = false;
                        });
                });
                input.addEventListener('input', function () { set('label', ''); set('bin', ''); set('bbl', ''); });
            })();
        </script>
    @endif
    @endif
</x-db.workspace>
@endsection
