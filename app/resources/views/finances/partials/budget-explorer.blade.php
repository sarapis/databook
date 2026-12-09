{{-- ============================================================
     THE BUDGET EXPLORER for one agency (docs/FINANCES-SECTION-PLAN.md §0, §3). ONE
     partial for /finances/budget/agency/{id} AND the Budget page of the agency
     profile's Finances tab group. Needs (FinancesController::explorer):
       $agency         /oce/budget/stages/org/{id}: OMB, one publication per stage,
                       with peers, trend, financial plan and headcount
       $checkbookRow   that organisation's Checkbook row for the same year, or null
       $agencyChoices  [{org_id, name}] for the agency and compare pickers
       $vs             the compared org ids, comma-separated
       $explorerUrl    fn (array $query) -> url of THIS explorer (page or profile tab)
       $agencyUrl      fn (org id) -> url of another agency's explorer
       $explorerState  the reader's choices (fiscal_year, vs, group, fringe, real, show, tab,
                       plan), every one in the URL; links change one and keep the rest
     Tabs (Civil Service Reform site, tasks T8-T13): Budget (the stages, peers, fringe as a
     checkbox T9, constant dollars T10, per budgeted position T11, mission groups T12),
     Plans (every plan for the year and one plan across years, with what changed, T8) and
     Funding source (City against State and Federal funds, T13).
     Every figure is the payload's; the view formats and looks up, never computes.
     An agency's own figures are WHOLE DOLLARS: Money::short gives "$1.6M" at all
     three stages for a small agency and hides the differences argued over.
     ============================================================ --}}
@php
    $a = $agency;
    $full = fn ($v) => $v === null ? '—' : '$' . number_format((float) $v);
    // The financial plan is published in thousands: printed in thousands, under a
    // header that says so, never as whole dollars beside the stages' exact figures.
    $thousands = fn ($v) => $v === null ? '—' : number_format((float) $v / 1000);
    $short = \App\Custom\Money::short(...);
    $pct = fn ($v) => $v === null ? '—' : (($v >= 0 ? '+' : '') . number_format($v * 100, 1) . '%');
    $fy = $a['fiscal_year'] ?? null;
    $st = $a['stages'] ?? [];
    $perPos = request('show') === 'per_position';
    $pubDate = function ($d) {
        $d = (string) $d;
        return strlen($d) >= 8 ? \App\Custom\DateText::month(substr($d, 0, 8)) : '';
    };
    $title = fn ($s) => \Illuminate\Support\Str::title(\Illuminate\Support\Str::lower((string) $s));
    $vsList = array_values(array_filter(explode(',', (string) $vs)));
    $peers = $a['peers'] ?? [];
    $byYear = array_reverse($a['by_year'] ?? []);
    $adoptedYears = array_values(array_filter($a['by_year'] ?? [], fn ($y) => isset($y['stages']['Adopted'])));
    $chartMain = ['labels' => array_map(fn ($y) => 'FY' . $y['fiscal_year'], $adoptedYears), 'fine' => true, 'series' => $perPos
        ? [['label' => 'PS per budgeted position', 'data' => array_map(fn ($y) => $y['stages']['Adopted']['ps_per_position'], $adoptedYears), 'color' => 'navy', 'type' => 'line']]
        : [['label' => 'PS', 'data' => array_map(fn ($y) => $y['stages']['Adopted']['ps'], $adoptedYears), 'color' => 'navy'],
           ['label' => 'OTPS', 'data' => array_map(fn ($y) => $y['stages']['Adopted']['otps'], $adoptedYears), 'color' => 'accent'],
           ['label' => 'Budgeted positions', 'data' => array_map(fn ($y) => $y['stages']['Adopted']['positions'], $adoptedYears), 'color' => 'grey', 'type' => 'line', 'axis' => 'right']]];
    $trend = $a['trend'] ?? [];
    $chartTrend = ['labels' => array_map(fn ($t) => 'FY' . $t['fiscal_year'], $trend), 'money' => false, 'zero' => false, 'type' => 'line', 'series' => [
        ['label' => 'This agency', 'data' => array_column($trend, 'agency'), 'color' => 'navy', 'type' => 'line'],
        ['label' => 'Citywide', 'data' => array_column($trend, 'citywide'), 'color' => 'accent', 'type' => 'line', 'dash' => true]]];
    $notAgencyGroup = 'Not an agency\'s budget';
    $choiceGroups = collect($agencyChoices)->groupBy(fn ($c) => ['agency' => 'Agencies', 'community_board' => 'Community boards']
        [$c['kind'] ?? 'agency'] ?? $notAgencyGroup)->sortBy(fn ($l, $g) => ['Agencies' => 0, 'Community boards' => 1][$g] ?? 2)->all();
    $plan = $a['financial_plan'] ?? ['available' => false];
    $hc = $a['headcount'] ?? ['available' => false];
    // The reader's choices: a link changes one and keeps the rest.
    $state = $explorerState ?? [];
    $url = fn (array $over) => $explorerUrl(array_merge($state, $over));
    $tab = $state['tab'] ?? 'budget';
    $adj = $a['adjusted'] ?? [];
    $fringeOn = (bool) ($adj['fringe'] ?? false);
    $fringe = $a['fringe'] ?? ['available' => false];
    $realLabel = $adj['real_label'] ?? null;
    $share = fn ($v) => $v === null ? '—' : number_format($v * 100, 1) . '%';
    $signed = fn ($v) => $v === null ? '—' : (($v > 0 ? '+' : ($v < 0 ? '−' : '')) . '$' . number_format(abs((float) $v)));
    // A plan's change from the plan before: none when equal, or equal within OMB's rounding to thousands.
    $delta = fn ($p) => ($p['change'] ?? null) === null ? '—' : ((($p['within_rounding'] ?? false) || (float) $p['change'] === 0.0) ? 'none' : $signed($p['change']));
    // A plan figure OMB publishes in thousands carries an asterisk, so it never reads as exact.
    $planMoney = fn ($p, $k = 'total') => ($p[$k] ?? null) === null ? '—' : ($full($p[$k]) . (($p['thousands'] ?? false) ? '*' : ''));
    $plans = $a['plans'] ?? ['available' => false];
    $planKey = $state['plan'] ?? ($plans['default'] ?? null);
    $steps = $plans['steps'] ?? [];
    $stepAt = array_search($planKey, array_column($steps, 'key'), true);
    $chosen = $stepAt === false ? null : $steps[$stepAt];
    $before = ($stepAt !== false && $stepAt > 0) ? $steps[$stepAt - 1] : null;
    $across = $plans['across'][$planKey] ?? [];
    $acrossNow = collect($across)->firstWhere('fiscal_year', $fy);
    $funding = $a['funding'] ?? ['available' => false];
    $groups = $a['groups'] ?? [];
    $group = $a['group'] ?? null;
