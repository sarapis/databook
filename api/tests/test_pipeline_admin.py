"""The Data Health buttons' api routes (routers/pipeline_admin.py, 2026-10-02).

A signed-in ADMIN only: the app's service credential plus a verified person
holding `admin`. No legacy no-person path, no query-string key. And both manual
triggers refuse (409) while a run they would collide with is going, because two
runs DROP+RENAME the same table at once.
"""
from unittest.mock import AsyncMock, patch

import pytest

from routers import data_pipeline as dp
from routers import org_admin
from routers import pipeline_admin as pa

EDITOR = {"id": 1, "email": "app", "scope": "write"}
ROUTES = ("/admin/pipeline/check", "/admin/pipeline/check/contracts")


def _person(role):
    import useridentity as uid
    return uid.Person(7, "ada@example.org", "Ada", [{"role": role, "scope": None}])


def _as(role):
    """The app's credential, and (role given) a verified person holding it."""
    import useridentity as uid
    patches = [patch.object(org_admin, "require_editor", new=AsyncMock(return_value=EDITOR))]
    if role:
        patches.append(patch.object(uid, "acting_person", new=AsyncMock(return_value=_person(role))))
    return patches


class _Started:
    """Records which trigger ran instead of starting a real check."""
    def __init__(self):
        self.full, self.single = 0, []

    def full_check(self):
        self.full += 1
        return {"result": "OK"}

    async def single_check(self, table, skip=False):
        self.single.append(table)
        return {"result": "OK"}


async def _post(client, path, role, headers=None, started=None):
    started = started or _Started()
    ps = _as(role) + [patch.object(dp, "start_full_check", new=started.full_check),
                      patch.object(dp, "start_single_check", new=started.single_check)]
    for p in ps:
        p.start()
    try:
        return await client.post(path, headers=headers or ({"X-Databook-User": "tok"} if role else {})), started
    finally:
        for p in reversed(ps):
            p.stop()


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ROUTES)
async def test_nobody_but_a_signed_in_admin_starts_anything(client, path):
    r, s = await _post(client, path, None, headers={})
    assert r.status_code in (401, 403), r.text
    # the app's credential alone (the legacy path other workspace routes keep)
    r, s2 = await _post(client, path, None, headers={"Authorization": "Bearer x"})
    with patch.object(org_admin, "require_editor", new=AsyncMock(return_value=EDITOR)):
        r = await client.post(path)
    assert r.status_code == 403 and "signed-in admin" in r.text
    for role in ("volunteer", "reviewer", "vendor-review"):
        r, s3 = await _post(client, path, role)
        assert r.status_code == 403, (role, r.status_code)
        assert s3.full == 0 and s3.single == [], f"{role} started a check"
    assert s.full == 0 and s.single == [] and s2.full == 0 and s2.single == []


@pytest.mark.asyncio
async def test_the_query_string_key_is_refused_even_when_right(client):
    r = await client.post("/admin/pipeline/check?api_key=test-secret-key")
    assert r.status_code == 400 and "X-API-Key" in r.text


@pytest.mark.asyncio
async def test_an_admin_starts_the_same_triggers_the_machine_key_routes_run(client):
    r, s = await _post(client, "/admin/pipeline/check", "admin")
    assert r.status_code == 200 and s.full == 1
    r, s = await _post(client, "/admin/pipeline/check/contracts", "admin")
    assert r.status_code == 200 and s.single == ["contracts"]
    r, s = await _post(client, "/admin/pipeline/check/Robert'); DROP", "admin")
    assert r.status_code in (404, 422) and s.single == []


# ── the collision guard, on the shared helpers ──────────────────────────────

def test_a_full_check_is_refused_while_any_check_runs():
    import data_scheduler as ds
    with patch.object(ds, "_FULL_CHECKS_RUNNING", 1), patch("asyncio.create_task") as ct:
        r = dp.start_full_check()
    assert r.status_code == 409 and ct.call_count == 0
    with patch.object(dp, "_SINGLE_RUNNING", {"contracts"}), patch("asyncio.create_task") as ct:
        r = dp.start_full_check()
    assert r.status_code == 409 and b"contracts" in r.body and ct.call_count == 0


@pytest.mark.asyncio
async def test_a_single_check_is_refused_during_a_full_cycle_or_a_check_of_the_same_table():
    import data_scheduler as ds
    with patch.object(ds, "_FULL_CHECKS_RUNNING", 1), \
         patch.object(ds, "get_db_connection", new=AsyncMock()) as conn:
        r = await dp.start_single_check("contracts")
    assert r.status_code == 409 and conn.await_count == 0
    with patch.object(dp, "_SINGLE_RUNNING", {"contracts"}), \
         patch.object(ds, "get_db_connection", new=AsyncMock()) as conn:
        r = await dp.start_single_check("contracts")
    assert r.status_code == 409 and conn.await_count == 0


@pytest.mark.asyncio
async def test_the_running_count_comes_back_down_when_a_cycle_dies():
    import data_scheduler as ds
    before = ds._FULL_CHECKS_RUNNING
    with patch.object(ds, "_run_data_check", new=AsyncMock(side_effect=RuntimeError("boom"))):
        with pytest.raises(RuntimeError):
            await ds.run_data_check()
    assert ds._FULL_CHECKS_RUNNING == before and not ds.full_check_running()
