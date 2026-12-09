"""A project site's own connector for AI assistants (PROJECT-SITES-PLAN decision 47;
parity item 3): `https://databook.nyc/sites/<slug>/mcp`, an MCP server a person adds to
claude.ai (or any MCP client) and signs in to with their Databook account, over OAuth
2.1 with PKCE and dynamic client registration (RFC 7591, 8414, 9728).

What a connection may do is narrow on purpose:
  - ONE project: a token names the project it was approved for and works nowhere else;
  - read what that person may read on the site (projectsites.for_viewer), and post an
    answer to a public question as them (sitecomments.submit: the same 20 a day,
    suspension and moderation as the page);
  - nothing else in the api: the token is checked only by the connector endpoint, never
    by useridentity.acting_person, so it can never stand in for a signed-in session.

Tokens are random, shown once, stored as sha256. An access token lasts an hour; the
refresh token 30 days, and it ROTATES (a used one is spent). The person sees and revokes
each connection on /my/ai-tools.

The open Databook MCP (api.databook.nyc/mcp) is unchanged: anonymous, no sign-in.

Pure functions first (no database), then the database.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
CODE_TTL = timedelta(minutes=10)
ACCESS_TTL = timedelta(hours=1)
REFRESH_TTL = timedelta(days=30)
MAX_REDIRECT_URIS = 5
MAX_CLIENT_NAME = 80
ACCESS_PREFIX, REFRESH_PREFIX = "dbs_", "dbr_"
SCOPE = "site"


class OAuthError(ValueError):
    """An OAuth error response: `code` is the RFC 6749 error, the message its description."""

    def __init__(self, code: str, description: str):
        super().__init__(description)
        self.code = code


def public_base() -> str:
    """Where the site is served (the issuer and every URL a client is given)."""
    return (os.environ.get("SITE_PUBLIC_BASE") or "https://databook.nyc").rstrip("/")


def resource_url(project: str) -> str:
    return f"{public_base()}/sites/{project}/mcp"


def project_of_resource(resource: str | None) -> str | None:
    """`https://databook.nyc/sites/<slug>/mcp` -> slug; anything else -> None."""
    m = re.fullmatch(re.escape(public_base()) + r"/sites/([a-z0-9][a-z0-9-]{0,62})/mcp/?", resource or "")
    return m.group(1) if m else None


def protected_resource_metadata(project: str) -> dict:
    """RFC 9728, at /.well-known/oauth-protected-resource/sites/<slug>/mcp."""
    return {"resource": resource_url(project), "authorization_servers": [public_base()],
            "scopes_supported": [SCOPE], "bearer_methods_supported": ["header"],
            "resource_name": f"Databook project: {project}"}


def authorization_server_metadata() -> dict:
    """RFC 8414, at /.well-known/oauth-authorization-server."""
    b = public_base()
    return {"issuer": b,
            "authorization_endpoint": f"{b}/connect/authorize",
            "token_endpoint": f"{b}/oauth/token",
            "registration_endpoint": f"{b}/oauth/register",
            "revocation_endpoint": f"{b}/oauth/revoke",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none"],
            "scopes_supported": [SCOPE]}


def redirect_uri_ok(uri: str) -> bool:
    """https anywhere, or http only to this machine (a desktop client's loopback, RFC 8252).
    No fragment, no credentials in the URL."""
    try:
        u = urlsplit(uri)
    except ValueError:
        return False
    if u.fragment or u.username or u.password or not u.hostname:
        return False
    if u.scheme == "https":
        return True
    return u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost", "::1")


def clean_registration(data: dict) -> dict:
    """RFC 7591 request -> what is stored. Refuses (OAuthError) a client that cannot be
    sent anywhere safely; a public client only (no secret: PKCE protects the code)."""
    uris = data.get("redirect_uris")
    if not isinstance(uris, list) or not uris or len(uris) > MAX_REDIRECT_URIS:
        raise OAuthError("invalid_redirect_uri", f"between 1 and {MAX_REDIRECT_URIS} redirect_uris")
    for u in uris:
        if not isinstance(u, str) or not redirect_uri_ok(u):
            raise OAuthError("invalid_redirect_uri", f"not an allowed redirect_uri: {str(u)[:200]}")
    method = data.get("token_endpoint_auth_method") or "none"
    if method != "none":
        raise OAuthError("invalid_client_metadata", "only public clients (token_endpoint_auth_method none)")
    name = str(data.get("client_name") or "An AI assistant").strip()[:MAX_CLIENT_NAME] or "An AI assistant"
    return {"client_name": name, "redirect_uris": uris}


def pkce_ok(verifier: str | None, challenge: str | None) -> bool:
    """S256 only (RFC 7636): BASE64URL(SHA256(verifier)) == challenge."""
    if not verifier or not challenge or not re.fullmatch(r"[A-Za-z0-9._~-]{43,128}", verifier):
        return False
    digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    # Bytes: compare_digest raises TypeError on a non-ASCII str (review 2026-11-14 L14).
    return secrets.compare_digest(digest.encode(), challenge.encode("utf-8", "replace"))


def new_token(prefix: str = "") -> str:
    return prefix + secrets.token_urlsafe(32)


def hashed(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def www_authenticate(project: str) -> str:
    """What a 401 from the connector says, so a client can find how to sign in (RFC 9728)."""
    return (f'Bearer resource_metadata="{public_base()}/.well-known/oauth-protected-resource/sites/{project}/mcp", '
            f'scope="{SCOPE}"')


# --- the database ------------------------------------------------------------------

DDL = """
CREATE TABLE IF NOT EXISTS site_connector_client (
    client_id     text PRIMARY KEY,
    client_name   text NOT NULL,
    redirect_uris json NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS site_connector_code (
    code_hash      char(64) PRIMARY KEY,
    client_id      text NOT NULL REFERENCES site_connector_client(client_id),
    person_id      bigint NOT NULL,
    project        text NOT NULL,
    redirect_uri   text NOT NULL,
    code_challenge text NOT NULL,
    expires_at     timestamptz NOT NULL,
    used_at        timestamptz
);
CREATE TABLE IF NOT EXISTS site_connector_grant (
    id                 bigserial PRIMARY KEY,
    client_id          text NOT NULL REFERENCES site_connector_client(client_id),
    person_id          bigint NOT NULL,              -- the accounts database's person.id
    project            text NOT NULL,
    access_hash        char(64) UNIQUE,
    access_expires_at  timestamptz,
    refresh_hash       char(64) UNIQUE,
    refresh_expires_at timestamptz,
    created_at         timestamptz NOT NULL DEFAULT now(),
    last_used_at       timestamptz,
    revoked_at         timestamptz
);
CREATE INDEX IF NOT EXISTS site_connector_grant_person ON site_connector_grant (person_id) WHERE revoked_at IS NULL;
"""
# When the client was first issued a code (issue_code). A client registered openly and never
# used (used_at NULL, no code, no grant) is deleted 30 days on (modules/retention, review
# 2026-11-14 L12): codes expire and are deleted, so this column is what remembers a use.
USED_AT_DDL = "ALTER TABLE site_connector_client ADD COLUMN IF NOT EXISTS used_at timestamptz;"
DDL += USED_AT_DDL + "\n"


# A client never used: registered `days` ago or more, no first use recorded, and no code or
# connection on record (modules/retention deletes it; review 2026-11-14 L12).
UNUSED_CLIENTS_WHERE = """
FROM site_connector_client c
WHERE c.created_at < now() - make_interval(days => $1)
  AND {used}
  AND NOT EXISTS (SELECT 1 FROM site_connector_code k WHERE k.client_id = c.client_id)
  AND NOT EXISTS (SELECT 1 FROM site_connector_grant g WHERE g.client_id = c.client_id)
"""
USED_NULL = "c.used_at IS NULL"
COUNT_UNUSED_CLIENTS_SQL = "SELECT count(*) " + UNUSED_CLIENTS_WHERE
DELETE_UNUSED_CLIENTS_SQL = ("DELETE FROM site_connector_client WHERE client_id IN (SELECT c.client_id "
                             + UNUSED_CLIENTS_WHERE.format(used=USED_NULL) + ")")
HAS_USED_AT_SQL = ("SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' "
                   "AND table_name = 'site_connector_client' AND column_name = 'used_at')")


async def unused_clients(conn, days: int, apply: bool) -> int:
    """How many never-used clients there are (apply=False: counted, no DDL, nothing touched)
    or were deleted (apply=True)."""
    if apply:
        await conn.execute(USED_AT_DDL)
        status = await conn.execute(DELETE_UNUSED_CLIENTS_SQL, days)
        return int(str(status).split()[-1] or 0)
    # Before the column exists (no DDL in a dry run), no client has a recorded use.
    used = USED_NULL if await conn.fetchval(HAS_USED_AT_SQL) else "true"
    return int(await conn.fetchval(COUNT_UNUSED_CLIENTS_SQL.format(used=used), days) or 0)


async def ensure_tables(conn) -> None:
    await conn.execute(DDL)


async def register(conn, data: dict) -> dict:
    c = clean_registration(data)
    client_id = "dbc_" + secrets.token_urlsafe(18)
    await conn.execute("INSERT INTO site_connector_client (client_id, client_name, redirect_uris) "
                       "VALUES ($1, $2, $3::json)", client_id, c["client_name"], json.dumps(c["redirect_uris"]))
    return {"client_id": client_id, "client_name": c["client_name"], "redirect_uris": c["redirect_uris"],
            "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
            "token_endpoint_auth_method": "none"}


async def client(conn, client_id: str) -> dict | None:
    r = await conn.fetchrow("SELECT client_id, client_name, redirect_uris FROM site_connector_client "
                            "WHERE client_id = $1", client_id or "")
    if r is None:
        return None
    uris = r["redirect_uris"]
    return {"client_id": r["client_id"], "client_name": r["client_name"],
            "redirect_uris": json.loads(uris) if isinstance(uris, str) else uris}


async def issue_code(conn, client_id: str, person_id: int, project: str, redirect_uri: str,
                     code_challenge: str, method: str) -> str:
    """The person approved this client on this project: a one-time code for its redirect."""
    c = await client(conn, client_id)
    if c is None:
        raise OAuthError("invalid_client", "unknown client")
    if redirect_uri not in c["redirect_uris"]:
        raise OAuthError("invalid_request", "redirect_uri is not one the client registered")
    if method != "S256" or not re.fullmatch(r"[A-Za-z0-9_-]{43}", code_challenge or ""):
        raise OAuthError("invalid_request", "PKCE with S256 is required")
    if not SLUG_RE.match(project or ""):
        raise OAuthError("invalid_target", "no such project")
    code = new_token()
    # An expired code can never be exchanged, so it is kept no longer (review 2026-11-14 L12).
    await conn.execute("DELETE FROM site_connector_code WHERE expires_at < now()")
    await conn.execute("UPDATE site_connector_client SET used_at = now() WHERE client_id = $1 AND used_at IS NULL",
                       client_id)
    await conn.execute(
        "INSERT INTO site_connector_code (code_hash, client_id, person_id, project, redirect_uri, code_challenge, "
        "expires_at) VALUES ($1, $2, $3, $4, $5, $6, now() + $7::interval)",
        hashed(code), client_id, person_id, project, redirect_uri, code_challenge, CODE_TTL)
    return code


def _tokens() -> tuple:
    return new_token(ACCESS_PREFIX), new_token(REFRESH_PREFIX)


def _token_response(access: str, refresh: str, project: str) -> dict:
    return {"access_token": access, "token_type": "Bearer", "expires_in": int(ACCESS_TTL.total_seconds()),
            "refresh_token": refresh, "scope": SCOPE, "resource": resource_url(project)}


async def exchange_code(conn, code: str, client_id: str, redirect_uri: str, verifier: str) -> dict:
    """authorization_code -> a new connection's tokens. The code is spent whatever happens
    after it is found, so a replay finds nothing (RFC 6749 §4.1.2).

    ⚠ The spend is its OWN statement, committed before any check (review 2026-11-14 L12):
    inside one transaction with the checks, a refused exchange rolled the mark back and the
    same code could be presented again. The caller's connection holds no transaction."""
    row = await conn.fetchrow(
        "UPDATE site_connector_code SET used_at = now() WHERE code_hash = $1 AND used_at IS NULL "
        "RETURNING client_id, person_id, project, redirect_uri, code_challenge, expires_at > now() AS fresh",
        hashed(code or ""))
    if row is None or not row["fresh"]:
        raise OAuthError("invalid_grant", "the code is unknown, used or expired")
    if row["client_id"] != client_id or row["redirect_uri"] != redirect_uri:
        raise OAuthError("invalid_grant", "the code was issued to another client or redirect_uri")
    if not pkce_ok(verifier, row["code_challenge"]):
        raise OAuthError("invalid_grant", "code_verifier does not match")
    access, refresh = _tokens()
    await conn.execute(
        "INSERT INTO site_connector_grant (client_id, person_id, project, access_hash, access_expires_at, "
        "refresh_hash, refresh_expires_at) VALUES ($1, $2, $3, $4, now() + $5::interval, $6, now() + $7::interval)",
        client_id, row["person_id"], row["project"], hashed(access), ACCESS_TTL, hashed(refresh), REFRESH_TTL)
    return _token_response(access, refresh, row["project"])


async def refresh(conn, token: str, client_id: str) -> dict:
    """refresh_token -> new tokens for the same connection; the old refresh token is spent."""
    access, new_refresh = _tokens()
    row = await conn.fetchrow(
        "UPDATE site_connector_grant SET access_hash = $3, access_expires_at = now() + $4::interval, "
        "refresh_hash = $5, refresh_expires_at = now() + $6::interval "
        "WHERE refresh_hash = $1 AND client_id = $2 AND revoked_at IS NULL AND refresh_expires_at > now() "
        "RETURNING project", hashed(token or ""), client_id, hashed(access), ACCESS_TTL, hashed(new_refresh), REFRESH_TTL)
    if row is None:
        raise OAuthError("invalid_grant", "the refresh token is unknown, spent, revoked or expired")
    return _token_response(access, new_refresh, row["project"])


async def bearer(conn, token: str, project: str) -> int | None:
    """The person an access token acts for on THIS project, or None."""
    if not (token or "").startswith(ACCESS_PREFIX):
        return None
    row = await conn.fetchrow(
        "UPDATE site_connector_grant SET last_used_at = now() WHERE access_hash = $1 AND project = $2 "
        "AND revoked_at IS NULL AND access_expires_at > now() RETURNING person_id", hashed(token), project)
    return row["person_id"] if row else None


async def revoke_token(conn, token: str) -> None:
    """RFC 7009: either token ends its whole connection. Unknown tokens are not an error."""
    h = hashed(token or "")
    await conn.execute("UPDATE site_connector_grant SET revoked_at = now() WHERE revoked_at IS NULL "
                       "AND (access_hash = $1 OR refresh_hash = $1)", h)


async def connections(conn, person_id: int) -> list:
    rows = await conn.fetch(
        "SELECT g.id, g.project, g.created_at, g.last_used_at, c.client_name FROM site_connector_grant g "
        "JOIN site_connector_client c ON c.client_id = g.client_id "
        "WHERE g.person_id = $1 AND g.revoked_at IS NULL AND g.refresh_expires_at > now() "
        "ORDER BY g.created_at DESC", person_id)
    return [{"id": r["id"], "project": r["project"], "client_name": r["client_name"],
             "created_at": r["created_at"].isoformat(),
             "last_used_at": r["last_used_at"].isoformat() if r["last_used_at"] else None} for r in rows]


async def disconnect(conn, person_id: int, grant_id: int) -> bool:
    r = await conn.execute("UPDATE site_connector_grant SET revoked_at = now() WHERE id = $1 AND person_id = $2 "
                           "AND revoked_at IS NULL", grant_id, person_id)
    return r.endswith(" 1")
