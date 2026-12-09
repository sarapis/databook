"""Following (docs/FOLLOWING-PLAN.md §5; modules/follows): THE ONE READER of the follow tables.

Signed out (the app forwards; machine key; Turnstile, failing CLOSED without a secret):
  POST /follows/email                 follow by email: returns the confirm token for the app to mail
  POST /follows/confirm               the confirmation email's button (the first time: what the app's
                                      welcome email says, and the address to send it to)
  POST /follows/peek                  a stop link's follow, by name, for its button page (reads only)
  POST /follows/unsubscribe           the stop link in every email (one click)
  POST /follows/unsubscribe-legacy    a stop link from a title-follow email sent before this store
  POST /follows/manage                a reader's "change what you follow" link (signed address hash;
                                      `yours` when the signed-in person's address is the link's)
Signed in (gate "person": ANY signed-in person, no role, no confirmation: owner 2026-11-08, "it
should be as easy as possible to follow"):
  GET  /follows/mine                  everything they follow, and their digest cadence
  POST /follows/mine                  follow, in one click, with their account's address
  POST /follows/mine/{id}             change how they hear, or stop
  PUT  /follows/cadence               weekly (the default) or daily digest
The app's sender (machine key): GET /restricted/follows/due, POST /restricted/follows/sent,
GET /restricted/follows/stats.
Admin (a signed-in person holding the admin grant; addresses are personal data): GET /restricted/follows/followers
(every follower address, grouped) and GET /restricted/follows/overview (who follows what, counted).
Projects (machine key): POST /restricted/follows/project-grant (a Member's follow, a subscription's) and
POST /restricted/follows/project-leave (the person's last grant on the project went: their membership follow ends).
Accounts (machine key; docs/FOLLOW-ACCOUNTS-PLAN.md, owner 2026-11-25: every follower has an account):
  POST /restricted/follows/attach     put an address's follows on the person the app made or found
                                      for it at the confirm (a signed-in read of /follows/mine or
                                      /mine/updates does the same for the person's own address)
  GET  /restricted/follows/without-account  addresses with a confirmed follow and no person yet (the
                                      app's one-time backfill, follows:make-accounts)
Public, no personal data: GET /oce/follows/feed (a title's or a list's events, for Atom feeds),
GET /oce/follows/list-agencies (which agencies a title's lists were certified to).

⚠ Route order: every literal path is declared before a path with a parameter (#1194).
"""
from __future__ import annotations

import asyncio
import datetime as dt
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
import json
import re
import logging
import os
import sys
from typing import Optional

from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modules"))
try:
    import contractgrain
    import follows as fl
    import opendata
    import orgname
    import retention
    import siterecommend as sr
    import titlefollow as tf
    import vendorids
except ImportError:                                     # pragma: no cover
    from modules import contractgrain
    from modules import follows as fl
    from modules import opendata
    from modules import orgname
    from modules import retention
    from modules import siterecommend as sr
    from modules import titlefollow as tf
    from modules import vendorids
from routers import page_reports as cmr
from routers import project_sites as psr
from routers.org_admin import gate, require_editor

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Follows"])
NO_STORE = {"Cache-Control": "private, no-store", "X-Robots-Tag": "noindex"}
SITE = "https://databook.nyc"
_ready = False
_lock = asyncio.Lock()

_LIMIT_MESSAGE = {
    "ip": "Several requests have come from this network recently. Please try again later.",
    "email": "Several requests have come for this email address recently. Please try again later.",
    "site": "Following is temporarily unavailable. Please try again tomorrow.",
}


async def _conn():
    global _ready
    conn = await psr._conn()
    if not _ready:
        try:
            async with _lock:
                if not _ready:
                    await fl.ensure(conn)
                    await migrate_title_follows(conn)
                    _ready = True
        except BaseException:
            await conn.close()   # a pooled connection: never strand it (performance #1434)
            raise
    return conn


def _refuse(code: str, detail: str, status: int) -> JSONResponse:
    return JSONResponse({"code": code, "detail": detail}, status_code=status, headers=NO_STORE)


def _key():
    return fl.hash_key()


async def migrate_title_follows(conn) -> int:
    """Copy every title_follow row into `follow` once (§5.1): same confirm hash, so a link already
    emailed still confirms; `legacy_title_follow_id` makes a second run a no-op and lets an old
    stop link find its row. A stopped row stays stopped and keeps no address. ⚠ A request
    re-sent on 11-08 carries its `reissued_at` as its age, or the 7-day purge would delete
    it (and its fresh link) on the first run after the move (review)."""
    key = _key()
    if not key or not await conn.fetchval("SELECT to_regclass('public.title_follow') IS NOT NULL"):
        return 0
    rows = await conn.fetch(
        "SELECT t.id, t.title_code, t.email, t.confirm_hash, coalesce(t.reissued_at, t.created_at) AS created_at, "
        "       t.confirmed_at, t.unsubscribed_at, "
        "       s.title FROM title_follow t LEFT JOIN title_summary s ON s.title_code = t.title_code "
        "WHERE NOT EXISTS (SELECT 1 FROM follow f WHERE f.legacy_title_follow_id = t.id)")
    n = 0
    for r in rows:
        email = r["email"] or ""
        n += await conn.fetchval(
            "INSERT INTO follow (kind, target, options, label, delivery, email, email_hash, confirm_hash, created_at, "
            "confirmed_at, unsubscribed_at, legacy_title_follow_id) VALUES ('title', $1, $2::jsonb, $3, 'digest', $4, $5, "
            "$6, $7, $8, $9, $10) ON CONFLICT DO NOTHING RETURNING id",
            r["title_code"], fl.as_json({k: True for k, _ in fl.OPTIONS["title"]}), fl._readable(r["title"] or r["title_code"]),
            email, fl.email_hash(key, email) if email else "", r["confirm_hash"], r["created_at"], r["confirmed_at"],
            r["unsubscribed_at"], r["id"]) is not None
    if n:
        logger.info("[follows] %d title follow(s) moved into the follow store", n)
    return n


async def _has_legacy(conn) -> bool:
    return bool(await conn.fetchval("SELECT to_regclass('public.title_follow') IS NOT NULL"))


async def _stop_legacy(conn, ids) -> None:
    """A stop through the follow store also stops the title_follow row it was moved from, so
    that row keeps no address either (review 2026-11-14 L6: it kept it, and that table's own
    purge ran only from a route nothing calls)."""
    ids = sorted({int(i) for i in ids if i})
    if ids and await _has_legacy(conn):
        await conn.execute(tf.UNSUB_IDS_SQL, ids)


# The largest follow id a caller may name: `follow.id` is a bigint, and a larger number is no
# follow (404), never an asyncpg overflow (a 500; review 2026-11-14 L14).
MAX_ID = 2**62


PROJECT_MANIFEST_SQL = ("SELECT v.manifest FROM project_site_live l JOIN project_site_version v ON v.id = l.version_id "
                        "WHERE l.project = $1")


async def _project_manifest(conn, project: str) -> dict | None:
    """The LIVE site's manifest (what the public is served, before the api strips members' parts), or None."""
    m = await conn.fetchval(PROJECT_MANIFEST_SQL, project)
    if m is None:
        return None
    return json.loads(m) if isinstance(m, str) else m


