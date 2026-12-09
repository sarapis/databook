"""Payroll by title: GET /get/titles/{code}/payroll[?org=] (WHERE-I-WORK-PLAN §6 step 4).

For the NEWEST payroll fiscal year (NYC Open Data k397-673e): the people paid in the title,
the median annual base salary (`per Annum` rows), Regular Gross Paid, Total OT Paid, Total
Other Pay and their sum, City-wide or at one org, with `as_of` and the share of the title's
Civil List people the crosswalk covers. Read from `payroll_title_pay`, which
build_payroll_title_crosswalk.py builds from CONFIRMED crosswalk rows only: payroll has no title
code, and a string the rules cannot place (modules/payrolltitles) is held for review, never
counted under a code. So:

- no confirmed mapping       -> `available: false`, reason "no confirmed payroll title",
                                with `in_review` (how many cases name this code as candidate);
- fewer than MIN_CELL people -> `available: false`, no figures and no count (the pay spread's
                                minimum cell, WHERE-I-WORK-PLAN §9 Q4);
- tables not built yet       -> `available: false`, reason "not built";
- any other failure          -> 503 `no-store`, never a cacheable "no data" (CLAUDE.md).

⚠ Declared in a router included BEFORE main.py's /get/titles/{id}/{tbl}, which would take
"payroll" as a table name and answer 404 "Unknown table".
"""
from __future__ import annotations

import logging
import os
import sys
from typing import Optional

import asyncpg
from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from postgrex import PostgresModelAsync
from modules.errfmt import exc_str

# The real module in both worlds (conftest replaces `modules` with a MagicMock): review.py's idiom.
sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modules"))
try:
    import payrolltitles as pt
except ImportError:                                     # pragma: no cover
    from modules import payrolltitles as pt

logger = logging.getLogger("routers.title_payroll")
router = APIRouter(tags=["Titles"])


def _title_code(id: str) -> str:
    """main._title_code: 5 characters, leading zeros kept, as the City's tables store it."""
    return (id or "").strip().upper().rjust(5, "0")


@router.get("/get/titles/{id}/payroll")
async def get_title_payroll(id: str, org: Optional[int] = Query(None, ge=1)):
    code = _title_code(id)
    org_s = str(org) if org is not None else None
    base = {"title_code": code, **({"org_id": org_s} if org_s is not None else {})}
    try:
        rows = await PostgresModelAsync.select_safe(pt.pay_row_sql(), [code, org_s])
        review = await PostgresModelAsync.select_safe(pt.in_review_sql(), [code, org_s])
    except asyncpg.exceptions.UndefinedTableError:
        return {"available": False, "reason": "not built", **base}
    except Exception as e:                              # noqa: BLE001
        logger.error("[title payroll] %s: %s", code, exc_str(e))
        return JSONResponse(status_code=503, content={"detail": "payroll by title is unavailable"},
                            headers={"Cache-Control": "no-store"})
    n = (review[0].get("n") if review else 0) or 0
    return pt.figures(rows[0] if rows else None, title_code=code, org_id=org_s, in_review=n)
