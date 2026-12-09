@extends('layouts.workspace')

@section('head')
@endsection

@section('content')
{{-- /my/work, the Work tab's staff part, Where I work (docs/WHERE-I-WORK-PLAN.md; WORKSPACE-PLAN §4): a
     person's job (a title and an agency) and its context, in the owner's order: My job, My career, My
     agency, The systems I use, Following. MyWork passes the api's GET /get/work/{title}/{org} payload
     ($w; routers/work.py); every figure is the api's. The kept rate ($rate) is placed on the pay
     bands HERE ($youBand), never sent to the api. Each part says when it could not be read, never 0. --}}
@php
    $num = fn ($v) => $v === null || $v === '' ? '—' : number_format((float) $v);
    $money = fn ($v) => \App\Custom\Money::short($v, '—');
    $date = fn ($v) => $v ? \App\Custom\DateText::date((string) $v) : null;
    $job = $w['job'] ?? null;
    $car = $w['career'] ?? null;
    $ag = $w['agency'] ?? null;
    $sys = $w['systems'] ?? null;
    $titleName = $job['title']['name'] ?? null;
    $orgName = $ag['name'] ?? null;
    $code = $work['title_code'] ?? null;
    $orgId = $work['org_id'] ?? null;
    $orgSlug = \Illuminate\Support\Str::slug($orgName ?? '') ?: 'organization';
    $orgUrl = $orgId ? url('/o/' . $orgId . '-' . $orgSlug) : null;
    $agencyName = collect($agencies)->firstWhere('org_id', (string) ($find['org_id'] ?? $orgId))['agency'] ?? null;
