"""A title's pay spread in bands: City-wide, or at ONE agency with the minimum cell rule.

`/get/titles/{code}/pay-spread` reads the newest Civil List year's yearly rates (the rollup's
`_rate` and `SALARIED_MIN`, build_title_rollups) and hands them here. City-wide, the answer is
twelve equal-width bands, as it has been since the title page redesign (2026-10-26).

⚠⚠ AT ONE AGENCY (`?org=`, WHERE-I-WORK-PLAN §3.1 and §9 Q4, the owner's recommendation taken
2026-12-02): a title at one agency can be a handful of people, and a band of two at an agency is
two named people's pay on a public page. So:
- fewer than MIN_CELL (10) salaried people: no figures at all, only `available: false` and the
  reason. Never the count either: "7 people" is itself the small cell.
- otherwise adjacent bands are merged until none holds 1 to SMALL_BAND - 1 (4) people; a band of
  0 stays (the gap between Police Officer's two humps is the finding, §3.1). LL18 publishes
  groups under 5 as "<5"; this is the same line.
- any other count of 1-4 (people at the top rate) and any summary of fewer than 10 hourly or
  daily people is withheld the same way.
Dependency-free: tests load it by path (test_pay_spread_at_agency.py).
"""
from __future__ import annotations

BANDS = 12
MIN_CELL = 10
SMALL_BAND = 5
REASON = "fewer than 10 people"


def summary(xs: list[float]) -> dict:
    """count, min, max and median of SORTED rates ({'count': 0} for none)."""
    return {'count': len(xs), 'min': xs[0], 'max': xs[-1], 'median': xs[len(xs) // 2]} if xs else {'count': 0}


def bands(yearly: list[float], n: int = BANDS) -> list[dict]:
    """SORTED yearly rates in `n` equal-width bands from the lowest to the highest rate."""
    if not yearly:
        return []
    lo, hi = yearly[0], yearly[-1]
    width = (hi - lo) / n or 1
    counts = [0] * n
    for r in yearly:
        counts[min(n - 1, int((r - lo) / width))] += 1
    return [{'from': round(lo + i * width), 'to': round(lo + (i + 1) * width), 'people': c}
            for i, c in enumerate(counts)]


def merge_small(bands_in: list[dict], floor: int = SMALL_BAND) -> list[dict]:
    """Merge adjacent bands until no band holds 1..floor-1 people. Returns NEW dicts.

    The smallest offending band goes first (leftmost on a tie) and joins its NEAREST non-empty
    neighbour, taking the empty bands between them along (they become part of its range). When
    both neighbours are as near, it joins the smaller, so the large humps keep their own edges;
    on a full tie, the left. Empty bands away from a merge stay, so a gap stays visible. Ends
    when every band is 0 or >= floor, or when one band is left (a total under `floor`; the
    caller's MIN_CELL rule means it never returns that)."""
    out = [dict(b) for b in bands_in]
    while len(out) > 1:
        small = [i for i, b in enumerate(out) if 0 < b['people'] < floor]
        if not small:
            break
        i = min(small, key=lambda k: (out[k]['people'], k))
        left = next((j for j in range(i - 1, -1, -1) if out[j]['people'] > 0), None)
        right = next((j for j in range(i + 1, len(out)) if out[j]['people'] > 0), None)
        if left is None and right is None:
            # The only people anywhere: fold everything into one band.
            lo, hi = 0, len(out) - 1
        elif right is None or (left is not None and (
                (i - left, out[left]['people']) <= (right - i, out[right]['people']))):
            lo, hi = left, i
        else:
            lo, hi = i, right
        part = out[lo:hi + 1]
        out[lo:hi + 1] = [{'from': part[0]['from'], 'to': part[-1]['to'],
                           'people': sum(b['people'] for b in part)}]
    return out


def withheld(n: int | None, floor: int = SMALL_BAND):
    """A count as shown at one agency: None when it is 1..floor-1."""
    return None if n is not None and 0 < n < floor else n


def at_agency(yearly: list[float], other: list[float], people: int) -> dict:
    """The agency answer's figures from SORTED yearly and other rates, or the refusal.

    Returns {'available': False, 'reason': REASON} under MIN_CELL salaried people; else the
    City-wide shape (people, yearly, other, bands) with small cells withheld and `merged` set
    when bands were joined."""
    if len(yearly) < MIN_CELL:
        return {'available': False, 'reason': REASON}
    raw = bands(yearly)
    merged = merge_small(raw)
    y = summary(yearly)
    y['at_max'] = withheld(sum(1 for r in yearly if r == yearly[-1]))
    if 0 < len(other) < MIN_CELL:
        # A median of three hourly people is three people's pay; and with `people` and the
        # yearly count both shown, the hidden count would be one subtraction away.
        o, shown_people = {'count': None, 'withheld': REASON}, None
    else:
        o, shown_people = summary(other), people
    return {'available': True, 'people': shown_people, 'yearly': y, 'other': o,
            'bands': merged, 'merged': len(merged) < len(raw)}
