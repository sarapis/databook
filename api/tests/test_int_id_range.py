"""An id Postgres cannot hold is a 422 at the route's edge, never a database error.

⚠ Sentry DATABOOK-API-3F (2026-10-02 03:12 UTC): a crawler's
`GET /get/orgs/profile/2800000000` reached asyncpg as $1 against
`wegov_orgs.id integer`; asyncpg could not encode it ("value out of int32
range"), the route 500'd and Sentry logged an ERROR. Every route that takes an
id and hands it to Postgres now declares the column's range (modules/pgint.py),
so FastAPI answers 422 before the handler — and so before any query — runs.

Each test below patches EVERYTHING the guarded handlers would touch first (the
selects, the review connection, the auth gates) and asserts none of it was
called: a 422 that came from inside the handler would still have hit the DB.
"""
import os
import sys
from contextlib import ExitStack
from unittest.mock import AsyncMock, patch

import annotated_types
import pytest
from fastapi.routing import APIRoute

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from main import app  # noqa: E402
import main  # noqa: E402
from modules.pgint import INT4_MAX, INT8_MAX  # noqa: E402
from postgrex import PostgresModelAsync  # noqa: E402  (conftest's shared mock)
from routers import org_admin, review, web_estate_security  # noqa: E402

TOO_BIG = 2_800_000_000          # the crawler's id: > INT4_MAX
NEGATIVE = -5

# (method, path template, the column the id reaches)
INT4_ROUTES = [
    ("get", "/get/orgs/profile/{}", "wegov_orgs.id integer"),
    ("get", "/oce/org/vendor-activity?org_id={}", "org_vendor_crosswalk.org_id integer"),
    ("get", "/oce/digital-reform/agency/{}/web-estate", "web_estate_host.org_id integer"),
    ("get", "/restricted/web-estate/agency/{}", "web_estate_host.org_id integer"),
    ("get", "/admin/orgs/{}", "wegov_orgs.id integer"),
    ("patch", "/admin/orgs/{}", "wegov_orgs.id integer"),
    ("post", "/admin/orgs/{}/retire", "wegov_orgs.id integer"),
    ("post", "/admin/orgs/{}/unretire", "wegov_orgs.id integer"),
    ("delete", "/admin/orgs/{}", "(answers 405; bounded for uniformity)"),
    ("post", "/pipeline/unmapped/{}/resolve", "unmapped_entities.id serial"),
]
INT8_ROUTES = [
    ("post", "/review/queues/q/links/{}/delete", "review_link.id bigserial"),
    ("post", "/review/queues/q/links/{}/source", "review_link.id bigserial"),
]


class _NoDB:
    """Patch every first touch of a guarded handler; record whether any ran."""

    def __enter__(self):
        self._stack = ExitStack()
        self.mocks = {
            "main.select": self._stack.enter_context(
                patch.object(main, "select", new_callable=AsyncMock, return_value={"rows": []})),
            "select_safe": self._stack.enter_context(
                patch.object(PostgresModelAsync, "select_safe", new_callable=AsyncMock, return_value=[])),
            "execute": self._stack.enter_context(
                patch.object(PostgresModelAsync, "execute", new_callable=AsyncMock)),
            "org_admin.gate": self._stack.enter_context(
                patch.object(org_admin, "gate", new_callable=AsyncMock)),
            # (user, person): /review refuses a call with no person (review 2026-11-10 L1)
            "review.gate": self._stack.enter_context(
                patch.object(review, "gate", new_callable=AsyncMock,
                             return_value=({"email": "app"}, object()))),
            "review._conn": self._stack.enter_context(
                patch.object(review, "_conn", new_callable=AsyncMock)),
            "require_editor": self._stack.enter_context(
                patch.object(web_estate_security, "require_editor", new_callable=AsyncMock)),
        }
        return self

    def called(self):
        return [k for k, m in self.mocks.items() if m.await_count]

    def __exit__(self, *exc):
        self._stack.close()


