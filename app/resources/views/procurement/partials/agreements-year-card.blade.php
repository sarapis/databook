{{-- The Agreements band's "Registered amount running in each year" card, in ONE place:
     below the band on the city pages, beside the headroom list on the agency
     tab. ⚠ An @include renders in its own scope: pass `ab` and `fmtM`. --}}
            <div class="db-chart-card {{ $cardClass ?? 'mb-3' }}">
                <div class="db-chart-head">
                    <span class="db-chart-title">Registered amount running in each year</span>
                </div>
                <div class="db-chart-body" style="height: 300px;"><canvas id="ovAgrYearChart"></canvas></div>
                {{-- ⚠⚠ THESE BARS DO NOT SUM TO THE TOTAL, AND THE NOTE SAYS SO.
                     An agreement counts in EVERY year of its term, so the series
                     adds to far more than the $3.2B of ceiling that exists —
                     adding them answers no question. It is "how much headroom was
                     live that year", not "how much was signed".
                     ⚠⚠ AND THERE IS NO SPEND SERIES BESIDE IT BECAUSE THERE IS
                     NONE TO DRAW. Measured against the spending lake itself:
                     ZERO of the 182 agreements carry a payment under their own
                     contract id (a positive control of 8 ordinary contracts was
                     found by the identical query, so the probe works). Checkbook
                     publishes one cumulative figure per contract with no year
                     dimension. Drawdowns are filed under the purchase orders
                     agencies raise, which carry their own ids.
                     ⚠ "With a Checkbook figure" is `tracked` (any figure, $0 included),
                     never `drawn` (a payment above $0): the story names both, and
                     this note once printed `drawn` under the other's words (2026-10-13). --}}
                <p class="ds-chart-note">
                    Registered amounts live in each year. An agreement counts in every year of its term, so
                    <strong>these bars are not added together</strong> and do not sum to the
                    {{ $fmtM($ab['ceiling'] ?? 0) }} on the books. There is no spending line: no
                    agreement has payments by year under its own contract id, and the
                    {{ number_format($ab['tracked'] ?? 0) }} with a Checkbook figure give only a lifetime total.
                </p>
            </div>
