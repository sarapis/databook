{{--
    Capital Program storyscroller — the editorial introduction at the top of
    /projects/about, above the Overview tiles.

    Recreated from design_handoff_capital_storyscroller (Claude Design).
    Markup, copy, SVG geometry and animation timings are transcribed from the
    handoff; colours are var(--db-*) tokens (2026-10-27: they were their hex
    values, 629 of them; SVG fill/stroke attributes take var() in Chromium,
    WebKit and Firefox). One colour has no token: the coral #ff8a7a that marks
    "The important question" on the navy band. Type and spacing stay inline,
    the way the Digital Services storyboard writes them. Behaviour lives in
    public/js/capital-story.js and follows public/js/digital-services-storyboard.js
    beat for beat: the same reveal/draw/grow/count vocabulary, the same
    collapse/replay control, the same rail rules.

    Every figure the Overview endpoint serves is READ from it here, never
    typed: the projects tracked and in the current plan, and the six money
    measures with their populations. Figures the endpoint cannot serve — the
    Ten-Year Strategy totals, the skyline dollars, the budget-line count, the
    HPD schedule finding, the Comptroller's coverage figure, the city cost
    survey — are the handoff's own, and each sits beside the source it cites.
--}}
<div id="capStoryboard">

@php
    // ⚠ Every conditional phrase is composed here, never inline. A Blade
    // directive glued to a word character is not compiled and the page 500s
    // on the unclosed @if — the trap this repo has recorded three times.
    $cs        = is_array($capital ?? null) ? $capital : [];
    $csOk      = !empty($cs['available']) && !empty($cs['projects']);
    $csTracked = $csOk ? (int) $cs['projects'] : null;
    $csPlan    = $csOk ? (int) ($cs['in_current_plan'] ?? 0) : null;

    // ONE money spelling for the whole partial — "$201.6B", never "$201.60B"
    // two beats apart. Mirrors $fmtB on the Overview below it.
    $csB = \App\Custom\Money::short(...);

    // The six measures, keyed, in the endpoint's own order. Bar width is each
    // value's share of the LARGEST, so "Adopted" is the full track — which is
    // how the handoff drew it (47.2 = 201.6 / 427.1). Populations are served
    // beside every figure, because six sums over six subsets read as a funnel
    // that leaks unless the denominators are visible.
    $csMeasures = [];
    $csMax = 0.0;
    foreach (($cs['money']['measures'] ?? []) as $m) {
        if (!is_numeric($m['value'] ?? null)) { continue; }
        $csMeasures[] = $m;
        $csMax = max($csMax, (float) $m['value']);
    }
    $csHasBars = $csOk && $csMax > 0 && count($csMeasures) > 0;
    $csBarPct = function ($m) use ($csMax) {
        return $csMax > 0 ? round(100 * ((float) $m['value']) / $csMax, 1) : 0;
    };
    $csBarDelay = [200, 270, 340, 410, 480, 550];

    // Stage 4's pill, the whole-picture card's line and beat 11's spine count
    // each lose their numeric clause AS A WHOLE when the endpoint is silent.
    // A sentence with a hole where a number was is the defect, not the fallback.
    $csPlanPill = $csPlan
        ? '<span data-count="' . $csPlan . '" data-dec="0">' . number_format($csPlan) . '</span>&nbsp;projects in the current plan'
        : 'Every project in the current plan';
    $csCardLine = '$173.4B · ' . ($csPlan ? number_format($csPlan) . ' projects · ' : '') . '1,913 budget lines';
    $csSpineLine = $csTracked
        ? 'Every page reads the same table of <strong style="color: var(--db-primary);">' . number_format($csTracked) . '</strong> projects, keyed on agency and FMS id, so every spelling of a project lands on the same record.'
        : 'Every page reads one table of projects, keyed on agency and FMS id, so every spelling of a project lands on the same record.';
    // ⚠ The "no published schedule" count is the handoff's own measurement
    // (7,349, within the plan, September 2026). The endpoint serves a count
    // over ALL tracked projects (8,541 of 17,024), which is a different claim,
    // so it is not substituted; only the denominator is read from the payload.
    $csPlanDenom = $csPlan ? number_format($csPlan) : '12,905';