async def _send(client, method, path):
    # The machine key is sent so a key-guarded write route (the /pipeline writes,
    # #549) reaches its id validation: this test is about the id bound, and an
    # unauthenticated bad id is a 401 there, which never reaches the DB either.
    kw = {"json": {}} if method in ("post", "patch") else {}
    return await getattr(client, method)(path, headers={"X-API-Key": "test-secret-key"}, **kw)


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [TOO_BIG, NEGATIVE, 0])
@pytest.mark.parametrize("method,tmpl,column", INT4_ROUTES)
async def test_an_id_outside_int4_is_a_422_that_never_reaches_the_db(client, method, tmpl, column, bad):
    with _NoDB() as nodb:
        resp = await _send(client, method, tmpl.format(bad))
    assert resp.status_code == 422, f"{method.upper()} {tmpl.format(bad)} -> {resp.status_code} ({column})"
    assert nodb.called() == [], f"{tmpl} reached {nodb.called()} with id {bad}"


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [INT8_MAX + 1, NEGATIVE, 0])
@pytest.mark.parametrize("method,tmpl,column", INT8_ROUTES)
async def test_an_id_outside_int8_is_a_422_that_never_reaches_the_db(client, method, tmpl, column, bad):
    with _NoDB() as nodb:
        resp = await _send(client, method, tmpl.format(bad))
    assert resp.status_code == 422, f"{method.upper()} {tmpl.format(bad)} -> {resp.status_code} ({column})"
    assert nodb.called() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("good", [170010040, 1, INT4_MAX])
async def test_a_real_org_id_still_returns_its_profile(client, good):
    row = {"rows": [{"id": good, "name": "Department of Education", "parent_id": None}]}
    with patch.object(main, "select", new_callable=AsyncMock, return_value=row) as sel:
        resp = await client.get(f"/get/orgs/profile/{good}")
    assert resp.status_code == 200
    assert resp.json() == row
    assert sel.await_args.args[1] == (good,)


@pytest.mark.asyncio
async def test_the_int8_bound_admits_a_bigint_link_id(client):
    """review_link.id is a bigserial: an id past INT4 is a real id there, not junk."""
    with _NoDB() as nodb:
        resp = await client.post(f"/review/queues/no-such-queue/links/{INT4_MAX + 1}/delete")
    assert resp.status_code == 404          # past validation, into the handler
    assert "review.gate" in nodb.called()


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [TOO_BIG, NEGATIVE, 36501])
async def test_a_notice_window_postgres_cannot_subtract_is_a_422(client, bad):
    """`days` is formatted into INTERVAL 'N days'; out of range it is a Postgres 500."""
    with _NoDB() as nodb:
        resp = await client.get(f"/get/notices/stats/procurement/{bad}")
    assert resp.status_code == 422
    assert nodb.called() == []


@pytest.mark.asyncio
async def test_a_normal_notice_window_still_counts(client):
    with patch.object(main, "select", new_callable=AsyncMock, return_value={"rows": [{"res": 3}]}):
        resp = await client.get("/get/notices/stats/procurement/7")
    assert resp.status_code == 200 and resp.json() == {"rows": [{"res": 3}]}


def _upper_bound(field):
    return next((m.le for m in field.field_info.metadata if isinstance(m, annotated_types.Le)), None)


def _api_routes(routes):
    """Every APIRoute, including those inside included routers. FastAPI 0.142 (the
    pinned version) keeps each `app.include_router(...)` as one `_IncludedRouter`
    entry in `app.routes`, with its routes under `original_router`; 0.115 flattened
    them. Walking only the top level saw 135 of ~275 routes on CI and found 1 id."""
    for r in routes:
        if isinstance(r, APIRoute):
            yield r
        inner = getattr(r, "original_router", None)
        if inner is not None:
            yield from _api_routes(inner.routes)


def test_the_route_walk_reaches_the_included_routers():
    paths = {r.path for r in _api_routes(app.routes)}
    assert len(paths) > 250, f"walked only {len(paths)} routes"
    assert "/pipeline/unmapped/{entity_id}/resolve" in paths


def test_every_int_id_parameter_declares_an_upper_bound():
    """A NEW route that takes `id`/`*_id: int` and forgets the bound fails here.

    Python ints are unbounded and Postgres columns are not, so an unbounded int
    id is DATABOOK-API-3F waiting for its crawler. Use modules/pgint.
    """
    unbounded, seen = [], 0
    for route in _api_routes(app.routes):
        for field in route.dependant.path_params + route.dependant.query_params:
            name = field.alias or field.name
            if field.field_info.annotation is not int:
                continue
            if not (name == "id" or name.endswith("_id")):
                continue
            seen += 1
            le = _upper_bound(field)
            if le is None or le > INT8_MAX:
                unbounded.append(f"{sorted(route.methods)} {route.path} :: {name}")
    assert seen >= 12, f"scan found only {seen} int id params — is it still looking?"
    assert unbounded == [], "unbounded int id parameters:\n  " + "\n  ".join(unbounded)
