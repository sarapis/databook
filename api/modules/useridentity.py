"""Who is acting: a person, proven by the IdP, never a name the app forwards.

docs/VOLUNTEER-ANNOTATION-PLAN.md §4.1: "The API trusts tokens, not forwarded
names." The app (databook.nyc) signs people in through accounts.databook.nyc and
forwards the person's ACCESS TOKEN in the `X-Databook-User` header, alongside its
own machine credential. This module verifies that token locally against the IdP's
published keys (no network call per request once the keys are cached), resolves
it to a `person` in the `accounts` database, and loads their active grants.

The machine credential still gates the endpoint (`org_admin.require_editor`); this
decides WHO is acting and WHAT they may do.

⚠ A header that is PRESENT BUT INVALID is a 401, never a quiet fall back to the
legacy forwarded name. Falling back would let an expired or forged token act with
the machine credential's full power under whatever name the app sent.

⚠ The audience is the app's client id (`databook-web`), not the plan's sketched
`databook-api`: Authentik stamps an access token's `aud` with the client that
requested it, and a second audience would need a second provider for no gain,
since only the app ever calls these endpoints with a user token.
"""
from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urlsplit

import jwt
from fastapi import HTTPException, Request

logger = logging.getLogger(__name__)

HEADER = "X-Databook-User"
# Every role a grant row may hold (modules/access.ROLES; the app's People::ROLES and the
# grants_role_check constraint match it: test_role_lists.py). Legacy roles leave after P4.
ROLES = ("admin", "moderator", "ai", "member", "manager", "project-admin", "pro",
         "volunteer", "reviewer", "trusted", "vendor-review")
# A year of Pro (docs/PRODUCT-TIERS-PLAN.md §5.1): the only role with an expiry, and
# where it came from. The payment webhook (later) writes `gift`; until then an admin
# grants `complimentary`; an Enterprise client's people get `enterprise`.
PRO_SOURCES = ("gift", "complimentary", "enterprise")
# ⚠ THE one live predicate: a grant counts while it is neither revoked nor expired.
# Every read of `grants` here goes through GRANTS_SQL (test_pro_grant.py); the app's
# twin is App\Identity\People::live.
LIVE_GRANT = "revoked_at IS NULL AND (expires_at IS NULL OR expires_at > now())"
GRANTS_SQL = f"SELECT role, scope, expires_at FROM grants WHERE person_id = $1 AND {LIVE_GRANT} ORDER BY id"
_KEYS_TTL = 3600
# When the IdP cannot be reached (review 2026-11-14 L7): the last good keys keep verifying for
# up to _KEYS_MAX_STALE past their TTL, and after a failed fetch nobody tries again for
# _KEYS_RETRY seconds, so an IdP outage costs one fetch timeout per retry window, never one
# per signed-in request. With no usable keys at all the request is a 503, never a 500.
_KEYS_MAX_STALE = 24 * 3600
_KEYS_RETRY = 30
_KEYS_TIMEOUT = 8


def _issuer() -> str:
    return (os.environ.get("OIDC_ISSUER") or "https://accounts.databook.nyc").rstrip("/") + "/"


def _audience() -> str:
    return os.environ.get("OIDC_AUDIENCE") or "databook-web"


def _jwks_url() -> str:
    """Where THIS container fetches the keys. On the box that is the Docker
    network name, so the request carries the issuer's Host (see _headers)."""
    explicit = os.environ.get("OIDC_JWKS_URL")
    if explicit:
        return explicit
    return _issuer() + "application/o/" + _audience() + "/jwks/"


def _headers() -> dict:
    # ⚠ Reaching the IdP by its Docker name, send the PUBLIC host and scheme so
    # Authentik answers as the issuer (the same rule as the app's OidcClient).
    p = urlsplit(_issuer())
    if urlsplit(_jwks_url()).netloc == p.netloc:
        return {}
    return {"Host": p.netloc, "X-Forwarded-Proto": p.scheme}