async def _label(conn, kind: str, target: str) -> str:
    """What the reader follows, in words (the panel, the emails, /my/notifications)."""
    if kind == "title":
        t = await conn.fetchval("SELECT title FROM title_summary WHERE title_code = $1", target)
        if not t:
            raise fl.Invalid("That title was not found.")
        return fl._readable(t)
    if kind == "list_position":
        e, t, a = target.split("|")
        title = await conn.fetchval("SELECT title FROM title_summary WHERE title_code = $1", t)
        if not title:
            raise fl.Invalid("That title was not found.")
        exams = {fl.exam_key(r["exam_no"]) for r in await conn.fetch(
            "SELECT DISTINCT exam_no FROM title_list WHERE title_code = $1 AND coalesce(trim(exam_no), '') <> ''", t)}
        if e not in exams:
            raise fl.Invalid("That list is not active for this title.")
        out = f"{fl._readable(title)}, exam {e.lstrip('0') or e} list"
        if a != "*":
            name = await conn.fetchval(
                f"SELECT {orgname.sql('w')} FROM list_certification c "
                "JOIN wegov_orgs w ON w.id::text = c.org_id WHERE c.agency_code = $1 LIMIT 1", a)
            out += f" ({name or 'agency ' + a})"
        return out
    if kind == "contract":
        row = await conn.fetchrow(f"SELECT contract_title, vendor_name FROM ({contractgrain.current_sql('WHERE contract_id = $1')}) c",
                                  target)
        if not row:
            raise fl.Invalid("That contract was not found.")
        return f"{(row['contract_title'] or target).strip()} ({target})"
    if kind == "org":
        row = await conn.fetchrow(f"SELECT {orgname.sql()} AS name, retired_at FROM wegov_orgs "
                                  "WHERE id::text = $1", target)
        if not row or not row["name"]:
            raise fl.Invalid("That organization was not found.")
        if row["retired_at"] is not None:
            raise fl.Invalid("That organization is retired from Databook's register; follow its successor instead.")
        return row["name"].strip()
    if kind == "vendor":
        name = await conn.fetchval('SELECT min("Vendor Name") FROM vendors WHERE "PASSPort Supplier-ID" = $1', target)
        if not name:
            raise fl.Invalid("That vendor was not found.")
        # Contracts carry a vendor NAME; only a name that means this supplier alone can be followed
        # (vendorids.SQL's rule; 48 names are shared). Refused, never a follow that hears nothing.
        if not await conn.fetchval(f"SELECT 1 FROM ({vendorids.SQL}) m WHERE vendor_id = $1 LIMIT 1", target):
            raise fl.Invalid(fl.VENDOR_SHARED_NAME)
        return name.strip()
    if kind == "saved_posting":
        row = await conn.fetchrow(f"SELECT p.business_title, {orgname.sql('w', 'p.agency')} AS agency "
                                  "FROM job_posting_seen p LEFT JOIN wegov_orgs w ON w.id::text = p.org_id WHERE p.job_id = $1", target)
        if not row:
            # Listed on the City's newest file but not yet in the postings history (it is written by
            # the daily run): read the live file (review 12-02).
            row = await conn.fetchrow('SELECT max(nullif(trim("Business Title"), \'\')) AS business_title, '
                                      'max(coalesce(nullif("wegov-org-name", \'\'), "Agency")) AS agency '
                                      'FROM nycjobs WHERE trim("Job ID") = $1 HAVING count(*) > 0', target)
        if not row:
            raise fl.Invalid("That posting was not found.")
        return f"{(row['business_title'] or 'Job ' + target).strip()}" + (f" at {row['agency']}" if row["agency"] else "")
    if kind == "capital_project":
        ak, _, fid = target.partition("|")
        row = await conn.fetchrow("SELECT description, in_current_plan, in_dashboard FROM capital_projects "
                                  "WHERE agency_key = $1 AND fms_id = $2", ak, fid)
        if not row:
            raise fl.Invalid("That capital project was not found.")
        # Decision 9 (§12): a project only in the series retired in 2023 will never change.
        if not row["in_current_plan"] and not row["in_dashboard"]:
            raise fl.Invalid(fl.CAPITAL_RETIRED)
        return (row["description"] or fid).strip()
    if kind == "place_district":
        t, _, n = target.partition(":")
        if t in fl.COUNT_ONLY_DISTRICTS:
            # A service district (§6a): its weekly count line only. Its id must be one the district page lists.
            if not opendata.valid_id(t, n):
                raise fl.Invalid("That district was not found.")
            return fl.district_label(target)
        if not await conn.fetchval("SELECT 1 FROM capital_project_districts WHERE dist_type = $1 AND dist = $2 LIMIT 1", t, n):
            raise fl.Invalid("Databook places no capital projects in that district.")
        return fl.district_label(target)
    if kind == "school":
        row = await conn.fetchrow("SELECT name FROM school_register WHERE dbn = $1", target)
        if not row:
            raise fl.Invalid("That school is not in Databook's school register.")
        return row["name"].strip()
    if kind == "project":
        m = await _project_manifest(conn, target)
        if m is None or fl.project_private(m):
            raise fl.Invalid("That project was not found.")       # a private project is not followable: never say it exists
        return fl.project_name(m, target)
    if kind == "council_bill":
        row = await conn.fetchrow("SELECT coalesce(nullif(name, ''), title) AS name FROM council_bills WHERE file = $1", target)
        if not row:
            raise fl.Invalid("That bill is not in Databook's copy of the Council's legislation.")
        return f"{target}: {fl._clip(row['name'], 90)}" if row["name"] else target
    if kind == "council_member":
        has = await conn.fetchval("SELECT to_regclass('public.council_members') IS NOT NULL")
        row = await conn.fetchrow("SELECT name FROM council_members WHERE slug = $1 AND current", target) if has else None
        if not row:
            raise fl.Invalid("That is not a sitting Council member in Databook's copy of the Council's records.")
        return fl.member_label(row["name"])
    if kind == "council_committee":
        if not await conn.fetchval("SELECT 1 FROM council_bills WHERE committee = $1 LIMIT 1", target):
            raise fl.Invalid("No bill in Databook's copy of the Council's legislation is in that committee.")
        return target
    if kind == "facility":
        row = await conn.fetchrow("SELECT facname FROM facilitydb WHERE uid = $1", target)
        if not row:
            raise fl.Invalid("That facility is not in City Planning's Facilities Database.")
        return fl.facility_label(row["facname"])
    if kind in fl.WORD_SEARCH_KINDS:
        raise fl.Invalid("A search is labelled from its words.")      # the caller uses its kind's label
    raise fl.Invalid("That cannot be followed yet.")


def _url(kind: str, target: str, params: dict | None = None) -> str:
    if kind == "title":
        return f"{SITE}/t/{target}"
    if kind == "list_position":
        return f"{SITE}/t/{target.split('|')[1]}/candidates"
    if kind == "contract":
        return f"{SITE}/procurement/contract/{target}"
    if kind == "search":
        from urllib.parse import urlsplit, urlencode
        return f"{SITE}/procurement/solicitations?" + urlencode({k: v for k, v in (params or {}).items() if k in fl.SEARCH_FIELDS})
    if kind == "job_search":
        return f"{SITE}/jobs"
    if kind == "council_topic":
        return f"{SITE}/council"
    if kind == "notices":
        return f"{SITE}/notices"
    if kind == "saved_posting":
        return f"https://cityjobs.nyc.gov/jobs?q={target}"
    if kind == "vendor":
        return f"{SITE}/procurement/vendor/{target}"
    if kind == "org":
        return fl.org_url(target, (params or {}).get("slug"))
    if kind == "capital_project":
        ak, _, fid = target.partition("|")
        return fl.capital_url(ak, fid)
    if kind == "place_district":
        return fl.district_url(target)
    if kind == "place_building":
        return fl.building_url(target, (params or {}).get("bin"))
    if kind == "near":
        return f"{SITE}/my/places/{target}"
    if kind == "project":
        return fl.project_url(target)
    if kind == "council_bill":
        return fl.council_bill_url(target)
    if kind in ("council_committee", "council_member"):
        return f"{SITE}/council"
    if kind == "facility":
        return fl.facility_url(target)
    if kind == "school":
        code = (params or {}).get("code")
        return fl.school_url(code, (params or {}).get("slug") or "") if code else f"{SITE}/schools"
    return SITE


async def _label_of(conn, f: dict) -> str:
    if f["kind"] == "search":
        return fl.search_label(f["params"])
    if f["kind"] == "council_topic":
        return fl.topic_label(f["params"])
    if f["kind"] == "notices":
        return fl.notices_label(f["params"])
    if f["kind"] == "job_search":
        name = None
        if f["params"].get("org"):
            name = await conn.fetchval(f"SELECT {orgname.sql()} FROM wegov_orgs WHERE id::text = $1",
                                       f["params"]["org"])
            if not name:
                raise fl.Invalid("That agency was not found.")
        return fl.job_search_label(f["params"], name)
    if f["kind"] == "near":
        return fl.near_label(f["params"])
    if f["kind"] == "place_building":
        return await _building_label(f["target"])
    return await _label(conn, f["kind"], f["target"])


BOROUGH_NAMES = {"MN": "Manhattan", "BX": "Bronx", "BK": "Brooklyn", "QN": "Queens", "SI": "Staten Island"}


async def _building_label(bbl: str) -> str:
    """A lot's MAIN address and borough from the PLUTO copy (owner, 2026-11-30: addresses are not
    protected; the address is the follow's label). The copy unreadable, "Lot <BBL>"; read, and no such
    lot, refused."""
    from routers import buildings
    rows = await buildings._copies("pluto", "bbl", [bbl])
    if rows is None:
        return f"Lot {bbl}"
    row = next((r for r in rows if isinstance(r, dict)), None)
    if not row:
        raise fl.Invalid("That lot was not found.")
    # the address as every page and map shows it (displaycase.address; owner, 2026-12-04), never str.title()'s "72Nd"
    addr = fl.displaycase.address((row.get("address") or "").strip())
    boro = BOROUGH_NAMES.get(str(row.get("borough") or "").strip(), "")
    return ", ".join(x for x in (addr, boro) if x) or f"Lot {bbl}"


def _via(row):
    """`member` for a follow membership made (the app's note on /my/following), else None."""
    try:
        return row["via"]
    except (KeyError, IndexError):
        return None


def _public(row) -> dict:
    """A follow as its own reader sees it (never another reader's)."""
    params = row["params"] if isinstance(row["params"], dict) else json.loads(row["params"] or "{}")
    options = row["options"] if isinstance(row["options"], dict) else json.loads(row["options"] or "{}")
    return {"id": row["id"], "kind": row["kind"], "target": row["target"], "label": fl.shown(row["label"]),
            "url": _url(row["kind"], row["target"], params), "delivery": row["delivery"], "options": options,
            "params": params, "since": row["confirmed_at"].isoformat() if row["confirmed_at"] else None,
            "via": _via(row)}


class EmailFollowIn(BaseModel):
    kind: str = Field(..., max_length=20)
    target: str = Field(..., max_length=60)
    params: dict = Field(default_factory=dict)
    options: dict = Field(default_factory=dict)
    delivery: Optional[str] = Field(None, max_length=12)
    email: str = Field(..., max_length=fl.MAX_EMAIL * 2)
    ip: str = Field(..., min_length=2, max_length=64)
    turnstile: Optional[str] = Field(None, max_length=4096)


@router.post("/follows/email", summary="Follow by email, signed out (Turnstile + limits; the app mails the token)")
async def follow_by_email(request: Request, body: EmailFollowIn):
    await require_editor(request)
    key = _key()
    if not key or not cmr._secret():
        return _refuse("not_configured", "Following is temporarily unavailable.", 503)
    try:
        email = fl.clean_email(body.email)
        f = fl.creation_defaults(fl.clean(body.kind, body.target, body.params, body.options, body.delivery), body.params)
    except fl.Invalid as exc:
        return _refuse("invalid", str(exc), 422)
    if f["kind"] in fl.SIGNED_IN_ONLY:
        return _refuse("signed_in_only", "Sign in to Databook to save a posting.", 403)
    if not body.turnstile:
        return _refuse("turnstile_required", "Please confirm you are a person, then try again.", 400)
    conn = await _conn()
    try:
        try:
            label = await _label_of(conn, f)
        except fl.Invalid as exc:
            return _refuse("no_target", str(exc), 404)
        iph, emh = fl.ip_hash(key, body.ip), fl.email_hash(key, email)
        if await conn.fetchval(fl.RECENT_SQL, emh, f["kind"], f["target"]):
            return JSONResponse({"ok": True, "already_sent": True, "label": fl.shown(label)}, headers=NO_STORE)
        hit = fl.over_limit(fl.counts_of(await conn.fetchrow(fl.COUNT_SQL, iph, emh)))
        if hit:
            return _refuse("rate_limited", _LIMIT_MESSAGE[hit], 429)
        if not await cmr.verify_turnstile(body.turnstile, body.ip, action=fl.ACTION):
            return _refuse("turnstile_failed", "We could not confirm you are a person. Please try again.", 403)
        token, th = fl.new_token()
        async with conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext('follow'))")
            hit = fl.over_limit(fl.counts_of(await conn.fetchrow(fl.COUNT_SQL, iph, emh)))
            if hit:
                return _refuse("rate_limited", _LIMIT_MESSAGE[hit], 429)
            fid = await conn.fetchval(
                "INSERT INTO follow (kind, target, params, options, label, delivery, email, email_hash, ip_hash, confirm_hash) "
                "VALUES ($1, $2, $3::jsonb, $4::jsonb, $5, $6, $7, $8, $9, $10) RETURNING id",
                f["kind"], f["target"], fl.as_json(f["params"]), fl.as_json(f["options"]), label, f["delivery"],
                email, emh, iph, th)
        cadence = await _cadence_of(emh, conn)
    finally:
        await conn.close()
    logger.info("[follows] follow %s requested (%s)", fid, f["kind"])
    # What they chose, so the confirmation email says it back (2026-11-25: it listed every change
    # and promised "a few emails a year" whatever was ticked).
    return JSONResponse({"ok": True, "token": token, "kind": f["kind"], "label": fl.shown(label),
                         "chosen": fl.chosen(f["kind"], f["options"]), "delivery": f["delivery"],
                         "cadence": cadence}, headers=NO_STORE)


