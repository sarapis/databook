"""What a reader weighing an exam wants beside it (an agency user's report on /jobs-exams,
2026-11-14): when the title's exam was LAST OFFERED, how big its current eligible LIST is,
and how many BUDGETED POSITIONS the title has.

Every figure is title_summary's (build_title_rollups, the one owner of each title figure),
keyed by the window's title code, so /jobs-exams agrees with the title pages:
  - last_offered: the latest application window of the same title that CLOSED before this
    window OPENED, from this schedule's own windows and the rollup's last_exam_close
    (which also reaches windows known only through a list's exam number). ⚠ DCAS's schedule
    misses fiscal 2025's exams and most of fiscal 2021's, so an earlier offering can exist
    that neither source holds: None means "none on record", never "never offered".
  - list_names, lists: names on the title's ACTIVE eligible lists, and how many lists.
  - positions: full-time budgeted positions in the newest Position Schedule.
A window with no title code gets no context. Dependency-free so tests load it by path.
"""
from __future__ import annotations

SQL = ("SELECT title_code, last_exam_close, lists, list_eligibles, positions "
       "FROM title_summary")


def _day(v) -> str | None:
    s = str(v or "")[:10]
    return s if len(s) == 10 else None


def _code(v) -> str:
    v = str(v or "").strip()
    return v.zfill(5) if v else ""


# The schedule's statuses for an exam never given (build_title_rollups.NOT_GIVEN), compared case-folded.
NOT_GIVEN = ("postponed", "canceled", "cancelled")


def _given(w: dict) -> bool:
    return (w.get("open_competitive_promotion") or "").strip().lower() not in NOT_GIVEN


def attach(windows: list[dict], summary: list[dict]) -> list[dict]:
    """Each window gains `title_context` ({last_offered, lists, list_names, positions}) or None."""
    by = {_code(r.get("title_code")): r for r in summary or []}
    closes: dict[str, list[str]] = {}
    for w in windows:
        code, close = _code(w.get("title_code")), _day(w.get("application_period_end_date"))
        # A canceled or postponed exam was never given, so it is never the one "last offered"
        # (build_title_rollups.NOT_GIVEN, as last_exam_close; review 2026-11-20 L22).
        if code and close and _given(w):
            closes.setdefault(code, []).append(close)
    for w in windows:
        code = _code(w.get("title_code"))
        s = by.get(code) if code else None
        if s is None:
            w["title_context"] = None
            continue
        opened = _day(w.get("application_period_start")) or _day(w.get("application_period_end_date"))
        earlier = [c for c in closes.get(code, []) + [_day(s.get("last_exam_close"))]
                   if c and opened and c < opened]
        w["title_context"] = {
            "last_offered": max(earlier) if earlier else None,
            "lists": s.get("lists") or 0,
            "list_names": s.get("list_eligibles") or 0,
            "positions": s.get("positions") or 0,
        }
    return windows
