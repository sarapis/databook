"""Bounded integer route parameters, so an id Postgres cannot hold is a 422.

⚠ WHY THIS EXISTS (Sentry DATABOOK-API-3F, 2026-10-02): a crawler asked for
`/get/orgs/profile/2800000000`. FastAPI accepted it (Python ints are unbounded),
the route passed it to asyncpg as $1 against `wegov_orgs.id integer`, and asyncpg
refused to ENCODE it ("value out of int32 range") — a client-side
`asyncpg.exceptions._base.DataError` that became a 500 and an ERROR event. No
row can have that id, so the request is the caller's mistake, not ours.

The guard sits at the route's edge, not in postgrex: `select_safe` cannot tell
whether "no rows" is the right answer (the same parameter can be a LIMIT, an
`<>` or an UPDATE target), and turning every encode error into an empty result
would hide a real bug — a str sent to an int column — as silently as it hides a
crawler. A declared bound is also visible in the OpenAPI schema.

Use these for any id that reaches a Postgres column; `test_int_id_range.py`
fails a route that takes an `id`/`*_id` int without an upper bound.
"""
from __future__ import annotations

from typing import Annotated

from fastapi import Path, Query

INT4_MAX = 2_147_483_647            # Postgres `integer` / `serial`
INT8_MAX = 9_223_372_036_854_775_807  # Postgres `bigint` / `bigserial`

# Ids are >= 1: serials start at 1 and wegov_orgs ids are positive.
Int4Id = Annotated[int, Path(ge=1, le=INT4_MAX)]
Int8Id = Annotated[int, Path(ge=1, le=INT8_MAX)]
