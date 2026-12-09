"""Candidates to answer a project site's questions: who might, and why (owner, 2026-10-20).

docs/CIVIL-SERVICE-PEOPLE-FINDING.md §2 and §4. A candidate is an organization, or a
person in a PUBLIC professional role, found in a public record that makes them able
to answer an addressee's questions (a report they wrote, testimony, a listed City
position, union office). Each record carries that one source.

PRIVATE: admins only, in the Workspace (routers/people_finding.py, the one reader).
Never on a public page, never in the MCP (every schema check REVOKEs the tables from
the MCP's role and asserts it), never in git or the nightly export.

The status rule is here, pure, so a test can pin it: nobody is `invited` who was not
first `approved`, and an approval is recorded with who gave it. Recording `invited`
sends nothing: the owner invites, and this table says that they did.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

try:
    import mcpprivate
except ImportError:                                     # pragma: no cover
    from modules import mcpprivate

MCP_ROLE = mcpprivate.MCP_ROLE
TABLES = ("people_finding_candidate", "people_finding_event")

KINDS = ("organization", "person")
STATUSES = ("candidate", "approved", "invited", "joined", "declined", "not-a-fit")
# status -> the statuses it may move to. `invited` is reachable ONLY from `approved`.
TRANSITIONS = {
    "candidate": ("approved", "not-a-fit"),
    "approved": ("invited", "candidate", "not-a-fit"),
    "invited": ("joined", "declined"),
    "joined": (),
    "declined": ("candidate",),
    "not-a-fit": ("candidate",),
}

# §2.3: contact only through a channel published for the role. No social media, no
# LinkedIn, no data brokers: a contact on one of these hosts is refused.
_REFUSED_CONTACT_HOSTS = (
    "linkedin.com", "facebook.com", "fb.com", "instagram.com", "twitter.com", "x.com",
    "tiktok.com", "threads.net", "bsky.app", "mastodon.social", "spokeo.com", "whitepages.com",
    "beenverified.com", "truepeoplesearch.com", "fastpeoplesearch.com", "rocketreach.co",
    "zoominfo.com", "apollo.io", "hunter.io", "contactout.com", "signalhire.com",
)
_KEY = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$", re.I)

# ⚠ No ';' inside a statement: ensure() runs each one in turn.
DDL = [
    """CREATE TABLE IF NOT EXISTS people_finding_candidate (
        id           BIGSERIAL PRIMARY KEY,
        project      TEXT NOT NULL,
        addressee    TEXT NOT NULL,
        kind         TEXT NOT NULL CHECK (kind IN ('organization', 'person')),
        name         TEXT NOT NULL,
        role         TEXT NOT NULL DEFAULT '',
        source_url   TEXT NOT NULL,
        questions    TEXT NOT NULL DEFAULT '',
        contact      TEXT NOT NULL DEFAULT '',
        status       TEXT NOT NULL DEFAULT 'candidate'
                     CHECK (status IN ('candidate', 'approved', 'invited', 'joined', 'declined', 'not-a-fit')),
        note         TEXT NOT NULL DEFAULT '',
        found_by     TEXT NOT NULL,
        found_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
        approved_by  TEXT,
        approved_at  TIMESTAMPTZ,
        updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
        CHECK (status NOT IN ('invited', 'joined', 'declined') OR approved_by IS NOT NULL)
    )""",
    "CREATE INDEX IF NOT EXISTS people_finding_candidate_project ON people_finding_candidate (project, addressee, status)",
    """CREATE TABLE IF NOT EXISTS people_finding_event (
        id            BIGSERIAL PRIMARY KEY,
        candidate_id  BIGINT NOT NULL REFERENCES people_finding_candidate (id) ON DELETE CASCADE,
        from_status   TEXT,
        to_status     TEXT NOT NULL,
        by_who        TEXT NOT NULL,
        note          TEXT NOT NULL DEFAULT '',
        at            TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    "CREATE INDEX IF NOT EXISTS people_finding_event_candidate ON people_finding_event (candidate_id, at)",
    "REVOKE ALL ON people_finding_candidate, people_finding_event FROM PUBLIC",
]


class Refused(ValueError):
    """A record or a move the rules do not allow; the message says which rule."""


def may_move(current: str, to: str) -> bool:
    return to in TRANSITIONS.get(current, ())


def check_move(current: str, to: str, approved_by=None) -> None:
    if to not in STATUSES:
        raise Refused(f"unknown status {to!r}")
    if not may_move(current, to):
        if to == "invited":
            raise Refused("only an approved candidate can be invited: approve them first")
        raise Refused(f"a {current} candidate cannot become {to}")
    if to == "invited" and not approved_by:
        raise Refused("this candidate's approval is not on record: approve them first")


def _host(url: str) -> str:
    return (urlparse(url).hostname or "").lower().removeprefix("www.")


def _refused_host(host: str) -> bool:
    return any(host == h or host.endswith("." + h) for h in _REFUSED_CONTACT_HOSTS)


def clean(rec: dict, addressees) -> dict:
    """A new candidate, checked against §2: a known addressee, a kind, a name, ONE public
    source (an http(s) URL), and a contact that is empty, a published email address or
    a published page, never a social or people-search site. Raises Refused."""
    out = {k: " ".join(str(rec.get(k) or "").split()) for k in
           ("addressee", "kind", "name", "role", "source_url", "questions", "contact", "note")}
    if not _KEY.match(out["addressee"]) or out["addressee"] not in set(addressees or ()):
        raise Refused(f"no addressee {out['addressee']!r} on this site")
    if out["kind"] not in KINDS:
        raise Refused("kind is organization or person")
    if not out["name"] or len(out["name"]) > 200:
        raise Refused("a name is needed (200 characters at most)")
    src = out["source_url"]
    if urlparse(src).scheme not in ("http", "https") or not _host(src) or len(src) > 1000:
        raise Refused("the source is the public record's URL (http or https)")
    c = out["contact"]
    if c:
        if c.lower().startswith("mailto:"):
            c = out["contact"] = c[7:]
        if _EMAIL.match(c):
            if _refused_host(c.rsplit("@", 1)[1].lower()):
                raise Refused("that contact is not a channel published for the role")
        elif urlparse(c).scheme in ("http", "https") and _host(c):
            if _refused_host(_host(c)):
                raise Refused("no social media, LinkedIn or people-search sites: use a channel the "
                              "person or their organization publishes for the role")
        else:
            raise Refused("the contact is a published email address or page, or empty")
    for k, cap in (("role", 300), ("questions", 1000), ("note", 2000), ("contact", 500)):
        if len(out[k]) > cap:
            raise Refused(f"{k} is {cap} characters at most")
    return out


async def ensure(conn) -> bool:
    """Create the tables if need be and take them from the MCP's role, then CHECK it:
    a REVOKE that silently did nothing would leave the list one MCP query away.
    Returns whether the role exists (it does on prod; a local or CI database may not)."""
    for stmt in DDL:
        await conn.execute(stmt)
    return await mcpprivate.revoke(conn, TABLES)
