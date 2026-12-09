@extends('layout')

{{-- The Civil Service Reform project site's "How often the City offers exams" Page
     (docs/TITLE-EXPLORER-PLAN.md §9b, S2): for the City's larger titles, how often an exam
     window opens, how long their lists last and how many names a certification sends per
     vacancy. The /titles explorer's own query (/get/titles/analysis, modules/titleanalysis);
     site_consistency checks the two agree. No figure is typed here. --}}

@section('head')
    <meta name="description" content="How often New York City offers each civil service title's exam, how long its lists last, and how many names it certifies per vacancy." />
    @include('civil-service._styles')
@endsection

@section('menubar')
@include('sub.menubar')
@endsection

@section('content')
@php
    $fv = fn ($k) => $filters[$k] ?? '';
    $tot = is_array($result) ? ($result['totals'] ?? null) : null;
@endphp
<div class="inner_container">
<div class="container cs-page">
    <h1 class="h3 mb-2">How often the City offers exams</h1>
    <p class="mb-2">A competitive title can only be filled from an eligible list, and a list exists only after an exam, so how
        often the City holds a title’s exam decides how often it can hire into that title. Agency HR leads asked how often
        each title’s exam is offered; City employees asked how long a list lasts and how far down it the City reaches.
        The table below lists the titles in the City’s titles list held by at least {{ $fv('min_people') ?: 'any number of' }} {{ $fv('staff') === 'all' ? 'people' : 'salaried staff' }},
        those with the fewest exam windows in the last five years first. The Department of Education, CUNY and the Transit
        Authority hire under their own titles, which are left out by default: DCAS does not examine most of them.</p>
    <p class="mb-2" id="ex-examined">@if ($fv('examined') && $fv('examined') !== '0')
        It covers <strong>titles the City has examined</strong>: any eligible list, exam window, ended list or certification on record.
        Only the competitive class is filled by examination, and most titles with no exam are non-competitive, labor or exempt.
        The City does not publish a title’s jurisdictional class, so having been examined is the honest stand-in for it until DCAS publishes the class.
        @else
        It covers every title, examined or not: a title with no exam window may be non-competitive, labor or exempt and need none.
        @endif</p>
    @if ($tot)
        <p class="mb-3" id="ex-gap"><strong>{{ number_format($tot['without_exam_5y']) }} of these {{ number_format($tot['titles']) }} titles</strong>
            had no exam window tied to them in the last five years.</p>
    @endif

    <form method="get" action="{{ route('civil-service.exams') }}" class="row g-2 align-items-end mb-3" id="ex-form">
        @include('partials.title-staff-select', ['fv' => $fv, 'id' => 'ex-staff'])
        <div class="col-6 col-md-4"><label class="form-label small mb-1" for="ex-minp">Titles held by at least this many <span data-count-unit>{{ $fv('staff') === 'all' ? 'people' : 'salaried staff' }}</span></label>
            <input class="form-control form-control-sm" id="ex-minp" name="min_people" type="number" min="0" value="{{ $fv('min_people') }}"></div>
        <div class="col-6 col-md-4"><label class="form-label small mb-1" for="ex-union">Union (optional)</label>
            <input class="form-control form-control-sm" id="ex-union" name="union" value="{{ $fv('union') }}" maxlength="80"></div>
        {{-- Even rows (owner, 2026-11-17): the three fields, then the ticks on one line, then the buttons. --}}
        <div class="col-12 small d-flex flex-wrap gap-3">
            <label><input type="checkbox" name="no_exam_5y" value="1" @if ($fv('no_exam_5y')) checked @endif> only titles with no exam in 5 years</label>
            {{-- On by default; unticked must send examined=0, or the default would come back. --}}
            <input type="hidden" name="examined" value="0">
            <label><input type="checkbox" name="examined" value="1" @if ($fv('examined') === '1') checked @endif> only titles the City has examined</label>
            {{-- An unticked box sends nothing, so the default would come back: send listed=0 instead. --}}
            <input type="hidden" name="listed" value="0">
            <label><input type="checkbox" name="listed" value="1" @if ($fv('listed') === '1') checked @endif> only titles in the City’s titles list</label>
        </div>
        <input type="hidden" name="sort" value="{{ $fv('sort') ?: 'exams_5y' }}">
        <input type="hidden" name="dir" value="{{ $fv('dir') ?: 'asc' }}">
        <div class="col-12 d-flex gap-2">
            <button type="submit" class="db-btn db-btn-primary db-btn-sm">Update</button>
            <a class="db-btn db-btn-ghost db-btn-sm" href="{{ route('civil-service.exams') }}">Reset</a>
        </div>
    </form>

    @include('partials.title-explorer-results', ['result' => $result, 'filters' => $filters,
        'routeName' => 'civil-service.exams', 'csvUrl' => $csvUrl, 'limit' => 200])

    {{-- Promotion exams with no open-competitive twin (agency user's answer, 2026-10-31; T3): the list
         that decides whether such exams should count as offerings of their own. The api applies the
         same window rule as the counts above (modules/titleanalysis.PROMOTION_ALONE_SQL). --}}
    @php $alone = is_array($promotionAlone ?? null) && !empty($promotionAlone['available']) ? $promotionAlone['windows'] : null; @endphp
    <h2 class="h5 mt-4" id="promotion-alone">Promotion exams given on their own dates</h2>
    @if ($alone === null)
        <p class="small text-muted">This list could not be loaded just now.</p>
    @elseif (!$alone)
        <p class="small">In the last five years every promotion exam was given with its open-competitive twin.</p>
    @else
        <p class="small">{{ number_format(count($alone)) }} application {{ count($alone) === 1 ? 'window' : 'windows' }} since
            {{ \App\Custom\DateText::month($promotionAlone['since']) }} had a promotion exam and no open-competitive exam for
            the same title on the same dates. Each is counted as one window above, and in “Of which promotion”.</p>
        <div class="table-responsive">
            <table class="db-table db-dt small">
                <thead><tr><th>Title</th><th>Applications</th><th>Exam</th></tr></thead>
                <tbody>
                @foreach ($alone as $w)
                    <tr>
                        <td><a href="{{ url('/t/' . rawurlencode($w['title_code']) . '/exams') }}">{{ $w['title'] ?? $w['title_code'] }}</a> <span class="text-muted">{{ $w['title_code'] }}</span></td>
                        <td class="text-nowrap" data-order="{{ \App\Custom\DateText::order($w['closed']) }}">{{ $w['opened'] ? \App\Custom\DateText::date($w['opened']) . ' – ' : '' }}{{ \App\Custom\DateText::date($w['closed']) }}</td>
                        <td>{{ implode(', ', $w['exam_keys'] ?? []) }}</td>
                    </tr>
                @endforeach
                </tbody>
            </table>
        </div>
    @endif

    <h2 class="h5 mt-4">How to read it</h2>
    <ul class="small">
        <li><strong>Not every title has an exam.</strong> Non-competitive, labor and exempt titles fill without one,
            and the City’s open data does not say which class a title is in. So this page shows titles the City has examined by default:
            any eligible list, exam window, ended list or certification on record.</li>
        <li><strong>A promotion exam given with its open-competitive twin is one window.</strong> DCAS usually gives the two at the same
            time (same title, same dates), so they count once; “Of which promotion” says how many windows had a promotion exam.
            An exam that was postponed or canceled is not a window.</li>
        <li><strong>An exam window is tied to a title</strong> when DCAS’s schedule names the title’s code, or when the
            list it produced does. Windows the schedule lists without a code, and that never produced a list, are not counted.</li>
        <li><strong>Some windows come from the exam’s own notice.</strong> DCAS numbers its exams by fiscal year (a 5000-series exam is one of
            fiscal 2025’s), and its published schedule is a set of yearly snapshots that missed whole years: none of fiscal 2025’s exams and
            almost none of fiscal 2021’s appear in it. Where an exam produced a list but has no window on the schedule, we read the window from
            DCAS’s Notice of Examination for it (“When to apply: From … To …”), and the exam pages mark it. A list whose notice DCAS no longer
            posts still has no window on record, so a title can show more lists than windows.</li>
        <li><strong>Names certified per vacancy</strong> counts names, not hires: the City does not publish who was appointed from a certification.</li>
        <li><strong>Passed per vacancy</strong> is the people on the title’s active lists (they passed its exam) over the vacancies agencies
            named when they asked DCAS for names in five years (certification requests). That is our vacancy: it is neither a job posting
            while a list was active nor a hire, because hires are not published.</li>
        <li>Each title opens on its own page on Databook, with its exams, lists and openings.
            <a href="{{ $explorerUrl }}">Open these filters in the titles explorer</a>, or download the CSV. Method for time to a list:
            <a href="{{ url('/sites/civil-service-reform/time-to-hire') }}">Time to hire</a>.</li>
    </ul>
</div>
</div>
@endsection
