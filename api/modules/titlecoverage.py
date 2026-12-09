"""How few titles hold how much of the workforce: the Civil Service Reform Titles page's
coverage curve (an agency user's suggestion, 2026-11-14: "how many of the most populous
titles would cover 25% of the city's workforce? 50%? 75%? 90%?").

Input: title_summary rows (build_title_rollups, the ONE owner of each title's count),
each {"salaried": int|None, "in_titles_dataset": bool}. Salaried staff, as everywhere on
the title pages: people on the newest Civil List paid an annual rate.

Two bases, both stated on the page:
  - listed: titles in the City's titles dataset (the explorer's default, `listed=1`);
  - all:    every code, the Transit Authority's, CUNY's and DOE's own included.

Dependency-free so tests load it by path (conftest mocks `modules`).
"""
from __future__ import annotations

SHARES = (25, 50, 75, 90)


def _basis(counts: list[int]) -> dict:
    counts = sorted((c for c in counts if c and c > 0), reverse=True)
    total = sum(counts)
    out = {"titles": len(counts), "staff": total, "thresholds": {}, "curve": []}
    if not total:
        return out
    run, keep, k = 0, set(), 1
    while k <= len(counts):                      # ~log-spaced points, so a few hundred titles stay light
        keep.add(k)
        k = k + 1 if k < 20 else int(k * 1.15) + 1
    keep.add(len(counts))
    for i, c in enumerate(counts, 1):
        run += c
        pct = run * 100 / total
        for s in SHARES:
            if str(s) not in out["thresholds"] and pct >= s:
                out["thresholds"][str(s)] = i
                keep.add(i)
        if i in keep:
            out["curve"].append([i, round(pct, 2)])
    return out


def coverage(rows) -> dict:
    """{"listed": basis, "all": basis}; each basis: titles (with salaried staff), staff
    (their total), thresholds {"25": n, ...} (the fewest titles that reach the share),
    curve [[titles, cumulative %], ...] largest first."""
    rows = list(rows or [])
    return {
        "listed": _basis([r.get("salaried") or 0 for r in rows if r.get("in_titles_dataset")]),
        "all": _basis([r.get("salaried") or 0 for r in rows]),
    }