async def _cadence_of(ehash: str, conn) -> str:
    """A reader's email cadence (daily unless they chose weekly or no email; §3b)."""
    return await conn.fetchval("SELECT cadence FROM follow_reader WHERE email_hash = $1", ehash) or fl.DEFAULT_CADENCE


class TokenIn(BaseModel):
    token: str = Field(..., min_length=10, max_length=200)


async def _replace_older(conn, row) -> None:
    """One active follow per address and thing: a new one replaces the old (its choices win)."""
    old = await conn.fetch(
        "UPDATE follow SET unsubscribed_at = now(), email = '', email_hash = '', ip_hash = '', params = '{}'::jsonb "
        "WHERE email_hash = $1 AND kind = $2 AND target = $3 AND id <> $4 AND confirmed_at IS NOT NULL "
        "AND unsubscribed_at IS NULL RETURNING legacy_title_follow_id",
        row["email_hash"], row["kind"], row["target"], row["id"])
    await _stop_legacy(conn, [o["legacy_title_follow_id"] for o in old])


def _params(v) -> dict:
    return v if isinstance(v, dict) else json.loads(v or "{}")


def _manage(key, ehash: str) -> dict:
    return {"h": ehash, "sig": fl.manage_sig(key, ehash)} if key and ehash else {}


@router.post("/follows/confirm", summary="Confirm a follow from the emailed button")
async def confirm(request: Request, body: TokenIn):
    await require_editor(request)
    conn = await _conn()
    try:
        row = await conn.fetchrow("SELECT id, kind, target, label, params, options, delivery, email, email_hash, confirmed_at, "
                                  "unsubscribed_at FROM follow WHERE confirm_hash = $1", fl.token_hash(body.token))
        if not row or row["unsubscribed_at"]:
            # A follow stopped since still names its page, so the expired page can link back to it.
            return JSONResponse({"code": "no_follow", "detail": "This link is not valid any more.",
                                 "url": _url(row["kind"], row["target"], _params(row["params"])) if row else None},
                                status_code=404, headers=NO_STORE)
        first = not row["confirmed_at"]
        if first:
            async with conn.transaction():
                await conn.execute("UPDATE follow SET confirmed_at = now() WHERE id = $1", row["id"])
                await _replace_older(conn, row)
        key, params = _key(), _params(row["params"])
        out = {"ok": True, "first": first, "kind": row["kind"], "target": row["target"], "label": fl.shown(row["label"]),
               "url": _url(row["kind"], row["target"], params), "manage": _manage(key, row["email_hash"]),
               "chosen": fl.chosen(row["kind"], _params(row["options"])), "delivery": row["delivery"],
               "cadence": await _cadence_of(row["email_hash"], conn)}
        # The welcome email (owner, 2026-11-25): sent once, by the app, on the confirm that started
        # the follow, never on a second press. It needs the address (the app's machine key only,
        # never a log) and what has happened on the follow lately, baseline rows included (dated
        # context, never news: due_items sends only what came after confirmed_at).
        if first and key:
            rows = await conn.fetch(fl.LATELY_SQL, sorted(fl.match_keys(row["kind"], row["target"], _params(row["params"]))))
            out |= {"email": row["email"], "stop": {"id": row["id"], "sig": fl.unsub_sig(key, row["id"])},
                    "lately": fl.lately(row["kind"], params, rows)}
    finally:
        await conn.close()
    logger.info("[follows] follow %s confirmed%s", row["id"], "" if first else " again")
    return JSONResponse(out, headers=NO_STORE)


class UnsubIn(BaseModel):
    id: int = Field(..., ge=1, le=2**62)
    sig: str = Field(..., min_length=8, max_length=64)


@router.post("/follows/unsubscribe", summary="Stop a follow from the emailed link (one click)")
async def unsubscribe(request: Request, body: UnsubIn):
    await require_editor(request)
    if not fl.unsub_ok(_key(), body.id, body.sig):
        return _refuse("no_follow", "This link is not valid.", 404)
    conn = await _conn()
    try:
        row = await conn.fetchrow(fl.UNSUB_SQL, body.id)
        if row:
            await _stop_legacy(conn, [row["legacy_title_follow_id"]])
        await conn.execute(fl.PURGE_READER_SQL)
    finally:
        await conn.close()
    logger.info("[follows] follow %s stopped", body.id)
    return JSONResponse({"ok": bool(row), "label": fl.shown(row["label"]) if row else None,
                         "url": _url(row["kind"], row["target"]) if row else None}, headers=NO_STORE)


@router.post("/follows/peek", summary="A stop link's follow, by name, for its button page (reads only; machine key)")
async def peek(request: Request, body: UnsubIn):
    """The stop page names what it stops (2026-11-25: "Stop these emails?" never said which). It
    reads only: a mail scanner opening the link still stops nothing."""
    await require_editor(request)
    if not fl.unsub_ok(_key(), body.id, body.sig):
        return _refuse("no_follow", "This link is not valid.", 404)
    conn = await _conn()
    try:
        row = await conn.fetchrow("SELECT kind, target, label, unsubscribed_at FROM follow WHERE id = $1", body.id)
    finally:
        await conn.close()
    if not row:
        return _refuse("no_follow", "This link is not valid.", 404)
    return JSONResponse({"ok": True, "label": fl.shown(row["label"]), "url": _url(row["kind"], row["target"]),
                         "stopped": row["unsubscribed_at"] is not None}, headers=NO_STORE)


@router.post("/follows/unsubscribe-legacy", summary="Stop a follow from a title-follow email sent before the follow store")
async def unsubscribe_legacy(request: Request, body: UnsubIn):
    await require_editor(request)
    secret = cmr._secret()
    if not secret or not tf.unsub_ok(tf.hash_key(secret), body.id, body.sig):
        return _refuse("no_follow", "This link is not valid.", 404)
    conn = await _conn()
    try:
        fid = await conn.fetchval("SELECT id FROM follow WHERE legacy_title_follow_id = $1", body.id)
        row = await conn.fetchrow(fl.UNSUB_SQL, fid) if fid else None
        if await _has_legacy(conn):
            await conn.execute(tf.UNSUB_SQL, body.id)
    finally:
        await conn.close()
    logger.info("[follows] legacy follow %s stopped", body.id)
    return JSONResponse({"ok": True, "label": fl.shown(row["label"]) if row else None}, headers=NO_STORE)


# ── a reader's own follows: by signed link (signed out) or signed in ─────────

async def _of_reader(conn, ehash: str, person_id=None) -> dict:
    rows = await conn.fetch(
        "SELECT id, kind, target, label, delivery, options, params, confirmed_at, via FROM follow "
        "WHERE (email_hash = $1 OR ($2::bigint IS NOT NULL AND person_id = $2)) AND email_hash <> '' "
        "AND confirmed_at IS NOT NULL AND unsubscribed_at IS NULL ORDER BY kind, label", ehash, person_id)
    cadence = await _cadence_of(ehash, conn)
    return {"follows": [_public(r) for r in rows], "cadence": cadence,
            "cadences": [{"cadence": c, "label": fl.CADENCE_LABELS[c]} for c in fl.CADENCES],
            "deliveries": [{"delivery": d, "label": fl.DELIVERY_LABELS[d]} for d in fl.DELIVERIES],
            "options": {k: [{"option": o, "label": l} for o, l in v] for k, v in fl.OPTIONS.items()},
            "margins": list(fl.MARGINS)}


async def forget_person(person) -> int:
    """An account deleted (owner, 2026-12-04; routers/account_delete.py): every follow of the
    person, by id or by their address, with the address and its hash, what was sent for them,
    their reader row, and the title_follow rows those were moved from (which then keep no
    address). This router stays the one writer of the follow tables."""
    key = _key()
    ehash = fl.email_hash(key, person.email) if key and "@" in (person.email or "") else ""
    conn = await _conn()
    try:
        async with conn.transaction():
            rows = await conn.fetch(fl.FORGET_PERSON_SQL, person.id, ehash)
            ids = [r["id"] for r in rows]
            if ids:
                await conn.execute(fl.FORGET_DELIVERIES_SQL, ids)
            await _stop_legacy(conn, [r["legacy_title_follow_id"] for r in rows])
            if ehash:
                await conn.execute(fl.FORGET_READER_SQL, ehash)
    finally:
        await conn.close()
    return len(ids)
async def of_person(person) -> dict | None:
    """The person's own follows and digest cadence, as GET /follows/mine lists them, for the
    account's download (routers/my_data.py): this router stays the one reader of the follow
    tables. Reads only: no claim, no read receipt. None while following is not configured."""
    key = _key()
    if not key or "@" not in (person.email or ""):
        return None
    conn = await _conn()
    try:
        mine = await _of_reader(conn, fl.email_hash(key, person.email), person.id)
    finally:
        await conn.close()
    return {"follows": mine["follows"], "cadence": mine["cadence"]}


async def _set_cadence(conn, ehash: str, cadence: str) -> None:
    if cadence not in fl.CADENCES:
        raise fl.Invalid("A digest is weekly or daily.")
    await conn.execute("INSERT INTO follow_reader (email_hash, cadence) VALUES ($1, $2) ON CONFLICT (email_hash) "
                       "DO UPDATE SET cadence = EXCLUDED.cadence, updated_at = now()", ehash, cadence)