@dataclass
class Person:
    id: int
    email: str
    name: str
    grants: list = field(default_factory=list)   # [{"role", "scope", "expires_at"?}]

    @property
    def actor(self) -> str:
        """What audit and decision rows record: a stable id, never a name."""
        return f"person:{self.id}"

    def access(self):
        """What this person's grants mean (modules/access: THE owner)."""
        return _access().resolve(self.grants)

    def may(self, role: str, scope: str | None = None, project: str | None = None) -> bool:
        """A gate verb (`person`, `volunteer`, `reviewer`, `trusted`, `access`, `moderator`,
        `vendor-review`, `ai`, `pro`, `admin`, or a project level) for a queue/unit `scope`
        or the item's `project`. Meanings: modules/access.may (docs/ACCESS-MODEL-PLAN.md)."""
        return _access().may(self.access(), role, scope, project)

    @property
    def holds_pro(self) -> bool:
        return self.access().holds_pro

    def projects_for(self, role: str) -> set:
        """The projects this person holds `role` on BY A PROJECT GRANT (admin's everywhere is
        not listed): `reviewer` = Manager and up, `access` = Member and up."""
        rank = {"access": 1, "member": 1, "reviewer": 2, "manager": 2, "trusted": 2,
                "project-admin": 3}.get(role)
        return self.access().projects_at(rank) if rank else set()


def _live(g: dict) -> bool:
    """False for a grant past its expiry (modules/access.live)."""
    return _access().live(g)


