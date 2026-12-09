"""Titles as cards (docs/AI-HELPERS-PLAN.md §6, H0):

- POST /get/titles/by-work {q, min_pay?, has_postings?, limit?}
                                                       titles whose name or specification matches
                                                       the words of a description, as cards, best
                                                       first; no model (the plain search the job
                                                       finder falls back to, and its card shape).
                                                       A POST BODY: a reader's description and pay
                                                       floor never sit in a URL, so never in a log
- GET /get/titles/cards?codes=10251,40510              cards for given codes, in that order

Every figure is modules/titlecards' (the title rollups and the spec), never computed here.
⚠ Included BEFORE main.py's /get/titles/{id}, which would take "by-work" as a title code.
An internal failure is a 503 no-store, never a cacheable empty list (CLAUDE.md).
"""
from __future__ import annotations

import logging
import os
import sys
from typing import Optional

import asyncpg
from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from fastapi.responses import JSONResponse

from postgrex import PostgresModelAsync
from modules.errfmt import exc_str

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modules"))
try:
    import titlecards as tc
except ImportError:                                     # pragma: no cover
    from modules import titlecards as tc

logger = logging.getLogger("routers.title_cards")
router = APIRouter(tags=["Titles"])
UNAVAILABLE = {"detail": "title search is unavailable"}


def _unavailable():
    return JSONResponse(status_code=503, content=UNAVAILABLE, headers={"Cache-Control": "no-store"})


class ByWorkIn(BaseModel):
    q: str = Field("", max_length=tc.QUERY_CHARS)
    min_pay: Optional[int] = Field(None, ge=0, le=1_000_000)
    has_postings: bool = False
    limit: int = Field(8, ge=1, le=tc.MAX_CARDS)


@router.post("/get/titles/by-work", summary="Titles whose name or specification matches a description of the work")
async def by_work(body: ByWorkIn):
    q, min_pay, has_postings, limit = body.q, body.min_pay, body.has_postings, body.limit
    ws = tc.words(q)
    if not ws:
        return {"available": True, "words": [], "cards": [],
                "note": "Describe the work in a few words, such as \"accounting\" or \"working with children\"."}
    sql, params = tc.by_work_sql(ws, min_pay=min_pay, has_postings=has_postings, limit=limit)
    try:
        rows = await PostgresModelAsync.select_safe(sql, params)
    except asyncpg.exceptions.UndefinedTableError:
        return {"available": False, "words": ws, "cards": []}
    except Exception as e:                              # noqa: BLE001
        logger.error("[title cards] by-work: %s", exc_str(e))
        return _unavailable()
    return {"available": True, "words": ws, "cards": [tc.card(r) for r in rows]}


@router.get("/get/titles/cards", summary="Title cards for given codes, in that order")
async def cards(codes: str = Query(..., max_length=200)):
    wanted = [c for c in (tc.clean_code(x) for x in codes.split(",")) if c][:tc.MAX_CARDS]
    if not wanted:
        return {"available": True, "cards": []}
    try:
        rows = await PostgresModelAsync.select_safe(tc.CARDS_SQL, [list(dict.fromkeys(wanted))])
    except asyncpg.exceptions.UndefinedTableError:
        return {"available": False, "cards": []}
    except Exception as e:                              # noqa: BLE001
        logger.error("[title cards] cards: %s", exc_str(e))
        return _unavailable()
    return {"available": True, "cards": tc.ordered(rows, wanted)}