async def _change(conn, ehash: str, person_id, fid: int, change: dict) -> bool:
    """Change one of the reader's own follows: how they hear, which changes, a list number's
    margin, or stop. A follow that is not theirs changes nothing."""
    row = await conn.fetchrow("SELECT id, kind, target, options, params FROM follow WHERE id = $1 AND unsubscribed_at IS NULL "
                              "AND confirmed_at IS NOT NULL AND email_hash <> '' AND (email_hash = $2 OR "
                              "($3::bigint IS NOT NULL AND person_id = $3))", fid, ehash, person_id)
    if not row:
        return False
    if change.get("stop") is True:
        stopped = await conn.fetchrow(fl.UNSUB_SQL, fid)
        await _stop_legacy(conn, [stopped["legacy_title_follow_id"]] if stopped else [])
        return True
    # Any JSON can arrive here: a non-object would be a TypeError below (review 2026-11-14 L14).
    if not isinstance(change.get("params") or {}, dict) or not isinstance(change.get("options") or {}, dict):
        raise fl.Invalid("Those choices could not be read.")
    cur = _public({**dict(row), "label": "", "delivery": "digest", "confirmed_at": None})
    # A search's words are its identity (target): changing them is a new follow, not this one.
    new_params = {} if row["kind"] in fl.WORD_SEARCH_KINDS else (change.get("params") or {})
    f = fl.clean(row["kind"], row["target"], {**cur["params"], **new_params},
                 {**cur["options"], **(change.get("options") or {})}, change.get("delivery") or None)
    sets = ["params = $2::jsonb", "options = $3::jsonb"]
    args = [fid, fl.as_json(f["params"]), fl.as_json(f["options"])]
    if change.get("delivery"):
        sets.append("delivery = $4")
        args.append(f["delivery"])
    await conn.execute(f"UPDATE follow SET {', '.join(sets)} WHERE id = $1", *args)
    return True


class ManageIn(BaseModel):
    h: str = Field(..., min_length=16, max_length=80)
    sig: str = Field(..., min_length=8, max_length=64)
    cadence: Optional[str] = Field(None, max_length=10)
    changes: list = Field(default_factory=list)


@router.post("/follows/manage", summary="A reader's own follows from their signed link: list, change, stop (machine key)")
async def manage(request: Request, body: ManageIn):
    await require_editor(request)
    key = _key()
    if not fl.manage_ok(key, body.h, body.sig):
        return _refuse("no_reader", "This link is not valid.", 404)
    conn = await _conn()
    try:
        try:
            async with conn.transaction():
                if body.cadence:
                    await _set_cadence(conn, body.h, body.cadence)
                for c in body.changes[:50]:
                    if isinstance(c, dict) and isinstance(c.get("id"), int) and 1 <= c["id"] <= MAX_ID:
                        await _change(conn, body.h, None, c["id"], c)
        except fl.Invalid as exc:
            return _refuse("invalid", str(exc), 422)
        out = await _of_reader(conn, body.h)
    finally:
        await conn.close()
    # Opened by its own reader, signed in (docs/FOLLOW-ACCOUNTS-PLAN.md §5): the app sends them to
    # /my/following, where everything they follow is in one place. Only on a read, only when the
    # signed-in person's address IS the link's, never while an admin views as someone. Anyone else
    # (signed out, or signed in as someone else) uses the link as before: it needs no sign-in.
    out["yours"] = not body.changes and not body.cadence and await _is_own_link(request, key, body.h)
    return JSONResponse(out, headers=NO_STORE)


async def _is_own_link(request: Request, key, h: str) -> bool:
    if request is None or not (request.headers.get("X-Databook-User") or "").strip() \
            or getattr(request.state, "viewing_as", False):
        return False
    try:
        _, person = await gate(request, "person")
    except HTTPException:
        return False                                    # an expired or refused token: the link still works
    return bool(person and "@" in (person.email or "") and fl.email_hash(key, person.email) == h)


class StopAllIn(BaseModel):
    h: str = Field(..., min_length=16, max_length=80)
    sig: str = Field(..., min_length=8, max_length=64)


@router.post("/follows/stop-all", summary="Stop every follow of one address (a digest's one-click header; machine key)")
async def stop_all(request: Request, body: StopAllIn):
    await require_editor(request)
    if not fl.manage_ok(_key(), body.h, body.sig):
        return _refuse("no_reader", "This link is not valid.", 404)
    conn = await _conn()
    try:
        stopped = await conn.fetch(fl.STOP_ALL_SQL, body.h)
        await _stop_legacy(conn, [s["legacy_title_follow_id"] for s in stopped])
        await conn.execute(fl.PURGE_READER_SQL)
    finally:
        await conn.close()
    logger.info("[follows] a reader stopped every follow (%d)", len(stopped))
    return JSONResponse({"ok": True}, headers=NO_STORE)


async def _person(request: Request):
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(401, "this needs a signed-in person")
    if "@" not in (person.email or ""):
        raise HTTPException(422, "your account has no email address")
    return person


async def _claim(conn, request: Request, ehash: str, person) -> None:
    """Every follower has an account (docs/FOLLOW-ACCOUNTS-PLAN.md): follows made by email with this
    person's verified address before it had an account become theirs (person_id), the first time
    they read their follows signed in. They are listed by address either way; this makes them the
    person's (an address change, /admin/people). Never while an admin views as someone, never moves
    a follow from one person to another (ATTACH_SQL)."""
    if getattr(request.state, "viewing_as", False) if request is not None else False:
        return
    n = await conn.fetchval(fl.ATTACH_SQL, ehash, person.id)
    if n:
        logger.info("[follows] %d follow(s) put on person %s at a sign-in", n, person.id)


UPDATES_SQL = """SELECT id, event, scope, facts, sentence, record_url, source_url, occurred_on, created_at FROM follow_event
WHERE news AND created_at > $1 AND scope && $2::text[] ORDER BY created_at DESC, id DESC LIMIT 2000"""
MY_FOLLOWS_SQL = """SELECT id, kind, target, label, options, params, confirmed_at FROM follow
WHERE (email_hash = $1 OR person_id = $2) AND email_hash <> '' AND confirmed_at IS NOT NULL AND unsubscribed_at IS NULL"""


def _is_new(u: dict, seen) -> bool:
    """Unseen: written after the reader last looked. History from before a follow began never is."""
    return not u.get("before") and (seen is None or dt.datetime.fromisoformat(u["created_at"]) > seen)


async def _updates(conn, ehash: str, person_id) -> tuple[list, object]:
    rows = [dict(r) for r in await conn.fetch(MY_FOLLOWS_SQL, ehash, person_id)]
    for f in rows:
        f["options"], f["params"] = _params(f["options"]), _params(f["params"])
    if not rows:
        return [], None
    keys = sorted(set().union(*[fl.match_keys(f["kind"], f["target"], f["params"]) for f in rows]))
    since = min(f["confirmed_at"] for f in rows) - dt.timedelta(days=fl.HISTORY_DAYS)   # each follow's recent history
    events = [{**dict(e), "facts": _params(e["facts"])} for e in await conn.fetch(UPDATES_SQL, since, keys)]
    seen = await conn.fetchval("SELECT last_seen_at FROM follow_reader WHERE email_hash = $1", ehash)
    return fl.updates_for(rows, events), seen


@router.get("/follows/mine/updates", summary="What changed on the signed-in person's follows, newest first (the Feed, /my)")
async def my_updates(request: Request, kind: str = Query("", pattern="^(|title|list_position|contract|search|job_search|saved_posting|vendor|org|capital_project|place_district|place_building|near|school|facility|council_bill|council_committee|council_member|council_topic|notices|project)$"),
                     limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0, le=5000),
                     mark_seen: bool = Query(False)):
    person = await _person(request)
    key = _key()
    if not key:
        return _refuse("not_configured", "Following is temporarily unavailable.", 503)
    ehash = fl.email_hash(key, person.email)
    conn = await _conn()
    try:
        await _claim(conn, request, ehash, person)
        items, seen = await _updates(conn, ehash, person.id)
        unseen = sum(1 for u in items if _is_new(u, seen))
        if kind:
            items = [u for u in items if u["kind"] == kind]
        # A GET that writes: never while an admin views as someone (review 2026-11-14 M1), whose
        # calls carry the ADMIN's token, so it would mark the admin's own updates seen.
        if mark_seen and not getattr(request.state, "viewing_as", False):
            await conn.execute("INSERT INTO follow_reader (email_hash, last_seen_at) VALUES ($1, now()) ON CONFLICT (email_hash) "
                               "DO UPDATE SET last_seen_at = now()", ehash)
    finally:
        await conn.close()
    page = items[offset:offset + limit]
    for u in page:
        u["new"] = _is_new(u, seen)
    return JSONResponse({"total": len(items), "unseen": unseen, "items": page,
                         "last_seen": seen.isoformat() if seen else None}, headers=NO_STORE)


@router.get("/follows/mine/unseen", summary="How many updates on the signed-in person's follows they have not seen (the account menu)")
async def my_unseen(request: Request):
    person = await _person(request)
    key = _key()
    if not key:
        return _refuse("not_configured", "Following is temporarily unavailable.", 503)
    ehash = fl.email_hash(key, person.email)
    conn = await _conn()
    try:
        items, seen = await _updates(conn, ehash, person.id)
    finally:
        await conn.close()
    return JSONResponse({"unseen": sum(1 for u in items if _is_new(u, seen))}, headers=NO_STORE)


@router.get("/follows/mine", summary="Everything the signed-in person follows, and their digest cadence")
async def mine(request: Request):
    person = await _person(request)
    key = _key()
    if not key:
        return _refuse("not_configured", "Following is temporarily unavailable.", 503)
    conn = await _conn()
    try:
        ehash = fl.email_hash(key, person.email)
        await _claim(conn, request, ehash, person)
        return JSONResponse(await _of_reader(conn, ehash, person.id), headers=NO_STORE)
    finally:
        await conn.close()


class MineIn(BaseModel):
    kind: str = Field(..., max_length=20)
    target: str = Field(..., max_length=60)
    params: dict = Field(default_factory=dict)
    options: dict = Field(default_factory=dict)
    delivery: Optional[str] = Field(None, max_length=12)