@endphp
@include('finances.partials.styles')

@if(!($a['available'] ?? false))
    <x-db.empty title="This agency's budget at each stage is not available.">
        {{ ($a['reason'] ?? '') ? 'OMB\'s expense budget has no rows for this organisation.' : 'Try again shortly.' }}
    </x-db.empty>
@else
    {{-- Controls: one GET form; every choice is in the URL, so a view can be shared. --}}
    <form class="db-card mb-3" method="get" action="{{ $explorerUrl([]) }}">
        <div class="db-card-body" style="display: flex; flex-wrap: wrap; gap: var(--db-space-3); align-items: flex-end;">
            <label style="flex: 1 1 240px;">
                <span class="db-stat-label">Agency</span>
                <select class="form-select" onchange="if (this.value) location.href = this.value" aria-label="Choose an agency">
                    @foreach($choiceGroups as $group_ => $list)
                        <optgroup label="{{ $group_ }}">
                            @foreach($list as $c)
                                <option value="{{ $agencyUrl($c['org_id']) }}" @selected((string) $c['org_id'] === (string) $a['org_id'])>{{ $c['name'] }}</option>
                            @endforeach
                        </optgroup>
                    @endforeach
                </select>
            </label>
            <label>
                <span class="db-stat-label">Fiscal year</span>
                <select name="fiscal_year" class="form-select" onchange="this.form.requestSubmit()">
                    @foreach(array_reverse($a['years'] ?? []) as $y)
                        <option value="{{ $y }}" @selected($y == $fy)>FY{{ $y }}</option>
                    @endforeach
                </select>
            </label>
            <label>
                <span class="db-stat-label">Dollars</span>
                <select name="real" class="form-select" onchange="this.form.requestSubmit()" aria-label="Dollars as published or adjusted for inflation">
                    <option value="">As published</option>
                    @foreach($a['indexes'] ?? [] as $ix)
                        <option value="{{ $ix['key'] }}" @selected(($adj['real'] ?? null) === $ix['key'])>Adjusted: {{ $ix['label'] }}</option>
                    @endforeach
                </select>
            </label>
            <div>
                <span class="db-stat-label">Show</span>
                <div class="btn-group btn-group-sm d-flex" role="group">
                    <a class="btn {{ $perPos ? 'btn-outline-secondary' : 'btn-primary' }}" href="{{ $url(['show' => null]) }}">Dollars</a>
                    <a class="btn {{ $perPos ? 'btn-primary' : 'btn-outline-secondary' }}" href="{{ $url(['show' => 'per_position']) }}"
                       title="Per employee: personal services divided by the positions OMB budgets, not by filled headcount">Per budgeted position</a>
                </div>
            </div>
            @if($fringe['available'] ?? false)
                <label class="form-check" style="margin-bottom: var(--db-space-1);">
                    <input class="form-check-input" type="checkbox" name="fringe" value="1" @checked($fringeOn) onchange="this.form.requestSubmit()">
                    <span class="form-check-label">Include fringe benefits</span>
                </label>
            @endif
            <a class="db-btn db-btn-secondary" href="{{ route('finances.budget.agency.csv', ['id' => $a['org_id']]) }}"><i class="bi bi-download"></i> CSV</a>
            @foreach(['group', 'show', 'tab', 'plan'] as $k)
                @if(isset($state[$k]))<input type="hidden" name="{{ $k }}" value="{{ $state[$k] }}">@endif
            @endforeach
        </div>
    </form>
    @if($realLabel || $fringeOn)
        <p class="fin-note mb-3" id="ex-adjusted">
            @if($realLabel)In FY{{ $adj['base_year'] }} dollars, adjusted by the {{ $realLabel }}; a year after FY{{ $adj['base_year'] }} carries its index (no forecast).@endif
            @if($fringeOn)Personal services include OMB’s fringe benefits allocation, budgeted centrally and allocated back to each agency. OMB allocates the Preliminary and Executive budgets only, so an Adopted budget carries its Executive allocation; years before FY2022 have none and show salaries only.@endif
        </p>
    @endif
    <ul class="nav nav-tabs mb-3" id="ex-tabs" data-compare="{{ route('finances.budget.agency.compare', ['id' => $a['org_id']]) }}">
        <li class="nav-item"><a class="nav-link {{ $tab === 'budget' ? 'active' : '' }}" @if($tab === 'budget') aria-current="page" @endif href="{{ $url(['tab' => null]) }}">Budget</a></li>
        <li class="nav-item"><a class="nav-link {{ $tab === 'plans' ? 'active' : '' }}" @if($tab === 'plans') aria-current="page" @endif href="{{ $url(['tab' => 'plans']) }}">Plans and what changed</a></li>
        @if($funding['available'] ?? false)
            <li class="nav-item"><a class="nav-link {{ $tab === 'funding' ? 'active' : '' }}" @if($tab === 'funding') aria-current="page" @endif href="{{ $url(['tab' => 'funding']) }}">Funding source</a></li>
        @endif
    </ul>

    {{-- The Council's discretionary awards, by the name budget readers use for them: "Schedule C"
         (agency user's answer, 2026-10-31; Civil Service Reform T17: it was on Databook, unfound). --}}
    @php
        $orgName = $a['name'] ?? ($a['agency_name'] ?? '');
        $discretionaryUrl = route('orgSection', ['id' => (int) $a['org_id'], 'orgslug' => \Illuminate\Support\Str::slug((string) $orgName, '-') ?: 'org',
                                                 'section' => 'city-council-discretionary']);
    @endphp
    <p class="small mt-2 mb-0" id="ex-schedule-c"><i class="bi bi-bank" aria-hidden="true"></i>
        Also for this agency: <a href="{{ $discretionaryUrl }}">the City Council’s discretionary funding</a>,
        the awards known as Schedule C, from the Council’s own disclosure.</p>

    @if($tab === 'budget')
    {{-- 1. The year at each stage --}}
    <section class="fin-band" aria-labelledby="ex-stage-h">
        <h2 id="ex-stage-h" class="fin-band-title">FY{{ $fy }}: the budget at each <x-db.term slug="budget-stage">stage</x-db.term></h2>
        <p class="fin-band-lead" style="margin-bottom: var(--db-space-3);">
            One publication per stage, each a snapshot of the plan for FY{{ $fy }}: <x-db.term slug="personal-services">personal services (PS)</x-db.term>,
            <x-db.term slug="otps">other than personal services (OTPS)</x-db.term> and <x-db.term slug="budgeted-position">budgeted positions</x-db.term>.
            @if($a['self']['prior_adopted'] ?? null)
                FY{{ $fy - 1 }}'s adopted budget was {{ $full($a['self']['prior_adopted']['total']) }}.
            @endif
        </p>
        <div class="db-stat-grid fin-stage-grid">
            @foreach(['Preliminary', 'Executive', 'Adopted'] as $name)
                @php $s = $st[$name] ?? null; @endphp
                <x-db.stat :label="$name . ($s ? ' · ' . $pubDate($s['publication_date']) : '')" :accent="$name === 'Adopted'"
                    :sub="$s ? ($perPos ? (number_format($s['positions']) . ' positions · PS ' . $full($s['ps'])) : ('PS ' . $full($s['ps']) . ' · OTPS ' . $full($s['otps']) . ' · ' . number_format($s['positions']) . ' positions')) : 'not published'">
                    {{ $s ? ($perPos ? $full($s['ps_per_position']) : $full($s['total'])) : '—' }}
                    @if($s && $perPos)<x-db.provenance-mark tier="derived"><dl><dt>How</dt><dd>Per employee, as the budget counts them: personal services divided by the positions budgeted in the same publication, not by filled headcount.
                        {{ $fringeOn ? 'Personal services include OMB’s fringe benefits allocation.' : 'Fringe benefits are budgeted centrally, so this is salaries, not full cost; tick “Include fringe benefits” to add them.' }}</dd></dl></x-db.provenance-mark>@endif
                    @if($s && $fringeOn)
                        <span class="fin-note d-block">{{ ($s['fringe_missing'] ?? false) ? 'No fringe allocation published: salaries only' : 'Includes ' . $full($s['fringe']) . ' fringe' . ($name === 'Adopted' ? ' (the Executive allocation)' : '') }}</span>
                    @endif
                </x-db.stat>
            @endforeach
        </div>
    </section>

    {{-- 2. Over time, and against the citywide trend --}}
    <section class="fin-band" aria-label="Over time">
        <div class="row g-4">
            <div class="col-lg-7">
                <div class="db-chart-card h-100">
                    <div class="db-chart-head"><span class="db-chart-title">{{ $perPos ? 'Adopted: PS per budgeted position' : 'Adopted: PS, OTPS and budgeted positions' }}</span></div>
                    <div class="db-chart-body" style="height: 280px;"><canvas id="exMain" data-fin-chart='@json($chartMain)'></canvas></div>
                </div>
            </div>
            <div class="col-lg-5">
                <div class="db-chart-card h-100">
                    <div class="db-chart-head"><span class="db-chart-title">Against the citywide trend (FY{{ $a['trend_base_year'] }} = 100)</span></div>
                    <div class="db-chart-body" style="height: 280px;"><canvas id="exTrend" data-fin-chart='@json($chartTrend)'></canvas></div>
                    <p class="fin-note fin-chart-note">Each adopted budget against its own first year, so a small agency and the City can share one axis.
                        <x-db.provenance-mark tier="derived"><dl><dt>How</dt><dd>Each year's adopted budget divided by the FY{{ $a['trend_base_year'] }} adopted budget, times 100, for this agency and for the City.</dd></dl></x-db.provenance-mark></p>
                </div>
            </div>
        </div>
    </section>

    {{-- 2b. The three inflation indexes side by side (T10: "so the differences show") --}}
    @php $inf = $a['inflation'] ?? ['available' => false]; @endphp
    @if($inf['available'] ?? false)
        <section class="fin-band" aria-labelledby="ex-infl-h">
            <h2 id="ex-infl-h" class="fin-band-title">FY{{ $inf['from'] }} to FY{{ $inf['to'] }}, after inflation</h2>
            <p class="fin-band-lead" style="margin-bottom: var(--db-space-3);">The adopted budget's change, in dollars of each year and after each of three price indexes. Choose one under “Dollars” to see every figure on this page in its constant dollars.</p>
            <div class="db-table-wrap fin-table-wrap">
                <table class="db-table" style="max-width: 720px;">
                    <thead><tr><th>Measure</th><th class="fin-num">Prices rose</th><th class="fin-num">Adopted budget</th></tr></thead>
                    <tbody>
                        <tr><td>In dollars of each year</td><td class="fin-num">—</td><td class="fin-num">{{ $pct($inf['nominal']) }}</td></tr>
                        @foreach($inf['indexes'] as $ix)
                            <tr @if(($adj['real'] ?? null) === $ix['key']) style="background: var(--db-bg-band);" @endif>
                                <td>{{ $ix['label'] }}</td><td class="fin-num">{{ $pct($ix['inflation']) }}</td>
                                <td class="fin-num">{{ $pct($ix['real']) }}
                                    <x-db.provenance-mark tier="derived"><dl><dt>How</dt><dd>Each year's adopted budget times the index's FY{{ $ix['base_year'] }} value over its value for that year (fiscal-year means, July to June), then the change.</dd></dl></x-db.provenance-mark></td>
                            </tr>
                        @endforeach
                    </tbody>
                </table>
            </div>
            <p class="fin-note">Indexes: CPI-U for the New York-Newark-Jersey City area and for the U.S. (Bureau of Labor Statistics), and the price deflator for state and local government spending (Bureau of Economic Analysis), all via FRED. OMB and IBO publish no deflator history as data; these are the series their forecasts and analyses use.</p>
        </section>
    @endif

    {{-- 3. Every stage, every year --}}
    <section class="fin-band" aria-labelledby="ex-years-h">
        <h2 id="ex-years-h" class="fin-band-title">Every stage, every year</h2>
        <p class="fin-band-lead" style="margin-bottom: var(--db-space-3);">OMB's published plans, newest first. The CSV has every year.</p>
        <div class="db-table-wrap fin-table-wrap">
            <table class="db-table">
                <thead>
                    <tr><th></th>@foreach(['Preliminary', 'Executive', 'Adopted'] as $name)<th colspan="3" class="text-center">{{ $name }}</th>@endforeach</tr>
                    <tr><th>Year</th>@foreach(['Preliminary', 'Executive', 'Adopted'] as $name)<th class="fin-num">{{ $perPos ? 'PS / position' : 'PS' }}</th><th class="fin-num">OTPS</th><th class="fin-num">Positions</th>@endforeach</tr>
                </thead>
                <tbody>
                    @foreach($byYear as $y)
                        <tr>
                            <td class="fw-semibold">FY{{ $y['fiscal_year'] }}</td>
                            @foreach(['Preliminary', 'Executive', 'Adopted'] as $name)
                                @php $s = $y['stages'][$name] ?? null; @endphp
                                @if($s)
                                    <td class="fin-num">{{ $perPos ? $full($s['ps_per_position']) : $full($s['ps']) }}</td>
                                    <td class="fin-num">{{ $full($s['otps']) }}</td>
                                    <td class="fin-num">{{ number_format($s['positions']) }}</td>
                                @else
                                    <td class="fin-num text-muted" colspan="3">not published</td>
                                @endif
                            @endforeach
                        </tr>
                    @endforeach
                </tbody>
            </table>
        </div>
    </section>

    {{-- 4. Against other agencies --}}
    <section class="fin-band" aria-labelledby="ex-peers-h">
        <div class="fin-band-head">
            <div>
                <h2 id="ex-peers-h" class="fin-band-title">Against other agencies, FY{{ $fy }} adopted</h2>
                @php $within = rtrim(rtrim(number_format((float) ($a['peer_within'] ?? 2), 1), '0'), '.'); @endphp
                <p class="fin-band-lead" id="ex-peers-lead">Each change is on that agency's own FY{{ $fy - 1 }} adopted budget. The citywide row is the trend, not a peer.
                    @if($group && !$vs)
                        Compared with its mission group: {{ $group }}.
                    @elseif(!$vs && ($a['suggested_basis'] ?? null) === 'nearest')
                        Suggested: the agencies nearest in size. Fewer than three have an adopted budget within {{ $within }} times this one's.
                    @elseif(!$vs)
                        Suggested: agencies of similar size, with an adopted budget within {{ $within }} times this one's.
                    @endif</p>
                @if($groups)
                    <div class="d-flex flex-wrap gap-2 mt-2" id="ex-groups" role="group" aria-label="Compare with">
                        <a class="btn btn-sm {{ !$group && !$vs ? 'btn-primary' : 'btn-outline-secondary' }}" data-ex-group href="{{ $url(['group' => null]) }}">Similar size</a>
                        @foreach($groups as $g)
                            @continue(!$g['org_ids'])
                            <a class="btn btn-sm {{ $group === $g['name'] && !$vs ? 'btn-primary' : 'btn-outline-secondary' }}" data-ex-group href="{{ $url(['group' => $g['name']]) }}">{{ $g['name'] }}@if($g['name'] === ($a['mission_group'] ?? null)) <span class="visually-hidden">(this agency's group)</span><i class="bi bi-dot" title="This agency's group" aria-hidden="true"></i>@endif</a>
                        @endforeach
                    </div>
                @endif
            </div>
            {{-- The set goes in the URL fragment (#vs=…), applied by the script at the end of this
                 partial: never in the query, which a crawler walked combination by combination (#1483). --}}
            <form onsubmit="return false" style="display: flex; gap: var(--db-space-2); align-items: center;">
                <select class="form-select form-select-sm" aria-label="Add an agency to compare"
                        id="exAdd">
                    <option value="">+ Add an agency</option>
                    @foreach($choiceGroups as $group_ => $list)
                        @continue($group_ === $notAgencyGroup)
                        <optgroup label="{{ $group_ }}">
                            @foreach($list as $c)
                                @continue((string) $c['org_id'] === (string) $a['org_id'])
                                <option value="{{ $c['org_id'] }}">{{ $c['name'] }}</option>
                            @endforeach
                        </optgroup>
                    @endforeach
                </select>
            </form>
        </div>
        @php $rows = array_merge($a['self'] ? [$a['self']] : [], $peers); $cur = implode(',', $vsList ?: array_column($peers, 'org_id')); @endphp
        <div class="db-table-wrap fin-table-wrap" id="ex-peers-table" data-vs="{{ $cur }}">
            <table class="db-table">
                <thead><tr><th>Agency</th><th class="fin-num">PS</th><th class="fin-num">PS change</th><th class="fin-num">OTPS</th><th class="fin-num">OTPS change</th>
                    <th class="fin-num">Positions</th><th class="fin-num">PS per position</th><th></th></tr></thead>
                <tbody>
                    @foreach($rows as $r)
                        @php $me = (string) $r['org_id'] === (string) $a['org_id']; @endphp
                        <tr @if($me) style="background: var(--db-bg-band);" @endif>
                            <td class="fw-semibold">@if($me){{ $r['name'] ?? $title($r['agency_name']) }}@else<a href="{{ $agencyUrl($r['org_id']) }}">{{ $r['name'] ?? $title($r['agency_name']) }}</a>@endif</td>
                            <td class="fin-num">{{ $full($r['adopted']['ps']) }}</td>
                            <td class="fin-num">{{ $pct($r['change']['ps'] ?? null) }}</td>
                            <td class="fin-num">{{ $full($r['adopted']['otps']) }}</td>
                            <td class="fin-num">{{ $pct($r['change']['otps'] ?? null) }}</td>
                            <td class="fin-num">{{ number_format($r['adopted']['positions']) }}</td>
                            <td class="fin-num">{{ $full($r['adopted']['ps_per_position']) }}</td>
                            <td>@unless($me)<a class="text-muted" title="Remove from the comparison" href="#vs={{ implode(',', array_diff(explode(',', $cur), [(string) $r['org_id']])) ?: '0' }}"><i class="bi bi-x-lg"></i></a>@endunless</td>
                        </tr>
                    @endforeach
                    @php $c = $a['citywide']['adopted'] ?? null; @endphp
                    @if($c)
                        <tr style="border-top: 2px solid var(--db-border);">
                            <td><em>Citywide</em></td><td class="fin-num">{{ $short($c['ps']) }}</td><td></td>
                            <td class="fin-num">{{ $short($c['otps']) }}</td><td></td>
                            <td class="fin-num">{{ number_format($c['positions']) }}</td>
                            <td class="fin-num" title="Citywide PS includes pay budgeted centrally, so it is not comparable">—</td><td></td>
                        </tr>
                    @endif
                </tbody>
            </table>
        </div>
    </section>

    {{-- 5. The financial plan and headcount ahead --}}
    @if(($plan['available'] ?? false) || ($hc['available'] ?? false))
        <section class="fin-band" aria-labelledby="ex-plan-h">
            <h2 id="ex-plan-h" class="fin-band-title">The <x-db.term slug="financial-plan">financial plan</x-db.term> ahead</h2>
            @if($plan['available'] ?? false)
                @php $y1 = $plan['fiscal_year_1']; @endphp
                <p class="fin-band-lead" style="margin-bottom: var(--db-space-3);">OMB's plan published {{ $pubDate($plan['publication_date']) }}: FY{{ $y1 }}'s budget and forecast, and the four years after. In thousands of dollars, as OMB publishes it.</p>
                <div class="db-table-wrap fin-table-wrap">
                    <table class="db-table">
                        <thead><tr><th>Line ($ thousands)</th><th class="fin-num">FY{{ $y1 - 1 }} actual</th><th class="fin-num">FY{{ $y1 }} Executive</th><th class="fin-num">FY{{ $y1 }} forecast</th>
                            @for($k = 1; $k <= 4; $k++)<th class="fin-num">FY{{ $y1 + $k }}</th>@endfor</tr></thead>
                        <tbody>
                            @foreach($plan['lines'] as $l)
                                <tr>
                                    <td @if($l['indent']) style="padding-left: var(--db-space-4);" class="text-muted" @else class="fw-semibold" @endif>{{ preg_replace('/\s*\(\d+ Above\)/i', '', $l['description']) }}</td>
                                    <td class="fin-num">{{ $thousands($l['prior_actual']) }}</td>
                                    <td class="fin-num">{{ $thousands($l['executive']) }}</td>
                                    <td class="fin-num">{{ $thousands($l['forecast']) }}</td>
                                    @foreach($l['out_years'] as $v)<td class="fin-num">{{ $thousands($v) }}</td>@endforeach
                                </tr>
                            @endforeach
                        </tbody>
                    </table>
                </div>
            @endif
            @if($hc['available'] ?? false)
                <h3 class="fin-book-h">Full-time and FTE headcount <span class="fin-book-src">{{ $hc['stage'] ?? '' }} plan, {{ $pubDate($hc['publication_date']) }}</span></h3>
                <div class="db-table-wrap fin-table-wrap">
                    <table class="db-table">
                        <thead><tr><th>Year</th>@foreach($hc['years'] as $h)<th class="fin-num">FY{{ $h['fiscal_year'] }}</th>@endforeach</tr></thead>
                        <tbody>
                            <tr><td>City-funded</td>@foreach($hc['years'] as $h)<td class="fin-num">{{ number_format($h['city']) }}</td>@endforeach</tr>
                            <tr><td>All funds</td>@foreach($hc['years'] as $h)<td class="fin-num">{{ number_format($h['total']) }}</td>@endforeach</tr>
                        </tbody>
                    </table>
                </div>
            @endif
        </section>
    @endif

    {{-- 6. How the year went (Checkbook) --}}
    @if($checkbookRow)
        <section class="fin-band" aria-labelledby="ex-went-h">
            <h2 id="ex-went-h" class="fin-band-title">How FY{{ $checkbookYear }} went <span class="fin-book-src">Checkbook NYC</span></h2>
            <div class="db-stat-grid">
                <x-db.stat label="Adopted" sub="the same figure as OMB's">{{ $full($checkbookRow['adopted']) }}</x-db.stat>
                <x-db.stat label="Modified" sub="by year end">{{ $full($checkbookRow['modified']) }}</x-db.stat>
                <x-db.stat label="Committed">{{ $full($checkbookRow['committed']) }}</x-db.stat>
                <x-db.stat label="Spent" :sub="number_format(($checkbookRow['utilization'] ?? 0) * 100, 1) . '% of modified'">{{ $full($checkbookRow['spent']) }}
                    <x-db.provenance-mark tier="derived"><dl><dt>How</dt><dd>Spent divided by the modified budget, both from Checkbook NYC.</dd></dl></x-db.provenance-mark></x-db.stat>
            </div>
        </section>
    @endif

    {{-- 7. The drill-downs --}}
    <section class="fin-band" aria-label="Drill-downs">
        @if($a['units'] ?? [])
            <details class="mb-3">
                <summary class="fw-semibold">By <x-db.term slug="unit-of-appropriation">unit of appropriation</x-db.term>, FY{{ $fy }} adopted</summary>
                <div class="db-table-wrap fin-table-wrap mt-2">
                    <table class="db-table">
                        <thead><tr><th>Unit</th><th class="fin-num">PS</th><th class="fin-num">OTPS</th><th class="fin-num">Positions</th></tr></thead>
                        <tbody>@foreach($a['units'] as $u)
                            <tr><td>{{ $u['unit_number'] }} · {{ $title($u['unit_name']) }}</td><td class="fin-num">{{ $full($u['ps']) }}</td>
                                <td class="fin-num">{{ $full($u['otps']) }}</td><td class="fin-num">{{ number_format($u['positions']) }}</td></tr>
                        @endforeach</tbody>
                    </table>
                </div>
            </details>
        @endif
        @if($a['object_classes'] ?? [])
            <details>
                <summary class="fw-semibold">By object class (what the money buys), FY{{ $fy }} adopted</summary>
                <div class="db-table-wrap fin-table-wrap mt-2">
                    <table class="db-table">
                        <thead><tr><th>Object class</th><th></th><th class="fin-num">Amount</th></tr></thead>
                        <tbody>@foreach($a['object_classes'] as $o)
                            <tr><td>{{ $title($o['name']) }}</td><td class="text-muted">{{ $o['ps'] ? 'PS' : 'OTPS' }}</td><td class="fin-num">{{ $full($o['amount']) }}</td></tr>
                        @endforeach</tbody>
                    </table>
                </div>
            </details>
        @endif
        <p class="fin-note">Sources: the Office of Management and Budget's Expense Budget, financial plan and headcount on NYC Open Data, each publication read on its own and never added to another; Checkbook NYC for how the year went.</p>
    </section>
    @elseif($tab === 'plans')
    {{-- PLANS (T8): the latest stage by default, the November and January plans as
         options; at a glance the change from the plan before and from the same plan a
         year earlier; every plan for the year; one plan across years; what changed. --}}
    @if(!($plans['available'] ?? false))
        <x-db.empty title="OMB's plans for this agency are not available.">Try again shortly.</x-db.empty>
    @else
        <section class="fin-band" aria-labelledby="ex-plan1-h">
            <div class="fin-band-head">
                <h2 id="ex-plan1-h" class="fin-band-title">FY{{ $fy }}: the {{ $chosen['label'] ?? 'plan' }}</h2>
                <div class="btn-group btn-group-sm flex-wrap" role="group" aria-label="Which plan">
                    @foreach($plans['choices'] as $c)
                        @if($c['available'])
                            <a class="btn {{ $c['key'] === $planKey ? 'btn-primary' : 'btn-outline-secondary' }}" href="{{ $url(['plan' => $c['key']]) }}">{{ $c['label'] }}</a>
                        @else
                            <span class="btn btn-outline-secondary disabled" title="Not published for FY{{ $fy }}">{{ $c['label'] }}</span>
                        @endif
                    @endforeach
                </div>
            </div>
            @if($chosen)
                <div class="db-stat-grid fin-stage-grid">
                    <x-db.stat :label="$chosen['label'] . ' · ' . $pubDate($chosen['publication_date'])" :accent="true"
                        :sub="($chosen['ps'] !== null ? 'PS ' . $planMoney($chosen, 'ps') . ' · OTPS ' . $planMoney($chosen, 'otps') : 'all funds')">{{ $planMoney($chosen) }}</x-db.stat>
                    <x-db.stat label="Change from the plan before" :sub="$before ? 'the ' . $before['label'] . ', ' . $pubDate($before['publication_date']) : 'the first plan for the year'">
                        {{ $before ? $delta($chosen) : '—' }}</x-db.stat>
                    <x-db.stat label="Change from a year earlier" :sub="'FY' . ($fy - 1) . '’s ' . ($chosen['label'] ?? '')">{{ $pct($acrossNow['change'] ?? null) }}</x-db.stat>
                </div>
                @if($fringeOn)<p class="fin-note">Plans are shown as OMB publishes them, without the fringe allocation.</p>@endif
            @endif
        </section>

        <section class="fin-band" aria-labelledby="ex-plan2-h">
            <h2 id="ex-plan2-h" class="fin-band-title">Every plan for FY{{ $fy }}</h2>
            <p class="fin-band-lead" style="margin-bottom: var(--db-space-3);">Each a publication of its own, all funds, oldest first, with the change from the plan before it. Under it, what OMB says changed, by name: new needs and re-estimates, savings and Council initiatives, City funds only, as OMB lists them.</p>
            <div class="db-table-wrap fin-table-wrap">
                <table class="db-table">
                    <thead><tr><th>Plan</th><th>Published</th><th class="fin-num">Total</th><th class="fin-num">Change</th><th>What changed (City funds)</th></tr></thead>
                    <tbody>
                        @foreach($steps as $p)
                            <tr @if($p['key'] === $planKey) style="background: var(--db-bg-band);" @endif>
                                <td class="fw-semibold">{{ $p['label'] }} <span class="text-muted fw-normal small">{{ $p['when'] }}</span></td>
                                <td>{{ $pubDate($p['publication_date']) }}</td>
                                <td class="fin-num">{{ $planMoney($p) }}</td>
                                <td class="fin-num">{{ $delta($p) }}</td>
                                <td>
                                    @forelse($p['changes'] as $kind => $k)
                                        <details class="small">
                                            <summary>{{ $plans['kind_labels'][$kind] ?? $kind }}: {{ $signed($k['total']) }} <span class="text-muted">({{ count($k['items']) }})</span></summary>
                                            <ul class="mb-1 ps-3">
                                                @foreach($k['items'] as $i)
                                                    <li>{{ $i['name'] }}: {{ $signed($i['amount']) }}@if($i['savings_type']) <span class="text-muted">· {{ $i['savings_type'] }}</span>@endif
                                                        @if($i['description'])<div class="text-muted">{{ $i['description'] }}</div>@endif</li>
                                                @endforeach
                                            </ul>
                                        </details>
                                    @empty
                                        <span class="text-muted small">none listed</span>
                                    @endforelse
                                </td>
                            </tr>
                        @endforeach
                    </tbody>
                </table>
            </div>
            <p class="fin-note">The Preliminary, Executive and Adopted budgets are OMB's Expense Budget, in whole dollars. The November, January, April and June plans are OMB's financial plan, published in thousands (marked *), so a change smaller than a thousand dollars beside one is rounding, shown as none. Sources: OMB's Expense Budget, Expense Financial Plan and Financial Plan Baseline &amp; Initiatives on NYC Open Data.</p>
        </section>

        @if($across)
            <section class="fin-band" aria-labelledby="ex-plan3-h">
                <h2 id="ex-plan3-h" class="fin-band-title">The {{ $chosen['label'] ?? 'plan' }} across years</h2>
                <p class="fin-band-lead" style="margin-bottom: var(--db-space-3);">The same plan for each fiscal year, with the change from the year before.</p>
                <div class="db-table-wrap fin-table-wrap">
                    <table class="db-table" style="max-width: 720px;">
                        <thead><tr><th>Year</th><th>Published</th><th class="fin-num">Total</th><th class="fin-num">Change from the year before</th></tr></thead>
                        <tbody>
                            @foreach(array_reverse($across) as $r)
                                <tr @if($r['fiscal_year'] == $fy) style="background: var(--db-bg-band);" @endif>
                                    <td class="fw-semibold"><a href="{{ $url(['fiscal_year' => $r['fiscal_year']]) }}">FY{{ $r['fiscal_year'] }}</a></td>
                                    <td>{{ $pubDate($r['publication_date']) }}</td>
                                    <td class="fin-num">{{ $planMoney($r) }}</td>
                                    <td class="fin-num">{{ $pct($r['change']) }}</td>
                                </tr>
                            @endforeach
                        </tbody>
                    </table>
                </div>
            </section>
        @endif
    @endif

    @elseif($tab === 'funding')
    {{-- FUNDING SOURCE (T13): City funds against State, Federal and other funds, a tab of its own. --}}
    @if(!($funding['available'] ?? false))
        <x-db.empty title="OMB's funding sources for this agency are not available.">Try again shortly.</x-db.empty>
    @else
    @php $fst = $funding['stages'] ?? []; $fadopted = $fst['Adopted'] ?? null; $fundCols = ['city' => 'City', 'state' => 'State', 'federal' => 'Federal', 'other' => 'Other']; @endphp
    <section class="fin-band" aria-labelledby="ex-fund1-h">
        <h2 id="ex-fund1-h" class="fin-band-title">FY{{ $fy }}: where the money comes from</h2>
        <p class="fin-band-lead" style="margin-bottom: var(--db-space-3);">Each stage's budget by funding source. Other is inter-fund agreements (capital funds), intra-city sales, other categorical grants and community development funds.</p>
        <div class="db-table-wrap fin-table-wrap">
            <table class="db-table">
                <thead><tr><th>Stage</th>@foreach($fundCols as $label)<th class="fin-num">{{ $label }}</th>@endforeach<th class="fin-num">Total</th><th class="fin-num">City share</th></tr></thead>
                <tbody>
                    @foreach(['Preliminary', 'Executive', 'Adopted'] as $name)
                        @php $f = $fst[$name] ?? null; @endphp
                        <tr>
                            <td class="fw-semibold">{{ $name }}</td>
                            @if($f)
                                @foreach($fundCols as $k => $label)<td class="fin-num">{{ $full($f[$k]) }}</td>@endforeach
                                <td class="fin-num">{{ $full($f['total']) }}</td><td class="fin-num">{{ $share($f['city_share']) }}</td>
                            @else
                                <td class="fin-num text-muted" colspan="6">not published</td>
                            @endif
                        </tr>
                    @endforeach
                </tbody>
            </table>
        </div>
        @if($fadopted)
            <h3 class="fin-book-h">Adopted, personal services and OTPS apart</h3>
            <div class="db-table-wrap fin-table-wrap">
                <table class="db-table">
                    <thead><tr><th></th>@foreach($fundCols as $label)<th class="fin-num">{{ $label }}</th>@endforeach<th class="fin-num">City share</th></tr></thead>
                    <tbody>
                        @foreach(['ps' => 'Personal services', 'otps' => 'OTPS'] as $part => $label)
                            <tr><td>{{ $label }}</td>@foreach($fundCols as $k => $_)<td class="fin-num">{{ $full($fadopted[$part][$k]) }}</td>@endforeach
                                <td class="fin-num">{{ $share($fadopted[$part]['city_share']) }}</td></tr>
                        @endforeach
                    </tbody>
                </table>
            </div>
        @endif
    </section>

    <section class="fin-band" aria-labelledby="ex-fund2-h">
        <h2 id="ex-fund2-h" class="fin-band-title">Every adopted budget by source</h2>
        <div class="db-table-wrap fin-table-wrap">
            <table class="db-table">
                <thead><tr><th>Year</th>@foreach($fundCols as $label)<th class="fin-num">{{ $label }}</th>@endforeach<th class="fin-num">City share</th></tr></thead>
                <tbody>
                    @foreach(array_reverse($funding['by_year'] ?? []) as $y)
                        @php $f = $y['stages']['Adopted'] ?? null; @endphp
                        @continue(!$f)
                        <tr><td class="fw-semibold">FY{{ $y['fiscal_year'] }}</td>@foreach($fundCols as $k => $_)<td class="fin-num">{{ $full($f[$k]) }}</td>@endforeach
                            <td class="fin-num">{{ $share($f['city_share']) }}</td></tr>
                    @endforeach
                </tbody>
            </table>
        </div>
    </section>

    <section class="fin-band" aria-labelledby="ex-fund3-h">
        <h2 id="ex-fund3-h" class="fin-band-title">Against other agencies, FY{{ $fy }} adopted</h2>
        <p class="fin-band-lead" style="margin-bottom: var(--db-space-3);">The same agencies as the Budget tab's comparison.</p>
        <div class="db-table-wrap fin-table-wrap" id="ex-fund-peers-table">
            <table class="db-table">
                <thead><tr><th>Agency</th>@foreach($fundCols as $label)<th class="fin-num">{{ $label }}</th>@endforeach<th class="fin-num">City share</th></tr></thead>
                <tbody>
                    @foreach(array_merge($a['self'] ? [$a['self']] : [], $peers) as $r)
                        @php $f = $funding['orgs'][(string) $r['org_id']] ?? null; $me = (string) $r['org_id'] === (string) $a['org_id']; @endphp
                        @continue(!$f)
                        <tr @if($me) style="background: var(--db-bg-band);" @endif>
                            <td class="fw-semibold">@if($me){{ $r['name'] ?? $title($r['agency_name']) }}@else<a href="{{ $agencyUrl($r['org_id']) }}">{{ $r['name'] ?? $title($r['agency_name']) }}</a>@endif</td>
                            @foreach($fundCols as $k => $_)<td class="fin-num">{{ $full($f[$k]) }}</td>@endforeach
                            <td class="fin-num">{{ $share($f['city_share']) }}</td>
                        </tr>
                    @endforeach
                </tbody>
            </table>
        </div>
        <p class="fin-note">Source: OMB's Expense Budget Funding - All Source on NYC Open Data, the same publications as the Expense Budget, totalling it to the dollar.</p>
    </section>
    @endif
    @endif
@endif

{{-- The comparison set lives in the URL fragment (#vs=1,2,3), never the query: browsers never send
     a fragment, so the server sees one URL per page, not one per set (performance #1483). This
     applies it: it fetches the compare endpoint and swaps in the two comparison tables and the
     lead, keeps the set on this explorer's own links and forms, and restores the suggested
     comparison when the fragment goes (Back). Without scripts the suggested comparison shows. --}}
<script>
(function () {
    var tabs = document.getElementById('ex-tabs');
    if (!tabs) return;
    var IDS = ['ex-peers-lead', 'ex-peers-table', 'ex-fund-peers-table'];
    var original = {};
    IDS.forEach(function (id) { var el = document.getElementById(id); if (el) original[id] = el.outerHTML; });
    var groupClass = [];
    document.querySelectorAll('[data-ex-group]').forEach(function (b) { groupClass.push([b, b.className]); });
    function hashVs() { var m = /(?:^#|&)vs=([0-9,]*)/.exec(location.hash); return m ? m[1] : null; }
    function swap(doc) {
        IDS.forEach(function (id) {
            var cur = document.getElementById(id), nu = doc ? doc.getElementById(id) : null;
            if (cur && (nu || !doc)) cur.outerHTML = doc ? nu.outerHTML : original[id];
        });
        groupClass.forEach(function (p) {
            p[0].className = doc ? p[1].replace('btn-primary', 'btn-outline-secondary') : p[1];
        });
    }
    function failed() {
        var t = document.getElementById('ex-peers-table') || document.getElementById('ex-fund-peers-table');
        if (!t || document.getElementById('ex-peers-error')) return;
        t.insertAdjacentHTML('beforebegin', '<p class="fin-note" id="ex-peers-error" role="alert">That comparison could not be loaded. The suggested comparison is shown.</p>');
    }
    var seq = 0;
    function apply() {
        var vs = hashVs(), err = document.getElementById('ex-peers-error');
        if (err) err.remove();
        if (vs === null) { swap(null); return; }
        var t = document.getElementById('ex-peers-table') || document.getElementById('ex-fund-peers-table'), mine = ++seq;
        var q = new URLSearchParams(location.search);
        q.set('vs', vs);
        if (t) t.setAttribute('aria-busy', 'true');
        fetch(tabs.getAttribute('data-compare') + '?' + q.toString(), {credentials: 'same-origin', headers: {Accept: 'text/html'}})
            .then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.text(); })
            .then(function (html) { if (mine === seq) swap(new DOMParser().parseFromString(html, 'text/html')); })
            .catch(function () { if (mine === seq) { if (t) t.removeAttribute('aria-busy'); failed(); } });
    }
    window.addEventListener('hashchange', apply);
    if (hashVs() !== null) apply();
    var add = document.getElementById('exAdd');
    if (add) add.addEventListener('change', function () {
        if (!this.value) return;
        var t = document.getElementById('ex-peers-table');
        var cur = (t ? t.getAttribute('data-vs') : '').split(',').filter(function (v) { return v && v !== '0'; });
        if (cur.indexOf(this.value) < 0) cur.push(this.value);
        this.value = '';
        location.hash = 'vs=' + cur.join(',');
    });
    // Keep the set across this explorer's other views (tab, year, per position, fringe).
    // A mission-group button chooses a different comparison, so it drops the set.
    document.addEventListener('click', function (e) {
        var a = e.target.closest && e.target.closest('a[href]');
        if (!a || hashVs() === null || a.hasAttribute('data-ex-group')) return;
        var u = new URL(a.href, location.href);
        if (u.origin === location.origin && u.pathname === location.pathname && !u.hash) a.href = u.pathname + u.search + location.hash;
    });
    document.addEventListener('submit', function (e) {
        var f = e.target;
        if (hashVs() === null || (f.method || 'get').toLowerCase() !== 'get') return;
        var u = new URL(f.action || location.href, location.href);
        if (u.origin === location.origin && u.pathname === location.pathname) f.action = u.pathname + location.hash;
    });
})();
</script>
