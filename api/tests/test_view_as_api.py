"""View as (owner, 2026-11-13): while an admin views Databook as one person, every api call
the app makes carries `X-Databook-View-As` beside the ADMIN's own token, and the api refuses
any write that carries it (main.refuse_writes_while_viewing_as), whatever the route. The app
refuses writes first (ViewAsReadOnly; app/tests/Feature/ViewAsTest.php); this is the second
lock, so a forgotten app route still cannot write during a view. Run through the real app.

It never acts as the viewed person: the app never forges their token, and the api has no
code path that turns the marker into a person (checked below)."""
import os
import re

import pytest

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(API)
H = {"X-Databook-View-As": "42"}


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
async def test_every_write_carrying_the_marker_is_refused_before_any_route(client, method):
    # A real write route and a made-up one: refused the same, before routing or auth.
    for path in ("/follows/confirm", "/no/such/route"):
        resp = await client.request(method.upper(), path, headers=H, json={})
        assert resp.status_code == 403, (method, path, resp.status_code)
        assert "viewing as" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_an_empty_marker_still_counts(client):
    resp = await client.post("/follows/confirm", headers={"X-Databook-View-As": ""}, json={})
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_reads_carrying_the_marker_go_through(client):
    plain = await client.get("/oce/budget/summary")
    marked = await client.get("/oce/budget/summary", headers=H)
    assert marked.status_code == plain.status_code != 403


@pytest.mark.asyncio
async def test_a_write_without_the_marker_is_not_touched(client):
    resp = await client.post("/follows/confirm", json={})
    assert resp.status_code != 403 or "viewing as" not in resp.text


def test_the_marker_never_turns_into_a_person():
    """The api acts as the token's person (the admin). Nothing reads the marker to pick
    whom to act as: only main.py names it, and only to refuse."""
    hits = []
    for base, _dirs, files in os.walk(API):
        if "/tests" in base or "__pycache__" in base:
            continue
        for f in files:
            if f.endswith(".py") and "View-As" in open(os.path.join(base, f), encoding="utf-8").read():
                hits.append(os.path.relpath(os.path.join(base, f), API))
    assert hits == ["main.py"], hits
    src = open(os.path.join(API, "main.py"), encoding="utf-8").read()
    i = src.index("async def refuse_writes_while_viewing_as(")
    body = src[i:src.index("\n\n\n", i)]
    assert "VIEW_AS_SAFE_METHODS" in body and "403" in body
    assert 'VIEW_AS_SAFE_METHODS = ("GET", "HEAD", "OPTIONS")' in src


def test_the_app_sends_the_marker_on_every_api_call_beside_the_admins_own_token():
    php = open(os.path.join(ROOT, "app", "app", "Custom", "DatabookAPI.php"), encoding="utf-8").read()
    req = php[php.index("static function adminReq("):php.index("static function userToken(")]
    assert "self::viewAsHeaders()" in req, "adminReq must mark calls made while viewing as someone"
    assert re.search(r"'X-Databook-View-As: ' \. \(int\) \$me\['id'\]", php)


def test_the_gets_that_write_skip_their_write_during_a_view():
    """Review 2026-11-14 M1: a read receipt is a write, and GET passes the marker guard. Each GET
    that marks something seen skips it on request.state.viewing_as, which main.py sets from the
    marker (the app also stops asking)."""
    main = open(os.path.join(API, "main.py"), encoding="utf-8").read()
    assert "request.state.viewing_as = viewing" in main
    follows = open(os.path.join(API, "routers", "follows.py"), encoding="utf-8").read()
    fn = follows[follows.index("async def my_updates("):]
    fn = fn[:fn.index("\n@router.")]
    assert 'if mark_seen and not getattr(request.state, "viewing_as", False):' in fn
    tasks = open(os.path.join(API, "routers", "site_tasks.py"), encoding="utf-8").read()
    fn = tasks[tasks.index("async def read_task("):]
    fn = fn[:fn.index("\n@router.")]
    guard = fn.index('if not getattr(request.state, "viewing_as", False):')
    assert guard < fn.index("st.mark_seen(") and guard < fn.index("pn.seen_task(")
    # The Feed (MyDashboard) is the one page that marks updates seen since /my/updates folded into it (2026-12-03).
    src = open(os.path.join(ROOT, "app", "app", "Http", "Controllers", "MyDashboard.php"), encoding="utf-8").read()
    assert "'mark_seen' => 1]" in src and "ViewAs::active(" in src
    other = open(os.path.join(ROOT, "app", "app", "Http", "Controllers", "MyFollowing.php"), encoding="utf-8").read()
    assert "mark_seen" not in other


@pytest.mark.asyncio
async def test_a_read_during_a_view_carries_the_flag_the_receipts_check(client):
    from main import app
    from fastapi import Request as _Req

    path = "/__test_view_as_flag"

    async def _flag(request: _Req):
        return {"viewing_as": getattr(request.state, "viewing_as", None)}
    app.add_api_route(path, _flag, methods=["GET"])
    try:
        assert (await client.get(path, headers=H)).json() == {"viewing_as": True}
        assert (await client.get(path)).json() == {"viewing_as": False}
    finally:   # leave the app's route table as it was for every other test
        app.router.routes[:] = [r for r in app.router.routes if getattr(r, "path", None) != path]