@router.post("/follows/mine", summary="Follow in one click, signed in (no confirmation: the account's address is verified)")
async def follow_mine(request: Request, body: MineIn):
    person = await _person(request)
    key = _key()
    if not key:
        return _refuse("not_configured", "Following is temporarily unavailable.", 503)
    try:
        f = fl.creation_defaults(fl.clean(body.kind, body.target, body.params, body.options, body.delivery), body.params)
    except fl.Invalid as exc:
        return _refuse("invalid", str(exc), 422)
    email = person.email.strip().lower()
    emh = fl.email_hash(key, email)
    conn = await _conn()
    try:
        try:
            label = await _label_of(conn, f)
        except fl.Invalid as exc:
            return _refuse("no_target", str(exc), 404)
        active = await conn.fetchval("SELECT count(*) FROM follow WHERE email_hash = $1 AND unsubscribed_at IS NULL", emh)
        if active >= fl.MAX_ACTIVE_PER_ADDRESS:
            return _refuse("too_many", f"You follow {active} things already; stop one first.", 429)
        async with conn.transaction():
            row = await conn.fetchrow(
                "INSERT INTO follow (kind, target, params, options, label, delivery, person_id, email, email_hash, confirmed_at) "
                "VALUES ($1, $2, $3::jsonb, $4::jsonb, $5, $6, $7, $8, $9, now()) "
                "RETURNING id, kind, target, label, delivery, options, params, confirmed_at, email_hash",
                f["kind"], f["target"], fl.as_json(f["params"]), fl.as_json(f["options"]), label, f["delivery"],
                person.id, email, emh)
            await _replace_older(conn, row)
        out = {"ok": True, "follow": _public(row)}
        # The welcome email, signed in too (owner, 2026-11-25), when the follow sends email at all:
        # "No email" (delivery none) gets none. The same payload as the first confirm's.
        if f["delivery"] != "none":
            rows = await conn.fetch(fl.LATELY_SQL, sorted(fl.match_keys(row["kind"], row["target"], _params(row["params"]))))
            params = _params(row["params"])
            out["welcome"] = {"first": True, "kind": row["kind"], "target": row["target"], "label": fl.shown(row["label"]),
                              "url": _url(row["kind"], row["target"], params), "manage": _manage(key, emh),
                              "chosen": fl.chosen(row["kind"], _params(row["options"])), "delivery": row["delivery"],
                              "cadence": await _cadence_of(emh, conn), "email": email,
                              "stop": {"id": row["id"], "sig": fl.unsub_sig(key, row["id"])},
                              "lately": fl.lately(row["kind"], params, rows)}
    finally:
        await conn.close()
    logger.info("[follows] follow %s by person %s (%s)", row["id"], person.id, f["kind"])
    return JSONResponse(out, headers=NO_STORE)


class CadenceIn(BaseModel):
    cadence: str = Field(..., max_length=10)


@router.put("/follows/cadence", summary="The signed-in person's digest: weekly (the default) or daily")
async def cadence(request: Request, body: CadenceIn):
    person = await _person(request)
    key = _key()
    if not key:
        return _refuse("not_configured", "Following is temporarily unavailable.", 503)
    emh = fl.email_hash(key, person.email)
    conn = await _conn()
    try:
        try:
            await _set_cadence(conn, emh, body.cadence)
        except fl.Invalid as exc:
            return _refuse("invalid", str(exc), 422)
        return JSONResponse(await _of_reader(conn, emh, person.id), headers=NO_STORE)
    finally:
        await conn.close()


@router.post("/follows/mine/{fid}", summary="Change how the signed-in person hears about one follow, or stop it")
async def change_mine(request: Request, fid: int, payload: dict = Body(...)):
    person = await _person(request)
    if not 1 <= fid <= MAX_ID:
        return _refuse("no_follow", "That is not one of your follows.", 404)
    if not isinstance(payload, dict):
        return _refuse("invalid", "Those choices could not be read.", 422)
    key = _key()
    if not key:
        return _refuse("not_configured", "Following is temporarily unavailable.", 503)
    emh = fl.email_hash(key, person.email)
    conn = await _conn()
    try:
        try:
            if not await _change(conn, emh, person.id, fid, payload or {}):
                return _refuse("no_follow", "That is not one of your follows.", 404)
        except fl.Invalid as exc:
            return _refuse("invalid", str(exc), 422)
        return JSONResponse(await _of_reader(conn, emh, person.id), headers=NO_STORE)
    finally:
        await conn.close()


# ── the sender (machine key): what is due, and what went ─────────────────────

DUE_FOLLOWS_SQL = """SELECT f.id, f.kind, f.target, f.label, f.delivery, f.options, f.params, f.email, f.email_hash,
       f.confirmed_at, coalesce(r.cadence, 'daily') AS cadence, r.last_digest_at, r.notice
FROM follow f LEFT JOIN follow_reader r ON r.email_hash = f.email_hash
WHERE f.confirmed_at IS NOT NULL AND f.unsubscribed_at IS NULL AND f.email <> '' AND f.delivery = $1
ORDER BY f.id"""
# Newest first; a release is written after its "new" (higher id), so it comes first (due_items).
DUE_EVENTS_SQL = f"""SELECT id, event, scope, facts, sentence, record_url, source_url, occurred_on, created_at
FROM follow_event WHERE news AND created_at > now() - interval '{fl.SEND_WINDOW_DAYS} days' ORDER BY occurred_on DESC NULLS LAST, id DESC"""


def due_items(follows: list, events: list, delivered: set, mode: str, today: dt.date, key,
              told: set = frozenset()) -> list:
    """Each address with its follows and their events not yet sent. Pure: rows in, payload out.
    A digest goes only to readers whose cadence is due today and who had none today.
    The weekly postings summary (J-migrate) rides in the digest run on its day, for a weekly-summary
    title follow whatever its delivery (right away or digest; "No email" is never fetched) and
    whatever the reader's cadence; `told` holds the follows that have had a summary already (the
    first one explains the change)."""
    by_email: dict = {}
    for f in follows:
        f = dict(f)
        f["label"] = fl.shown(f.get("label"))             # City names in normal case (design review M6), display only
        f["options"] = f["options"] if isinstance(f["options"], dict) else json.loads(f["options"] or "{}")
        f["params"] = f["params"] if isinstance(f["params"], dict) else json.loads(f["params"] or "{}")
        summary_only = mode == "digest" and f["delivery"] != "digest"     # a right-away title follow: its summary only
        if f.get("cadence") == "none":
            continue                                       # No email: the feed only (§3b)
        if mode == "digest":
            last = f.get("last_digest_at")
            if last and last.date() >= today:
                continue
            summary_due = fl.is_summary_day(today) and f["kind"] == "title" and fl.postings_mode(f) == "weekly"
            # A saved posting's notice is about the next three days: it goes in that day's email,
            # whatever the reader's cadence (§3a J4: "in that day's email").
            today_due = fl.is_digest_day(f["cadence"], today) or f["kind"] == "saved_posting"
            if not summary_due and (summary_only or not today_due):
                continue
            if summary_due and not today_due:
                summary_only = True
        keys = fl.match_keys(f["kind"], f["target"], f["params"])
        mine, released, postings = [], set(), []
        for e in events:
            if not fl.is_since(f, e) or not keys & set(e["scope"]):
                continue
            e = {**dict(e), "facts": e["facts"] if isinstance(e["facts"], dict) else json.loads(e["facts"] or "{}"),
                 "sentence": fl.shown(e["sentence"])}
            if (f["id"], e["id"]) in delivered:
                if e["event"] == "solicitation_released":          # sent before: its "new" twin stays unsent
                    released.add(e["facts"].get("epin"))
                continue
            if mode == "digest" and e["event"] == "posting_new" and fl.postings_mode(f) == "weekly":
                postings.append(e)                                 # held for the summary
                continue
            if summary_only or not fl.wants(f, e):
                continue
            # A solicitation first seen already released is one piece of news, not two.
            epin = e["facts"].get("epin") if e["event"].startswith("solicitation_") else None
            if epin and e["event"] == "solicitation_new" and epin in released:
                continue
            if epin and e["event"] == "solicitation_released":
                released.add(epin)
            mine.append({"id": e["id"], "event": e["event"], "sentence": e["sentence"], "personal": fl.shown(fl.personal_line(f, e)),
                         "record_url": e["record_url"], "source_url": e["source_url"],
                         "occurred_on": e["occurred_on"].isoformat() if e["occurred_on"] else None})
        if mode == "digest" and fl.is_summary_day(today):
            summary = fl.postings_summary(f, postings, f["id"] not in told, key)
            if summary:
                mine.insert(0, summary)
        if f["kind"] == "org":
            # An organization's job postings: more than 5 in one email is one line (§5a row 5: rolled up).
            posts = [m for m in mine if m["event"] == "posting_new"]
            if len(posts) > fl.ROLLUP_ABOVE:
                rolled = fl.search_rollup(f["label"], posts, fl.org_url(f["target"], (f["params"] or {}).get("slug"), "jobs"),
                                          f"{len(posts)} new City job postings at {f['label']}")
                mine = [rolled] + [m for m in mine if m["event"] != "posting_new"]
        if f["kind"] == "job_search" and len(mine) > fl.ROLLUP_ABOVE:
            mine = [fl.search_rollup(f["label"], mine, _url(f["kind"], f["target"], f["params"]))]
        if not mine:
            continue
        reader = by_email.setdefault(f["email_hash"], {"email": f["email"], "email_hash": f["email_hash"],
                                                       "notice": f.get("notice"),
                                                       "cadence": f["cadence"], "manage": _manage(key, f["email_hash"]),
                                                       "follows": []})
        reader["follows"].append({"id": f["id"], "kind": f["kind"], "group": fl.KIND_SPECS.get(f["kind"], {}).get("group", "more"),
                                  "label": f["label"], "url": _url(f["kind"], f["target"], f["params"]),
                                  "unsub_sig": fl.unsub_sig(key, f["id"]), "events": mine})
    return list(by_email.values())


async def _daily_retention(conn) -> None:
    """Old site versions and never-used connector clients (modules/retention, review 2026-11-14
    L12), run from this DAILY call (the digest, cron 20 13 * * *) rather than a cron of its own.
    A failure is an ERROR (a Sentry event) and never stops the digest."""
    try:
        done = await retention.run(conn, apply=True)
        logger.info("[retention] deleted %d site version(s) and %d unused connector client(s)",
                    done["site_versions"], done["connector_clients"])
    except Exception as e:  # noqa: BLE001 - the digest still goes out
        logger.error("[retention] failed: %s: %s", type(e).__name__, e)