@endphp

    {{-- ⚠ The only rules in this file that are not inline, because no media
         query can reach an inline style. `!important` is the only weight that
         beats one. Every selector is scoped to a data- hook this partial
         carries, so nothing here can reach the page below it. --}}
    <style>
        [data-cs-full] [data-m-only] { display: none; }
        [data-cs-clamp]:not([data-open="1"]) { cursor: default; }
        /* Each bar row is a wrapper only so the phone layout can restack it;
           on the desktop grid it must contribute its four cells directly. */
        [data-cs-bar-row] { display: contents; }
        @media (max-width: 719.98px) {
            [data-cs-full] [data-d-only] { display: none !important; }
            [data-cs-full] [data-m-only] { display: block !important; }
            [data-cs-col] { width: 88vw !important; }
            [data-cs-beat] { padding: 72px 0 88px !important; }
            [data-cs-sticky] { padding: 14px 0 56px !important; height: calc(100svh - var(--db-header-h) - var(--db-submenu-h)) !important; }
            [data-sky-section] > [data-cs-sticky] > [data-cs-col] { height: 100%; display: flex; flex-direction: column; margin: 0 auto !important; }
            [data-cs-stage] { flex: 1 1 auto; min-height: 0; }
            [data-cs-stage-h2] { font-size: 24px !important; }
            [data-cs-clamp="3"]:not([data-open="1"]) { display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; cursor: pointer; }
            [data-cs-clamp="1"]:not([data-open="1"]) { white-space: nowrap; text-overflow: ellipsis; overflow: hidden; cursor: pointer; flex-shrink: 0; }
            [data-ov-row] { grid-template-columns: minmax(0, 150px) minmax(0, 1fr) !important; }
            [data-ov-dur] { grid-column: 1; grid-row: 2; font-size: 11px !important; white-space: normal !important; margin-top: -12px; }
            [data-cs-bars] { grid-template-columns: minmax(0, 1fr) auto !important; gap: 6px 12px !important; }
            [data-cs-bar-row] { display: contents; }
            [data-cs-bar-track] { grid-column: 1 / -1; height: 18px !important; }
            [data-cs-bar-count] { grid-column: 1 / -1; margin-bottom: 10px; }
            [data-cs-schools-grid] { grid-template-columns: minmax(0, 1fr) !important; gap: 20px !important; }
            [data-cs-schools-grid] > div { padding-top: 0 !important; }
            [data-whole-grid] { grid-template-columns: minmax(0, 1fr) !important; grid-template-areas: 'c' 'tl' 'tr' 'bl' 'br' !important; gap: 12px !important; margin-top: 24px !important; }
            [data-cs-rail] { left: 50% !important; top: auto !important; bottom: 14px !important; transform: translateX(-50%) !important; flex-direction: row !important; gap: 10px !important; padding: 8px 12px; background: rgba(255,255,255,.92); border: 1px solid var(--db-gray-300); border-radius: 999px; }
            [data-fix-cta] { right: 12px !important; font-size: 14px !important; }
        }
    </style>

    {{-- Returning-visitor collapsed state: the same one-location toggle as
         the Digital Services storyboard, normal flow, no background. --}}
    <div data-cs-collapsed hidden>
        <button type="button" data-cs-replay hidden style="display: flex; width: 100%; align-items: center; justify-content: center; gap: 6px; background: none; border: 0; padding: 10px 16px; font: 700 13px 'Public Sans', sans-serif; color: var(--db-primary); cursor: pointer;">
            Show story
            <svg viewBox="0 0 16 16" style="width: 12px; height: 12px;" aria-hidden="true"><path d="M4 6 L8 10 L12 6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"></path></svg>
        </button>
    </div>

    {{-- ⚠ No overflow on this wrapper: an overflow-x alone makes it a scroll
         container and the two pinned scenes would stick to it instead of the
         window. Full-bleed via the negative margin, as the DS storyboard. --}}
    <div data-cs-full style="position: relative; font-family: 'Public Sans', system-ui, sans-serif; color: var(--db-primary); background: var(--db-white); margin: 0 calc(50% - 50vw);">

        {{-- A sibling BEFORE beat 01, not inside it, for the reason the DS
             partial records: the section centres its column vertically, so a
             control inside it floats. Painted beat 01's own var(--db-gray-050) so it
             blends with the scene below it. --}}
        <button type="button" data-cs-skip style="display: flex; width: 100%; align-items: center; justify-content: center; gap: 6px; background: var(--db-gray-050); border: 0; padding: 10px 16px; font: 700 13px 'Public Sans', sans-serif; color: var(--db-primary); cursor: pointer;">
            Collapse story
            <svg viewBox="0 0 16 16" style="width: 12px; height: 12px;" aria-hidden="true"><path d="M4 10 L8 6 L12 10" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"></path></svg>
        </button>

        {{-- Floating "Let's fix the data" CTA. Visible from beat 06 to beat 11's
             midline; inverts over the navy panel of beat 09. Placed by JS.
             ⚠ TODO (handoff open item 1): `#petition` is a placeholder for the
             real petition URL. The same href is on the Stage 5 button. --}}
        {{-- Top-right, just below the site's sticky banner (header + submenu),
             not the handoff's bottom-right — owner request 2026-09-28. The
             bottom-right corner already holds the site's scroll-to-top button
             and, on a phone, the rail pill. --}}
        <a data-fix-cta href="#petition" style="position: fixed; right: 24px; top: calc(var(--db-header-h) + var(--db-submenu-h) + 16px); z-index: 45; display: flex; align-items: center; gap: 10px; padding: 12px 18px; border-radius: 999px; background: var(--db-white); color: var(--db-primary); font: 700 15px/1 'Public Sans', sans-serif; text-decoration: none; box-shadow: 0 12px 28px rgba(11,31,58,.12); opacity: 0; pointer-events: none; transform: translateY(-12px); transition: opacity .3s ease, transform .3s ease; border: 1px solid var(--db-gray-300);">
            <span data-fix-dot style="width: 9px; height: 9px; border-radius: 999px; background: var(--db-brand); flex-shrink: 0;"></span>
            <span>Let's fix the data</span>
            <i class="bi bi-arrow-right"></i>
        </a>

        {{-- Progress rail: 14 dots — the seven views of the pinned opening scene,
             beats 06/07/08, beat 09's two views, beats 10/11. Starts HIDDEN and
             is placed by JS, so a JS failure paints no rail over the page. --}}
        <nav data-cs-rail style="position: fixed; left: 26px; top: 50%; transform: translateY(-50%); z-index: 40; display: none; flex-direction: column; gap: 13px; align-items: center;">
            @for ($i = 0; $i < 14; $i++)
            <div data-rail-dot="{{ $i }}" style="width: {{ $i === 0 ? 9 : 7 }}px; height: {{ $i === 0 ? 9 : 7 }}px; border-radius: 999px; background: {{ $i === 0 ? 'var(--db-brand)' : 'var(--db-gray-400)' }}; transition: all .3s ease;"></div>
            @endfor
        </nav>

        {{-- ============ BEATS 01–06 — the pinned opening scene ============ --}}
        {{-- ⚠ Both pinned scenes stick BELOW the site chrome, not at top: 0. The
             header and submenu pin site-wide (`.db-chrome`, 100px), so a scene
             pinned at 0 puts its first 100px — the opener's eyebrow and the
             stage row — behind the navigation. Measured before this offset: the
             stage row never showed at any scroll position at 1440. The two
             tokens are the ones the site's own scroll-padding uses. --}}
        <section data-beat="0" data-sky-section data-screen-label="01–06 Capital, the strategy and its stages" style="height: 960vh; position: relative; background: var(--db-gray-050);">
            <div data-cs-sticky style="position: sticky; top: calc(var(--db-header-h) + var(--db-submenu-h)); height: calc(100vh - var(--db-header-h) - var(--db-submenu-h)); display: flex; flex-direction: column; overflow: hidden; padding: 24px 0; box-sizing: border-box;">
            <div data-cs-col style="width: min(1080px, 86vw); margin: auto;">
                <div data-sky-grid style="display: grid;">
                    <div data-sky-t1 style="grid-area: 1 / 1;">
                        <div>
                            <div data-reveal style="font: 700 20px/1 'Public Sans', sans-serif; letter-spacing: .06em; text-transform: uppercase; color: var(--db-brand);">{{ \App\Custom\CapitalStoryOpening::EYEBROW }}</div>
                            <h2 data-reveal data-delay="80" style="font: 700 clamp(30px, 3.8vw, 52px)/1.1 'Public Sans', sans-serif; letter-spacing: -0.015em; color: var(--db-primary); margin: 16px 0 0; max-width: 18ch;">{{ \App\Custom\CapitalStoryOpening::HEADLINE }}</h2>
                            <p data-reveal data-delay="160" style="font: 400 16px/1.6 'Public Sans', sans-serif; color: var(--db-gray-700); margin: 16px 0 0; max-width: 60ch; text-wrap: pretty;">{{ \App\Custom\CapitalStoryOpening::LEAD }}</p>
                            <p data-reveal data-delay="240" style="font: 400 13.5px/1.55 'Public Sans', sans-serif; color: var(--db-gray-600); margin: 14px 0 0; max-width: 60ch; text-wrap: pretty;"><strong style="color: var(--db-gray-700);">Not in this budget:</strong> subways are built by the MTA and ports and airports by the Port Authority, each with its own plan. The School Construction Authority builds schools with city capital dollars, but the SCA uses a different format for documenting its capital spending so it doesn't fit neatly with the rest.</p>
                        </div>
                    </div>
                    <div data-sky-t0 style="position: absolute; top: 0; left: 0; right: 0; opacity: 0; pointer-events: none;">
                        <div data-ov-copy>
                            <div style="font: 700 20px/1 'Public Sans', sans-serif; letter-spacing: .06em; text-transform: uppercase; color: var(--db-brand);">How the money moves</div>
                            <h2 style="font: 700 clamp(30px, 3.8vw, 52px)/1.1 'Public Sans', sans-serif; letter-spacing: -0.015em; color: var(--db-primary); margin: 12px 0 0; max-width: 30ch;">Five stages, each on its own clock.</h2>
                            <p style="font: 400 14.5px/1.4 'Public Sans', sans-serif; color: var(--db-gray-700); margin: 10px 0 0; max-width: 90ch; text-wrap: pretty;">No dollar is spent in one step. It is planned, then authorized, then scheduled for a contract, then paid out. Each step is recorded in a different document with its own timeline and publishing cycle.</p>
                        </div>
                        <div data-ov-tl style="display: flex; flex-direction: column; gap: 2px; margin-top: 12px; max-width: 980px;">
                            <div data-ov-row style="display: grid; grid-template-columns: minmax(0, 200px) minmax(0, 1fr) minmax(0, 200px); gap: 16px; align-items: center; min-height: 16px;"><div><span data-ov-chip="0" style="display: inline-flex; align-items: center; gap: 7px; color: var(--db-primary); font: 700 13px/1 'Public Sans', sans-serif; letter-spacing: .05em; text-transform: uppercase; white-space: nowrap; transform-origin: 0 0; will-change: transform;"><span style="width: 8px; height: 8px; border-radius: 999px; background: var(--db-primary); border: 1.5px solid var(--db-primary);"></span>01 Ten-year strategy</span></div><div data-ov-fade style="display: grid; grid-template-columns: repeat(10, minmax(0, 1fr)); gap: 3px; align-items: center;"><div style="grid-column: 1 / span 10; grid-row: 1; border-radius: 3px; height: 12px; background: var(--db-primary);"></div></div><div data-ov-fade data-ov-dur style="font: 400 12px/1.2 'Roboto Mono', monospace; color: var(--db-gray-700); white-space: nowrap;">10 years · rewritten every 2</div></div>
                            <div data-ov-row style="display: grid; grid-template-columns: minmax(0, 200px) minmax(0, 1fr) minmax(0, 200px); gap: 16px; align-items: center; min-height: 16px;"><div><span data-ov-chip="1" style="display: inline-flex; align-items: center; gap: 7px; color: var(--db-primary); font: 700 13px/1 'Public Sans', sans-serif; letter-spacing: .05em; text-transform: uppercase; white-space: nowrap; transform-origin: 0 0; will-change: transform;"><span style="width: 8px; height: 8px; border-radius: 999px; background: var(--db-primary); border: 1.5px solid var(--db-primary);"></span>02 Capital budget</span></div><div data-ov-fade style="display: grid; grid-template-columns: repeat(10, minmax(0, 1fr)); gap: 3px; align-items: center;"><div style="grid-column: 1 / span 1; grid-row: 1; border-radius: 3px; height: 12px; background: var(--db-primary);"></div>@for ($c = 2; $c <= 10; $c++)<div style="grid-column: {{ $c }} / span 1; grid-row: 1; border-radius: 3px; height: 12px; background: var(--db-primary); opacity: .14;"></div>@endfor</div><div data-ov-fade data-ov-dur style="font: 400 12px/1.2 'Roboto Mono', monospace; color: var(--db-gray-700); white-space: nowrap;">1 year · adopted every year</div></div>
                            <div data-ov-row style="display: grid; grid-template-columns: minmax(0, 200px) minmax(0, 1fr) minmax(0, 200px); gap: 16px; align-items: center; min-height: 16px;"><div><span data-ov-chip="2" style="display: inline-flex; align-items: center; gap: 7px; color: var(--db-primary); font: 700 13px/1 'Public Sans', sans-serif; letter-spacing: .05em; text-transform: uppercase; white-space: nowrap; transform-origin: 0 0; will-change: transform;"><span style="width: 8px; height: 8px; border-radius: 999px; background: var(--db-primary); border: 1.5px solid var(--db-primary);"></span>03 Commitment plan</span></div><div data-ov-fade style="display: grid; grid-template-columns: repeat(10, minmax(0, 1fr)); gap: 3px; align-items: center;"><div style="grid-column: 1 / span 4; grid-row: 1; border-radius: 3px; height: 12px; background: var(--db-primary);"></div><div style="grid-column: 5 / span 4; grid-row: 1; border-radius: 3px; height: 12px; background: var(--db-primary); opacity: .14;"></div><div style="grid-column: 9 / span 2; grid-row: 1; border-radius: 3px; height: 12px; background: var(--db-primary); opacity: .07;"></div></div><div data-ov-fade data-ov-dur style="font: 400 12px/1.2 'Roboto Mono', monospace; color: var(--db-gray-700); white-space: nowrap;">4 years · revised 3× a year</div></div>
                            <div data-ov-row style="display: grid; grid-template-columns: minmax(0, 200px) minmax(0, 1fr) minmax(0, 200px); gap: 16px; align-items: center; min-height: 16px;"><div><span data-ov-chip="3" style="display: inline-flex; align-items: center; gap: 7px; color: var(--db-primary); font: 700 13px/1 'Public Sans', sans-serif; letter-spacing: .05em; text-transform: uppercase; white-space: nowrap; transform-origin: 0 0; will-change: transform;"><span style="width: 8px; height: 8px; border-radius: 999px; background: var(--db-primary); border: 1.5px solid var(--db-primary);"></span>04 Projects</span></div><div data-ov-fade style="display: grid; grid-template-columns: repeat(10, minmax(0, 1fr)); gap: 3px; align-items: center;"><div style="grid-column: 1 / span 3; grid-row: 1; border-radius: 3px; height: 5px; background: var(--db-primary);"></div><div style="grid-column: 2 / span 5; grid-row: 2; border-radius: 3px; height: 5px; background: var(--db-primary);"></div><div style="grid-column: 4 / span 2; grid-row: 3; border-radius: 3px; height: 5px; background: var(--db-primary);"></div></div><div data-ov-fade data-ov-dur style="font: 400 12px/1.2 'Roboto Mono', monospace; color: var(--db-gray-700); white-space: nowrap;">Varies by project</div></div>
                            <div data-ov-row style="display: grid; grid-template-columns: minmax(0, 200px) minmax(0, 1fr) minmax(0, 200px); gap: 16px; align-items: center; min-height: 16px;"><div><span data-ov-chip="4" style="display: inline-flex; align-items: center; gap: 7px; color: var(--db-primary); font: 700 13px/1 'Public Sans', sans-serif; letter-spacing: .05em; text-transform: uppercase; white-space: nowrap; transform-origin: 0 0; will-change: transform;"><span style="width: 8px; height: 8px; border-radius: 999px; background: var(--db-primary); border: 1.5px solid var(--db-primary);"></span>05 Spending</span></div><div data-ov-fade style="display: grid; grid-template-columns: repeat(10, minmax(0, 1fr)); gap: 3px; align-items: center;"><div style="grid-column: 1; height: 12px; background: repeating-linear-gradient(90deg, var(--db-primary) 0 1.5px, transparent 1.5px 5px);"></div><div style="grid-column: 2 / span 9; height: 12px; opacity: .14; background: repeating-linear-gradient(90deg, var(--db-primary) 0 1.5px, transparent 1.5px 5px);"></div></div><div data-ov-fade data-ov-dur style="font: 400 12px/1.2 'Roboto Mono', monospace; color: var(--db-gray-700); white-space: nowrap;">Payments · published nightly</div></div>
                        </div>
                    </div>
                    @php
                        // The persistent stage row. One copy is lifted out of Stage 1
                        // by the JS and pinned above the grid; the copies in Stages 2–5
                        // are hidden. Rendered from one list so the five labels cannot
                        // drift between the six places they appear.
                        $csStages = ['01 Ten-year strategy', '02 Capital budget', '03 Commitment plan', '04 Projects', '05 Spending'];
                        $csChipRow = function ($on) use ($csStages) {
                            $h = '';
                            foreach ($csStages as $i => $label) {
                                if ($i > 0) { $h .= '<span style="width: 14px; height: 1px; background: var(--db-gray-500);"></span>'; }
                                $st = $i < $on ? 'done' : ($i === $on ? 'on' : 'off');
                                $col = $st === 'on' ? 'var(--db-brand)' : ($st === 'done' ? 'var(--db-primary)' : 'var(--db-gray-500)');
                                $bg  = $st === 'off' ? 'transparent' : $col;
                                $h .= '<span style="display: inline-flex; align-items: center; gap: 7px; color: ' . $col . ';"><span style="width: 8px; height: 8px; border-radius: 999px; background: ' . $bg . '; border: 1.5px solid ' . $col . ';"></span>' . $label . '</span>';
                            }
                            return $h;
                        };
                        $csRowStyle = "display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font: 700 11px/1 'Public Sans', sans-serif; letter-spacing: .04em; text-transform: uppercase; margin-bottom: 14px;";
                    @endphp
                    <div data-sky-t2 style="grid-area: 1 / 1; opacity: 0; pointer-events: none;">
                        <div data-sky-chiprow style="{{ $csRowStyle }} margin-bottom: 18px;">{!! $csChipRow(0) !!}</div>
                        <div>
                            <h2 data-cs-stage-h2 style="font: 700 clamp(28px, 3.4vw, 44px)/1.15 'Public Sans', sans-serif; letter-spacing: -0.012em; color: var(--db-primary); margin: 16px 0 0; max-width: 22ch;">One plan says where the $173.4 billion is meant to go.</h2>
                            <p data-cs-clamp="3" style="font: 400 16px/1.6 'Public Sans', sans-serif; color: var(--db-gray-700); margin: 16px 0 0; max-width: 62ch; text-wrap: pretty;">The Ten-Year Capital Strategy is the city's long-range capital plan, required by the City Charter and published by OMB alongside the Executive Budget. It is a statement of intent, not a record of spending: how much each part of the city expects to build over the coming decade.</p>
                        </div>
                    </div>
                    <div data-sky-t3 style="grid-area: 1 / 1; opacity: 0; pointer-events: none;">
                        <div style="{{ $csRowStyle }}">{!! $csChipRow(1) !!}</div>
                        <h2 data-cs-stage-h2 style="font: 700 clamp(26px, 3vw, 40px)/1.15 'Public Sans', sans-serif; letter-spacing: -0.012em; color: var(--db-primary); margin: 12px 0 0; max-width: 26ch;">Each year, the Council votes the next slice into law.</h2>
                        <p data-cs-clamp="3" style="font: 400 15.5px/1.6 'Public Sans', sans-serif; color: var(--db-gray-700); margin: 14px 0 0; max-width: 64ch; text-wrap: pretty;">The Mayor proposes a capital budget in January and again in April; the City Council adopts it by June 30. It is written in budget lines, not projects. Each line carries an agency, a code and an appropriation for the coming fiscal year plus three more. An appropriation is permission to spend, not a plan to build.</p>
                        <div style="display: inline-flex; font: 700 12px/1 'Public Sans', sans-serif; letter-spacing: .04em; color: var(--db-primary); background: var(--db-navy-050); border-radius: 999px; padding: 7px 11px; margin-top: 14px;">Every year · 1,913 budget lines</div>
                    </div>
                    <div data-sky-t4 style="grid-area: 1 / 1; opacity: 0; pointer-events: none;">
                        <div style="{{ $csRowStyle }}">{!! $csChipRow(2) !!}</div>
                        <h2 data-cs-stage-h2 style="font: 700 clamp(26px, 3vw, 40px)/1.15 'Public Sans', sans-serif; letter-spacing: -0.012em; color: var(--db-primary); margin: 12px 0 0; max-width: 26ch;">The schedule for actually spending it.</h2>
                        <p data-cs-clamp="3" style="font: 400 15.5px/1.6 'Public Sans', sans-serif; color: var(--db-gray-700); margin: 14px 0 0; max-width: 64ch; text-wrap: pretty;">Appropriations are permission; commitments are contracts. The Commitment Plan, published three times a year, says when each budget line's money is expected to be registered as contracts, fiscal year by fiscal year. It is the document that lets an agency sign. Money not committed on schedule rolls forward, so every new edition reshuffles the last one.</p>
                        <div style="display: inline-flex; font: 700 12px/1 'Public Sans', sans-serif; letter-spacing: .04em; color: var(--db-primary); background: var(--db-navy-050); border-radius: 999px; padding: 7px 11px; margin-top: 14px;">3 times a year · rolling four-year window</div>
                    </div>
                    <div data-sky-t5 style="grid-area: 1 / 1; opacity: 0; pointer-events: none;">
                        <div style="{{ $csRowStyle }}">{!! $csChipRow(3) !!}</div>
                        <h2 data-cs-stage-h2 style="font: 700 clamp(26px, 3vw, 40px)/1.15 'Public Sans', sans-serif; letter-spacing: -0.012em; color: var(--db-primary); margin: 12px 0 0; max-width: 26ch;">Only at the end does the money get a name.</h2>
                        <p data-cs-clamp="3" style="font: 400 15.5px/1.6 'Public Sans', sans-serif; color: var(--db-gray-700); margin: 14px 0 0; max-width: 64ch; text-wrap: pretty;">A project is the work itself: a specific bridge, playground or sewer, with an FMS project id, a budget and a schedule. This is where budget lines finally meet the ground, and the mapping is many-to-many. One line funds many projects; a single project can draw on one line or thirty-four.</p>
                        <div style="display: inline-flex; font: 700 12px/1 'Public Sans', sans-serif; letter-spacing: .04em; color: var(--db-primary); background: var(--db-navy-050); border-radius: 999px; padding: 7px 11px; margin-top: 14px;">{!! $csPlanPill !!}</div>
                    </div>
                    <div data-sky-t6 style="grid-area: 1 / 1; opacity: 0; pointer-events: none;">
                        <div style="{{ $csRowStyle }}">{!! $csChipRow(4) !!}</div>
                        <h2 data-cs-stage-h2 style="font: 700 clamp(26px, 3vw, 40px)/1.15 'Public Sans', sans-serif; letter-spacing: -0.012em; color: var(--db-primary); margin: 12px 0 0; max-width: 26ch;">The money goes out the door, and the trail goes cold.</h2>
                        <p data-cs-clamp="3" style="font: 400 15.5px/1.6 'Public Sans', sans-serif; color: var(--db-gray-700); margin: 14px 0 0; max-width: 64ch; text-wrap: pretty;">The Comptroller pays every invoice and publishes every payment. But a payment does not carry the budget line, the commitment or the project id it came from, so the last stage cannot be joined back to the first four. To get the full view, the city has to fill in the gap.</p>
                    </div>
                </div>

                <div data-cs-stage style="position: relative; margin-top: 12px;">
                <svg data-sky-svg viewBox="0 0 1100 383.9" style="width: 100%; height: auto; max-height: 36vh; overflow: visible; display: block;">
                    <path data-draw data-delay="200" d="M0 150 H1100" fill="none" stroke="var(--db-primary)" stroke-width="2" stroke-linecap="round"></path>
                    <path data-draw data-delay="1000" d="M0 230 H1100" fill="none" stroke="var(--db-gray-500)" stroke-width="1.5" stroke-linecap="round"></path>
                    <g data-sky-ep style="will-change: transform;">
                        <path data-draw data-delay="900" d="M0 248 H1100" fill="none" stroke="var(--db-primary)" stroke-width="2" stroke-linecap="round" stroke-dasharray="10 8"></path>
                        <text data-sky-t1 x="6" y="270" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-gray-600);">water mains and sewers</text>
                        <g data-sky-t2 style="opacity: 0;">
                            <text data-sky-fig data-fig="33.3" x="6" y="272" style="font: 700 14px 'Roboto Mono', monospace; fill: var(--db-primary); letter-spacing: -0.01em;">$33.3B</text>
                            <text x="66" y="272" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-gray-700);">Environmental protection · water mains, sewers, treatment plants</text>
                        </g>
                    </g>
                    <g data-reveal data-delay="1100" data-sky-fade>
                        <rect x="880" y="235" width="180" height="22" rx="6" fill="none" stroke="var(--db-gray-500)" stroke-width="2" stroke-dasharray="6 5" stroke-linejoin="round" vector-effect="non-scaling-stroke"></rect>
                        <path d="M900 235 V257 M940 235 V257 M980 235 V257 M1020 235 V257" stroke="var(--db-gray-500)" stroke-width="1.5" stroke-dasharray="4 4"></path>
                        <text x="970" y="274" text-anchor="middle" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-gray-600);">Subway</text>
                    </g>
                    <g data-reveal data-delay="300">
                        <g data-sky-shape data-cx1="51" data-cx2="70.4" data-s="1.938" data-off="0" style="transform-box: view-box; transform-origin: 51px 150px; will-change: transform;"><path d="M25 150 V110.3 h9" fill="none" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path><circle cx="34" cy="110.3" r="3.5" fill="var(--db-brand)"></circle><path d="M45 150 V86 M67 150 V86" fill="none" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path><path d="M35 123.1 H77" fill="none" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path><path d="M45 86 L56 123.1 L67 86" fill="none" stroke="var(--db-primary)" stroke-width="1.5" vector-effect="non-scaling-stroke"></path></g>
                    </g>
                    <g data-reveal data-delay="350">
                        <g data-sky-shape data-cx1="113" data-cx2="185.5" data-s="1.671" data-off="0" style="transform-box: view-box; transform-origin: 113px 150px; will-change: transform;"><path d="M87 150 V98 H139 V150" fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path><path d="M105 150 V124.4 H121 V150 M125 107.8 H135 V121.2 H125 Z M91 107.8 H101 V121.2 H91 Z" fill="none" stroke="var(--db-primary)" stroke-width="1.5" vector-effect="non-scaling-stroke"></path><path d="M113 98 V86 h10" fill="none" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path></g>
                    </g>
                    <g data-reveal data-delay="400">
                        <g data-sky-shape data-cx1="175" data-cx2="291.2" data-s="1.573" data-off="0" style="transform-box: view-box; transform-origin: 175px 150px; will-change: transform;"><path d="M149 150 V86 H201 V150" fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path><path d="M156 95 h8 M171 95 h8 M186 95 h8 M156 105.2 h8 M171 105.2 h8 M186 105.2 h8 M156 115.4 h8 M171 115.4 h8 M186 115.4 h8 M156 125.7 h8 M171 125.7 h8 M186 125.7 h8" fill="none" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path><rect x="169" y="136" width="12" height="14" fill="var(--db-primary)"></rect></g>
                    </g>
                    <g data-reveal data-delay="450">
                        <g data-sky-shape data-cx1="237" data-cx2="770.3" data-s="0.65" data-off="372" style="transform-box: view-box; transform-origin: 237px 150px; will-change: transform;"><path d="M211 150 V86 H233 V150" fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path><path d="M241 150 V98.8 H263 V150" fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path><path d="M217 95 h10 M217 105.2 h10 M217 115.4 h10 M217 125.7 h10 M217 135.9 h10 M247 107 h10 M247 116.2 h10 M247 125.4 h10 M247 134.6 h10" fill="none" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path></g>
                    </g>
                    <g data-sky-keep data-reveal data-delay="500">
                        <g data-sky-shape data-cx1="299" data-cx2="465.1" data-s="1.105" data-off="0" style="transform-box: view-box; transform-origin: 299px 150px; will-change: transform;"><path d="M295 150 V118" fill="none" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path><circle cx="295" cy="108" r="22" fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></circle><path d="M314 150 V127" fill="none" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path><circle cx="314" cy="116" r="11" fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></circle></g>
                    </g>
                    <g data-reveal data-delay="550">
                        <g data-sky-shape data-cx1="361" data-cx2="384.2" data-s="1.186" data-off="-124" style="transform-box: view-box; transform-origin: 361px 150px; will-change: transform;"><path d="M335 150 V86 H387 V150" fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path><path d="M342 103.9 h13 v19.2 h-13 Z M367 103.9 h13 v19.2 h-13 Z M346 103.9 v19.2 M351 103.9 v19.2 M371 103.9 v19.2 M376 103.9 v19.2" fill="none" stroke="var(--db-primary)" stroke-width="1.5" vector-effect="non-scaling-stroke"></path><rect x="355" y="136" width="12" height="14" fill="var(--db-primary)"></rect></g>
                    </g>
                    <g data-reveal data-delay="600">
                        <g data-sky-shape data-cx1="423" data-cx2="929.3" data-s="0.573" data-off="372" style="transform-box: view-box; transform-origin: 423px 150px; will-change: transform;"><path d="M401 150 V103.9 H445 V150" fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path><path d="M408 145 V103.9 M418 145 V103.9 M428 145 V103.9 M438 145 V103.9" fill="none" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path><path d="M397 103.9 H449 L423 86 Z" fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path></g>
                    </g>
                    <g data-reveal data-delay="650">
                        <g data-sky-shape data-cx1="485" data-cx2="1069.8" data-s="0.391" data-off="496" style="transform-box: view-box; transform-origin: 485px 150px; will-change: transform;"><path d="M459 150 V86 H511 V150" fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path><path d="M459 127 H511" fill="none" stroke="var(--db-primary)" stroke-width="1.5" vector-effect="non-scaling-stroke"></path><path d="M467 98.8 h11 v15.4 h-11 Z M492 98.8 h11 v15.4 h-11 Z" fill="none" stroke="var(--db-primary)" stroke-width="1.5" vector-effect="non-scaling-stroke"></path><rect x="479" y="136" width="12" height="14" fill="var(--db-primary)"></rect></g>
                    </g>
                    <g data-reveal data-delay="700">
                        <g data-sky-shape data-cx1="547" data-cx2="1026.4" data-s="0.46" data-off="372" style="transform-box: view-box; transform-origin: 547px 150px; will-change: transform;"><path d="M521 150 V86 H573 V150" fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path><rect x="529" y="111.6" width="36" height="38.4" fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></rect><path d="M529 121.2 H565 M533 95.6 h8 M553 95.6 h8" fill="none" stroke="var(--db-primary)" stroke-width="1.5" vector-effect="non-scaling-stroke"></path></g>
                    </g>
                    <g data-reveal data-delay="750">
                        <g data-sky-shape data-cx1="609" data-cx2="658.7" data-s="0.685" data-off="-124" style="transform-box: view-box; transform-origin: 609px 150px; will-change: transform;"><path d="M583 150 V86 H635 V150" fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path><path d="M601 110.3 h16 M609 102.3 v16" fill="none" stroke="var(--db-brand)" stroke-width="4" stroke-linecap="round" vector-effect="non-scaling-stroke"></path><rect x="589" y="134" width="11" height="16" fill="var(--db-primary)"></rect><rect x="618" y="134" width="11" height="16" fill="var(--db-primary)"></rect></g>
                    </g>
                    <g data-reveal data-delay="800">
                        <g data-sky-shape data-cx1="671" data-cx2="877.4" data-s="0.603" data-off="62" style="transform-box: view-box; transform-origin: 671px 150px; will-change: transform;"><path d="M649 150 V100 H693 V150" fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path><path d="M657 150 V110 M666 150 V110 M676 150 V110 M685 150 V110" fill="none" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path><path d="M645 100 H697 L671 86 Z" fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path></g>
                    </g>
                    <g data-reveal data-delay="850">
                        <g data-sky-shape data-cx1="733" data-cx2="824.5" data-s="0.613" data-off="-62" style="transform-box: view-box; transform-origin: 733px 150px; will-change: transform;"><path d="M707 150 V86 H759 V150" fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path><rect x="712" y="111.6" width="18" height="38.4" fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="1.5" vector-effect="non-scaling-stroke"></rect><rect x="736" y="111.6" width="18" height="38.4" fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="1.5" vector-effect="non-scaling-stroke"></rect><path d="M712 121.2 h18 M736 121.2 h18" fill="none" stroke="var(--db-primary)" stroke-width="1.5" vector-effect="non-scaling-stroke"></path></g>
                    </g>
                    <g data-reveal data-delay="900">
                        <g data-sky-shape data-cx1="795" data-cx2="979.3" data-s="0.531" data-off="62" style="transform-box: view-box; transform-origin: 795px 150px; will-change: transform;"><path d="M769 150 V86 H821 V150" fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path><path d="M769 94 H821" fill="none" stroke="var(--db-primary)" stroke-width="1.5" vector-effect="non-scaling-stroke"></path><path d="M776 101.4 h8 M791 101.4 h8 M806 101.4 h8 M776 112.9 h8 M791 112.9 h8 M806 112.9 h8 M776 124.4 h8 M791 124.4 h8 M806 124.4 h8" fill="none" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path><rect x="790" y="137" width="10" height="13" fill="var(--db-primary)"></rect></g>
                    </g>
                    <g data-reveal data-delay="950">
                        <g data-sky-shape data-cx1="857" data-cx2="715" data-s="0.659" data-off="-310" style="transform-box: view-box; transform-origin: 857px 150px; will-change: transform;"><path d="M841 150 V137.2 H873 V150" fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path><path d="M857 137.2 V91" fill="none" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path><path d="M845 100 h24 M838 112 h38 M831 124 h52" fill="none" stroke="var(--db-primary)" stroke-width="1.5" vector-effect="non-scaling-stroke"></path><circle cx="857" cy="89" r="3.5" fill="var(--db-brand)"></circle></g>
                    </g>
                    <g data-reveal data-delay="1000">
                        <g data-sky-shape data-cx1="919" data-cx2="538.1" data-s="0.88" data-off="-558" style="transform-box: view-box; transform-origin: 919px 150px; will-change: transform;"><path d="M893 150 V110.3 Q919 61.7 945 110.3 V150" fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path><path d="M893 110.3 H945" fill="none" stroke="var(--db-primary)" stroke-width="1.5" vector-effect="non-scaling-stroke"></path><path d="M903 150 V127 h10 V150 M925 150 V127 h10 V150" fill="none" stroke="var(--db-primary)" stroke-width="1.5" vector-effect="non-scaling-stroke"></path></g>
                    </g>
                    <g data-reveal data-delay="1050">
                        <g data-sky-shape data-cx1="981" data-cx2="600.9" data-s="0.718" data-off="-558" style="transform-box: view-box; transform-origin: 981px 150px; will-change: transform;"><path d="M955 150 V86 H975 V118 H987 V150" fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"></path><path d="M961 96 V110 M969 96 V110" fill="none" stroke="var(--db-primary)" stroke-width="1.5" vector-effect="non-scaling-stroke"></path><path d="M989 143 q5 -5 9 0 t9 0 M989 134 q5 -5 9 0 t9 0" fill="none" stroke="var(--db-primary)" stroke-width="1.5" vector-effect="non-scaling-stroke"></path></g>
                    </g>
                    <g data-reveal data-delay="1100" data-sky-fade>
                        <g>
                            <path d="M1019 150 V105.2 H1045 V150 M1019 105.2 V86 H1069 M1057 86 V105.2" fill="none" stroke="var(--db-gray-500)" stroke-width="2" stroke-dasharray="6 5" stroke-linejoin="round" vector-effect="non-scaling-stroke"></path>
                            <text x="1043" y="188" text-anchor="middle" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-gray-600);">Port</text>
                        </g>
                    </g>
                    <g data-reveal data-delay="420">
                        <text data-sky-lbl data-dx="19.4" x="51" y="173" text-anchor="middle" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-gray-700); will-change: transform;">Transportation</text>
                        <text data-sky-lbl data-dx="72.5" x="113" y="188" text-anchor="middle" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-gray-700); will-change: transform;">Education</text>
                        <text data-sky-lbl data-dx="116.2" x="175" y="203" text-anchor="middle" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-gray-700); will-change: transform;">Housing</text>
                        <text data-sky-lbl data-dx="161.3" x="609" y="173" text-anchor="middle" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-gray-700); will-change: transform;">NYCHA</text>
                        <text data-sky-lbl data-dx="166.1" x="299" y="188" text-anchor="middle" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-gray-700); will-change: transform;">Parks</text>
                        <text data-sky-lbl data-dx="147.2" x="237" y="173" text-anchor="middle" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-gray-700); will-change: transform;">Correction</text>
                        <text data-sky-lbl data-dx="134.3" x="795" y="173" text-anchor="middle" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-gray-700); will-change: transform;">Courts</text>
                        <text data-sky-lbl data-dx="88.8" x="981" y="173" text-anchor="middle" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-gray-700); will-change: transform;">Police</text>
                        <text data-sky-lbl data-dx="107.4" x="919" y="203" text-anchor="middle" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-gray-700); will-change: transform;">Fire</text>
                        <text data-sky-lbl data-dx="173.7" x="485" y="188" text-anchor="middle" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-gray-700); will-change: transform;">Hospitals</text>
                        <text data-sky-lbl data-dx="144.4" x="733" y="203" text-anchor="middle" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-gray-700); will-change: transform;">Libraries &amp; culture</text>
                        <text data-sky-lbl data-dx="153.5" x="671" y="188" text-anchor="middle" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-gray-700); will-change: transform;">Sanitation</text>
                        <text data-sky-lbl data-dx="122.3" x="857" y="188" text-anchor="middle" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-gray-700); will-change: transform;">Public buildings</text>
                        <text data-sky-lbl data-dx="168" x="547" y="203" text-anchor="middle" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-gray-700); will-change: transform;">Technology &amp; equipment</text>
                        <text data-sky-lbl data-dx="177.1" x="361" y="203" text-anchor="middle" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-gray-700); will-change: transform;">Economic development</text>
                        <text data-sky-lbl data-dx="177.9" x="423" y="173" text-anchor="middle" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-gray-700); will-change: transform;">Coastal resiliency</text>
                    </g>
                    @php
                        // Ten-Year Capital Strategy FY2026–2035 dollars per category,
                        // positioned over each resized building. The handoff's own.
                        $csFigs = [['32.0', 70.4, 16], ['23.8', 185.5, 33.1], ['21.1', 291.2, 39.3], ['3.6', 770.3, 98.4], ['10.4', 465.1, 69.3], ['12.0', 384.2, 64.1], ['2.8', 929.3, 103.3], ['1.3', 1069.8, 115], ['1.8', 1026.4, 110.6], ['4.0', 658.7, 96.2], ['3.1', 877.4, 101.4], ['3.2', 824.5, 100.8], ['2.4', 979.3, 106], ['3.7', 715, 97.8], ['6.6', 538.1, 83.7], ['4.4', 600.9, 94]];
                    @endphp
                    @foreach ($csFigs as $f)
                    <text data-sky-fig data-fig="{{ $f[0] }}" x="{{ $f[1] }}" y="{{ $f[2] }}" text-anchor="middle" style="font: 700 14px 'Roboto Mono', monospace; fill: var(--db-primary); opacity: 0; letter-spacing: -0.01em;">${{ $f[0] }}B</text>
                    @endforeach
                </svg>
                <svg data-sky-layer="3" viewBox="0 0 1000 300" preserveAspectRatio="xMidYMid meet" style="position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible; pointer-events: none;">
                    <text x="0" y="16" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-gray-600);">From the strategy</text>
                    <rect x="0" y="30" width="236" height="56" rx="6" fill="none" stroke="var(--db-primary)" stroke-width="2"></rect><rect data-park-target x="12" y="36" width="50" height="46" fill="none"></rect>
                    <text x="72" y="54" style="font: 700 14px 'Public Sans', sans-serif; fill: var(--db-primary);">Parks &amp; Recreation</text>
                    <text x="72" y="74" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-gray-700);">$10.4B · FY2026–2035</text>
                    <path d="M236 58 H264" fill="none" stroke="var(--db-primary)" stroke-width="2"></path>
                    <path d="M258 52 L266 58 L258 64" fill="none" stroke="var(--db-primary)" stroke-width="2"></path>
                    <text x="270" y="16" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-gray-600);">One fiscal year of it</text>
                    <rect x="270" y="30" width="170" height="56" rx="6" fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="2"></rect>
                    <text x="286" y="54" style="font: 700 14px 'Public Sans', sans-serif; fill: var(--db-primary);">FY2027 appropriation</text>
                    <text x="286" y="74" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-gray-700);">adopted by June 30</text>
                    <path d="M440 58 H480 V52 M480 58 V118 M480 58 V178 M480 58 V238" fill="none" stroke="var(--db-primary)" stroke-width="2"></path>
                    <path d="M480 52 H520 M480 118 H520 M480 178 H520 M480 238 H520" fill="none" stroke="var(--db-primary)" stroke-width="2"></path>
                    <text x="530" y="16" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-gray-600);">Budget lines the Council votes on</text>
                    <g data-sky-keep2>
                        <g data-sky-keep2-shape data-cx="765" data-cy="52" data-h="44" style="transform-box: view-box; transform-origin: 765px 52px; will-change: transform;">
                        <rect x="530" y="30" width="470" height="44" rx="6" fill="var(--db-white)" stroke="var(--db-gray-300)" stroke-width="1"></rect>
                        <text x="546" y="57" style="font: 700 12px 'Roboto Mono', monospace; fill: var(--db-brand);">P-xxx</text>
                        <text x="610" y="57" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-primary);">Park reconstruction, citywide</text>
                        <rect x="850" y="46" width="132" height="12" rx="2" fill="var(--db-primary)"></rect>
                        </g>
                    </g>
                    <g>
                        <rect x="530" y="96" width="470" height="44" rx="6" fill="var(--db-white)" stroke="var(--db-gray-300)" stroke-width="1"></rect>
                        <text x="546" y="123" style="font: 700 12px 'Roboto Mono', monospace; fill: var(--db-brand);">P-xxx</text>
                        <text x="610" y="123" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-primary);">Playgrounds and recreation centers</text>
                        <rect x="850" y="112" width="84" height="12" rx="2" fill="var(--db-primary)"></rect>
                    </g>
                    <g>
                        <rect x="530" y="156" width="470" height="44" rx="6" fill="var(--db-white)" stroke="var(--db-gray-300)" stroke-width="1"></rect>
                        <text x="546" y="183" style="font: 700 12px 'Roboto Mono', monospace; fill: var(--db-brand);">P-xxx</text>
                        <text x="610" y="183" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-primary);">Waterfront parks and greenways</text>
                        <rect x="850" y="172" width="58" height="12" rx="2" fill="var(--db-primary)"></rect>
                    </g>
                    <g>
                        <rect x="530" y="216" width="470" height="44" rx="6" fill="var(--db-white)" stroke="var(--db-gray-300)" stroke-width="1"></rect>
                        <text x="546" y="243" style="font: 700 12px 'Roboto Mono', monospace; fill: var(--db-brand);">P-xxx</text>
                        <text x="610" y="243" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-primary);">Tree planting and natural areas</text>
                        <rect x="850" y="232" width="30" height="12" rx="2" fill="var(--db-primary)"></rect>
                    </g>
                    <text x="0" y="290" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-gray-600);">Each line: agency · code · appropriation for the coming year plus three more. No project names yet.</text>
                </svg>
                <svg data-sky-layer="4" viewBox="0 0 1000 350" preserveAspectRatio="xMidYMid meet" style="position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible; opacity: 0; pointer-events: none;">
                    <rect data-line-target x="0" y="0" width="470" height="44" fill="none"></rect>
                    <text x="490" y="28" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-gray-600);">← one budget line, scheduled</text>
                    <g transform="translate(0 60)">
                    <text x="40" y="20" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-gray-600);">FY2026</text><path d="M40 32 V250" stroke="var(--db-gray-300)" stroke-width="1"></path><text x="270" y="20" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-gray-600);">FY2027</text><path d="M270 32 V250" stroke="var(--db-gray-300)" stroke-width="1"></path><text x="500" y="20" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-gray-600);">FY2028</text><path d="M500 32 V250" stroke="var(--db-gray-300)" stroke-width="1"></path><text x="730" y="20" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-gray-600);">FY2029</text><path d="M730 32 V250" stroke="var(--db-gray-300)" stroke-width="1"></path>
                    <text x="40" y="42" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-gray-700);">Plan of January 2025</text>
                    <g data-reveal data-delay="500">
                        <rect x="40" y="48" width="190" height="26" rx="4" fill="var(--db-primary)"></rect><text x="52" y="66" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-white);">$120M planned</text>
                        <rect x="270" y="48" width="130" height="26" rx="4" fill="var(--db-primary)" fill-opacity=".7"></rect><text x="282" y="66" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-white);">$80M</text>
                        <rect x="500" y="48" width="90" height="26" rx="4" fill="var(--db-primary)" fill-opacity=".45"></rect><text x="512" y="66" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-white);">$55M</text>
                    </g>
                    <text x="40" y="112" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-gray-700);">Plan of September 2025</text>
                    <g data-reveal data-delay="800">
                        <rect x="40" y="118" width="70" height="26" rx="4" fill="var(--db-primary)"></rect><text x="48" y="136" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-white);">$45M</text>
                        <rect x="112" y="118" width="118" height="26" rx="4" fill="none" stroke="var(--db-brand)" stroke-width="2" stroke-dasharray="5 4"></rect>
                        <path data-draw data-delay="1000" d="M171 144 V166 H300 V150" fill="none" stroke="var(--db-brand)" stroke-width="2"></path>
                        <path d="M294 156 L300 148 L306 156" fill="none" stroke="var(--db-brand)" stroke-width="2"></path>
                        <rect x="270" y="118" width="205" height="26" rx="4" fill="var(--db-primary)" fill-opacity=".7"></rect><text x="282" y="136" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-white);">$155M</text>
                        <rect x="500" y="118" width="90" height="26" rx="4" fill="var(--db-primary)" fill-opacity=".45"></rect><text x="512" y="136" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-white);">$55M</text>
                        <text x="118" y="192" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-brand);">$75M not committed on time rolls forward</text>
                    </g>
                    <path d="M0 226 H1000" stroke="var(--db-gray-500)" stroke-width="1"></path>
                    <text x="0" y="252" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-gray-600);">Published three times a year</text>
                    <g data-reveal data-delay="1100">
                        <text x="240" y="252" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-primary);">January · Preliminary</text>
                        <text x="440" y="252" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-primary);">April · Executive</text>
                        <text x="620" y="252" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-primary);">September · Adopted</text>
                    </g>
                    <text x="0" y="282" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-gray-600);">One budget line, two editions of the plan. Amounts are illustrative.</text>
                    </g>
                </svg>
                <svg data-sky-layer="5" viewBox="0 0 1000 252" preserveAspectRatio="xMidYMin meet" style="position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible; opacity: 0; pointer-events: none;">
                    <text x="620" y="-14" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-gray-600);">Projects · each with an FMS id</text>
                    <rect data-line-target2 x="0" y="0" width="470" height="44" fill="none"></rect><g data-reveal data-delay="500"><rect x="0" y="82" width="470" height="40" rx="6" fill="var(--db-white)" stroke="var(--db-gray-300)" stroke-width="1"></rect><text x="14" y="107" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-primary);">HW-xxx · Street reconstruction</text></g><g data-reveal data-delay="600"><rect x="0" y="162" width="470" height="40" rx="6" fill="var(--db-white)" stroke="var(--db-gray-300)" stroke-width="1"></rect><text x="14" y="187" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-primary);">SE-xxx · Sewer extensions</text></g>
                    <path data-draw data-delay="700" d="M 470 22 C 545 22 545 12 620 12" fill="none" stroke="var(--db-primary)" stroke-width="1.5" stroke-opacity="0.55"></path><path data-draw data-delay="780" d="M 470 22 C 545 22 545 162 620 162" fill="none" stroke="var(--db-primary)" stroke-width="1.5" stroke-opacity="0.55"></path><path data-draw data-delay="860" d="M 470 102 C 545 102 545 62 620 62" fill="none" stroke="var(--db-primary)" stroke-width="1.5" stroke-opacity="0.55"></path><path data-draw data-delay="940" d="M 470 102 C 545 102 545 212 620 212" fill="none" stroke="var(--db-brand)" stroke-width="2.5" stroke-opacity="1"></path><path data-draw data-delay="1020" d="M 470 182 C 545 182 545 112 620 112" fill="none" stroke="var(--db-primary)" stroke-width="1.5" stroke-opacity="0.55"></path><path data-draw data-delay="1100" d="M 470 182 C 545 182 545 212 620 212" fill="none" stroke="var(--db-brand)" stroke-width="2.5" stroke-opacity="1"></path><path data-draw data-delay="1180" d="M 470 22 C 545 22 545 212 620 212" fill="none" stroke="var(--db-brand)" stroke-width="2.5" stroke-opacity="1"></path>
                    <g data-reveal data-delay="900"><rect x="620" y="-8" width="380" height="40" rx="6" fill="var(--db-white)" stroke="var(--db-gray-300)" stroke-width="1"></rect><text x="636" y="17" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-primary);">Soundview Park comfort station</text></g><g data-reveal data-delay="980"><rect x="620" y="42" width="380" height="40" rx="6" fill="var(--db-white)" stroke="var(--db-gray-300)" stroke-width="1"></rect><text x="636" y="67" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-primary);">Grand Concourse phase 5</text></g><g data-reveal data-delay="1060"><rect x="620" y="92" width="380" height="40" rx="6" fill="var(--db-white)" stroke="var(--db-gray-300)" stroke-width="1"></rect><text x="636" y="117" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-primary);">Bruckner Blvd sewers</text></g><g data-reveal data-delay="1140"><rect x="620" y="142" width="380" height="40" rx="6" fill="var(--db-white)" stroke="var(--db-gray-300)" stroke-width="1"></rect><text x="636" y="167" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-primary);">Astoria Pool reconstruction</text></g><g data-reveal data-delay="1220"><rect x="620" y="192" width="380" height="40" rx="6" fill="var(--db-primary)" stroke="var(--db-primary)" stroke-width="2"></rect><text x="636" y="217" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-white);">Mott Haven streetscape</text></g>
                    {{-- ⚠ Two lines, as on the phone layer (data-sky-layer-m="5"): on one line it ran
                         ~41 units past the drawing's right edge (x 1000), so inside the signed-in site
                         shell, where the story fits the column and clips, "…thirty-four" was cut
                         (measured 2026-10-23 at 1400px: label to 1401px, column edge 1350px). --}}
                    <text x="620" y="254" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-brand);">one project, three budget lines —</text>
                    <text x="620" y="270" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-brand);">some draw on thirty-four</text>
                </svg>
                <svg data-sky-layer-m="3" viewBox="0 0 360 440" preserveAspectRatio="xMidYMin meet" style="position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible; pointer-events: none; display: none;">
                    <text x="0" y="16" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-gray-600);">From the strategy</text>
                    <rect x="0" y="28" width="260" height="56" rx="6" fill="none" stroke="var(--db-primary)" stroke-width="2"></rect><rect data-park-target x="10" y="34" width="48" height="44" fill="none"></rect>
                    <text x="68" y="52" style="font: 700 14px 'Public Sans', sans-serif; fill: var(--db-primary);">Parks &amp; Recreation</text>
                    <text x="68" y="72" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-gray-700);">$10.4B · FY2026–2035</text>
                    <path d="M30 84 V116" fill="none" stroke="var(--db-primary)" stroke-width="2"></path><path d="M24 110 L30 118 L36 110" fill="none" stroke="var(--db-primary)" stroke-width="2"></path>
                    <text x="44" y="106" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-gray-600);">One fiscal year of it</text>
                    <rect x="0" y="120" width="220" height="50" rx="6" fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="2"></rect>
                    <text x="14" y="142" style="font: 700 14px 'Public Sans', sans-serif; fill: var(--db-primary);">FY2027 appropriation</text>
                    <text x="14" y="160" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-gray-700);">adopted by June 30</text>
                    <path d="M30 170 V382 M30 238 H60 M30 286 H60 M30 334 H60 M30 382 H60" fill="none" stroke="var(--db-primary)" stroke-width="2"></path>
                    <text x="60" y="206" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-gray-600);">Budget lines the Council votes on</text>
                    <g data-sky-keep2><g data-sky-keep2-shape data-cx="210" data-cy="238" data-h="40" style="transform-box: view-box; transform-origin: 210px 238px; will-change: transform;"><rect x="60" y="218" width="300" height="40" rx="6" fill="var(--db-white)" stroke="var(--db-gray-300)" stroke-width="1"></rect><text x="72" y="243" style="font: 700 11px 'Roboto Mono', monospace; fill: var(--db-brand);">P-xxx</text><text x="114" y="235" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-primary);">Park reconstruction, citywide</text><rect x="114" y="242" width="172" height="7" rx="2" fill="var(--db-primary)"></rect></g></g>
                    <g><rect x="60" y="266" width="300" height="40" rx="6" fill="var(--db-white)" stroke="var(--db-gray-300)" stroke-width="1"></rect><text x="72" y="291" style="font: 700 11px 'Roboto Mono', monospace; fill: var(--db-brand);">P-xxx</text><text x="114" y="283" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-primary);">Playgrounds and recreation centers</text><rect x="114" y="290" width="109" height="7" rx="2" fill="var(--db-primary)"></rect></g>
                    <g><rect x="60" y="314" width="300" height="40" rx="6" fill="var(--db-white)" stroke="var(--db-gray-300)" stroke-width="1"></rect><text x="72" y="339" style="font: 700 11px 'Roboto Mono', monospace; fill: var(--db-brand);">P-xxx</text><text x="114" y="331" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-primary);">Waterfront parks and greenways</text><rect x="114" y="338" width="75" height="7" rx="2" fill="var(--db-primary)"></rect></g>
                    <g><rect x="60" y="362" width="300" height="40" rx="6" fill="var(--db-white)" stroke="var(--db-gray-300)" stroke-width="1"></rect><text x="72" y="387" style="font: 700 11px 'Roboto Mono', monospace; fill: var(--db-brand);">P-xxx</text><text x="114" y="379" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-primary);">Tree planting and natural areas</text><rect x="114" y="386" width="39" height="7" rx="2" fill="var(--db-primary)"></rect></g>
                    <text x="0" y="424" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-gray-600);">Each line: agency · code · four years of</text>
                    <text x="0" y="438" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-gray-600);">appropriations. No project names yet.</text>
                </svg>
                <svg data-sky-layer-m="4" viewBox="0 0 360 400" preserveAspectRatio="xMidYMin meet" style="position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible; pointer-events: none; display: none; opacity: 0;">
                    <rect data-line-target x="0" y="0" width="300" height="40" fill="none"></rect>
                    <text x="0" y="60" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-gray-600);">↑ one budget line, scheduled</text>
                    <text x="0" y="92" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-gray-600);">FY2026</text><text x="90" y="92" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-gray-600);">FY2027</text><text x="180" y="92" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-gray-600);">FY2028</text><text x="270" y="92" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-gray-600);">FY2029</text>
                    <path d="M0 100 V258 M90 100 V258 M180 100 V258 M270 100 V258" stroke="var(--db-gray-300)" stroke-width="1"></path>
                    <text x="4" y="118" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-gray-700);">Plan of January 2025</text>
                    <g data-reveal data-delay="500"><rect x="0" y="126" width="74" height="24" rx="4" fill="var(--db-primary)"></rect><text x="6" y="142" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-white);">$120M</text><rect x="90" y="126" width="51" height="24" rx="4" fill="var(--db-primary)" fill-opacity="0.7"></rect><text x="96" y="142" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-white);">$80M</text><rect x="180" y="126" width="35" height="24" rx="4" fill="var(--db-primary)" fill-opacity="0.45"></rect><text x="183" y="142" style="font: 400 10px 'Roboto Mono', monospace; fill: var(--db-white);">$55M</text></g>
                    <text x="4" y="176" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-gray-700);">Plan of September 2025</text>
                    <g data-reveal data-delay="800">
                        <rect x="0" y="184" width="27" height="24" rx="4" fill="var(--db-primary)"></rect><text x="3" y="200" style="font: 400 10px 'Roboto Mono', monospace; fill: var(--db-white);">$45M</text>
                        <rect x="29" y="184" width="46" height="24" rx="4" fill="none" stroke="var(--db-brand)" stroke-width="2" stroke-dasharray="5 4"></rect>
                        <path data-draw data-delay="1000" d="M52 208 V226 H117 V212" fill="none" stroke="var(--db-brand)" stroke-width="2"></path>
                        <path d="M111 218 L117 210 L123 218" fill="none" stroke="var(--db-brand)" stroke-width="2"></path>
                        <rect x="90" y="184" width="80" height="24" rx="4" fill="var(--db-primary)" fill-opacity="0.7"></rect><text x="96" y="200" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-white);">$155M</text><rect x="180" y="184" width="35" height="24" rx="4" fill="var(--db-primary)" fill-opacity="0.45"></rect><text x="183" y="200" style="font: 400 10px 'Roboto Mono', monospace; fill: var(--db-white);">$55M</text>
                        <text x="0" y="248" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-brand);">$75M not committed on time rolls forward</text>
                    </g>
                    <path d="M0 270 H360" stroke="var(--db-gray-500)" stroke-width="1"></path>
                    <text x="0" y="292" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-gray-600);">Published three times a year</text>
                    <g data-reveal data-delay="1100">
                        <text x="0" y="312" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-primary);">January · Preliminary</text>
                        <text x="0" y="328" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-primary);">April · Executive</text>
                        <text x="0" y="344" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-primary);">September · Adopted</text>
                    </g>
                    <text x="0" y="374" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-gray-600);">One budget line, two editions of the plan.</text>
                    <text x="0" y="388" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-gray-600);">Amounts are illustrative.</text>
                </svg>
                <svg data-sky-layer-m="5" viewBox="0 0 360 460" preserveAspectRatio="xMidYMin meet" style="position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible; pointer-events: none; display: none; opacity: 0;">
                    <text x="60" y="14" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-gray-600);">Budget lines</text>
                    <rect data-line-target2 x="60" y="24" width="300" height="40" fill="none"></rect>
                    <g data-reveal data-delay="500"><rect x="60" y="72" width="300" height="40" rx="6" fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="2"></rect><text x="72" y="97" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-primary);">HW-xxx · Street reconstruction</text></g>
                    <g data-reveal data-delay="600"><rect x="60" y="120" width="300" height="40" rx="6" fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="2"></rect><text x="72" y="145" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-primary);">SE-xxx · Sewer extensions</text></g>
                    <text x="60" y="190" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-gray-600);">Projects · each with an FMS id</text>
                    <path data-draw data-delay="700" d="M60 44 C 44 44, 44 217, 60 217" fill="none" stroke="var(--db-primary)" stroke-width="1.5" stroke-opacity="0.55"></path><path data-draw data-delay="780" d="M60 92 C 38 92, 38 259, 60 259" fill="none" stroke="var(--db-primary)" stroke-width="1.5" stroke-opacity="0.55"></path><path data-draw data-delay="860" d="M60 140 C 32 140, 32 301, 60 301" fill="none" stroke="var(--db-primary)" stroke-width="1.5" stroke-opacity="0.55"></path><path data-draw data-delay="940" d="M60 44 C 26 44, 26 343, 60 343" fill="none" stroke="var(--db-primary)" stroke-width="1.5" stroke-opacity="0.55"></path><path data-draw data-delay="1020" d="M60 92 C 18 92, 18 385, 60 385" fill="none" stroke="var(--db-brand)" stroke-width="2.5" stroke-opacity="1"></path><path data-draw data-delay="1100" d="M60 140 C 10 140, 10 385, 60 385" fill="none" stroke="var(--db-brand)" stroke-width="2.5" stroke-opacity="1"></path><path data-draw data-delay="1180" d="M60 44 C 2 44, 2 385, 60 385" fill="none" stroke="var(--db-brand)" stroke-width="2.5" stroke-opacity="1"></path>
                    <g data-reveal data-delay="900"><rect x="60" y="200" width="300" height="34" rx="6" fill="var(--db-white)" stroke="var(--db-gray-300)" stroke-width="1"></rect><text x="72" y="222" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-primary);">Soundview Park comfort station</text></g><g data-reveal data-delay="980"><rect x="60" y="242" width="300" height="34" rx="6" fill="var(--db-white)" stroke="var(--db-gray-300)" stroke-width="1"></rect><text x="72" y="264" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-primary);">Grand Concourse phase 5</text></g><g data-reveal data-delay="1060"><rect x="60" y="284" width="300" height="34" rx="6" fill="var(--db-white)" stroke="var(--db-gray-300)" stroke-width="1"></rect><text x="72" y="306" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-primary);">Bruckner Blvd sewers</text></g><g data-reveal data-delay="1140"><rect x="60" y="326" width="300" height="34" rx="6" fill="var(--db-white)" stroke="var(--db-gray-300)" stroke-width="1"></rect><text x="72" y="348" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-primary);">Astoria Pool reconstruction</text></g><g data-reveal data-delay="1220"><rect x="60" y="368" width="300" height="34" rx="6" fill="var(--db-primary)" stroke="var(--db-primary)" stroke-width="2"></rect><text x="72" y="390" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-white);">Mott Haven streetscape</text></g>
                    <text x="0" y="432" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-brand);">one project, three budget lines —</text>
                    <text x="0" y="448" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-brand);">some draw on thirty-four</text>
                </svg>
                <svg data-sky-layer="6" viewBox="0 0 1000 252" preserveAspectRatio="xMidYMin meet" style="position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible; opacity: 0; pointer-events: none;">
                    <text x="0" y="16" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-gray-600);">Projects · budget lines · commitments</text>
                    <g style="opacity: .55;"><rect x="0" y="30" width="380" height="40" rx="6" fill="var(--db-white)" stroke="var(--db-gray-300)"></rect><text x="16" y="55" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-primary);">Soundview Park comfort station</text><text x="364" y="55" text-anchor="end" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-gray-600);">FMS id</text><rect x="0" y="82" width="380" height="40" rx="6" fill="var(--db-white)" stroke="var(--db-gray-300)"></rect><text x="16" y="107" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-primary);">Astoria Pool reconstruction</text><text x="364" y="107" text-anchor="end" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-gray-600);">FMS id</text><rect x="0" y="134" width="380" height="40" rx="6" fill="var(--db-white)" stroke="var(--db-gray-300)"></rect><text x="16" y="159" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-primary);">Mott Haven streetscape</text><text x="364" y="159" text-anchor="end" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-gray-600);">FMS id</text></g>
                    <path data-draw data-delay="300" d="M490 0 V252" fill="none" stroke="var(--db-brand)" stroke-width="2" stroke-dasharray="6 5"></path>
                    <g data-reveal data-delay="400"><rect x="410" y="196" width="160" height="24" rx="4" fill="var(--db-brand-wash)"></rect><text x="490" y="212" text-anchor="middle" style="font: 700 11px 'Roboto Mono', monospace; fill: var(--db-primary);">no shared id</text></g>
                    <text x="600" y="16" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-gray-600);">Comptroller · every payment, nightly</text>
                    <text x="992" y="16" text-anchor="end" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-gray-600);">project id</text>
                    @php
                        // Illustrative ledger rows, stated as such in the caption below.
                        $csLedger = [['2026-02-14', 'Skanska USA Civil', '$1,204,500.00'], ['2026-02-14', 'Gilbane Building Co.', '$318,240.10'], ['2026-02-21', 'WSP USA Inc.', '$92,600.00'], ['2026-03-03', 'Tully Construction', '$2,410,000.00'], ['2026-03-03', 'Judlau Contracting', '$655,318.75']];
                    @endphp
                    @foreach ($csLedger as $i => $r)
                    <g data-reveal data-delay="{{ 500 + 80 * $i }}"><rect x="600" y="{{ 40 + 30 * $i }}" width="400" height="24" rx="3" fill="var(--db-white)" stroke="var(--db-gray-300)"></rect><text x="610" y="{{ 56 + 30 * $i }}" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-gray-700);">{{ $r[0] }}</text><text x="700" y="{{ 56 + 30 * $i }}" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-primary);">{{ $r[1] }}</text><text x="948" y="{{ 56 + 30 * $i }}" text-anchor="end" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-primary);">{{ $r[2] }}</text><text x="992" y="{{ 56 + 30 * $i }}" text-anchor="end" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-brand);">—</text></g>
                    @endforeach
                    <text x="600" y="226" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-gray-600);">Payments name a date, a vendor and an amount.</text><text x="600" y="242" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-gray-600);">The column that would tie them back is empty.</text>
                </svg>
                <svg data-sky-layer-m="6" viewBox="0 0 360 400" preserveAspectRatio="xMidYMin meet" style="position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible; opacity: 0; pointer-events: none; display: none;">
                    <text x="0" y="14" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-gray-600);">Projects · budget lines · commitments</text>
                    <g style="opacity: .55;"><rect x="0" y="26" width="360" height="32" rx="6" fill="var(--db-white)" stroke="var(--db-gray-300)"></rect><text x="12" y="47" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-primary);">Soundview Park comfort station</text><text x="348" y="47" text-anchor="end" style="font: 400 10px 'Roboto Mono', monospace; fill: var(--db-gray-600);">FMS id</text><rect x="0" y="66" width="360" height="32" rx="6" fill="var(--db-white)" stroke="var(--db-gray-300)"></rect><text x="12" y="87" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-primary);">Astoria Pool reconstruction</text><text x="348" y="87" text-anchor="end" style="font: 400 10px 'Roboto Mono', monospace; fill: var(--db-gray-600);">FMS id</text><rect x="0" y="106" width="360" height="32" rx="6" fill="var(--db-white)" stroke="var(--db-gray-300)"></rect><text x="12" y="127" style="font: 600 11px 'Public Sans', sans-serif; fill: var(--db-primary);">Mott Haven streetscape</text><text x="348" y="127" text-anchor="end" style="font: 400 10px 'Roboto Mono', monospace; fill: var(--db-gray-600);">FMS id</text></g>
                    <path data-draw data-delay="300" d="M0 170 H360" fill="none" stroke="var(--db-brand)" stroke-width="2" stroke-dasharray="6 5"></path>
                    <g data-reveal data-delay="400"><rect x="120" y="158" width="120" height="24" rx="4" fill="var(--db-brand-wash)"></rect><text x="180" y="174" text-anchor="middle" style="font: 700 11px 'Roboto Mono', monospace; fill: var(--db-primary);">no shared id</text></g>
                    <text x="0" y="214" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-gray-600);">Comptroller · every payment, nightly</text>
                    <text x="352" y="238" text-anchor="end" style="font: 400 10px 'Roboto Mono', monospace; fill: var(--db-gray-600);">project id</text>
                    @foreach (array_slice($csLedger, 0, 4) as $i => $r)
                    <g data-reveal data-delay="{{ 500 + 80 * $i }}"><rect x="0" y="{{ 250 + 30 * $i }}" width="360" height="24" rx="3" fill="var(--db-white)" stroke="var(--db-gray-300)"></rect><text x="8" y="{{ 266 + 30 * $i }}" style="font: 400 10px 'Roboto Mono', monospace; fill: var(--db-gray-700);">{{ substr($r[0], 5) }}</text><text x="52" y="{{ 266 + 30 * $i }}" style="font: 600 10px 'Public Sans', sans-serif; fill: var(--db-primary);">{{ $r[1] }}</text><text x="300" y="{{ 266 + 30 * $i }}" text-anchor="end" style="font: 400 10px 'Roboto Mono', monospace; fill: var(--db-primary);">{{ substr($r[2], 0, -3) }}</text><text x="352" y="{{ 266 + 30 * $i }}" text-anchor="end" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-brand);">—</text></g>
                    @endforeach
                    <text x="0" y="386" style="font: 400 10px 'Roboto Mono', monospace; fill: var(--db-gray-600);">The column that would tie payments back is empty.</text>
                </svg>
                </div>
                <div data-sky-cta style="display: flex; justify-content: flex-start; margin-top: 18px; opacity: 0; pointer-events: none;"><a href="#petition" data-cs-petition style="display: inline-flex; align-items: center; gap: 10px; font: 700 13px/1 'Public Sans', sans-serif; letter-spacing: .04em; color: var(--db-white); background: var(--db-primary); border-radius: 999px; padding: 10px 14px; margin-top: 0; text-decoration: none;"><span data-fix-new style="font: 700 10px/1 'Public Sans', sans-serif; letter-spacing: .08em; text-transform: uppercase; color: var(--db-primary); background: var(--db-brand); border-radius: 999px; padding: 4px 6px;">New</span>Sign the petition: tell the City Council to mandate it<i class="bi bi-arrow-right"></i></a></div>
                <p data-reveal data-cs-clamp="1" style="font: 400 13px/1.5 'Public Sans', sans-serif; color: var(--db-gray-600); margin: 12px 0 0;">Sources: OMB, Ten-Year Capital Strategy FY2026–2035 (May 2025) and Capital Commitment Plan; IBO, "Understanding New York City's Budget: A Guide to the Capital Budget"; Capital Projects Database (Executive FY2027 plan, May 2026). Skyline omits CUNY, health and social services ($3.9B). Budget-line codes, commitment amounts and project pairings are illustrative.</p>
            </div>
            </div>
        </section>

        {{-- ============ BEAT 06 — Six figures that don't add up — white ============ --}}
        <section data-beat="5" data-cs-beat data-screen-label="06 Six figures that don't add up" style="min-height: 100vh; display: flex; align-items: center; background: var(--db-white); padding: 110px 0;">
            <div data-cs-col style="width: min(1080px, 86vw); margin: 0 auto;">
                <div data-reveal style="font: 700 20px/1 'Public Sans', sans-serif; letter-spacing: .06em; text-transform: uppercase; color: var(--db-brand);">So how much money is it, really?</div>
                <h2 data-reveal data-delay="80" style="font: 700 clamp(30px, 3.6vw, 48px)/1.15 'Public Sans', sans-serif; letter-spacing: -0.012em; color: var(--db-primary); margin: 16px 0 0; max-width: 22ch;">Ask the five stages how much money there is and you get six answers.</h2>
                <p data-reveal data-delay="140" style="font: 400 17px/1.65 'Public Sans', sans-serif; color: var(--db-gray-700); margin: 18px 0 0; max-width: 62ch; text-wrap: pretty;">Each stage keeps its own count, over its own window, for its own subset of projects. The budget adopts and allocates, the commitment plan schedules, contracts commit, and the Comptroller pays. Adopted funding is more than twice planned commitments; committed is a third of spent. Drawn as a funnel, money would seem to vanish between boxes that were never a sequence.</p>

                @if ($csHasBars)
                <div data-cs-bars style="display: grid; grid-template-columns: 200px minmax(0, 1fr) 80px 170px; gap: 12px 20px; align-items: center; margin-top: 40px;">
                    @foreach ($csMeasures as $i => $m)
                    @php $d = $csBarDelay[$i] ?? 550; $orange = ($m['key'] ?? '') === 'checkbook_usd'; @endphp
                    <div data-cs-bar-row>
                        <div data-reveal data-delay="{{ $d }}" style="font: 400 15px/1.2 'Public Sans', sans-serif; color: var(--db-gray-700);">{{ $m['label'] }}</div>
                        <div data-cs-bar-track style="height: 26px; background: var(--db-gray-050); border: 1px solid var(--db-gray-300); border-radius: 3px;"><div data-groww="{{ $csBarPct($m) }}" data-delay="{{ $d }}" style="height: 100%; background: {{ $orange ? 'var(--db-brand)' : 'var(--db-primary)' }}; border-radius: 2px;"></div></div>
                        <div data-reveal data-delay="{{ $d }}" style="font: 700 14px/1 'Roboto Mono', monospace; color: var(--db-primary); text-align: right;">{{ $csB($m['value']) }}</div>
                        <div data-cs-bar-count data-reveal data-delay="{{ $d }}" style="font: 400 13px/1.3 'Public Sans', sans-serif; color: var(--db-gray-600);">{{ is_numeric($m['population'] ?? null) ? number_format($m['population']) . ' projects' : '' }}</div>
                    </div>
                    @endforeach
                </div>
                @else
                {{-- The six figures are the Overview endpoint's. When it is silent
                     the chart is absent and says so, rather than drawn from a
                     typed copy that would look measured. --}}
                <p data-reveal data-delay="200" style="font: 400 14px/1.6 'Public Sans', sans-serif; color: var(--db-gray-600); margin: 30px 0 0; max-width: 62ch;">The six figures are not available right now.</p>
                @endif

                <p data-reveal data-delay="600" style="font: 400 14px/1.6 'Public Sans', sans-serif; color: var(--db-gray-700); margin: 30px 0 0; max-width: 72ch; padding: 16px 20px; background: var(--db-gray-050); border: 1px solid var(--db-gray-300); border-radius: 8px;">"The Capital Projects Database is not a project or financial management system. Budgetary information may be incomplete since all monies committed to or spent on a project may not be captured." <em style="color: var(--db-gray-600);">Department of City Planning, dataset notes.</em></p>
                <p data-reveal data-cs-clamp="1" style="font: 400 13px/1.5 'Public Sans', sans-serif; color: var(--db-gray-600); margin: 22px 0 0;">Capital Projects Database, Executive FY2027 plan (May 2026){{ $csPlan ? ', of ' . number_format($csPlan) . ' rows' : '' }}. Committed is within the current plan period; spent is cumulative over the project's life.</p>
            </div>
        </section>

        {{-- ============ BEAT 07 — Schools — var(--db-navy-050) ============ --}}
        <section data-beat="6" data-cs-beat data-screen-label="07 Schools" style="min-height: 100vh; display: flex; align-items: center; background: var(--db-navy-050); padding: 110px 0;">
            <div data-cs-col style="width: min(1080px, 86vw); margin: 0 auto;">
                <div data-cs-schools-grid style="display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 300px); gap: 40px; align-items: start;">
                    <div>
                        <div data-reveal style="font: 700 20px/1 'Public Sans', sans-serif; letter-spacing: .06em; text-transform: uppercase; color: var(--db-brand);">Schools</div>
                        <h2 data-reveal data-delay="80" style="font: 700 clamp(30px, 3.6vw, 48px)/1.15 'Public Sans', sans-serif; letter-spacing: -0.012em; color: var(--db-primary); margin: 16px 0 0; max-width: 22ch;">School money follows the same path, then changes hands.</h2>
                        <p data-reveal data-delay="140" style="font: 400 17px/1.65 'Public Sans', sans-serif; color: var(--db-gray-700); margin: 18px 0 0; max-width: 60ch; text-wrap: pretty;">Education is the third-largest program in the plan. It is budgeted, committed and financed by the City like any other, and the School Construction Authority builds it.</p>
                        <p data-reveal data-delay="200" style="font: 400 17px/1.65 'Public Sans', sans-serif; color: var(--db-gray-700); margin: 14px 0 0; max-width: 60ch; text-wrap: pretty;">The City reports that money in large blocks. The SCA reports the individual projects (each building, each phase, each budget) under its own building IDs. No shared identifier links a City block to an SCA project.</p>
                    </div>
                    <div style="display: flex; flex-direction: column; gap: 14px; padding-top: 36px;">
                        <div data-reveal data-delay="260" style="border-top: 1px dashed var(--db-gray-500); padding-top: 12px;"><div style="font: 700 24px/1 'Roboto Mono', monospace; color: var(--db-primary); letter-spacing: -0.01em;"><span data-count="23.8" data-dec="1" data-pre="$" data-post="B">$23.8B</span></div><div style="font: 400 13.5px/1.5 'Public Sans', sans-serif; color: var(--db-gray-700); margin-top: 6px;">for Education in the ten-year strategy: $9.3B new construction, $14.9B reconstruction and rehabilitation.</div></div>
                        <div data-reveal data-delay="340" style="border-top: 1px dashed var(--db-gray-500); padding-top: 12px;"><div style="font: 700 24px/1 'Roboto Mono', monospace; color: var(--db-primary); letter-spacing: -0.01em;">0%</div><div style="font: 400 13.5px/1.5 'Public Sans', sans-serif; color: var(--db-gray-700); margin-top: 6px;">of school projects appear on the Mayor's Capital Projects Dashboard. SCA's own filings are the only published schedules.</div></div>
                    </div>
                </div>

                @php
                    // The SCA cell grid: 14 × 5 desktop, 12 × 5 mobile. Illustrative
                    // counts, stated in the sources line.
                    $csCellsD = []; for ($r = 0; $r < 5; $r++) { for ($c = 0; $c < 14; $c++) { $csCellsD[] = [round(620 + 27.4 * $c, 1), round(184 + 18.8 * $r, 1)]; } }
                    $csCellsM = []; for ($r = 0; $r < 5; $r++) { for ($c = 0; $c < 12; $c++) { $csCellsM[] = [30 * $c, 376 + 19 * $r]; } }
                @endphp
                <svg data-d-only viewBox="0 0 1000 330" style="width: 100%; height: auto; overflow: visible; display: block; margin-top: 44px;">
                    <text x="0" y="14" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-gray-600);">City budget lines</text>
                    <text x="620" y="14" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-gray-600);">Projects</text>
                    <g data-reveal data-delay="200" style="opacity: .5;">
                        <text x="0" y="40" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-gray-600);">Parks, for comparison</text>
                        <rect x="0" y="50" width="470" height="40" rx="6" fill="var(--db-white)" stroke="var(--db-gray-500)" stroke-width="1.5"></rect>
                        <text x="14" y="75" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-gray-700);">P-xxx · Park reconstruction, citywide</text>
                        <path d="M470 70 C 545 70, 545 36, 620 36 M470 70 C 545 70, 545 58, 620 58 M470 70 C 545 70, 545 80, 620 80 M470 70 C 545 70, 545 102, 620 102" fill="none" stroke="var(--db-gray-600)" stroke-width="1.5"></path>
                        <rect x="620" y="28" width="380" height="16" rx="3" fill="var(--db-white)" stroke="var(--db-gray-500)"></rect>
                        <rect x="620" y="50" width="380" height="16" rx="3" fill="var(--db-white)" stroke="var(--db-gray-500)"></rect>
                        <rect x="620" y="72" width="380" height="16" rx="3" fill="var(--db-white)" stroke="var(--db-gray-500)"></rect>
                        <rect x="620" y="94" width="380" height="16" rx="3" fill="var(--db-white)" stroke="var(--db-gray-500)"></rect>
                        <text x="632" y="40" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-gray-700);">846 P-xxx · one FMS id per project</text>
                    </g>
                    <path d="M0 140 H1000" stroke="var(--db-gray-300)" stroke-width="1"></path>
                    <text data-reveal data-delay="300" x="0" y="172" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-primary);">Education</text>
                    <g data-reveal data-delay="350">
                        <rect x="0" y="184" width="470" height="92" rx="6" fill="var(--db-primary)"></rect>
                        <text x="16" y="212" style="font: 700 12px 'Roboto Mono', monospace; fill: var(--db-brand);">E-xxx</text>
                        <text x="16" y="234" style="font: 600 13px 'Public Sans', sans-serif; fill: var(--db-white);">SCA five-year plan · new schools, rehabilitation</text>
                        <text x="16" y="258" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-on-dark-accent);">reported as a block, not by school</text>
                    </g>
                    <path data-draw data-delay="600" d="M470 230 H546" fill="none" stroke="var(--db-primary)" stroke-width="6" stroke-linecap="round"></path>
                    <path data-draw data-delay="800" d="M572 156 V318" fill="none" stroke="var(--db-brand)" stroke-width="2" stroke-dasharray="6 5"></path>
                    <g data-reveal data-delay="900">
                        <rect x="492" y="288" width="160" height="24" rx="4" fill="var(--db-brand-wash)"></rect>
                        <text x="572" y="304" text-anchor="middle" style="font: 700 11px 'Roboto Mono', monospace; fill: var(--db-primary);">FMS id ≠ building id</text>
                    </g>
                    <g data-reveal data-delay="1000">
                        <text x="620" y="172" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-primary);">School Construction Authority · by building and phase</text>
                        <g fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="1">@foreach ($csCellsD as $c)<rect x="{{ $c[0] }}" y="{{ $c[1] }}" width="22" height="13" rx="2"></rect>@endforeach</g>
                        <rect x="702.2" y="221.6" width="22" height="13" rx="2" fill="var(--db-brand)" stroke="var(--db-brand)"></rect>
                        <path d="M713 236 V296" fill="none" stroke="var(--db-brand)" stroke-width="1.5"></path>
                        <text x="1000" y="310" text-anchor="end" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-primary);">one building, one phase: budget, estimate, spent</text>
                    </g>
                </svg>
                <svg data-m-only viewBox="0 0 360 510" style="width: 100%; height: auto; overflow: visible; margin-top: 36px;">
                    <g data-reveal data-delay="200" style="opacity: .5;">
                        <text x="0" y="14" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-gray-600);">Parks, for comparison</text>
                        <rect x="0" y="24" width="360" height="36" rx="6" fill="var(--db-white)" stroke="var(--db-gray-500)" stroke-width="1.5"></rect>
                        <text x="12" y="46" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-gray-700);">P-xxx · Park reconstruction, citywide</text>
                        <path d="M30 60 V137 M30 83 H60 M30 101 H60 M30 119 H60 M30 137 H60" fill="none" stroke="var(--db-gray-600)" stroke-width="1.5"></path>
                        <rect x="60" y="76" width="300" height="14" rx="3" fill="var(--db-white)" stroke="var(--db-gray-500)"></rect><rect x="60" y="94" width="300" height="14" rx="3" fill="var(--db-white)" stroke="var(--db-gray-500)"></rect><rect x="60" y="112" width="300" height="14" rx="3" fill="var(--db-white)" stroke="var(--db-gray-500)"></rect><rect x="60" y="130" width="300" height="14" rx="3" fill="var(--db-white)" stroke="var(--db-gray-500)"></rect>
                        <text x="68" y="87" style="font: 400 10px 'Roboto Mono', monospace; fill: var(--db-gray-700);">846 P-xxx · one FMS id per project</text>
                    </g>
                    <path d="M0 164 H360" stroke="var(--db-gray-300)" stroke-width="1"></path>
                    <text data-reveal data-delay="300" x="0" y="188" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-primary);">Education</text>
                    <g data-reveal data-delay="350">
                        <rect x="0" y="198" width="360" height="78" rx="6" fill="var(--db-primary)"></rect>
                        <text x="14" y="220" style="font: 700 12px 'Roboto Mono', monospace; fill: var(--db-brand);">E-xxx</text>
                        <text x="14" y="241" style="font: 600 12px 'Public Sans', sans-serif; fill: var(--db-white);">SCA five-year plan · new schools, rehabilitation</text>
                        <text x="14" y="262" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-on-dark-accent);">reported as a block, not by school</text>
                    </g>
                    <path data-draw data-delay="600" d="M180 276 V296" fill="none" stroke="var(--db-primary)" stroke-width="6" stroke-linecap="round"></path>
                    <path data-draw data-delay="800" d="M0 314 H360" fill="none" stroke="var(--db-brand)" stroke-width="2" stroke-dasharray="6 5"></path>
                    <g data-reveal data-delay="900">
                        <rect x="95" y="302" width="170" height="24" rx="4" fill="var(--db-brand-wash)"></rect>
                        <text x="180" y="318" text-anchor="middle" style="font: 700 11px 'Roboto Mono', monospace; fill: var(--db-primary);">FMS id ≠ building id</text>
                    </g>
                    <g data-reveal data-delay="1000">
                        <text x="0" y="350" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-primary);">School Construction Authority</text>
                        <text x="0" y="365" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-gray-700);">by building and phase</text>
                        <g fill="var(--db-white)" stroke="var(--db-primary)" stroke-width="1">@foreach ($csCellsM as $c)<rect x="{{ $c[0] }}" y="{{ $c[1] }}" width="24" height="13" rx="2"></rect>@endforeach</g>
                        <rect x="60" y="414" width="24" height="13" rx="2" fill="var(--db-brand)" stroke="var(--db-brand)"></rect>
                        <path d="M72 427 V486" fill="none" stroke="var(--db-brand)" stroke-width="1.5"></path>
                        <text x="0" y="502" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-primary);">one building, one phase: budget, estimate, spent</text>
                    </g>
                </svg>

                <div data-reveal data-delay="1100" style="display: flex; align-items: center; gap: 10px; margin-top: 36px; font: 600 15px/1.3 'Public Sans', sans-serif;">
                    <a href="{{ url('/schools') }}" style="color: var(--db-link); text-decoration: none; display: inline-flex; align-items: center; gap: 8px;">View our Schools page to see construction by school and district <i class="bi bi-arrow-right"></i></a>
                </div>
                <p data-reveal data-cs-clamp="1" style="font: 400 13px/1.5 'Public Sans', sans-serif; color: var(--db-gray-600); margin: 22px 0 0;">Sources: OMB, Ten-Year Capital Strategy FY2026–2035; Mayor's Office of Operations, Capital Projects Dashboard; SCA, Capital Project Schedules and Budgets (NYC Open Data 2xh6-psuq). Budget-line code and cell counts are illustrative.</p>
            </div>
        </section>

        {{-- ============ BEAT 08 — How is it tracked — var(--db-gray-050) ============ --}}
        <section data-beat="7" data-cs-beat data-screen-label="08 How is it tracked" style="min-height: 100vh; display: flex; align-items: center; background: var(--db-gray-050); padding: 110px 0;">
            <div data-cs-col style="width: min(1080px, 86vw); margin: 0 auto;">
                <div data-reveal style="font: 700 20px/1 'Public Sans', sans-serif; letter-spacing: .06em; text-transform: uppercase; color: var(--db-brand);">Tracking</div>
                <h2 data-reveal data-delay="80" style="font: 700 clamp(30px, 3.6vw, 48px)/1.15 'Public Sans', sans-serif; letter-spacing: -0.012em; color: var(--db-primary); margin: 16px 0 0; max-width: 22ch;">How does any of this actually get tracked?</h2>
                <p data-reveal data-delay="140" style="font: 400 17px/1.65 'Public Sans', sans-serif; color: var(--db-gray-700); margin: 18px 0 0; max-width: 62ch; text-wrap: pretty;">Six figures and no one office to reconcile them. Since October 2023, when OMB retired its project detail series, the answer to almost any real question is assembled from at least four publishers. Each is good at its own job. None is complete, and nothing in the City's publishing says so.</p>

                @php
                    // The Comptroller card's total is the served Checkbook measure,
                    // the same figure beat 06's last bar reads; the clause goes as a
                    // whole when the endpoint is silent.
                    $csPaid = null;
                    foreach ($csMeasures as $m) { if (($m['key'] ?? '') === 'checkbook_usd') { $csPaid = (float) $m['value']; } }
                    $csPaidLine = 'Checkbook NYC. Payments published nightly' . ($csPaid ? ', ' . $csB($csPaid) . ' to date across the program.' : '.');
                    $csTrackers = [
                        ['City Planning', 'What the project is, and what it costs', 'Capital Projects Database. Every project in the plan, six money figures each.', '850GKOH15-01', false],
                        ["Mayor's Office of Operations", 'When it is meant to happen', 'Capital Projects Dashboard. Four phases with actual dates, for the projects it covers.', 'GKOH15-01', false],
                        ['Comptroller', 'What has actually been paid', $csPaidLine, '850GKOH15-01', false],
                        ['Agency trackers', 'The detail, one agency at a time', 'Parks and NYCHA relaunched their own trackers in 2024. Richer than anything citywide, each covering only itself.', '850 GKOH15-01', true],
                    ];
                @endphp
                <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 18px; margin-top: 44px;">
                    @foreach ($csTrackers as $i => $t)
                    <div data-reveal data-delay="{{ 200 + 100 * $i }}" style="border-top: 2px solid {{ $t[4] ? 'var(--db-brand)' : 'var(--db-primary)' }}; padding-top: 16px;">
                        <div style="font: 700 13px/1 'Public Sans', sans-serif; letter-spacing: .06em; text-transform: uppercase; color: var(--db-gray-600);">{{ $t[0] }}</div>
                        <div style="font: 700 18px/1.25 'Public Sans', sans-serif; color: var(--db-primary); margin-top: 10px;">{{ $t[1] }}</div>
                        <p style="font: 400 14px/1.55 'Public Sans', sans-serif; color: var(--db-gray-700); margin: 8px 0 0;">{{ $t[2] }}</p>
                        <div style="font: 400 14px/1 'Roboto Mono', monospace; color: var(--db-primary); margin-top: 14px; background: {{ $t[4] ? 'var(--db-brand-wash)' : 'var(--db-navy-050)' }}; border-radius: 4px; padding: 8px 10px; display: inline-block;">{{ $t[3] }}</div>
                    </div>
                    @endforeach
                </div>
                <p data-reveal data-delay="560" style="font: 400 15px/1.6 'Public Sans', sans-serif; color: var(--db-gray-700); margin: 30px 0 0; max-width: 62ch;">One project, one id, three spellings. The join is left as an exercise for whoever is asking, every time, and a wrong join produces a plausible wrong answer rather than an error.</p>
            </div>
        </section>

        {{-- ============ BEAT 09 — The important question, then the whole picture — navy, pinned ============ --}}
        <section data-beat="8" data-whole-section data-screen-label="09 The important question, then the whole picture" style="height: 440vh; position: relative; background: var(--db-navy-800);">
            <div data-cs-sticky data-whole-sticky style="position: sticky; top: calc(var(--db-header-h) + var(--db-submenu-h)); height: calc(100vh - var(--db-header-h) - var(--db-submenu-h)); overflow: hidden; display: flex; align-items: center; padding: 24px 0; box-sizing: border-box;">
                <div data-whole-dark style="position: absolute; inset: 0; background: var(--db-navy-800); display: flex; align-items: center; transform-origin: 50% 50%; will-change: transform, opacity; z-index: 3; border-radius: 0;">
                <div data-whole-dark-inner data-cs-col style="width: min(1080px, 86vw); margin: 0 auto; transform-origin: 50% 50%;">
                <div data-reveal style="font: 700 20px/1 'Public Sans', sans-serif; letter-spacing: .06em; text-transform: uppercase; color: #ff8a7a;">The important question</div>
                <h2 data-reveal data-delay="80" style="font: 700 clamp(30px, 3.6vw, 48px)/1.15 'Public Sans', sans-serif; letter-spacing: -0.012em; color: var(--db-white); margin: 16px 0 0; max-width: 20ch;">Why is all of this so confusing?</h2>
                <p data-reveal data-delay="140" style="font: 400 17px/1.65 'Public Sans', sans-serif; color: var(--db-on-dark-accent); margin: 18px 0 0; max-width: 60ch; text-wrap: pretty;">Not because the subject is hard. Because the picture is incomplete, the agencies do not share a reporting standard, and the documents were written for the people who already know.</p>

                <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 28px; margin-top: 48px;">
                    <div data-reveal data-delay="200" style="border-left: 3px solid #ff8a7a; padding-left: 22px;">
                        <div style="font: 700 clamp(40px, 4.6vw, 56px)/1 'Roboto Mono', monospace; color: var(--db-white); letter-spacing: -0.02em;">2</div>
                        <div style="font: 700 17px/1.3 'Public Sans', sans-serif; color: var(--db-white); margin-top: 12px;">systems outside the budget, one reported apart</div>
                        <p style="font: 400 14px/1.6 'Public Sans', sans-serif; color: var(--db-on-dark-accent); margin: 8px 0 0; text-wrap: pretty;">Subways and ports are in neither the city's capital plan nor its data. Schools are in the plan, but their projects are reported in a separate system. The picture is fundamentally partial.</p>
                    </div>
                    <div data-reveal data-delay="300" style="border-left: 3px solid #ff8a7a; padding-left: 22px;">
                        <div style="font: 700 clamp(40px, 4.6vw, 56px)/1 'Roboto Mono', monospace; color: var(--db-white); letter-spacing: -0.02em;"><span data-count="7349" data-dec="0">7,349</span></div>
                        <div style="font: 700 17px/1.3 'Public Sans', sans-serif; color: var(--db-white); margin-top: 12px;">projects with no published schedule</div>
                        <p style="font: 400 14px/1.6 'Public Sans', sans-serif; color: var(--db-on-dark-accent); margin: 8px 0 0; text-wrap: pretty;">Well over half of the {{ $csPlanDenom }} projects in the plan. The Comptroller put Dashboard coverage at 46.8% in December 2025 and named housing among the gaps.</p>
                    </div>
                    <div data-reveal data-delay="400" style="border-left: 3px solid #ff8a7a; padding-left: 22px;">
                        <div style="font: 700 clamp(40px, 4.6vw, 56px)/1 'Roboto Mono', monospace; color: var(--db-white); letter-spacing: -0.02em;"><span data-count="1913" data-dec="0">1,913</span></div>
                        <div style="font: 700 17px/1.3 'Public Sans', sans-serif; color: var(--db-white); margin-top: 12px;">budget lines that don't map to projects</div>
                        <p style="font: 400 14px/1.6 'Public Sans', sans-serif; color: var(--db-on-dark-accent); margin: 8px 0 0; text-wrap: pretty;">A line can fund many projects and a project can draw on many lines. Budget lines come in four punctuation styles across four datasets.</p>
                    </div>
                </div>

                <div data-reveal data-delay="520" style="display: flex; flex-wrap: wrap; align-items: baseline; gap: 12px 18px; margin-top: 44px; padding: 20px 24px; border: 1px dashed rgba(255,255,255,.35); border-radius: 8px;">
                    <div style="font: 700 30px/1 'Roboto Mono', monospace; color: #ff8a7a;">259</div>
                    <p style="font: 400 15px/1.6 'Public Sans', sans-serif; color: var(--db-on-dark-accent); margin: 0; max-width: 70ch;">Every one of Housing Preservation and Development's 259 projects with a published schedule in 2023 has none today. The budgets are still there. Any public statement of when the work will happen is gone.</p>
                </div>
                <p data-reveal style="font: 400 13px/1.5 'Public Sans', sans-serif; color: var(--db-text-on-navy-muted); margin: 26px 0 0;">Measured against NYC Open Data, September 2026. Office of the Comptroller, "Flying Blind on Billions" (December 2025).</p>
                </div>
                </div>
                <div data-whole-inner data-cs-col style="width: min(1080px, 86vw); margin: 0 auto; transform-origin: 50% 50%; will-change: transform;">
                    <div data-whole-copy style="opacity: 0; will-change: transform, opacity;">
                        <div style="font: 700 20px/1 'Public Sans', sans-serif; letter-spacing: .06em; text-transform: uppercase; color: #ff8a7a;">Zooming out</div>
                        <h2 style="font: 700 clamp(28px, 3.2vw, 42px)/1.15 'Public Sans', sans-serif; letter-spacing: -0.012em; color: var(--db-white); margin: 12px 0 0; max-width: 20ch;">Want the whole picture?</h2>
                        <p style="font: 400 16px/1.55 'Public Sans', sans-serif; color: var(--db-on-dark-accent); margin: 14px 0 0; max-width: 64ch; text-wrap: pretty;">Then MTA, Port Authority, NYCHA and New York State data need to fit too. It is a long journey, but there is no way to get a transparent city government without walking it.</p>
                    </div>
                    @php
                        // ⚠ Handoff open item 2: the MTA "$68B … 2025–29" figure is to be
                        // confirmed. Transcribed as reviewed; flagged.
                        $csWhole = [
                            ['tl', -40, -24, 'MTA', 'Subways, buses and commuter rail. Its own $68B capital program for 2025–29, with its own project ids.', 'MTA Capital Program Dashboard'],
                            ['tr', 40, -24, 'Port Authority', 'Airports, seaports, PATH, the Hudson crossings. A bi-state agency with its own ten-year capital plan.', 'PANYNJ capital plan'],
                            ['bl', -40, 24, 'NYCHA', "Public housing. City capital plus federal funds, tracked in NYCHA's own project system since 2024.", 'NYCHA Capital Projects Tracker'],
                            ['br', 40, 24, 'New York State', 'School building aid, state roads, DASNY-financed hospitals and CUNY. Budgeted and reported in Albany.', 'NYS Division of the Budget · Open Book'],
                        ];
                    @endphp
                    <div data-whole-grid style="display: grid; grid-template-columns: minmax(0, 1fr) minmax(260px, 340px) minmax(0, 1fr); grid-template-rows: auto auto; grid-template-areas: 'tl c tr' 'bl c br'; gap: 16px; align-items: center; margin-top: 28px;">
                        @foreach ($csWhole as $i => $w)
                        @if ($i === 2)
                        <div data-whole-card style="grid-area: c; background: var(--db-navy-600); border: 1px solid rgba(255,255,255,.28); border-radius: 10px; padding: 22px 24px; opacity: 0; will-change: opacity; z-index: 2;">
                            <div style="font: 700 12px/1 'Public Sans', sans-serif; letter-spacing: .06em; text-transform: uppercase; color: #ff8a7a;">The City's capital program</div>
                            <div style="font: 700 22px/1.2 'Public Sans', sans-serif; color: var(--db-white); margin-top: 10px;">Five stages, four publishers, one partial picture</div>
                            <div style="display: flex; flex-wrap: wrap; gap: 8px 12px; font: 700 10px/1 'Public Sans', sans-serif; letter-spacing: .05em; text-transform: uppercase; margin-top: 14px;">@foreach (['01 Strategy', '02 Budget', '03 Commitments', '04 Projects', '05 Spending'] as $k => $s)@php $sc = $k < 4 ? 'var(--db-brand)' : 'var(--db-on-dark-accent)'; @endphp<span style="display: inline-flex; align-items: center; gap: 6px; color: {{ $sc }};"><span style="width: 7px; height: 7px; border-radius: 999px; background: {{ $sc }};"></span>{{ $s }}</span>@endforeach</div>
                            <div style="font: 400 12px/1.5 'Roboto Mono', monospace; color: var(--db-on-dark-accent); margin-top: 14px;">{{ $csCardLine }}</div>
                        </div>
                        @endif
                        <div data-whole-box data-dx="{{ $w[1] }}" data-dy="{{ $w[2] }}" style="grid-area: {{ $w[0] }}; background: var(--db-white); border: 1px solid var(--db-gray-300); border-radius: 8px; padding: 14px 16px; opacity: 0; will-change: transform, opacity;">
                            <div style="font: 700 17px/1.2 'Public Sans', sans-serif; color: var(--db-primary);">{{ $w[3] }}</div>
                            <p style="font: 400 13px/1.45 'Public Sans', sans-serif; color: var(--db-gray-700); margin: 6px 0 0; text-wrap: pretty;">{{ $w[4] }}</p>
                            <div style="display: inline-flex; font: 400 11px/1 'Roboto Mono', monospace; color: var(--db-primary); background: var(--db-navy-050); border-radius: 4px; padding: 4px 7px; margin-top: 8px;">{{ $w[5] }}</div>
                        </div>
                        @endforeach
                    </div>
                </div>
            </div>
        </section>

        {{-- ============ BEAT 10 — Why it matters — white ============ --}}
        <section data-beat="9" data-cs-beat data-screen-label="10 Why it matters" style="min-height: 100vh; display: flex; align-items: center; background: var(--db-white); padding: 110px 0;">
            <div data-cs-col style="width: min(1080px, 86vw); margin: 0 auto;">
                <div data-reveal style="font: 700 20px/1 'Public Sans', sans-serif; letter-spacing: .06em; text-transform: uppercase; color: var(--db-brand);">Why it matters</div>
                <h2 data-reveal data-delay="80" style="font: 700 clamp(30px, 3.6vw, 48px)/1.15 'Public Sans', sans-serif; letter-spacing: -0.012em; color: var(--db-primary); margin: 16px 0 0; max-width: 22ch;">A city that cannot see its capital program cannot allocate it strategically.</h2>
                <p data-reveal data-delay="140" style="font: 400 17px/1.65 'Public Sans', sans-serif; color: var(--db-gray-700); margin: 18px 0 0; max-width: 62ch; text-wrap: pretty;">Every year the Council votes billions into budget lines without a reliable way to ask which projects those lines fund, which are stalled, which are quietly finished and which hold money they cannot spend. Money cannot move from a failing project to a ready one if no one can see both at once. And the cost of choosing badly is higher here than anywhere: of 99 cities surveyed in 2025, New York ranked first for construction cost, more than double the typical city.</p>

                {{-- The 99 city ticks and the hover tooltip are drawn by the JS from
                     its CITIES table (one per city, New York in orange). --}}
                <div data-reveal data-delay="200" data-cs-cities-wrap style="margin-top: 44px; position: relative;">
                    <div data-cs-tip hidden style="position: absolute; top: 46%; pointer-events: none; white-space: nowrap; padding: 0 8px;">
                        <div data-cs-tip-name style="font: 700 14px/1.2 'Public Sans', sans-serif; color: var(--db-primary);"></div>
                        <div data-cs-tip-detail style="font: 400 13px/1.4 'Roboto Mono', monospace; color: var(--db-gray-700);"></div>
                    </div>
                    @php
                        // Bell curve (mean $2,800, SD $1,277) sampled every 7.33 units
                        // on x = 40 + v/6000·880, y = 160 − 104·exp(−½z²); the handoff's
                        // path, regenerated here rather than pasted as 120 pairs.
                        $csCurve = function ($x0, $x1, $n, $base, $amp, $mean, $sd, $vmax) {
                            $pts = [];
                            for ($i = 0; $i <= $n; $i++) {
                                $x = $x0 + ($x1 - $x0) * $i / $n;
                                $v = ($x - $x0) / ($x1 - $x0) * $vmax;
                                $z = ($v - $mean) / $sd;
                                $pts[] = number_format($x, 1, '.', '') . ' ' . number_format($base - $amp * exp(-0.5 * $z * $z), 1, '.', '');
                            }
                            return 'M' . implode(' L', $pts);
                        };
                        $csCurveD = $csCurve(40, 920, 120, 160, 104, 2800, 1277, 6000);
                        $csCurveM = $csCurve(12, 348, 120, 170, 100, 2800, 1277, 6000);
                    @endphp
                    <svg data-d-only data-cs-cities-svg viewBox="0 0 1000 200" style="width: 100%; height: auto; overflow: visible; display: block; cursor: crosshair; touch-action: none;">
                        <rect x="263.4" y="44" width="374.6" height="118" fill="var(--db-navy-050)"></rect>
                        <text x="450.7" y="32" text-anchor="middle" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-gray-600);">two-thirds of cities fall between $1,500 and $4,000</text>
                        <path data-reveal data-delay="300" d="{{ $csCurveD }} L920.0 160 L40.0 160 Z" fill="var(--db-primary)" fill-opacity="0.07"></path>
                        <path data-draw data-delay="400" d="{{ $csCurveD }}" fill="none" stroke="var(--db-primary)" stroke-width="1.5" stroke-opacity="0.5"></path>
                        <line data-draw data-delay="600" x1="450.7" y1="44" x2="450.7" y2="172" stroke="var(--db-primary)" stroke-width="1.5" stroke-dasharray="5 5"></line>
                        <text x="458.7" y="188" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-primary);">mean $2,800</text>
                        <line data-draw data-delay="100" x1="40" y1="162" x2="920" y2="162" stroke="var(--db-gray-500)" stroke-width="1"></line>
                        <g data-cs-ticks></g>
                        <text x="40" y="188" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-gray-600);">$0</text>
                        <text x="333.3" y="188" text-anchor="middle" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-gray-600);">$2,000</text>
                        <text x="626.7" y="188" text-anchor="middle" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-gray-600);">$4,000</text>
                        <text x="920" y="188" text-anchor="end" style="font: 400 12px 'Roboto Mono', monospace; fill: var(--db-gray-600);">$6,000 per m²</text>
                        <line data-cs-guide x1="0" y1="0" x2="0" y2="118" stroke="var(--db-primary)" stroke-width="1.25" style="display: none;"></line>
                        <text data-reveal data-delay="900" x="882.5" y="26" text-anchor="end" style="font: 700 22px 'Roboto Mono', monospace; fill: var(--db-brand); letter-spacing: -0.01em;">$5,744</text>
                        <text data-reveal data-delay="900" x="882.5" y="46" text-anchor="end" style="font: 700 13px 'Public Sans', sans-serif; fill: var(--db-primary);">New York · 2.3 SD above the mean</text>
                    </svg>
                    <svg data-m-only data-cs-cities-svg-m viewBox="0 0 360 220" style="width: 100%; height: auto; overflow: visible; cursor: crosshair; touch-action: none;">
                        <rect x="97.3" y="44" width="143" height="126" fill="var(--db-navy-050)"></rect>
                        <text x="168.8" y="20" text-anchor="middle" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-gray-600);">two-thirds of cities fall</text>
                        <text x="168.8" y="34" text-anchor="middle" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-gray-600);">between $1,500 and $4,000</text>
                        <path d="{{ $csCurveM }} L348.0 170 L12.0 170 Z" fill="var(--db-primary)" fill-opacity="0.07"></path>
                        <path data-draw data-delay="400" d="{{ $csCurveM }}" fill="none" stroke="var(--db-primary)" stroke-width="1.5" stroke-opacity="0.5"></path>
                        <line x1="168.8" y1="44" x2="168.8" y2="180" stroke="var(--db-primary)" stroke-width="1.5" stroke-dasharray="5 5"></line>
                        <line x1="12" y1="170" x2="348" y2="170" stroke="var(--db-gray-500)" stroke-width="1"></line>
                        <g data-cs-ticks-m></g>
                        <text x="12" y="194" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-gray-600);">$0</text>
                        <text x="124" y="194" text-anchor="middle" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-gray-600);">$2,000</text>
                        <text x="236" y="194" text-anchor="middle" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-gray-600);">$4,000</text>
                        <text x="348" y="194" text-anchor="end" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-gray-600);">$6,000/m²</text>
                        <text x="174" y="212" style="font: 400 11px 'Roboto Mono', monospace; fill: var(--db-primary);">mean $2,800</text>
                        <line data-cs-guide-m x1="0" y1="0" x2="0" y2="100" stroke="var(--db-primary)" stroke-width="2" style="display: none;"></line>
                        <text data-reveal data-delay="900" x="350" y="60" text-anchor="end" style="font: 700 18px 'Roboto Mono', monospace; fill: var(--db-brand);">$5,744</text>
                        <text data-reveal data-delay="900" x="350" y="76" text-anchor="end" style="font: 700 12px 'Public Sans', sans-serif; fill: var(--db-primary);">New York</text>
                        <text data-reveal data-delay="900" x="350" y="90" text-anchor="end" style="font: 400 12px 'Public Sans', sans-serif; fill: var(--db-gray-700);">2.3 SD above the mean</text>
                    </svg>
                </div>
                <p data-reveal data-cs-clamp="1" style="font: 400 13px/1.5 'Public Sans', sans-serif; color: var(--db-gray-600); margin: 26px 0 0;">Each tick is one of 99 cities. Hover to see the city and its cost. Average construction cost per square metre, Q1 2025, US dollars. Source: Turner &amp; Townsend, Global construction market intelligence 2025 (costs derived from the report's location index, London = $5,385); Citizens Budget Commission, "Why it costs so much to build in New York City" (2025).</p>
            </div>
        </section>

        {{-- ============ BEAT 11 — What Databook does — var(--db-navy-050) ============ --}}
        <section data-beat="10" data-cs-beat data-screen-label="11 What Databook does" style="min-height: 100vh; display: flex; align-items: center; background: var(--db-navy-050); padding: 110px 0 90px;">
            <div data-cs-col style="width: min(1080px, 86vw); margin: 0 auto;">
                <div data-reveal style="font: 700 20px/1 'Public Sans', sans-serif; letter-spacing: .06em; text-transform: uppercase; color: var(--db-brand);">What Databook does about it</div>
                <h2 data-reveal data-delay="80" style="font: 700 clamp(30px, 3.6vw, 48px)/1.15 'Public Sans', sans-serif; letter-spacing: -0.012em; color: var(--db-primary); margin: 16px 0 0; max-width: 20ch;">The joins get done here, so nobody has to do them again.</h2>
                <p data-reveal data-delay="140" style="font: 400 17px/1.65 'Public Sans', sans-serif; color: var(--db-gray-700); margin: 18px 0 0; max-width: 62ch; text-wrap: pretty;">When the city's own documentation is obscure and budget lines don't correspond, anybody can be misdirected. We believe being anti-obscurantist is the most comprehensive direction to combatting misdirection, and Databook is our best shot at it.</p>

                <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 18px; margin-top: 44px;">
                    <div data-reveal data-delay="220" style="background: var(--db-gray-050); border: 1px solid var(--db-gray-300); border-radius: 8px; padding: 22px;">
                        <i class="bi bi-diagram-3" style="font-size: 22px; color: var(--db-primary);"></i>
                        <div style="font: 700 18px/1.25 'Public Sans', sans-serif; color: var(--db-primary); margin-top: 12px;">One spine, one key</div>
                        <p style="font: 400 14px/1.55 'Public Sans', sans-serif; color: var(--db-gray-700); margin: 8px 0 0; text-wrap: pretty;">{!! $csSpineLine !!}</p>
                    </div>
                    <div data-reveal data-delay="320" style="background: var(--db-gray-050); border: 1px solid var(--db-gray-300); border-radius: 8px; padding: 22px;">
                        <i class="bi bi-calendar-event" style="font-size: 22px; color: var(--db-primary);"></i>
                        <div style="font: 700 18px/1.25 'Public Sans', sans-serif; color: var(--db-primary); margin-top: 12px;">Every figure carries its vintage</div>
                        <p style="font: 400 14px/1.55 'Public Sans', sans-serif; color: var(--db-gray-700); margin: 8px 0 0; text-wrap: pretty;">Which plan version, which reporting period. A capital number without its date is the failure this section was rebuilt to end.</p>
                    </div>
                    <div data-reveal data-delay="420" style="background: var(--db-gray-050); border: 1px solid var(--db-gray-300); border-radius: 8px; padding: 22px;">
                        <i class="bi bi-exclamation-circle" style="font-size: 22px; color: var(--db-brand);"></i>
                        <div style="font: 700 18px/1.25 'Public Sans', sans-serif; color: var(--db-primary); margin-top: 12px;">Absence is stated, never hidden</div>
                        <p style="font: 400 14px/1.55 'Public Sans', sans-serif; color: var(--db-gray-700); margin: 8px 0 0; text-wrap: pretty;">A project with no schedule says "no published schedule". A map says how many projects it could place. Empty means the City published nothing, and says so.</p>
                    </div>
                </div>

                {{-- Hands off to the Overview tiles directly below this partial. --}}
                <div data-reveal data-delay="520" style="display: flex; align-items: center; gap: 12px; margin-top: 48px; font: 600 15px/1 'Public Sans', sans-serif; color: var(--db-link);">
                    <i class="bi bi-arrow-down" style="font-size: 17px;"></i>
                    <span>The figures, as the City publishes them today</span>
                </div>
            </div>
        </section>

    </div>
</div>