@endphp
<x-db.workspace section="work" width="1040px">
    <h1 class="db-my-welcome">Work</h1>

    @if (session('work_ok'))
        <x-db.alert tone="success" class="mb-3">{{ session('work_ok') }}</x-db.alert>
    @endif
    @if (session('work_error'))
        <x-db.alert tone="warning" class="mb-3">{{ session('work_error') }}</x-db.alert>
    @endif

    @if (!empty($workHidden))
        <div class="db-my-card"><p class="mb-0 db-my-muted"><i class="bi bi-eye-slash" aria-hidden="true"></i> Not shown while you view as someone: where a person works is private to them.</p></div>
    @else
        {{-- ── The situation: any combination of the three (WORKSPACE-PLAN §4) ─────────────────── --}}
        <section class="db-my-card" aria-labelledby="situation">
            <h2 class="fs-6" id="situation">Your work and the City</h2>
            <form method="post" action="{{ route('my.work.situation') }}" class="d-flex flex-wrap gap-3 align-items-center">
                @csrf
                @foreach (['staff' => ['I work for the City', 'Your job, your pay, your career and your agency.'],
                           'prospective' => ['I want to work for the City', 'Titles, exams and job postings.'],
                           'vendor' => ['I do business with the City', "Your company's contracts and open solicitations."]] as $sk => [$sl, $sd])
                    <div class="form-check mb-0">
                        <input class="form-check-input" type="checkbox" name="{{ $sk }}" value="1" id="sit-{{ $sk }}" @checked($sit[$sk]) aria-describedby="sit-{{ $sk }}-d">
                        <label class="form-check-label" for="sit-{{ $sk }}">{{ $sl }}</label>
                        <div class="db-my-muted small" id="sit-{{ $sk }}-d">{{ $sd }}</div>
                    </div>
                @endforeach
                <div class="w-100"><button class="db-btn db-btn-outline db-btn-sm" type="submit">Save</button></div>
            </form>
            <p class="db-my-footer mb-0">Tick any that fit. This page then gathers what is public for each. Only you see it, and it proves and unlocks nothing.</p>
        </section>
        @if (!$sit['staff'] && !$sit['prospective'] && !$sit['vendor'])
            {{-- The follows the Feed counts under Work (Feed::groupOf, the one owner of that grouping) are
                 named here too, so Work never says "nothing" while the Feed says Work 2 (design review
                 2026-12-03, M15). --}}
            @php $workFollows = collect(\App\Custom\MyFollows::all())->filter(fn ($f) => is_array($f) && \App\Custom\Feed::groupOf((string) ($f['kind'] ?? '')) === 'work')->values(); @endphp
            @if ($workFollows->isNotEmpty())
                <p class="mt-3 mb-0">Already following for your work:
                    @foreach ($workFollows as $f){{ \App\Custom\DisplayCase::title($f['label'] ?? $f['target'] ?? '') }}@if (!$loop->last), @endif @endforeach.
                    <a href="{{ route('my.following') }}">Change</a>. Tick what fits above to see the rest.</p>
            @else
                <p class="db-my-muted mt-3">Nothing ticked yet: tick what fits above to see your job, the City jobs you want, or your company's business with the City.</p>
            @endif
        @endif
    @endif

    {{-- Board 6's frame (design review 2026-12-03, m16): "On this page" as a left rail beside the sections. --}}
    @php
        $workToc = empty($workHidden) ? array_filter([
            'job' => $sit['staff'] && !$changing && $w ? 'My job' : null, 'career' => $sit['staff'] && !$changing && $w ? 'My career' : null,
            'agency' => $sit['staff'] && !$changing && $w ? 'My agency' : null, 'systems' => $sit['staff'] && !$changing && $w ? 'The systems I use' : null,
            'records' => $sit['staff'] ? 'My records' : null, 'joining' => $sit['prospective'] ? 'Joining the City' : null,
            'business' => $sit['vendor'] ? 'Doing business' : null]) : [];
    @endphp
    <div class="db-work-layout{{ count($workToc) > 1 ? ' has-rail' : '' }}">
    @if (count($workToc) > 1)
        <aside class="db-work-rail">
            <nav aria-label="On this page">
                <h2 class="db-places-side-title">On this page</h2>
                @foreach ($workToc as $tid => $tl)<a href="#{{ $tid }}">{{ $tl }}</a>@endforeach
            </nav>
        </aside>
    @endif
    <div class="db-work-main">
    @if (empty($workHidden) && $sit['staff'] && $changing)
        {{-- ── Say where you work: the Civil List finder, then the fallback ─────────────────────── --}}
        <p class="db-my-muted mt-3">Tell Databook which City job is yours and this page gathers what is public about it: pay in your title, how to move up, your agency's budget and the systems it buys.</p>

        <h2 class="db-my-section" id="find">Find yourself on the Civil List</h2>
        <section class="db-my-card" aria-labelledby="find">
            <p class="mb-2">The City publishes every employee's title and pay rate each year. Search your agency's newest list by last name, then pick your row: it fills in your title and pay.</p>
            @if (!empty($find['error']))
                <x-db.alert tone="warning" class="mb-2">{{ $find['error'] }}</x-db.alert>
            @endif
            <form method="post" action="{{ route('my.work.find') }}" class="row g-2 align-items-end" autocomplete="off">
                @csrf
                <div class="col-sm-1">
                    <label class="form-label" for="work-initial">Initial</label>
                    <input class="form-control" id="work-initial" name="first_initial" maxlength="1" autocomplete="off" aria-describedby="work-initial-hint" value="{{ $find['first_initial'] ?? '' }}">
                </div>
                <div class="col-sm-3">
                    <label class="form-label" for="work-last-name">Last name</label>
                    <input class="form-control" id="work-last-name" name="last_name" maxlength="40" required autocomplete="off" value="{{ $find['last_name'] ?? '' }}">
                </div>
                <div class="col-sm-6">
                    <label class="form-label" for="work-agency">Agency</label>
                    <select class="form-select" id="work-agency" name="org_id" required>
                        <option value="">Choose your agency</option>
                        @foreach ($agencies as $a)
                            <option value="{{ $a['org_id'] }}" @selected(($find['org_id'] ?? (string) $orgId) === $a['org_id'])>{{ $a['agency'] }}</option>
                        @endforeach
                    </select>
                </div>
                <div class="col-sm-2"><button class="db-btn db-btn-primary w-100" type="submit">Search</button></div>
            </form>
            <p class="db-my-footer mb-0" id="work-initial-hint">The first initial is optional; it narrows a common last name. The name you type is used for this search only. It is not kept and not logged.</p>

            @if (!empty($find['searched']))
                @if (empty($find['rows']))
                    <p class="mt-3 mb-0">No one with that last name is on {{ $agencyName ?? 'this agency' }}'s {{ $find['year'] }} Civil List. New hires appear the year after they start: choose your title below instead.</p>
                @else
                    <form method="post" action="{{ route('my.work.save') }}" class="mt-3">
                        @csrf
                        <input type="hidden" name="org_id" value="{{ $find['org_id'] }}">
                        <input type="hidden" name="rate_year" value="{{ $find['year'] }}">
                        <fieldset>
                            <legend class="fs-6">Which row is yours? <span class="db-my-muted">({{ $agencyName }}, Civil List {{ $find['year'] }})</span></legend>
                            <div class="db-my-list">
                                @foreach ($find['rows'] as $i => $r)
                                    <label class="db-my-row" for="work-row-{{ $i }}">
                                        <span class="db-my-row-main">
                                            <span><input class="form-check-input me-2" type="radio" name="row" id="work-row-{{ $i }}" value="{{ $i }}" required
                                                data-title="{{ $r['title_code'] }}" data-rate="{{ $r['rate'] }}">
                                            <strong>{{ $r['name'] }}</strong></span>
                                            <span class="db-my-muted">{{ $r['title'] ? \App\Custom\DisplayCase::title($r['title']) : 'Title ' . $r['title_code'] }} · {{ \App\Custom\DisplayCase::rate($r['rate'], $r['pay_class']) }}</span>
                                        </span>
                                    </label>
                                @endforeach
                            </div>
                        </fieldset>
                        @if ($find['more'])
                            <p class="db-my-muted small mt-2">More people matched than are shown. Add your first initial and search again, or choose your title below.</p>
                        @endif
                        <input type="hidden" name="title_code" id="work-pick-title">
                        <input type="hidden" name="salary_rate" id="work-pick-rate">
                        <div class="form-check mt-2">
                            <input class="form-check-input" type="checkbox" name="drop_rate" value="1" id="work-drop-rate">
                            <label class="form-check-label" for="work-drop-rate">Don't keep my pay (the page then shows pay in your title without marking yours)</label>
                        </div>
                        <p class="db-my-footer">Databook keeps the title, the agency and, unless you tick the box, the pay rate. It does not keep the name you searched or the row you picked.</p>
                        <div class="db-work-pick-bar"><button class="db-btn db-btn-primary" type="submit">This is me</button></div>
                    </form>
                @endif
            @endif
        </section>

        <h2 class="db-my-section" id="choose">Or choose your title</h2>
        <section class="db-my-card" aria-labelledby="choose">
            <form method="post" action="{{ route('my.work.save') }}" class="row g-2 align-items-end">
                @csrf
                <div class="col-sm-3">
                    <label class="form-label" for="work-title-code">Title code</label>
                    <input class="form-control" id="work-title-code" name="title_code" maxlength="5" required inputmode="numeric" value="{{ $code }}">
                </div>
                <div class="col-sm-5">
                    <label class="form-label" for="work-agency-2">Agency</label>
                    <select class="form-select" id="work-agency-2" name="org_id" required>
                        <option value="">Choose your agency</option>
                        @foreach ($agencies as $a)
                            <option value="{{ $a['org_id'] }}" @selected((string) $orgId === $a['org_id'])>{{ $a['agency'] }}</option>
                        @endforeach
                    </select>
                </div>
                <div class="col-sm-2">
                    <label class="form-label" for="work-rate">Yearly pay <span class="db-my-muted">(optional)</span></label>
                    <input class="form-control" id="work-rate" name="salary_rate" inputmode="decimal" maxlength="12">
                </div>
                <div class="col-sm-2"><button class="db-btn db-btn-outline w-100" type="submit">Save</button></div>
            </form>
            <p class="db-my-footer mb-0">Don't know your title code? Find it on <a href="{{ url('/titles') }}">Civil service titles</a>; it is the five-character code beside each title.</p>
        </section>
        @if ($work)
            <p class="mt-3"><a href="{{ route('my.work') }}">Keep my current job</a></p>
        @endif
    @elseif (empty($workHidden) && $sit['staff'])
        {{-- ── The job, then its sections; the job and its actions in one card (design review m16) ─── --}}
        <section class="db-my-card db-work-head" aria-label="Your job">
            <p class="db-place-address mb-1"><i class="bi bi-briefcase" aria-hidden="true"></i>
                <strong>{{ $titleName ? \App\Custom\DisplayCase::title($titleName) : 'Title ' . $code }}</strong>{{ $orgName ? ' at ' . $orgName : '' }}</p>
            <div class="db-work-actions">
                <a class="db-work-action-link" href="{{ route('my.work', ['change' => 1]) }}">Change</a>
                <form method="post" action="{{ route('my.work.forget') }}" class="db-work-action-form">@csrf
                    <button class="db-work-action-link" type="submit">Remove my job</button></form>
                <span class="db-my-muted small">Only you see this page.</span>
            </div>
        </section>

        @if (!$w)
            <x-db.alert tone="warning" class="mt-3">The details for your job could not be loaded just now. Please try again shortly. Meanwhile: <a href="{{ url('/t/' . $code) }}">your title's page</a>@if ($orgUrl) and <a href="{{ $orgUrl }}">your agency's page</a>@endif.</x-db.alert>
        @else
        {{-- ── Hear when things change for your work (Board 6's band; was a "Following" section at the bottom) ── --}}
        {{-- Your agency is followed from its own card, My agency, where you read about it (owner, 2026-12-03); the band no
             longer offers it a second time (owner, 2026-12-04). --}}
        @php
            $workFollowRecs = [['title', $code, 'Your title', 'new exam windows, new lists, certifications and job postings', []]];
            $workFollowOpen = array_values(array_filter($workFollowRecs, fn ($f) => !\App\Custom\MyFollows::of($f[0], $f[1])));
        @endphp
        <section class="db-my-card db-place-band mt-3" id="following" aria-labelledby="following-title">
            @if (!$workFollowOpen)
                <p class="mb-0" id="following-title"><i class="bi bi-bell-fill" aria-hidden="true"></i> You follow your title · <a href="{{ route('my.following') }}">Manage</a></p>
            @else
                <h2 class="fs-6 mb-1" id="following-title"><i class="bi bi-bell" aria-hidden="true"></i> Hear when things change for your work</h2>
                <p class="db-my-muted small mb-2">In your daily email and your <a href="{{ route('my.dashboard') }}">Feed</a>. To track your place on an eligible list, use the <a href="{{ url('/t/' . $code . '/candidates') }}#active-lists">list's Track my place</a>.</p>
                <div class="db-my-list">
                @foreach ($workFollowRecs as [$fk, $ft, $flabel, $fwhat, $fparams])
                    @php $mine = \App\Custom\MyFollows::of($fk, $ft); @endphp
                    <div class="db-my-row">
                        <div class="db-my-row-main"><span class="db-my-row-title">{{ $flabel }}</span><span class="db-my-muted">{{ $fwhat }}</span></div>
                        @if ($mine)
                            <a href="{{ route('my.following') }}#following-list"><i class="bi bi-check2" aria-hidden="true"></i> Following</a>
                        @else
                            <form method="post" action="{{ route('follow.any') }}">@csrf
                                <input type="hidden" name="kind" value="{{ $fk }}"><input type="hidden" name="target" value="{{ $ft }}"><input type="hidden" name="back" value="work">
                                @foreach ($fparams as $pk => $pv)<input type="hidden" name="{{ $pk }}" value="{{ $pv }}">@endforeach
                                <button class="db-btn db-btn-outline db-btn-sm" type="submit">Follow</button>
                            </form>
                        @endif
                    </div>
                @endforeach
                </div>
            @endif
        </section>

        {{-- ── 1. My job ─────────────────────────────────────────────────────────── --}}
        <h2 class="db-my-section" id="job">My job</h2>
        <section class="db-my-card" aria-labelledby="job">
            @if (!($job['available'] ?? false))
                <p class="db-my-muted mb-0">Your title's details could not be read just now.</p>
            @else
                @php $t = $job['title']; $city = $job['city']; $here = $job['here']; $pay = $job['pay_city']; @endphp
                <p class="mb-2">{{ $t['union'] ?? '' }}@if ($t['levels']) · {{ $t['levels'] }} {{ \Illuminate\Support\Str::plural('level', (int) $t['levels']) }}@endif
                    @if ($t['band']) · published pay band {{ $money($t['band'][0]) }}–{{ $money($t['band'][1]) }}@endif</p>
                <x-db.stat-grid class="mb-2">
                    <x-db.stat label="People in this title, City-wide" :sub="'Civil List ' . ($city['cl_year'] ?? '')">{{ $num($city['people']) }}</x-db.stat>
                    <x-db.stat label="Agencies using it" :sub="'Civil List ' . ($city['cl_year'] ?? '')">{{ $num($city['agencies']) }}</x-db.stat>
                    @if ($here)
                        <x-db.stat label="In this title at your agency" :sub="'Civil List ' . ($city['cl_year'] ?? '')">{{ $num($here['people']) }}</x-db.stat>
                        <x-db.stat label="Budgeted positions at your agency" :sub="'Position Schedule ' . ($date($city['ps_publication'] ?? null) ?? '')">{{ $num($here['positions']) }}</x-db.stat>
                    @endif
                </x-db.stat-grid>
                @if (!$here)
                    <p class="db-my-muted">Your agency does not appear in this title's newest Civil List or Position Schedule.</p>
                @endif

                <h3 class="fs-6 mt-3">What people in this title are paid, City-wide</h3>
                @if (!($pay['available'] ?? false))
                    <p class="db-my-muted mb-0">Pay could not be read just now.</p>
                @elseif (empty($pay['bands']))
                    <p class="db-my-muted mb-0">No one in this title is on a yearly rate in the newest Civil List.</p>
                @else
                    @include('my.partials.work-bands', ['bands' => $pay['bands'], 'you' => $youBand, 'what' => 'Yearly pay rates in this title, City-wide'])
                    <p class="db-my-footer">Yearly rates on the {{ $pay['year'] }} Civil List; people paid by the hour or day are left out of the chart. In many titles pay rises in steps with time in the title, so a spread can have more than one peak.
                        @if ($rate !== null) Your rate ({{ '$' . number_format($rate) }}) is marked; only you see it.@else You chose not to keep your pay, so nothing is marked.@endif</p>
                @endif

                {{-- At your agency: the same spread for the title at the agency (PR #1525's ?org=; under 10
                     salaried people the api refuses, with no count, and bands holding 1-4 are merged). --}}
                <h3 class="fs-6 mt-3">What people in this title are paid at your agency</h3>
                @if (!$spreadHere)
                    <p class="db-my-muted mb-0">Pay at your agency could not be read just now.</p>
                @elseif (!($spreadHere['available'] ?? false))
                    <p class="db-my-muted mb-0">Too few people hold this title at your agency to show their pay without showing someone's.</p>
                @elseif (empty($spreadHere['bands']))
                    <p class="db-my-muted mb-0">No one in this title at your agency is on a yearly rate in the newest Civil List.</p>
                @else
                    @include('my.partials.work-bands', ['bands' => $spreadHere['bands'], 'you' => $youBandHere, 'what' => 'Yearly pay rates in this title at your agency'])
                    <p class="db-my-footer">Yearly rates on the {{ $spreadHere['year'] ?? '' }} Civil List at your agency.@if (!empty($spreadHere['merged'])) Bands holding fewer than 5 people are joined to a neighbour, so no one's pay stands alone.@endif
                        @if ($rate !== null && $youBandHere !== null) Your rate is marked; only you see it.@endif</p>
                @endif

                {{-- Payroll by title (PR #1531): payroll publishes title NAMES, not codes; only the names
                     Databook matched to this code with confidence are counted, and the page says how much
                     of the title that covers. Totals only: a median alone misleads where pay has two peaks. --}}
                <h3 class="fs-6 mt-3">What was paid in this title, from payroll <x-db.provenance-mark tier="derived"><p class="mb-0">Payroll lists title names, not codes. Databook matched each name to a title code by the people who appear under both, and counts only matches it could confirm; names it could not place are left out, never guessed.</p></x-db.provenance-mark></h3>
                @php $prRows = array_values(array_filter([['City-wide', $payrollCity], ['At your agency', $payrollHere]], fn ($x) => $x[1] !== null)); @endphp
                @if (!$prRows)
                    <p class="db-my-muted mb-0">Payroll for this title could not be read just now.</p>
                @else
                    <div class="table-responsive"><table class="table table-sm db-table mb-1">
                        <thead><tr><th scope="col"><span class="visually-hidden">Where</span></th><th scope="col" class="text-end">People paid</th><th scope="col" class="text-end">Regular pay</th>
                            <th scope="col" class="text-end">Overtime</th><th scope="col" class="text-end">Other pay</th><th scope="col" class="text-end">Total</th></tr></thead>
                        <tbody>
                            @foreach ($prRows as [$prLabel, $pr])
                                @if ($pr['available'] ?? false)
                                    <tr><th scope="row">{{ $prLabel }}</th><td class="text-end">{{ $num($pr['people']) }}</td><td class="text-end">{{ $money($pr['regular']) }}</td>
                                        <td class="text-end">{{ $money($pr['overtime']) }}</td><td class="text-end">{{ $money($pr['other']) }}</td><td class="text-end">{{ $money($pr['total_pay']) }}</td></tr>
                                @else
                                    <tr><th scope="row">{{ $prLabel }}</th><td colspan="5" class="db-my-muted">{{ str_starts_with((string) ($pr['reason'] ?? ''), 'fewer than') ? 'Too few people to show without showing someone\'s pay.' : (($pr['reason'] ?? '') === 'not built' ? 'Not built yet.' : 'Payroll\'s title names for this title are not matched yet' . (($pr['in_review'] ?? 0) > 0 ? ' (' . $num($pr['in_review']) . ' waiting for review)' : '') . '.') }}</td></tr>
                                @endif
                            @endforeach
                        </tbody>
                    </table></div>
                    @php $prAsOf = collect($prRows)->map(fn ($x) => $x[1])->first(fn ($x) => !empty($x['available'])); @endphp
                    @if ($prAsOf)
                        <p class="db-my-footer">Payroll for fiscal year {{ $prAsOf['as_of']['fiscal_year'] ?? '' }} (NYC Open Data), everyone paid during the year, part-timers and leavers included.
                            @php $prCov = !empty($payrollCity['available']) ? ($payrollCity['coverage'] ?? null) : null; @endphp
                            @if (($prCov['share'] ?? null) !== null) City-wide, the matched payroll names cover {{ $num($prCov['covered_people']) }} of the title's {{ $num($prCov['civil_list_people']) }} people on the {{ $payrollCity['as_of']['civil_list_year'] ?? '' }} Civil List ({{ round(100 * $prCov['share']) }}%).@endif</p>
                    @endif
                @endif
            @endif
            <p class="db-my-footer mb-0"><a href="{{ url('/t/' . $code) }}">Your title's full page: who holds it, lists and exams <span aria-hidden="true">&rarr;</span></a></p>
        </section>

        {{-- ── 2. My career ──────────────────────────────────────────────────────── --}}
        <h2 class="db-my-section" id="career">My career</h2>
        <section class="db-my-card" aria-labelledby="career">
            @if (!($car['available'] ?? false))
                <p class="db-my-muted mb-0">Your title's career details could not be read just now.</p>
            @else
                <h3 class="fs-6">How to move up</h3>
                @if ($car['promotes_to'] || $car['promotes_from'])
                    {{-- The ladder: the titles that lead here, this title, the titles it leads to. Each step
                         says where it came from: the specification's Lines of Promotion (read by Databook,
                         only where unambiguous) or a City promotion exam notice (linked). --}}
                    @php
                        $steps = array_merge($car['promotes_from'], $car['promotes_to']);
                        $fromSpec = collect($steps)->contains(fn ($x) => ($x['source'] ?? 'spec') === 'spec');
                        $notices = collect($steps)->filter(fn ($x) => ($x['source'] ?? '') === 'notice' && !empty($x['source_url']))->unique('source_url')->values();
                        $reviewed = collect($steps)->contains(fn ($x) => ($x['source'] ?? '') === 'reviewed');
                        $stepLabel = fn ($x) => \App\Custom\DisplayCase::title($x['title'] ?? $x['title_code']);
                    @endphp
                    <p class="mb-1">Promotion steps for your title <x-db.provenance-mark tier="derived">@if ($fromSpec)<p class="mb-1">Read by Databook from the titles' specifications, only where the reading is unambiguous; the specification is the authority.</p>@endif @if ($notices->isNotEmpty())<p class="mb-0">Steps with no specification on file are taken from the City's promotion exam notices, which say who may take each exam: @foreach ($notices as $n)<a href="{{ $n['source_url'] }}" rel="noopener">{{ $stepLabel($n) }}</a>@if (!$loop->last), @endif @endforeach.</p>@endif @if ($reviewed)<p class="mb-0">Where Databook could not read a specification with certainty, a reviewer read it against the specification.</p>@endif</x-db.provenance-mark></p>
                    <div class="db-work-ladder" role="group" aria-label="Promotion steps: titles that lead to yours, your title, and titles it leads to">
                        <div class="db-work-ladder-col">
                            <span class="db-work-ladder-head">Comes from</span>
                            @forelse ($car['promotes_from'] as $st)
                                <a class="db-work-ladder-step" href="{{ url('/t/' . $st['title_code']) }}">{{ $stepLabel($st) }}@if (($st['people'] ?? null) !== null)<small>{{ $num($st['people']) }} people</small>@endif</a>
                            @empty
                                <span class="db-my-muted small">No title is on record as leading here.</span>
                            @endforelse
                        </div>
                        <span class="db-work-ladder-arrow" aria-hidden="true"><i class="bi bi-arrow-right"></i></span>
                        <div class="db-work-ladder-col">
                            <span class="db-work-ladder-head">Your title</span>
                            <span class="db-work-ladder-step is-you">{{ $titleName ? \App\Custom\DisplayCase::title($titleName) : $code }}<small>{{ $code }}</small></span>
                        </div>
                        <span class="db-work-ladder-arrow" aria-hidden="true"><i class="bi bi-arrow-right"></i></span>
                        <div class="db-work-ladder-col">
                            <span class="db-work-ladder-head">Leads to</span>
                            @forelse ($car['promotes_to'] as $st)
                                <a class="db-work-ladder-step" href="{{ url('/t/' . $st['title_code']) }}">{{ $stepLabel($st) }}<small>@if (($st['people'] ?? null) !== null){{ $num($st['people']) }} people @endif @if (!empty($st['next_exam_close']))· promotion exam window closes {{ $date($st['next_exam_close']) }}@endif</small></a>
                            @empty
                                <span class="db-my-muted small">No promotion from this title is on record.</span>
                            @endforelse
                        </div>
                    </div>
                @elseif ($car['spec']['lines_of_promotion'] ?? null)
                    <p class="mb-1">The title's specification{{ $car['spec']['effective_date'] ? ' (' . $date($car['spec']['effective_date']) . ')' : '' }} says <x-db.provenance-mark tier="derived"><p class="mb-0">Machine-read from the specification's PDF: its two columns can read out of order. The specification is the authority.</p></x-db.provenance-mark></p>
                    <blockquote class="db-work-spec">{{ $car['spec']['lines_of_promotion'] }}</blockquote>
                @else
                    <p class="db-my-muted">No specification for this title is on file, so its lines of promotion are not shown.</p>
                @endif

                <h3 class="fs-6 mt-3">Exams and lists</h3>
                @php $ex = $car['exams']; $li = $car['lists']; $tt = $car['time_to_list']; @endphp
                <ul class="mb-2">
                    @if ($ex['next_open'] || $ex['next_close'])
                        <li>An exam window for this title is on DCAS's schedule: {{ $date($ex['next_open']) ?? '—' }} to {{ $date($ex['next_close']) ?? '—' }}.</li>
                    @elseif ($ex['last_close'])
                        <li>No exam for this title is on DCAS's schedule now. The last window closed {{ $date($ex['last_close']) }}.</li>
                    @else
                        <li>This title has not been on DCAS's exam schedule.</li>
                    @endif
                    @if ($li['available'] ?? true)
                        @if ($li['active'] ?? 0)
                            <li>{{ $num($li['active']) }} active {{ \Illuminate\Support\Str::plural('list', (int) $li['active']) }} with {{ $num($li['eligibles']) }} names; the newest was established {{ $date($li['newest_established']) ?? '—' }}.</li>
                        @else
                            <li>No active eligible list for this title.</li>
                        @endif
                    @else
                        <li class="db-my-muted">The eligible lists could not be read just now.</li>
                    @endif
                    @if (($tt['available'] ?? true) && ($tt['median_days'] ?? null) !== null)
                        <li>From an exam's close to its list: typically {{ $num($tt['median_days']) }} days <x-db.provenance-mark tier="derived"><p class="mb-0">Calculated by Databook: the median over this title's exam windows that were joined to an established list.</p></x-db.provenance-mark></li>
                    @endif
                    @if (($job['here']['provisionals'] ?? null) !== null || ($job['city']['provisionals'] ?? null) !== null)
                        <li>Provisional employees in this title: {{ $num($job['city']['provisionals'] ?? null) }} City-wide, {{ $num($job['here']['provisionals'] ?? null) }} at your agency (DCAS report, {{ $date($job['city']['prov_date'] ?? null) ?? '—' }}).</li>
                    @endif
                </ul>
                <p class="db-my-footer mb-0"><a href="{{ url('/t/' . $code . '/candidates') }}">Eligible lists and where they stand <span aria-hidden="true">&rarr;</span></a></p>
            @endif
        </section>

        {{-- ── 3. My agency ──────────────────────────────────────────────────────── --}}
        <h2 class="db-my-section" id="agency">My agency</h2>
        <section class="db-my-card" aria-labelledby="agency">
            <div class="d-flex flex-wrap justify-content-between align-items-start gap-2 mb-2">
            <p class="mb-0"><strong>{{ $orgName ?? 'Your agency' }}</strong>
                @if ($ag['head'] ?? null) · {{ $ag['head']['title'] ? $ag['head']['title'] . ': ' : '' }}{{ $ag['head']['name'] }}
                @elseif ($ag['head_read'] ?? false) <span class="db-my-muted">· No head on record</span>@endif</p>
            {{-- Following your own agency, where you read about it (owner, 2026-12-03). Its updates stay under
                 "More follows" in the Feed and emails; this is only a nearer button, the same follow as Following's below. --}}
            @if ($orgId)
                @if (\App\Custom\MyFollows::of('org', (string) $orgId))
                    <a class="db-btn db-btn-ghost db-btn-sm" href="{{ route('my.following') }}#following-list"><i class="bi bi-check2" aria-hidden="true"></i> Following your agency</a>
                @else
                    <form method="post" action="{{ route('follow.any') }}" class="m-0">@csrf
                        <input type="hidden" name="kind" value="org"><input type="hidden" name="target" value="{{ $orgId }}"><input type="hidden" name="back" value="work">
                        <input type="hidden" name="slug" value="{{ $orgSlug }}">
                        <button class="db-btn db-btn-primary db-btn-sm" type="submit"><i class="bi bi-plus-lg" aria-hidden="true"></i> Follow your agency</button>
                    </form>
                @endif
            @endif
            </div>
            @php $bud = $ag['budget'] ?? []; $hc = $ag['headcount'] ?? []; @endphp
            <h3 class="fs-6">Budget, fiscal year {{ $bud['fiscal_year'] ?? '' }}</h3>
            @if (!($bud['available'] ?? false))
                <p class="db-my-muted">The budget could not be read just now.</p>
            @else
                <x-db.stat-grid class="mb-2">
                    @foreach (['Preliminary', 'Executive', 'Adopted'] as $st)
                        @if ($bud['stages'][$st] ?? null)
                            <x-db.stat :label="$st" :sub="$num($bud['stages'][$st]['positions']) . ' positions'">{{ $money($bud['stages'][$st]['total']) }}</x-db.stat>
                        @endif
                    @endforeach
                </x-db.stat-grid>
                <p class="db-my-footer">{{ $bud['source'] ?? 'NYC OMB, Expense Budget' }}. <a href="{{ $orgUrl . '/budget' }}">The budget in full <span aria-hidden="true">&rarr;</span></a></p>
            @endif
            <h3 class="fs-6 mt-3">How many work there</h3>
            <p class="db-my-muted small">Three sources count different things, so they never agree; each is shown with its own meaning.</p>
            <div class="db-my-list">
                <div class="db-my-row"><div class="db-my-row-main"><span class="db-my-row-title">{{ $num($hc['omb_adopted_positions']['positions'] ?? null) }}</span><span class="db-my-muted">full-time positions in the adopted budget{{ ($hc['omb_adopted_positions'] ?? null) ? ', fiscal year ' . $hc['omb_adopted_positions']['fiscal_year'] : '' }} (OMB)</span></div></div>
                @if ($hc['workforce_read'] ?? false)
                    <div class="db-my-row"><div class="db-my-row-main"><span class="db-my-row-title">{{ $num($hc['civil_list']['people'] ?? null) }}</span><span class="db-my-muted">people in civil service titles on the {{ $hc['civil_list']['year'] ?? '' }} Civil List</span></div></div>
                    <div class="db-my-row"><div class="db-my-row-main"><span class="db-my-row-title">{{ $num($hc['payroll']['people'] ?? null) }}</span><span class="db-my-muted">people paid in fiscal year {{ $hc['payroll']['fiscal_year'] ?? '' }}, part-timers and leavers included (payroll){{ ($hc['payroll']['overtime'] ?? null) !== null ? '; overtime paid ' . $money($hc['payroll']['overtime']) : '' }}</span></div></div>
                @else
                    <div class="db-my-row"><div class="db-my-row-main"><span class="db-my-muted">The Civil List and payroll counts could not be read just now.</span></div></div>
                @endif
            </div>
            <p class="db-my-footer mb-0"><a href="{{ $orgUrl . '/workforce' }}">Your agency's workforce <span aria-hidden="true">&rarr;</span></a></p>
        </section>

        {{-- ── 4. The systems I use ──────────────────────────────────────────────── --}}
        <h2 class="db-my-section" id="systems">The systems I use</h2>
        <section class="db-my-card" aria-labelledby="systems">
            <p class="db-my-muted small">What your agency pays for, not what you use.</p>
            @php $lic = $sys['licences'] ?? []; $est = $sys['web_estate'] ?? []; @endphp
            <div class="db-my-list">
                <div class="db-my-row"><div class="db-my-row-main">
                    @if ($lic['available'] ?? false)
                        <span class="db-my-row-title">Software your agency buys</span><span class="db-my-muted">{{ $num($lic['contracts']) }} licence contracts from {{ $num($lic['publishers']) }} publishers</span>
                    @else
                        <span class="db-my-muted">Software licences could not be read just now.</span>
                    @endif
                </div></div>
                <div class="db-my-row"><div class="db-my-row-main">
                    @if ($est['available'] ?? false)
                        <span class="db-my-row-title">Your agency's websites</span><span class="db-my-muted">{{ $num($est['hosts']) }} found in the {{ $date($est['scanned']) ?? '' }} scan of the City's web estate</span>
                    @else
                        <span class="db-my-muted">The web estate could not be read just now.</span>
                    @endif
                </div></div>
            </div>
            <p class="db-my-footer mb-0"><a href="{{ $orgUrl . '/digital' }}">Your agency's software, contracts and websites <span aria-hidden="true">&rarr;</span></a></p>
        </section>
        @endif

    @endif

    @if (empty($workHidden) && $sit['staff'])
        {{-- ── Your records in City open data (WORKSPACE-PLAN §4, owner 2026-12-01) ──────────────
             The rows the person picked as theirs, read back by their keys; each under its source with
             a link to the public dataset. Names repeat: the finder never guesses, every row unlinks. --}}
        @php
            $recCols = [
                'civil_list' => [['year', 'Year'], ['agency', 'Agency'], ['title', 'Title'], ['rate', 'Pay rate', 'money'], ['pay_class', 'Pay class']],
                'payroll' => [['fiscal_year', 'Fiscal year'], ['agency', 'Agency'], ['title', 'Title'], ['start_date', 'Agency start'], ['base_salary', 'Base salary', 'money'],
                              ['pay_basis', 'Basis'], ['regular_gross', 'Regular gross', 'money'], ['overtime', 'Overtime', 'money'], ['other_pay', 'Other pay', 'money'], ['borough', 'Borough']],
                'eligible_list' => [['exam_no', 'Exam'], ['list_no', 'List number'], ['title', 'Title'], ['agency', 'Agency'], ['established', 'Established'], ['score', 'Score']],
                'personnel_notice' => [['published', 'Published'], ['agency', 'Agency'], ['reason', 'Change'], ['title_code', 'Title code'], ['effective', 'Effective'],
                                       ['salary', 'Salary', 'money'], ['provisional', 'Provisional']],
            ];
            $recName = fn ($r) => in_array($r['source'], ['civil_list', 'personnel_notice'], true) ? ($r['name'] ?? '') : implode(' ', array_filter([trim((string) ($r['first'] ?? '')), trim((string) ($r['mi'] ?? '')), trim((string) ($r['last'] ?? ''))], 'strlen'));
            $recVal = fn ($r, $c) => ($c[2] ?? null) === 'money' ? (($r[$c[0]] ?? null) === null ? '—' : '$' . number_format((float) $r[$c[0]], 2)) : (($r[$c[0]] ?? '') !== '' ? $r[$c[0]] : '—');
            $recSources = ['civil_list' => ['Civil List', 'https://data.cityofnewyork.us/d/ye3c-m4ga'], 'payroll' => ['Payroll', 'https://data.cityofnewyork.us/d/k397-673e'],
                           'eligible_list' => ['Eligible lists', 'https://data.cityofnewyork.us/d/vx8i-nprf'],
                           'personnel_notice' => ['City Record personnel notices', 'https://data.cityofnewyork.us/d/dg92-zbpx']];
        @endphp
        <h2 class="db-my-section" id="records">Your records in City open data</h2>
        <section class="db-my-card" aria-labelledby="records">
            <x-db.alert tone="info" class="mb-3">Everything here is already public. The City publishes these records, with names, in its open data. Databook only gathers the ones you picked, for you. Nobody else sees which ones you picked.</x-db.alert>
            @if ($records['error'] ?? false)
                <p class="db-my-muted">Your records could not be read just now. Please try again shortly.</p>
            @elseif ($records)
                @foreach ($recSources as $src => [$srcLabel, $srcUrl])
                    @if (!empty($records['by'][$src]) || in_array($src, $records['unread'], true))
                        <h3 class="fs-6 mt-2">{{ $srcLabel }} <a class="small fw-normal" href="{{ $srcUrl }}" rel="noopener">the public dataset <i class="bi bi-box-arrow-up-right" aria-hidden="true"></i></a></h3>
                        @if (in_array($src, $records['unread'], true))
                            <p class="db-my-muted">This source could not be read just now.</p>
                        @else
                            <div class="table-responsive"><table class="table table-sm db-table mb-2">
                                <thead><tr><th scope="col">Name as published</th>@foreach ($recCols[$src] as $c)<th scope="col">{{ $c[1] }}</th>@endforeach<th scope="col"><span class="visually-hidden">Unlink</span></th></tr></thead>
                                <tbody>
                                    @foreach ($records['by'][$src] as $r)
                                        <tr><td>{{ $recName($r) }}</td>@foreach ($recCols[$src] as $c)<td>{{ $recVal($r, $c) }}</td>@endforeach
                                            <td>@if ($r['id'])<form method="post" action="{{ route('my.work.records.forget') }}">@csrf<input type="hidden" name="id" value="{{ $r['id'] }}">
                                                <button class="btn btn-link db-my-muted small p-0" type="submit">Not you? Unlink</button></form>@endif
                                                @if ($src === 'eligible_list' && ($r['title_code'] ?? null))<a class="small d-block" href="{{ url('/t/' . $r['title_code'] . '/candidates') }}#active-lists">Track my place</a>@endif</td></tr>
                                    @endforeach
                                </tbody>
                            </table></div>
                        @endif
                    @endif
                @endforeach
                @if (($records['missing'] ?? 0) > 0)
                    <p class="db-my-muted small">{{ $records['missing'] }} linked {{ \Illuminate\Support\Str::plural('record', $records['missing']) }} no longer {{ $records['missing'] === 1 ? 'appears' : 'appear' }} in the City's data.</p>
                @endif
            @endif

            <h3 class="fs-6 mt-3">Find your records</h3>
            @if (!empty($recordsFind['error']))
                <x-db.alert tone="warning" class="mb-2">{{ $recordsFind['error'] }}</x-db.alert>
            @endif
            <form method="post" action="{{ route('my.work.records.find') }}#records" class="row g-2 align-items-end" autocomplete="off">
                @csrf
                <div class="col-sm-3"><label class="form-label" for="rec-first">First name</label><input class="form-control" id="rec-first" name="first_name" maxlength="40" required autocomplete="off"></div>
                <div class="col-sm-3"><label class="form-label" for="rec-last">Last name</label><input class="form-control" id="rec-last" name="last_name" maxlength="40" required autocomplete="off"></div>
                <div class="col-sm-4"><label class="form-label" for="rec-agency">Agency <span class="db-my-muted">(optional)</span></label>
                    <select class="form-select" id="rec-agency" name="org_id"><option value="">Any agency</option>
                        @foreach ($agencies as $a)<option value="{{ $a['org_id'] }}" @selected(($recordsFind['org_id'] ?? '') === $a['org_id'])>{{ $a['agency'] }}</option>@endforeach</select></div>
                <div class="col-sm-2"><button class="db-btn db-btn-outline w-100" type="submit">Search</button></div>
            </form>
            <p class="db-my-footer">Searches your exact name, every year. The names you type are used for this search only, not kept and not logged.</p>

            @if (!empty($recordsFind['searched']))
                @php $rf = $recordsFind['found']; @endphp
                <form method="post" action="{{ route('my.work.records') }}" class="mt-2">
                    @csrf
                    <p class="mb-1">Tick the rows that are yours. Names repeat, so check the agency, title and dates.</p>
                    @php $anyRows = false; @endphp
                    @foreach ($recSources as $src => [$srcLabel, $srcUrl])
                        @php $g = $rf[$src] ?? ['available' => false]; @endphp
                        <h4 class="fs-6 mt-2">{{ $srcLabel }}</h4>
                        @if (!($g['available'] ?? false))
                            <p class="db-my-muted">This source could not be searched just now.</p>
                        @elseif (!$g['rows'])
                            <p class="db-my-muted">No rows with that name.</p>
                        @else
                            @php $anyRows = true; @endphp
                            <div class="table-responsive"><table class="table table-sm db-table mb-1">
                                <thead><tr><th scope="col"><span class="visually-hidden">Yours</span></th><th scope="col">Name as published</th>@foreach ($recCols[$src] as $c)<th scope="col">{{ $c[1] }}</th>@endforeach</tr></thead>
                                <tbody>
                                    @foreach ($g['rows'] as $i => $r)
                                        @php $val = $src . '|' . $r['key']; $isKept = in_array($val, $recordsFind['kept'] ?? [], true); @endphp
                                        <tr><td>@if ($isKept)<span class="db-my-muted small">Linked</span>@else<input class="form-check-input" type="checkbox" name="rows[]" value="{{ $val }}" id="rec-{{ $src }}-{{ $i }}" aria-label="This {{ strtolower($srcLabel) }} row is mine">@endif</td>
                                            <td>{{ $recName($r) }}</td>@foreach ($recCols[$src] as $c)<td>{{ $recVal($r, $c) }}</td>@endforeach</tr>
                                    @endforeach
                                </tbody>
                            </table></div>
                            @if ($g['more'])<p class="db-my-muted small">More rows matched than are shown: choose your agency and search again.</p>@endif
                        @endif
                    @endforeach
                    @if ($anyRows)<button class="db-btn db-btn-primary mt-2" type="submit">These are mine</button>@endif
                </form>
            @endif
        </section>
    @endif

    @if (empty($workHidden) && $sit['prospective'])
        {{-- ── Joining the City: the titles the person wants (WORKSPACE-PLAN §4) ──────────────── --}}
        <h2 class="db-my-section" id="joining">Joining the City</h2>
        <section class="db-my-card" aria-labelledby="joining">
            @if (!$sit['wanted_titles'])
                <p class="mb-2">Add the civil service titles you would like to hold. For each, this shows whether an exam is open, the lists and jobs posted now, and lets you follow it.</p>
            @endif
            {{-- The way in (docs/AI-HELPERS-PLAN.md §6.1): describe the work, get title cards to add and
                 follow. Its plain search needs no AI; its suggestions are the job finder's. --}}
            @if (count($sit['wanted_titles']) < \App\Identity\YourWork::MAX_WANTED)
                <x-db.ai-helper key="job-finder" :wanted="$sit['wanted_titles']" />
            @endif
            @php
                // A title the rollup has no posting for is 0 posted, as on its card (titlefollow).
                $postings = fn ($ws) => (int) ($ws['open_postings'] ?? 0);
                $readTitles = array_filter($joining);
                $followedNotWanted = collect(\App\Custom\MyFollows::all())
                    ->filter(fn ($f) => ($f['kind'] ?? null) === 'title' && !in_array((string) ($f['target'] ?? ''), $sit['wanted_titles'], true))
                    ->values();
            @endphp
            @if ($sit['wanted_titles'] && $readTitles)
                {{-- The summary over the person's titles (Board 6; design review 2026-12-03, M19): each count
                     is the sum of the rows below, never a figure of its own. --}}
                <x-db.stat-grid class="mt-2 mb-1">
                    <x-db.stat label="Exams open now" :sub="'of your ' . count($sit['wanted_titles']) . ' ' . \Illuminate\Support\Str::plural('title', count($sit['wanted_titles']))">{{ number_format(collect($readTitles)->filter(fn ($ws) => !empty($ws['next_exam_open']) && \Carbon\Carbon::parse($ws['next_exam_open'])->isPast() && (empty($ws['next_exam_close']) || \Carbon\Carbon::parse($ws['next_exam_close'])->isFuture()))->count()) }}</x-db.stat>
                    <x-db.stat label="Exams on the schedule" sub="DCAS's exam schedule">{{ number_format(collect($readTitles)->filter(fn ($ws) => !empty($ws['next_exam_open']))->count()) }}</x-db.stat>
                    <x-db.stat label="Jobs posted now" sub="in your titles">{{ number_format(collect($readTitles)->sum($postings)) }}</x-db.stat>
                    <x-db.stat label="Active lists" sub="in your titles">{{ number_format(collect($readTitles)->sum(fn ($ws) => (int) ($ws['lists'] ?? 0))) }}</x-db.stat>
                </x-db.stat-grid>
            @endif
            @if ($followedNotWanted->isNotEmpty() && count($sit['wanted_titles']) < \App\Identity\YourWork::MAX_WANTED)
                <p class="mt-2 mb-1 small">You already follow
                    @foreach ($followedNotWanted as $f)
                        <form method="post" action="{{ route('my.work.titles') }}" class="d-inline">@csrf<input type="hidden" name="title_code" value="{{ $f['target'] }}">
                            <button class="btn btn-link p-0 align-baseline small" type="submit">{{ \App\Custom\DisplayCase::title($f['label'] ?? ('Title ' . $f['target'])) }} <span class="db-my-muted">· add to my titles</span></button></form>@if (!$loop->last), @endif
                    @endforeach
                </p>
            @endif
            @if ($sit['wanted_titles'])
                <h3 class="h6 mt-3 mb-1">Your titles</h3>
                <div class="db-my-list">
                    @foreach ($sit['wanted_titles'] as $wc)
                        @php $ws = $joining[$wc] ?? null; @endphp
                        <div class="db-my-row">
                            <div class="db-my-row-main">
                                <a class="db-my-row-title" href="{{ url('/t/' . $wc) }}">{{ $ws ? \App\Custom\DisplayCase::title($ws['title'] ?? $wc) : 'Title ' . $wc }}</a>
                                @if (!$ws)
                                    <span class="db-my-muted">This title's details could not be read just now.</span>
                                @else
                                    <span class="db-my-muted">
                                        @if ($ws['next_exam_open'] ?? null)
                                            Exam window on DCAS's schedule: {{ $date($ws['next_exam_open']) }} to {{ $date($ws['next_exam_close']) ?? '—' }}.
                                        @elseif ($ws['last_exam_close'] ?? null)
                                            No exam on the schedule now; the last window closed {{ $date($ws['last_exam_close']) }}.
                                        @else
                                            Not on DCAS's exam schedule.
                                        @endif
                                        {{ number_format($postings($ws)) }} {{ \Illuminate\Support\Str::plural('job', $postings($ws)) }} posted now · {{ $num($ws['lists'] ?? null) }} active {{ \Illuminate\Support\Str::plural('list', (int) ($ws['lists'] ?? 0)) }}
                                        @if (($ws['salaried_min_pay'] ?? null) !== null) · people in it are paid {{ $money($ws['salaried_min_pay']) }}–{{ $money($ws['salaried_max_pay']) }}@endif
                                    </span>
                                @endif
                            </div>
                            <span class="db-place-links">
                                @if (\App\Custom\MyFollows::of('title', $wc))
                                    <a href="{{ route('my.following') }}#following-list">Following ✓</a>
                                @else
                                    <form method="post" action="{{ route('follow.any') }}">@csrf
                                        <input type="hidden" name="kind" value="title"><input type="hidden" name="target" value="{{ $wc }}"><input type="hidden" name="back" value="work">
                                        <button class="db-btn db-btn-outline db-btn-sm" type="submit">Follow</button></form>
                                @endif
                                <form method="post" action="{{ route('my.work.titles.remove') }}">@csrf<input type="hidden" name="title_code" value="{{ $wc }}">
                                    <button class="btn btn-link db-my-muted small p-0" type="submit">Remove</button></form>
                            </span>
                        </div>
                    @endforeach
                </div>
            @endif
            @if (count($sit['wanted_titles']) < \App\Identity\YourWork::MAX_WANTED)
                <details class="mt-2"><summary class="small">Know the title code? Add it directly</summary>
                <form method="post" action="{{ route('my.work.titles') }}" class="row g-2 align-items-end mt-1">
                    @csrf
                    <div class="col-sm-3"><label class="form-label" for="want-title">Title code</label>
                        <input class="form-control" id="want-title" name="title_code" maxlength="5" required></div>
                    <div class="col-sm-2"><button class="db-btn db-btn-outline w-100" type="submit">Add</button></div>
                </form></details>
            @endif
            <p class="db-my-footer mb-0">Find titles on <a href="{{ url('/titles') }}">Civil service titles</a> and open exams on <a href="{{ url('/jobs-exams') }}">the exam schedule</a>. To hear about new job postings, <a href="{{ route('jobs') }}#follow">follow a job search</a>.</p>
        </section>
    @endif

    @if (empty($workHidden) && $sit['vendor'])
        {{-- ── Doing business with the City: the company the person picked (WORKSPACE-PLAN §4) ──── --}}
        <h2 class="db-my-section" id="business">Doing business with the City</h2>
        <section class="db-my-card" aria-labelledby="business">
            @if ($sit['vendor_id'] && $vendor)
                @if (!$vendor['read'])
                    <p class="db-my-muted">Your company's record could not be read just now.</p>
                @else
                    <p class="mb-1"><a class="db-my-row-title" href="{{ route('procurement.vendor', ['id' => $sit['vendor_id']]) }}">{{ \App\Custom\DisplayCase::title($vendor['name']) }}</a>
                        <span class="db-my-muted">· PASSPort {{ $vendor['status'] ?: 'status not given' }}{{ $vendor['business_category'] ? ' · ' . $vendor['business_category'] : '' }}{{ $vendor['certification_type'] ? ' · ' . $vendor['certification_type'] : '' }}</span></p>
                    @if (!empty($vendor['sbs_certification']))
                        <p class="mb-1 small">Certified by SBS: {{ $vendor['sbs_certification'] }}</p>
                    @endif
                    {{-- Its contracts as its own page lists them (one row per contract, /oce/vendor's grain), newest
                         end date first; only a count and links here, never a sum (design review 2026-12-03, M18). --}}
                    <h3 class="h6 mt-3 mb-1">Your company's contracts</h3>
                    @if (!$vendor['contracts_count'])
                        <p class="db-my-muted mb-0">No City contract is on record for it in PASSPort.</p>
                    @else
                        <p class="db-my-muted mb-1">{{ number_format($vendor['contracts_count']) }} {{ \Illuminate\Support\Str::plural('contract', $vendor['contracts_count']) }} on record{{ $vendor['contracts_count'] > count($vendor['contracts_recent']) ? '; the ones ending latest:' : ':' }}</p>
                        <div class="db-my-list">
                            @foreach ($vendor['contracts_recent'] as $vc)
                                <div class="db-my-row"><div class="db-my-row-main">
                                    @if (!empty($vc['contract_id']))<a class="db-my-row-title" href="{{ url('/procurement/contract/' . rawurlencode($vc['contract_id'])) }}">{{ $vc['contract_title'] ?: $vc['contract_id'] }}</a>
                                    @else<span class="db-my-row-title">{{ $vc['contract_title'] ?: 'In approval' }}</span>@endif
                                    <span class="db-my-muted">{{ $vc['agency'] ?: 'Agency not given' }}{{ $vc['end_date'] ? ' · ends ' . \App\Custom\DateText::date($vc['end_date']) : '' }}{{ empty($vc['contract_id']) ? ' · in approval' : '' }}</span>
                                </div></div>
                            @endforeach
                        </div>
                    @endif
                @endif
                <div class="db-my-list mt-2">
                    <div class="db-my-row"><div class="db-my-row-main"><span class="db-my-row-title">All its contracts, payments and amendments</span><span class="db-my-muted">on your company's page, from PASSPort and Checkbook NYC</span></div>
                        <a href="{{ route('procurement.vendor', ['id' => $sit['vendor_id']]) }}">Open <span aria-hidden="true">&rarr;</span></a></div>
                    <div class="db-my-row"><div class="db-my-row-main"><span class="db-my-row-title">Open solicitations</span><span class="db-my-muted">what City agencies are buying now</span></div>
                        <a href="{{ route('procurement.solicitations') }}">Browse <span aria-hidden="true">&rarr;</span></a></div>
                    <div class="db-my-row"><div class="db-my-row-main"><span class="db-my-row-title">Your company's news</span><span class="db-my-muted">new contracts and amendments, in your daily email</span></div>
                        @if (\App\Custom\MyFollows::of('vendor', $sit['vendor_id']))
                            <a href="{{ route('my.following') }}#following-list">Following ✓</a>
                        @else
                            <form method="post" action="{{ route('follow.any') }}">@csrf
                                <input type="hidden" name="kind" value="vendor"><input type="hidden" name="target" value="{{ $sit['vendor_id'] }}"><input type="hidden" name="back" value="work">
                                <button class="db-btn db-btn-outline db-btn-sm" type="submit">Follow</button></form>
                        @endif
                    </div>
                </div>
                <form method="post" action="{{ route('my.work.vendor.forget') }}" class="mt-2">@csrf
                    <button class="btn btn-link db-my-muted small p-0" type="submit">Not my company? Unlink it</button></form>
            @else
                <p class="mb-2">Find your company in PASSPort, the City's vendor register, and pick it. Linking it is private: it shows you your company's record and lets nothing be done in its name.</p>
                @if (!empty($vendorFind['error']))
                    <x-db.alert tone="warning" class="mb-2">{{ $vendorFind['error'] }}</x-db.alert>
                @endif
                <form method="post" action="{{ route('my.work.vendor.find') }}#business" class="row g-2 align-items-end">
                    @csrf
                    <div class="col-sm-6"><label class="form-label" for="vendor-q">Company name or PASSPort supplier id</label>
                        <input class="form-control" id="vendor-q" name="q" maxlength="80" required value="{{ $vendorFind['q'] ?? '' }}"></div>
                    <div class="col-sm-2"><button class="db-btn db-btn-primary w-100" type="submit">Search</button></div>
                </form>
                @if (!empty($vendorFind['searched']))
                    @if (!$vendorFind['rows'])
                        <p class="mt-2 mb-0">No company in the register matches that.</p>
                    @else
                        <div class="db-my-list mt-2">
                            @foreach ($vendorFind['rows'] as $vr)
                                <div class="db-my-row">
                                    <div class="db-my-row-main"><span class="db-my-row-title">{{ \App\Custom\DisplayCase::title($vr['name']) }}</span><span class="db-my-muted">PASSPort {{ $vr['id'] }}{{ $vr['status'] ? ' · ' . $vr['status'] : '' }}{{ $vr['category'] ? ' · ' . $vr['category'] : '' }}</span></div>
                                    <form method="post" action="{{ route('my.work.vendor') }}">@csrf<input type="hidden" name="vendor_id" value="{{ $vr['id'] }}">
                                        <button class="db-btn db-btn-outline db-btn-sm" type="submit">This is my company</button></form>
                                </div>
                            @endforeach
                        </div>
                    @endif
                @endif
            @endif
        </section>
    @endif
    </div>
    </div>
</x-db.workspace>
@endsection

@section('scripts')
<script>
document.addEventListener('DOMContentLoaded', function () {
    // The picked row fills the title and rate the form keeps (the row itself is never sent).
    var t = document.getElementById('work-pick-title'), r = document.getElementById('work-pick-rate');
    document.querySelectorAll('input[name="row"]').forEach(function (el) {
        el.addEventListener('change', function () { t.value = el.dataset.title || ''; r.value = el.dataset.rate || ''; });
    });
});
</script>
@endsection