@router.get("/restricted/follows/due", summary="Who to tell what, right away or in the digest (the app's command; machine key)")
async def due(request: Request, mode: str = Query("immediate", pattern="^(immediate|digest)$")):
    await require_editor(request)
    key = _key()
    if not key:
        return _refuse("not_configured", "FOLLOW_SECRET is not set.", 503)
    conn = await _conn()
    try:
        follows = await conn.fetch(DUE_FOLLOWS_SQL, mode)
        events = await conn.fetch(DUE_EVENTS_SQL) if follows else []
        if mode == "digest" and fl.is_summary_day(dt.date.today()):
            # The weekly postings summary goes to right-away title follows too (J-migrate).
            follows = list(follows) + [f for f in await conn.fetch(DUE_FOLLOWS_SQL, "immediate") if f["kind"] == "title"]
            events = await conn.fetch(DUE_EVENTS_SQL) if follows else []
        delivered = {(r["follow_id"], r["event_id"]) for r in await conn.fetch(
            "SELECT follow_id, event_id FROM follow_delivery WHERE follow_id = ANY($1::bigint[])",
            [f["id"] for f in follows])} if follows else set()
        told = {r["follow_id"] for r in await conn.fetch(
            "SELECT DISTINCT d.follow_id FROM follow_delivery d JOIN follow_event e ON e.id = d.event_id "
            "WHERE e.event = 'posting_new' AND d.follow_id = ANY($1::bigint[])", [f["id"] for f in follows])} if follows else set()
        await conn.execute(fl.PURGE_SQL)
        await conn.execute(fl.PURGE_DELIVERY_SQL)
        await conn.execute(fl.PURGE_READER_SQL)
        # title_follow's own purge (an address never confirmed goes after 7 days) ran only from
        # /restricted/title-follow/due, which nothing calls since the move: this daily run is its
        # caller now (review 2026-11-14 L6).
        if await _has_legacy(conn):
            await conn.execute(tf.PURGE_SQL)
        if mode == "digest":
            await _daily_retention(conn)
        readers = due_items(follows, events, delivered, mode, dt.date.today(), key, told)
        # An address that bounced or complained is mailed nothing (siterecommend.stops, the one
        # question every sender asks; review 2026-11-22 C7, the rest of 11-20 M6). Its follows
        # stay: the reader can see them signed in, and a later address change is theirs to make.
        kept = [r for r in readers if not await sr.stops(conn, r["email"], "notice")]
        if len(kept) < len(readers):
            logger.info("[follows] %d reader(s) skipped: the address bounced or complained", len(readers) - len(kept))
    finally:
        await conn.close()
    return JSONResponse({"mode": mode, "readers": kept}, headers=NO_STORE)


class PostingsIn(BaseModel):
    id: int = Field(..., ge=1, le=MAX_ID)
    action: str = Field(..., max_length=10)
    sig: str = Field(..., max_length=64)
    apply: bool = False


@router.post("/follows/postings", summary="A weekly postings summary's one-click link: stop postings, or get them daily (machine key)")
async def postings_link(request: Request, body: PostingsIn):
    """`stop`: the follow no longer hears job postings (the title's other news stays). `daily`: it
    hears each posting, and the address's email becomes daily (§3b: the account has one cadence).
    Without `apply`, names the follow for the button page and changes nothing (a mail scanner opens
    every GET)."""
    await require_editor(request)
    key = _key()
    if not key or not fl.postings_ok(key, body.id, body.action, body.sig):
        return _refuse("invalid", "This link is not valid.", 404)
    conn = await _conn()
    try:
        row = await conn.fetchrow("SELECT id, kind, target, label, options, params, email_hash FROM follow "
                                  "WHERE id = $1 AND unsubscribed_at IS NULL AND kind = 'title'", body.id)
        if not row:
            return _refuse("gone", "This follow has stopped.", 404)
        out = {"ok": True, "label": fl.shown(row["label"]), "url": _url("title", row["target"]), "action": body.action,
               "manage": _manage(key, row["email_hash"]), "applied": False}
        if body.apply:
            options, params = _params(row["options"]), _params(row["params"])
            async with conn.transaction():
                if body.action == "stop":
                    options["posting_new"] = False
                    await conn.execute("UPDATE follow SET options = $2::jsonb WHERE id = $1", row["id"], fl.as_json(options))
                else:
                    options["posting_new"] = True
                    params["postings"] = "each"
                    await conn.execute("UPDATE follow SET options = $2::jsonb, params = $3::jsonb WHERE id = $1",
                                       row["id"], fl.as_json(options), fl.as_json(params))
                    await _set_cadence(conn, row["email_hash"], "daily")
            out["applied"] = True
            logger.info("[follows] postings %s on follow %s", body.action, row["id"])
    finally:
        await conn.close()
    return JSONResponse(out, headers=NO_STORE)


class SentIn(BaseModel):
    mode: str = Field(..., pattern="^(immediate|digest)$")
    items: list = Field(default_factory=list)          # [[follow_id, event_id], ...]
    readers: list = Field(default_factory=list)        # email hashes whose digest went


@router.post("/restricted/follows/sent", summary="Record what the app sent (machine key)")
async def sent(request: Request, body: SentIn):
    await require_editor(request)
    pairs = [(int(a), int(b)) for a, b in (p for p in body.items if isinstance(p, list) and len(p) == 2)]
    conn = await _conn()
    try:
        async with conn.transaction():
            await conn.executemany("INSERT INTO follow_delivery (follow_id, event_id, mode) VALUES ($1, $2, $3) "
                                   "ON CONFLICT DO NOTHING", [(a, b, body.mode) for a, b in pairs])
            for h in [h for h in body.readers if isinstance(h, str)][:5000]:
                await conn.execute("UPDATE follow_reader SET notice = NULL WHERE email_hash = $1", h)   # told once (§3b)
                await conn.execute("INSERT INTO follow_reader (email_hash, last_digest_at) VALUES ($1, now()) "
                                   "ON CONFLICT (email_hash) DO UPDATE SET last_digest_at = now()", h)
    finally:
        await conn.close()
    return JSONResponse({"ok": True, "recorded": len(pairs)}, headers=NO_STORE)


class AttachIn(BaseModel):
    email: str = Field(..., max_length=fl.MAX_EMAIL * 2)
    person_id: int = Field(..., ge=1, le=MAX_ID)


@router.post("/restricted/follows/attach", summary="Put an address's follows on its Databook account (the app, at a confirm or a sign-in; machine key)")
async def attach(request: Request, body: AttachIn):
    """Every follower has an account (docs/FOLLOW-ACCOUNTS-PLAN.md): the app made or found the person
    for a verified address (a confirm link pressed, or a sign-in) and tells us its id. Only follows
    with no person yet, and not stopped, take it: a follow never moves from one person to another."""
    await require_editor(request)
    key = _key()
    if not key:
        return _refuse("not_configured", "Following is temporarily unavailable.", 503)
    email = (body.email or "").strip().lower()
    if "@" not in email:
        return _refuse("invalid", "That is not an email address.", 422)
    conn = await _conn()
    try:
        n = await conn.fetchval(fl.ATTACH_SQL, fl.email_hash(key, email), body.person_id)
    finally:
        await conn.close()
    if n:
        logger.info("[follows] %d follow(s) put on person %s", n, body.person_id)
    return JSONResponse({"ok": True, "attached": int(n or 0)}, headers=NO_STORE)


class ProjectPostIn(BaseModel):
    project: str = Field(..., max_length=64)
    slug: str = Field(..., max_length=200)
    title: str = Field(..., max_length=400)
    url: str = Field(..., max_length=500)


@router.post("/restricted/follows/project-post", summary="A project's post, published: one follow event (the app, at publish; machine key)")
async def project_post(request: Request, body: ProjectPostIn):
    """docs/TASKS-PLAN.md §4: a post is in the Feed the moment its admin publishes it, and in the next daily
    email. The app has already checked the post is public (ProjectPosts::post). Once per post (its dedupe)."""
    await require_editor(request)
    try:
        project, _ = fl._t_project(body.project, {})
    except fl.Invalid as exc:
        return _refuse("invalid", str(exc), 422)
    # The post's address must be on this project's site; the event carries it on the public host either way.
    path, root = urlsplit(body.url).path, urlsplit(fl.project_url(project)).path
    if not path.startswith(root + "/"):
        return _refuse("invalid", "The post's address is not this project's.", 422)
    url = fl.project_url(project) + path[len(root):]
    conn = await _conn()
    try:
        m = await _project_manifest(conn, project)
        if m is None or fl.project_private(m):
            return _refuse("no_target", "That project is not public: its posts are not followed.", 404)
        e = fl.project_post_event(project, fl.project_name(m, project), body.slug, body.title, url,
                                  dt.datetime.now(ZoneInfo("America/New_York")).date())
        made = await conn.fetchval(fl.INSERT_EVENT_SQL, *fl.event_args(e, True)) is not None
    finally:
        await conn.close()
    return JSONResponse({"ok": True, "made": made}, headers=NO_STORE)


class GrantIn(BaseModel):
    project: str = Field(..., max_length=64)
    email: str = Field(..., max_length=320)
    person_id: int | None = Field(None, ge=1, le=MAX_ID)
    delivery: str = Field("digest", max_length=12)
    # `member`: the follow a project grant makes (owner, 2026-12-04), stopped when the person's last grant on
    # the project goes (/restricted/follows/project-leave). Absent: a subscription's, never ended by a grant.
    via: Optional[str] = Field(None, max_length=12)


