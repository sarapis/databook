"""The Data Health page's two buttons, for a signed-in ADMIN (2026-10-02).

/about/data offers "check all datasets" and a per-dataset "check now". Both used
to POST through the app's /api/{path} proxy, which is GET-only (405), and their
targets, /pipeline/check and /pipeline/check/{table}, have needed the machine key
(X-API-Key) since #549. The app does not hold that key, and should not: it would
also open /import-csv and every other machine-key write.

So these routes take what the app DOES send for workspace actions: its own
service credential plus the signed-in person's token, verified here
(org_admin.gate), and that person must hold `admin`. Unlike the other workspace
routes there is NO legacy path: a request without a person is refused, because
nobody without a grant ever had these buttons.

The work itself is data_pipeline.start_full_check / start_single_check, the same
code the machine-key routes run, including the 409 while a run would collide.
"""
from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException, Request

from routers import data_pipeline
from routers.org_admin import gate

router = APIRouter(prefix="/admin/pipeline", tags=["Data pipeline (admin)"])

ROLE = "admin"

# Postgres identifiers as the registry spells them; nothing else reaches a query.
TABLE = re.compile(r"^[a-z][a-z0-9_]{0,62}$")


async def _admin(request: Request):
    """The signed-in admin, or 400/401/403. Never the query-string key (it lands
    in uvicorn's access log), and never the legacy no-person path."""
    if "api_key" in request.query_params:
        raise HTTPException(400, "send the machine key in the X-API-Key header, never in the query string")
    _, person = await gate(request, ROLE)
    if person is None:
        raise HTTPException(403, "a signed-in admin is required")
    return person


@router.post("/check", summary="Start a full data check (signed-in admin)")
async def admin_full_check(request: Request):
    person = await _admin(request)
    print(f"[pipeline-admin] full data check requested by {person.actor}", flush=True)
    return data_pipeline.start_full_check()


@router.post("/check/{table_name}", summary="Check one dataset now (signed-in admin)")
async def admin_single_check(table_name: str, request: Request):
    person = await _admin(request)
    if not TABLE.match(table_name):
        raise HTTPException(422, "not a table name")
    print(f"[pipeline-admin] check of {table_name} requested by {person.actor}", flush=True)
    return await data_pipeline.start_single_check(table_name)