def _access():
    """modules/access, loaded BY PATH like _projects (conftest mocks the `modules` package)."""
    import sys
    mod = sys.modules.get("access_model")
    if mod is None or not hasattr(mod, "resolve"):
        import importlib.util
        path = os.path.join(os.path.dirname(os.path.realpath(__file__)), "access.py")
        spec = importlib.util.spec_from_file_location("access_model", path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules["access_model"] = mod      # before exec: @dataclass looks its module up
        spec.loader.exec_module(mod)
    return mod


def _projects():
    """modules/workspaceprojects, loaded BY PATH: tests load this module on its own
    (spec_from_file_location) while conftest replaces the `modules` package with a
    MagicMock, and a mock would answer every project question with a truthy mock."""
    import sys
    mod = sys.modules.get("workspaceprojects")
    if mod is None or not hasattr(mod, "whole_queue_project"):
        import importlib.util
        path = os.path.join(os.path.dirname(os.path.realpath(__file__)), "workspaceprojects.py")
        spec = importlib.util.spec_from_file_location("workspaceprojects", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sys.modules["workspaceprojects"] = mod
    return mod


# ── keys ────────────────────────────────────────────────────────────────────

_keys: dict = {"at": 0.0, "set": None, "failed_at": 0.0}


class KeysUnavailable(Exception):
    """The IdP's keys cannot be fetched and no recent enough copy is held."""


async def _fetch_keys() -> dict:
    import httpx
    async with httpx.AsyncClient(timeout=_KEYS_TIMEOUT) as client:
        r = await client.get(_jwks_url(), headers=_headers())
        r.raise_for_status()
        return r.json()


async def _key_for(kid: str | None, refresh: bool = False):
    now = time.time()
    due = refresh or _keys["set"] is None or now - _keys["at"] > _KEYS_TTL
    if due and now - _keys["failed_at"] >= _KEYS_RETRY:
        try:
            fresh = jwt.PyJWKSet.from_dict(await _fetch_keys())
        except Exception as e:                          # noqa: BLE001 - the held keys stand
            _keys["failed_at"] = time.time()
            try:
                from modules.errfmt import exc_str
            except ImportError:                         # pragma: no cover
                from errfmt import exc_str
            logger.error("[identity] could not fetch the IdP's signing keys (%s); %s", exc_str(e),
                         "using the last good keys" if _keys["set"] is not None else "no keys held")
        else:
            _keys["set"], _keys["at"], _keys["failed_at"] = fresh, time.time(), 0.0
    if _keys["set"] is None or time.time() - _keys["at"] > _KEYS_TTL + _KEYS_MAX_STALE:
        raise KeysUnavailable("the IdP's signing keys are unavailable")
    for k in _keys["set"].keys:
        if kid is None or k.key_id == kid:
            return k
    return None


async def verify(token: str) -> dict:
    """The token's claims, or ValueError (KeysUnavailable when no keys can be had). RS256 only,
    with iss, aud and exp."""
    try:
        kid = jwt.get_unverified_header(token).get("kid")
    except jwt.PyJWTError as e:
        raise ValueError(f"not a JWT: {e}")
    key = await _key_for(kid)
    if key is None:                       # a key id we have not seen: rotated?
        key = await _key_for(kid, refresh=True)
    if key is None:
        raise ValueError("signed by a key the IdP does not publish")
    try:
        claims = jwt.decode(token, key.key, algorithms=["RS256"],
                            audience=_audience(), issuer=None, leeway=60,
                            options={"require": ["exp", "iat", "sub", "iss", "aud"]})
    except jwt.PyJWTError as e:
        raise ValueError(str(e))
    # ⚠ Checked by hand, tolerant of a trailing slash either way: PyJWT's issuer
    # check is an exact string match, and Authentik's global issuer ends in "/".
    if (claims.get("iss") or "").rstrip("/") + "/" != _issuer():
        raise ValueError(f"issued by {claims.get('iss')!r}, not {_issuer()!r}")
    return claims


# ── the accounts database (read-only for this role, plan decision 15) ───────

_pool = None


async def _accounts():
    global _pool
    if _pool is None:
        import asyncpg
        try:
            from modules import dbcreds
            from config import Config
            base = dbcreds.settings(Config.db)
        except ImportError:                                # pragma: no cover
            import dbcreds
            base = dbcreds.settings({})
        base["database"] = os.environ.get("ACCOUNTS_DB") or "accounts"
        _pool = await asyncpg.create_pool(min_size=0, max_size=2, **base)
    return _pool


async def _load(issuer: str, subject: str) -> Person | None:
    pool = await _accounts()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT p.id, p.email, p.display_name
                 FROM identity i JOIN person p ON p.id = i.person_id
                WHERE i.issuer = $1 AND i.subject = $2 AND p.disabled_at IS NULL""",
            issuer, subject)
        if not row:
            return None
        grants = await conn.fetch(GRANTS_SQL, row["id"])
    return Person(id=row["id"], email=row["email"], name=row["display_name"],
                  grants=[{"role": g["role"], "scope": g["scope"], "expires_at": g["expires_at"]}
                          for g in grants])


async def person_by_id(person_id: int) -> Person | None:
    """An active person and their grants, by id: for a caller that proved who they are
    some other way (the MCP server's personal keys, routers/contract_review.py)."""
    pool = await _accounts()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id, email, display_name FROM person WHERE id = $1 AND disabled_at IS NULL", person_id)
        if not row:
            return None
        grants = await conn.fetch(GRANTS_SQL, row["id"])
    return Person(id=row["id"], email=row["email"], name=row["display_name"],
                  grants=[{"role": g["role"], "scope": g["scope"], "expires_at": g["expires_at"]}
                          for g in grants])


# ── the request-facing API ──────────────────────────────────────────────────

async def acting_person(request: Request) -> Person | None:
    """The verified person behind this request, or None if the app sent no user
    token (the legacy, basic-auth path). A token that is sent and fails is 401."""
    token = (request.headers.get(HEADER) or "").strip()
    if not token:
        return None
    try:
        claims = await verify(token)
    except KeysUnavailable:
        # Not the person's fault and not a crash: say so (review 2026-11-14 L7).
        raise HTTPException(503, "sign-in is unavailable; try again shortly")
    except ValueError as e:
        logger.warning("[identity] rejected a user token: %s", e)
        raise HTTPException(401, "the signed-in person's token is not valid")
    try:
        person = await _load(claims["iss"].rstrip("/") + "/", str(claims["sub"]))
    except Exception as e:                              # noqa: BLE001
        # Fail CLOSED and say so: nobody acts as a person the api cannot look up.
        # ERROR, because every signed-in workspace call fails while this does.
        try:
            from modules.errfmt import exc_str
        except ImportError:                             # pragma: no cover
            from errfmt import exc_str
        logger.error("[identity] accounts database unavailable: %s", exc_str(e))
        raise HTTPException(503, "accounts are unavailable; try again shortly")
    if person is None:
        # Signed in at the IdP but unknown here, or disabled: the app creates the
        # person at sign-in, so this is a disabled account or a foreign token.
        raise HTTPException(403, "no active account for this sign-in")
    return person


def require(person: Person | None, role: str, scope: str | None = None,
            project: str | None = None) -> None:
    """403 unless the person holds the role (for the scope, or the item's
    project). No person means the legacy path, which this does not gate; callers
    decide that separately."""
    if person is not None and not person.may(role, scope, project):
        what = f"{role} ({scope})" if scope else role
        raise HTTPException(403, f"this needs the {what} role")