@router.post("/restricted/follows/project-grant", summary="Follow a project for a person the app vouches for: a Member (any project grant), a confirmed subscriber (machine key)")
async def project_grant(request: Request, body: GrantIn):
    """A `project` follow made by the app, not by the person's own click: a Member's automatic follow (every project
    grant, member, manager or project-admin: owner 2026-12-04, "always in your feed while you're a member"; via=member)
    and the migration of confirmed project subscriptions. Their address is proved (a sign-in, a confirm link, an
    invitation), so the follow is confirmed. An active follow of the same project by the same address (or person) is
    left as it is (its choices are the person's); none is ever made for a private project. A membership follow is never
    made over the person's own stop (`kept_stop`: 'project', they stopped a follow of this project, or 'all', Stop all;
    fl.KEPT_STOP_SQL); a membership that ends (`left`) is not their stop, so a later grant follows again."""
    await require_editor(request)
    key = _key()
    if not key:
        return _refuse("not_configured", "Following is temporarily unavailable.", 503)
    email = (body.email or "").strip().lower()
    if "@" not in email:
        return _refuse("invalid", "That is not an email address.", 422)
    if body.via is not None and body.via not in fl.VIAS:
        return _refuse("invalid", "A follow is made by membership or by a subscription.", 422)
    if body.via == fl.VIA_MEMBER and body.person_id is None:
        return _refuse("invalid", "A membership follow is a person's: their id is required.", 422)
    try:
        f = fl.creation_defaults(fl.clean("project", body.project, {}, None, body.delivery), {})
    except fl.Invalid as exc:
        return _refuse("invalid", str(exc), 422)
    emh = fl.email_hash(key, email)
    conn = await _conn()
    try:
        try:
            label = await _label_of(conn, f)
        except fl.Invalid as exc:
            return _refuse("no_target", str(exc), 404)
        if await conn.fetchval("SELECT 1 FROM follow WHERE (email_hash = $1 OR ($3::bigint IS NOT NULL AND person_id = $3)) "
                               "AND email_hash <> '' AND kind = 'project' AND target = $2 "
                               "AND confirmed_at IS NOT NULL AND unsubscribed_at IS NULL", emh, f["target"], body.person_id):
            return JSONResponse({"ok": True, "made": False}, headers=NO_STORE)
        if body.via == fl.VIA_MEMBER:
            why = await conn.fetchval(fl.KEPT_STOP_SQL, body.person_id, f["target"], emh)
            if why:
                return JSONResponse({"ok": True, "made": False, "kept_stop": why}, headers=NO_STORE)
        row = await conn.fetchrow(
            "INSERT INTO follow (kind, target, params, options, label, delivery, person_id, email, email_hash, confirmed_at, via) "
            "VALUES ('project', $1, '{}'::jsonb, $2::jsonb, $3, $4, $5, $6, $7, now(), $8) RETURNING id",
            f["target"], fl.as_json(f["options"]), label, f["delivery"], body.person_id, email, emh, body.via)
    finally:
        await conn.close()
    logger.info("[follows] project follow %s granted (%s%s)", row["id"], f["target"], ", membership" if body.via else "")
    return JSONResponse({"ok": True, "made": True, "id": row["id"]}, headers=NO_STORE)


@router.get("/restricted/follows/member-follows", summary="The live membership follows (person, project) and which projects can be followed (the backfill; machine key)")
async def member_follows(request: Request, projects: str = Query("", max_length=4000)):
    """For `follows:project-members`: every live via=member follow as (project, person_id), never an address, so the
    app can end the ones whose person holds no live grant any more (an expired grant, a disabled account); and, for
    the projects named (comma-separated), whether each can be followed (a public live site: PUBLIC ONLY above)."""
    await require_editor(request)
    names = []
    for p in [x for x in projects.split(",") if x.strip()][:500]:
        try:
            names.append(fl._t_project(p, {})[0])
        except fl.Invalid:
            return _refuse("invalid", "That is not a project.", 422)
    conn = await _conn()
    try:
        rows = await conn.fetch(fl.MEMBER_FOLLOWS_SQL)
        followable = {}
        for p in names:
            m = await _project_manifest(conn, p)
            followable[p] = m is not None and not fl.project_private(m)
    finally:
        await conn.close()
    return JSONResponse({"follows": [{"project": r["project"], "person_id": int(r["person_id"])} for r in rows],
                         "followable": followable}, headers=NO_STORE)


class ProjectLeaveIn(BaseModel):
    project: str = Field(..., max_length=64)
    person_id: int = Field(..., ge=1, le=MAX_ID)


@router.post("/restricted/follows/project-leave", summary="A person holds no grant on a project any more: end their membership follow of it (machine key)")
async def project_leave(request: Request, body: ProjectLeaveIn):
    """"While you're a member" (owner, 2026-12-04): the app asks here when it revoked a person's LAST grant on a
    project (App\\Identity\\ProjectFollows). Only the follow membership made (via=member) ends; a follow the person
    made themselves, or a subscription's, is theirs and stays. Re-runnable: a second call stops nothing."""
    await require_editor(request)
    try:
        project, _ = fl._t_project(body.project, {})
    except fl.Invalid as exc:
        return _refuse("invalid", str(exc), 422)
    conn = await _conn()
    try:
        n = await conn.fetchval(fl.PROJECT_LEAVE_SQL, body.person_id, project)
    finally:
        await conn.close()
    if n:
        logger.info("[follows] membership follow of %s stopped for person %s", project, body.person_id)
    return JSONResponse({"ok": True, "stopped": int(n or 0)}, headers=NO_STORE)


class ProjectStopIn(BaseModel):
    project: str = Field(..., max_length=64)
    email: str = Field(..., max_length=320)


@router.post("/restricted/follows/project-stop", summary="Stop an address's follow of a project (an old subscription's stop link; machine key)")
async def project_stop(request: Request, body: ProjectStopIn):
    """Stop links emailed before Phase 4 name a subscription row; the app stops the row and asks here to stop
    the follow it became, so a link already in someone's inbox keeps working."""
    await require_editor(request)
    key = _key()
    if not key:
        return _refuse("not_configured", "Following is temporarily unavailable.", 503)
    try:
        project, _ = fl._t_project(body.project, {})
    except fl.Invalid as exc:
        return _refuse("invalid", str(exc), 422)
    conn = await _conn()
    try:
        n = await conn.fetchval(
            "WITH s AS (UPDATE follow SET unsubscribed_at = now(), email = '', email_hash = '', ip_hash = '', params = '{}'::jsonb "
            "WHERE email_hash = $1 AND kind = 'project' AND target = $2 AND unsubscribed_at IS NULL RETURNING 1) SELECT count(*) FROM s",
            fl.email_hash(key, (body.email or "").strip().lower()), project)
    finally:
        await conn.close()
    return JSONResponse({"ok": True, "stopped": int(n or 0)}, headers=NO_STORE)


@router.get("/restricted/follows/project-followers", summary="How many follow a project: counts only (Manage site; machine key)")
async def project_followers(request: Request, project: str = Query(..., max_length=64)):
    await require_editor(request)
    try:
        project, _ = fl._t_project(project, {})
    except fl.Invalid as exc:
        return _refuse("invalid", str(exc), 422)
    conn = await _conn()
    try:
        row = await conn.fetchrow(
            "SELECT count(*) FILTER (WHERE confirmed_at IS NOT NULL AND unsubscribed_at IS NULL) AS following, "
            "count(*) FILTER (WHERE confirmed_at IS NOT NULL AND unsubscribed_at IS NULL AND delivery <> 'none') AS by_email, "
            "count(*) FILTER (WHERE confirmed_at IS NULL AND unsubscribed_at IS NULL) AS waiting, "
            "count(*) FILTER (WHERE unsubscribed_at IS NOT NULL) AS stopped "
            "FROM follow WHERE kind = 'project' AND target = $1", project)
    finally:
        await conn.close()
    return JSONResponse({k: int(row[k] or 0) for k in row.keys()}, headers=NO_STORE)


# D5 (PROJECT-UPDATES-PLAN), re-decided by the owner 2026-12-03: a project's export is its FOLLOWERS (project
# subscriptions became `project` follows in #1574), and only the ones who get email (a feed-only follower never asked
# to be written to). Still off per project until a Databook admin turns the switch on (the app checks it, in
# `accounts`) and logged there; here the person must be that project's Project admin. Addresses only, never logged.
PROJECT_EXPORT_SQL = ("SELECT email FROM follow WHERE kind = 'project' AND target = $1 AND confirmed_at IS NOT NULL "
                      "AND unsubscribed_at IS NULL AND delivery <> 'none' AND email <> '' "
                      "GROUP BY email ORDER BY min(created_at), email")


@router.get("/restricted/follows/project-export", summary="A project's followers who get email, for its export (its Project admin)")
async def project_export(request: Request, project: str = Query(..., max_length=64)):
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(403, "a signed-in person is required (the app sent no X-Databook-User)")
    try:
        project, _ = fl._t_project(project, {})
    except fl.Invalid as exc:
        return _refuse("invalid", str(exc), 422)
    try:
        from modules import projectsites as ps
    except ImportError:  # pragma: no cover
        import projectsites as ps
    if not ps.project_access(person, project)["project_admin"]:
        raise HTTPException(403, "only this project's Project admin may export its followers")
    conn = await _conn()
    try:
        rows = await conn.fetch(PROJECT_EXPORT_SQL, project)
    finally:
        await conn.close()
    logger.info("[follows] project export of %s: %d addresses", project, len(rows))
    return JSONResponse({"ok": True, "emails": [r["email"] for r in rows]}, headers=NO_STORE)


@router.get("/restricted/follows/without-account", summary="Addresses with a confirmed follow and no account yet (the app's one-time backfill; machine key)")
async def without_account(request: Request):
    """Owner, 2026-11-25: the followers from before accounts gave their address too, so they get an
    account without being asked again. The app's `follows:make-accounts` reads these addresses, makes
    or finds each one's person and attaches it. The machine key only, never cached, never logged."""
    await require_editor(request)
    conn = await _conn()
    try:
        rows = await conn.fetch(fl.WITHOUT_ACCOUNT_SQL)
    finally:
        await conn.close()
    return JSONResponse({"ok": True, "emails": [r["email"] for r in rows]}, headers=NO_STORE)


@router.get("/restricted/follows/stats", summary="How following is going, counted from the store (machine key)")
async def stats(request: Request):
    await require_editor(request)
    conn = await _conn()
    try:
        row = await conn.fetchrow(fl.STATS_SQL)
        events = await conn.fetchrow("SELECT count(*) FILTER (WHERE created_at > now() - interval '7 days' AND news) AS events_7d, "
                                     "max(created_at) AS newest FROM follow_event")
        # Each follow email by type over 7 and 30 days (/admin/emails): counts only, never an address.
        emails = fl.email_counts(await conn.fetchrow(fl.EMAIL_COUNTS_SQL))
    finally:
        await conn.close()
    return JSONResponse({**{k: int(row[k] or 0) for k in row.keys()}, "events_7d": int(events["events_7d"] or 0),
                         "newest_event": events["newest"].isoformat() if events["newest"] else None,
                         "emails": emails}, headers=NO_STORE)


@router.get("/restricted/follows/overview", summary="Who follows what, counted: kinds, readers, weeks, most followed (/admin/people; a signed-in admin)")
async def admin_overview(request: Request):
    """/admin/people/following (owner, 2026-12-07): counts and the follows' own labels, never an address.
    Still a signed-in admin's, as the followers list is: what a few people follow, with a building's or
    a search's label, can point at who they are. Never cached; never under the edge-cached /oce/."""
    _, person = await gate(request, "admin")
    if person is None:
        raise HTTPException(403, "a signed-in person is required (the app sent no X-Databook-User)")
    conn = await _conn()
    try:
        kinds = await conn.fetch(fl.OVERVIEW_KINDS_SQL)
        readers = await conn.fetchrow(fl.OVERVIEW_READERS_SQL)
        weeks = await conn.fetch(fl.OVERVIEW_GROWTH_SQL)
        top = await conn.fetch(fl.OVERVIEW_TOP_SQL, list(fl.UNRANKED_KINDS), fl.OVERVIEW_TOP)
    finally:
        await conn.close()
    return JSONResponse({"overview": fl.overview(kinds, readers, weeks, top)}, headers=NO_STORE)


@router.get("/restricted/follows/followers", summary="Every follower address, grouped (/admin/people; a signed-in admin)")
async def admin_followers(request: Request):
    """/admin/people's Followers: each address that asked to follow something, with what and in
    what state. Addresses are personal data, so the machine key alone is not enough: the app must
    send a signed-in person holding the admin grant (as /review/track-record does)."""
    _, person = await gate(request, "admin")
    if person is None:
        raise HTTPException(403, "a signed-in person is required (the app sent no X-Databook-User)")
    conn = await _conn()
    try:
        rows = await conn.fetch(fl.FOLLOWERS_SQL)
    finally:
        await conn.close()
    return JSONResponse({"followers": fl.followers(rows)}, headers=NO_STORE)


# ── public: feeds and the list-tracking form's agencies (no personal data) ────

@router.get("/oce/follows/feed", summary="A title's, list's, contract's, capital project's or district's news, newest first (public; the Atom feeds)")
async def feed(key: str = Query(..., max_length=40), limit: int = Query(50, ge=1, le=100)):
    try:
        k = fl.feed_key(key)
    except fl.Invalid as exc:
        raise HTTPException(422, str(exc))
    conn = await _conn()
    try:
        if k.startswith("contract:"):
            title_code = None
            title = await conn.fetchval(f"SELECT contract_title FROM ({contractgrain.current_sql('WHERE contract_id = $1')}) c",
                                        k.split(":", 1)[1])
        elif k.startswith("capital:"):
            title_code = None
            ak, _, fid = k.split(":", 1)[1].partition("|")
            title = await conn.fetchval("SELECT coalesce(nullif(description, ''), fms_id) FROM capital_projects "
                                        "WHERE agency_key = $1 AND fms_id = $2", ak, fid)
        elif k.startswith("district:"):
            title_code = None
            d = k.split(":", 1)[1]
            t, _, n = d.partition(":")
            title = fl.district_label(d) if await conn.fetchval(
                "SELECT 1 FROM capital_project_districts WHERE dist_type = $1 AND dist = $2 LIMIT 1", t, n) else None
        else:
            title_code = k.split("|")[-1] if k.startswith("list:") else k.split(":")[1]
            title = await conn.fetchval("SELECT title FROM title_summary WHERE title_code = $1", title_code)
        if not title:
            raise HTTPException(404, "not found")
        rows = await conn.fetch(
            "SELECT id, event, sentence, record_url, source_url, occurred_on, created_at FROM follow_event "
            # News only (2026-11-25): a detector's first run (news = false) is what was already
            # there and never sent to a follower, so a new subscriber's reader showed it as a backlog.
            "WHERE scope @> ARRAY[$1]::text[] AND news ORDER BY coalesce(occurred_on, created_at::date) DESC, id DESC LIMIT $2", k, limit)
    finally:
        await conn.close()
    return {"key": k, "title_code": title_code, "title": fl._readable(title),
            "events": [{"id": r["id"], "event": r["event"], "sentence": fl.shown(r["sentence"]), "record_url": r["record_url"],
                        "source_url": r["source_url"], "occurred_on": r["occurred_on"].isoformat() if r["occurred_on"] else None,
                        "created_at": r["created_at"].isoformat()} for r in rows]}


@router.get("/oce/follows/solicitations-feed", summary="New and released solicitations matching a search (public; Atom)")
async def solicitations_feed(q: str = Query("", max_length=fl.MAX_SEARCH), method: str = Query("", max_length=fl.MAX_SEARCH),
                             industry: str = Query("", max_length=fl.MAX_SEARCH), limit: int = Query(50, ge=1, le=100)):
    params = {k: v.strip() for k, v in (("q", q), ("method", method), ("industry", industry)) if v.strip()}
    conn = await _conn()
    try:
        rows = await conn.fetch(
            "SELECT id, event, sentence, record_url, source_url, occurred_on, created_at, facts FROM follow_event "
            "WHERE event IN ('solicitation_new', 'solicitation_released') AND news ORDER BY created_at DESC, id DESC LIMIT 2000")
    finally:
        await conn.close()
    out = []
    for r in rows:
        if params and not fl.search_matches(params, _params(r["facts"])):
            continue
        out.append({"id": r["id"], "event": r["event"], "sentence": fl.shown(r["sentence"]), "record_url": r["record_url"],
                    "source_url": r["source_url"], "occurred_on": r["occurred_on"].isoformat() if r["occurred_on"] else None,
                    "created_at": r["created_at"].isoformat()})
        if len(out) >= limit:
            break
    return {"key": "solicitations", "title": fl.search_label(params) if params else "Solicitations", "events": out}


@router.get("/oce/follows/popular", summary="The most-followed titles: counts only, each with at least POPULAR_MIN followers (public)")
async def popular(limit: int = Query(5, ge=1, le=20)):
    conn = await _conn()
    try:
        rows = await conn.fetch(
            "SELECT f.target AS title_code, s.title, count(*) AS followers FROM follow f "
            "JOIN title_summary s ON s.title_code = f.target WHERE f.kind = 'title' AND f.confirmed_at IS NOT NULL "
            "AND f.unsubscribed_at IS NULL GROUP BY 1, 2 HAVING count(*) >= $1 ORDER BY 3 DESC, 1 LIMIT $2",
            fl.POPULAR_MIN, limit)
    finally:
        await conn.close()
    return {"titles": [{"title_code": r["title_code"], "title": fl._readable(r["title"]), "followers": int(r["followers"])}
                       for r in rows]}


COUNCIL_FIND_MAX = 10


@router.get("/oce/follows/council-find", summary="Council bills, committees and members to follow, by bill number or words (public)")
async def council_find(q: str = Query(..., min_length=2, max_length=120)):
    """For Following's "Follow something new": a bill by its number ("Int 994-2024", "994-2024") or by words in
    its name and title (newest first), and committees whose name holds the words. Public data."""
    q = q.strip()
    conn = await _conn()
    try:
        q_file = None
        try:
            file = q_file = fl.council_file(q)
            bills = await conn.fetch("SELECT file, name, status, committee FROM council_bills WHERE file = $1", file)
        except fl.Invalid:
            words = [w for w in re.findall(r"[A-Za-z0-9]{3,}", q)][:6]
            bills = [] if not words else await conn.fetch(
                "SELECT file, name, status, committee FROM council_bills WHERE "
                + " AND ".join(f"(name ILIKE ${i + 1} OR title ILIKE ${i + 1})" for i in range(len(words)))
                + f" ORDER BY intro_date DESC NULLS LAST LIMIT {COUNCIL_FIND_MAX}", *[f"%{w}%" for w in words])
        words = [w for w in re.findall(r"[A-Za-z]{3,}", q) if w.lower() not in ("committee", "the", "and")][:4]
        committees = [] if not words else await conn.fetch(
            "SELECT committee, count(*) AS bills FROM council_bills WHERE committee ~ '^(Committee|Subcommittee) on ' AND "
            + " AND ".join(f"committee ILIKE ${i + 1}" for i in range(len(words)))
            + " GROUP BY 1 ORDER BY 2 DESC LIMIT 5", *[f"%{w}%" for w in words])
        # Sitting Council members whose name holds every word (the `council_member` follow; `council_members`, loaded
        # with the bills). Before its first load there is no table, and no member is offered.
        names = [] if bills and bills[0]["file"] == q_file else [w for w in re.findall(r"[A-Za-z]{2,}", q)][:4]
        members = [] if not names or not await conn.fetchval("SELECT to_regclass('public.council_members') IS NOT NULL") else \
            await conn.fetch("SELECT slug, name, cardinality(committees) AS committees FROM council_members WHERE current AND "
                             + " AND ".join(f"name ILIKE ${i + 1}" for i in range(len(names)))
                             + " ORDER BY name LIMIT 5", *[f"%{w}%" for w in names])
    finally:
        await conn.close()
    return {"bills": [{"file": r["file"], "name": fl._clip(r["name"] or "", 140), "status": r["status"],
                       "committee": r["committee"], "url": fl.council_bill_url(r["file"])} for r in bills],
            "committees": [{"name": r["committee"], "bills": int(r["bills"])} for r in committees],
            "members": [{"slug": r["slug"], "name": r["name"], "label": fl.member_label(r["name"]),
                         "committees": int(r["committees"] or 0)} for r in members]}


@router.get("/oce/follows/list-agencies", summary="For each active list of a title, the agencies certified from it so far (public)")
async def list_agencies(title: str = Query(..., max_length=8)):
    try:
        code = fl.title_code(title)
    except fl.Invalid as exc:
        raise HTTPException(422, str(exc))
    conn = await _conn()
    try:
        rows = await conn.fetch(
            f"SELECT c.exam_key, c.agency_code, {orgname.sql('w')} AS name, "
            "       max(c.reached) AS reached, max(c.certified) AS last_certified "
            "FROM list_certification c LEFT JOIN wegov_orgs w ON w.id::text = c.org_id "
            "WHERE c.title_code = $1 AND c.agency_code IS NOT NULL GROUP BY 1, 2, 3 ORDER BY 1, 3", code)
    finally:
        await conn.close()
    out: dict = {}
    for r in rows:
        out.setdefault(r["exam_key"], []).append({
            "agency": r["agency_code"], "name": r["name"] or f"Agency {r['agency_code']}",
            "reached": float(r["reached"]) if r["reached"] is not None else None,
            "last_certified": r["last_certified"].isoformat() if r["last_certified"] else None})
    return {"title_code": code, "lists": out}
