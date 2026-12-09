"""Saved chat artifacts (design study 2026-11-21, Hub f20b70c9, step A3): a table or an
answer a person saves from their own Ask conversation, kept as DATA plus a small "view",
never as HTML, with every change a new version.

The one owner of the two tables and their rules:
- `ask_artifact`: what it is, whose it is, where it came from, and `restricted_to`.
- `ask_artifact_version`: each version's content (a table: {data, view, call, as_of}; a
  document: {body_md, tables, sources, human_edited}) and how it was made.

⚠ Private. ensure() REVOKEs both tables from the open MCP's role and CHECKS it took, as
every private store does (modules/pagereports.py).
⚠ `restricted_to` says the artifact may hold a project's members-only material. It is set
when the artifact is saved and is never cleared (no UPDATE here writes it). A table is
unrestricted only when its tool is one of the open Databook MCP's read-only tools
(PUBLIC_DATA_TOOLS); a document only when its turn cited no project source and its chat
had no project. Anything else is restricted: to the chat's project, or to NO_PROJECT when
it had none, which no sharing step will ever accept (fail closed).
⚠ One read rule, readable(): its owner. Someone else's artifact reads exactly like a
missing one.

Dependency-free (the router passes rows in), so tests load it by path.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import re
import secrets
from typing import Optional

try:
    import mcpprivate
except ImportError:                                     # pragma: no cover
    from modules import mcpprivate

MCP_ROLE = mcpprivate.MCP_ROLE
TABLES = ("ask_artifact", "ask_artifact_version", "ask_artifact_rerun", "ask_artifact_share_day", "preview_link")
KINDS = ("table", "doc")
MADE_BY = ("save", "view", "chat", "manual", "rerun", "restore", "copy")
TITLE_CHARS = 200
MAX_PER_PERSON = 500
# Versions (review 2026-11-22 C6): each is a full copy, so an artifact keeps its newest
# MAX_VERSIONS plus any a link or a live preview link shows; a person makes at most
# VERSIONS_PER_DAY in a day across all of theirs.
MAX_VERSIONS = 100
VERSIONS_PER_DAY = 1000
ID_PATTERN = r"^[A-Za-z0-9_-]{16}$"
ANSWER = "answer"            # what Save as document passes in place of a table id
NO_PROJECT = "*"             # restricted with no project to belong to: never shareable
# A project chat's own sources (routers/ask.py PROJECT_SOURCE_KINDS): may be members-only.
PROJECT_SOURCE_KINDS = ("site", "document", "questions", "question")

# The open Databook MCP's read-only tools (api/mcp_server.py, every @mcp.tool with
# READ_ONLY_ANNOTATIONS): what they return is open to the world, so a table one of them
# made is safe to show the public. test_ask_artifacts pins this to the server's list: a new
# tool is NOT added here by default (the study's warning), it is added on purpose.
PUBLIC_DATA_TOOLS = frozenset({
    "about_databook", "compare_agency_budgets", "find_building", "find_titles", "get_agency_budget", "get_agency_digital_profile",
    "get_agency_procurement", "get_agency_projects", "get_building", "get_agency_workforce", "get_call_center_lens",
    # 2026-12-02, on purpose: each reads only the endpoint of a public page (district pages,
    # /finances/revenue, the Spending page's M/WBE lens), nothing members-only.
    "get_city_revenue", "get_district_data", "get_district_profile", "get_mwbe_spending",
    "get_capital_district", "get_contract_details", "get_contract_stats", "get_council_member",
    "get_data_purchases", "get_database_overview", "get_digital_services_overview", "get_exams",
    "get_facility_types", "get_flood_resilience_projects", "get_hearing_briefing", "get_hearing_detail", "get_housing_development", "get_job_details",
    "get_legislation_detail", "get_local_laws", "get_master_agreements", "get_notice_stats",
    "get_open_solicitations", "get_open_source_alternatives", "get_opportunities",
    "get_organization_notices", "get_organization_profile", "get_owner", "get_product_families",
    "get_product_family", "get_project_details", "get_provisionals", "get_public_safety", "get_recent_events",
    "get_recent_legislation", "get_renewal_queue", "get_salary_stats", "get_school_stats",
    "get_solicitation_details", "get_spending", "get_technology_vendors", "get_title_positions",
    "get_title_profile", "get_top_salaries", "get_upcoming_hearings", "get_vendor_profile",
    "get_web_estate_host", "search_capital_projects", "search_civil_titles", "search_contracts",
    "search_facilities", "search_jobs", "search_legislation", "search_notices", "search_organizations",
    "search_people", "search_schools", "search_solicitations", "search_technology_contracts",
    "search_vendors",
    # 2026-12-02: the Green Book's public directory and the project sites as a signed-out reader sees them.
    "get_agency_leadership", "list_project_sites", "read_project_site",
    # 2026-12-08: the City newsrooms' own releases, as the public /news page and org News tabs show them.
    "search_city_news",
})

DDL = [
    """CREATE TABLE IF NOT EXISTS ask_artifact (
        id                  TEXT PRIMARY KEY,
        owner_person_id     BIGINT NOT NULL,
        kind                TEXT NOT NULL CHECK (kind IN ('table', 'doc')),
        title               TEXT NOT NULL,
        restricted_to       TEXT,
        origin_conversation TEXT,
        origin_turn         INT,
        origin_item         TEXT,
        origin_record_id    BIGINT,
        origin_project      TEXT,
        thread_id           TEXT,
        head_version        INT NOT NULL DEFAULT 1,
        share               TEXT NOT NULL DEFAULT 'private' CHECK (share IN ('private', 'link', 'public')),
        share_token_hash    CHAR(64) UNIQUE,
        shared_version      INT,
        shared_at           TIMESTAMPTZ,
        created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
        taken_down_at       TIMESTAMPTZ,
        taken_down_by       BIGINT,
        taken_down_reason   TEXT
    )""",
    "CREATE INDEX IF NOT EXISTS ask_artifact_owner ON ask_artifact (owner_person_id, updated_at DESC)",
    """CREATE TABLE IF NOT EXISTS ask_artifact_version (
        artifact_id TEXT NOT NULL REFERENCES ask_artifact (id) ON DELETE CASCADE,
        n           INT NOT NULL,
        content     JSONB NOT NULL,
        evidence    JSONB,
        made_by     TEXT NOT NULL CHECK (made_by IN ('save', 'view', 'chat', 'manual', 'rerun', 'restore', 'copy')),
        note        TEXT,
        sha256      CHAR(64) NOT NULL,
        created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY (artifact_id, n)
    )""",
    # "Run again" (B3): how many re-runs each person started today, failures included.
    """CREATE TABLE IF NOT EXISTS ask_artifact_rerun (
        person_id BIGINT NOT NULL,
        day       DATE NOT NULL,
        runs      INT NOT NULL DEFAULT 0,
        PRIMARY KEY (person_id, day)
    )""",
    # Sharing (C2): the byline frozen when shared or updated, and how many links a person made today.
    # ⚠ Only when missing: ADD COLUMN IF NOT EXISTS still takes an ACCESS EXCLUSIVE lock on a
    # table that has it, which deadlocked against a request mid-transaction (tests, 2026-11-22).
    """DO $$ BEGIN
      IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                      WHERE table_schema = current_schema() AND table_name = 'ask_artifact'
                        AND column_name = 'shared_as') THEN
        ALTER TABLE ask_artifact ADD COLUMN shared_as TEXT;
      END IF;
    END $$""",
    """CREATE TABLE IF NOT EXISTS ask_artifact_share_day (
        person_id BIGINT NOT NULL,
        day       DATE NOT NULL,
        shares    INT NOT NULL DEFAULT 0,
        PRIMARY KEY (person_id, day)
    )""",
    # Preview links (C3): a frozen copy of one version for a reviewer, never a publication. The
    # project/site columns are for a project site's draft previews (design study D4).
    """CREATE TABLE IF NOT EXISTS preview_link (
        id               BIGSERIAL PRIMARY KEY,
        token_hash       CHAR(64) UNIQUE NOT NULL,
        artifact_id      TEXT REFERENCES ask_artifact (id) ON DELETE CASCADE,
        artifact_version INT,
        project          TEXT,
        site_version_id  BIGINT,
        audience         TEXT NOT NULL CHECK (audience IN ('public', 'members')),
        label            TEXT,
        created_by       BIGINT NOT NULL,
        created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
        expires_at       TIMESTAMPTZ NOT NULL,
        revoked_at       TIMESTAMPTZ,
        last_opened_at   TIMESTAMPTZ,
        opens            INT NOT NULL DEFAULT 0
    )""",
    "CREATE INDEX IF NOT EXISTS preview_link_artifact ON preview_link (artifact_id)",
    "CREATE INDEX IF NOT EXISTS preview_link_project ON preview_link (project)",
    # E5 (design study 2026-11-21): "always share the latest version". Added only when missing
    # (ADD COLUMN IF NOT EXISTS takes an ACCESS EXCLUSIVE lock even when it exists).
    """DO $$ BEGIN
      IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                      WHERE table_schema = current_schema() AND table_name = 'ask_artifact'
                        AND column_name = 'share_latest') THEN
        ALTER TABLE ask_artifact ADD COLUMN share_latest boolean NOT NULL DEFAULT false;
      END IF;
    END $$""",
    # E2: the sites that may embed a PUBLIC share (/artifact/{token}/embed's frame-ancestors).
    """DO $$ BEGIN
      IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                      WHERE table_schema = current_schema() AND table_name = 'ask_artifact'
                        AND column_name = 'embed_origins') THEN
        ALTER TABLE ask_artifact ADD COLUMN embed_origins text[];
      END IF;
    END $$""",
    # Re-review 2026-11-23 U8: when an admin stopped its link, so its owner is told (cleared on a new share).
    """DO $$ BEGIN
      IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                      WHERE table_schema = current_schema() AND table_name = 'ask_artifact'
                        AND column_name = 'link_stopped_at') THEN
        ALTER TABLE ask_artifact ADD COLUMN link_stopped_at timestamptz;
      END IF;
    END $$""",
    "REVOKE ALL ON ask_artifact, ask_artifact_version, ask_artifact_rerun, ask_artifact_share_day, preview_link FROM PUBLIC",
]

RERUNS_PER_DAY = 20
# One more re-run for this person today, only while under the cap (no row back: refused).
RERUN_COUNT_SQL = """
INSERT INTO ask_artifact_rerun (person_id, day, runs) VALUES ($1, $2, 1)
ON CONFLICT (person_id, day) DO UPDATE SET runs = ask_artifact_rerun.runs + 1
WHERE ask_artifact_rerun.runs < $3
RETURNING runs
"""
MAX_ARGS_BYTES = 2_000       # arttable.MAX_CALL_BYTES: the recorded call, as JSON


async def ensure(conn) -> bool:
    """Create the tables and take them from the MCP's role, then CHECK it took. Returns
    whether the role exists (it does on prod; a local or CI database may not)."""
    for stmt in DDL:
        await conn.execute(stmt)
    return await mcpprivate.revoke(conn, TABLES)


# ── sharing (design study 2026-11-21, C2) ────────────────────────────────────

SHARE_LEVELS = ("link", "public")      # signed-in Databook users with the link · anyone with the link
SHARES_PER_DAY = 5                     # new links a person makes a day (a new link after Stop counts)
SHARE_COUNT_SQL = """
INSERT INTO ask_artifact_share_day (person_id, day, shares) VALUES ($1, $2, 1)
ON CONFLICT (person_id, day) DO UPDATE SET shares = ask_artifact_share_day.shares + 1
 WHERE ask_artifact_share_day.shares < $3
RETURNING shares
"""
TOKEN_PATTERN = r"^[A-Za-z0-9_-]{43}$"


def new_token() -> str:
    """A share link's key: 256 random bits. Only its hash is ever stored."""
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


PREVIEW_DAYS = (1, 7, 30)               # how long a preview link lives (owner decision 7: 7 by default, 30 at most)
PREVIEWS_PER_ARTIFACT = 20              # live (unexpired, unrevoked) preview links on one artifact


def preview_audience(row) -> Optional[str]:
    """Who may open a preview link of this artifact, besides holding it: anyone (an open
    artifact shows only what it could share anyway) or the members of its project (a
    restricted one). None: no preview link at all, a restricted artifact with no project
    to belong to (NO_PROJECT), whose members no one can be."""
    if row["restricted_to"] is None:
        return "public"
    return None if row["restricted_to"] == NO_PROJECT else "members"


EMBED_SITES = 10
_ORIGIN = re.compile(r"^https://[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?)+(?::[0-9]{1,5})?$")


def clean_origins(raw) -> list:
    """The sites allowed to embed a shared artifact (E2): https origins only (scheme, host,
    port; no path, no wildcard), lower-cased, deduplicated, at most EMBED_SITES. ValueError
    names the first one that is not, so nothing is half saved."""
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > EMBED_SITES:
        raise ValueError(f"list at most {EMBED_SITES} sites")
    out = []
    for o in raw:
        o = str(o or "").strip().lower().rstrip("/")
        if not o:
            continue
        if not _ORIGIN.match(o):
            raise ValueError(f"{o[:80]} is not a site: write it as https://example.org")
        if o not in out:
            out.append(o)
    return out


def share_refusal(row, content) -> Optional[str]:
    """Why this version may NOT be shared, or None (at share and at every Update). Fails
    closed: restricted (a project's members-only material, never cleared); a table whose
    lookup is not one of the open Databook tools; a document citing a project source."""
    if row is None or row["restricted_to"] is not None:
        return "restricted"
    if not isinstance(content, dict):
        return "invalid"
    if row["kind"] == "table":
        data = content.get("data")
        return None if isinstance(data, dict) and data.get("tool") in PUBLIC_DATA_TOOLS else "restricted"
    if not isinstance(content.get("body_md"), str):
        return "invalid"
    for t in content.get("tables") or []:
        if not (isinstance(t, dict) and isinstance(t.get("data"), dict) and t["data"].get("tool") in PUBLIC_DATA_TOOLS):
            return "restricted"
    for src in content.get("sources") or []:
        if not isinstance(src, dict) or src.get("kind") in PROJECT_SOURCE_KINDS:
            return "restricted"
    return None


def new_id() -> str:
    return secrets.token_urlsafe(12)          # 16 characters, never a counter


def clean_title(title, fallback: str) -> str:
    t = " ".join(str(title or "").split())[:TITLE_CHARS]
    return t or " ".join(str(fallback or "Untitled").split())[:TITLE_CHARS] or "Untitled"


def content_sha(content: dict) -> str:
    return hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def restricted_for_table(table: dict, project: Optional[str]) -> Optional[str]:
    """None when the table came from an open Databook MCP tool; otherwise who it belongs to."""
    if isinstance(table, dict) and table.get("tool") in PUBLIC_DATA_TOOLS:
        return None
    return project or NO_PROJECT


def restricted_for_doc(entry: dict, project: Optional[str]) -> Optional[str]:
    """A written answer: open only when its chat had no project and it cited no project
    source and every table under it is open; else restricted (fail closed)."""
    if project:
        return project
    for s in entry.get("sources") or []:
        if not isinstance(s, dict) or s.get("kind") in PROJECT_SOURCE_KINDS:
            return NO_PROJECT
    for t in entry.get("artifacts") or []:
        if restricted_for_table(t, None) is not None:
            return NO_PROJECT
    return None


def find_turn(transcript, turn: int) -> Optional[dict]:
    for e in transcript or []:
        if isinstance(e, dict) and e.get("turn") == turn:
            return e
    return None


_REMOVED_NOTE = re.compile(r"\n*\[\d+ statement\(s\) removed:[^\]]*\]\s*$")


def table_content(table: dict, as_of) -> dict:
    """A saved table's version: the checked data, an empty view, the call that made it."""
    data = {k: v for k, v in table.items() if k != "call"}
    return {"data": data, "view": {}, "call": table.get("call"), "as_of": as_of}


def doc_content(entry: dict, tables: list) -> dict:
    """A saved answer's version: its text (without the removed-sentences note, which the
    page shows from `removed`), the tables under it, its numbered sources."""
    return {"body_md": _REMOVED_NOTE.sub("", str(entry.get("answer") or "")), "tables": tables,
            "sources": [s for s in (entry.get("sources") or []) if isinstance(s, dict)],
            "removed": [r for r in (entry.get("removed") or [])][:200], "human_edited": False}


MAX_DOC_SOURCES = 80                # numbered sources a document lists (a chat answer numbers 40)


def sources_max(content: dict) -> int:
    return max((s["n"] for s in content.get("sources") or [] if isinstance(s, dict) and isinstance(s.get("n"), int)),
               default=0)


def clean_sources_add(raw, have_max: int, room: int) -> list:
    """The document chat's new sources (its lookups, agent/artifact_doc): each a Databook
    lookup ("city": the open MCP tools are its only lookups, never a project's), numbered
    after every source the document lists, a link only to databook.nyc. Anything else is
    dropped, and its [^n] mark with it (known_marks_only)."""
    out, seen = [], set()
    for s in (raw or [])[:40] if isinstance(raw, list) else []:
        if len(out) >= room:
            break
        if not (isinstance(s, dict) and s.get("kind") == "city" and isinstance(s.get("n"), int)
                and not isinstance(s.get("n"), bool) and s["n"] > have_max and s["n"] not in seen
                and isinstance(s.get("title"), str) and s["title"].strip()):
            continue
        link = s.get("link")
        out.append({"n": s["n"], "kind": "city", "title": s["title"][:200],
                    "link": link if isinstance(link, str) and link.startswith("https://databook.nyc/") and len(link) <= 500 else None,
                    "version": None, "mark": None,
                    "passage": s["passage"][:300] if isinstance(s.get("passage"), str) else ""})
        seen.add(s["n"])
    return out


_MARK = re.compile(r"\[\^(\d{1,4})\]")


def known_marks_only(body: str, sources) -> str:
    """The text with every [^n] mark whose source the document does not list taken out: a
    mark the chat wrote (or someone typed) with nothing behind it would draw a footnote that
    leads nowhere. A document's lookups are Databook's open tools, which number no sources
    (only a project chat's and the web's lookups do: agent/citations.py); their tables
    carry their own source links."""
    have = {s.get("n") for s in sources or [] if isinstance(s, dict)}
    return _MARK.sub(lambda m: m.group(0) if int(m.group(1)) in have else "", body or "")


def readable(person_id: int, row) -> bool:
    """The ONE read rule for a person's routes: the owner, and only while not taken down
    by an admin. A miss and someone else's artifact are the same 404."""
    return bool(row) and row["owner_person_id"] == person_id and not row.get("taken_down_at")


def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def rerunnable(call) -> bool:
    """A recorded lookup that may be run again: one of the open Databook MCP's read-only
    tools, with plain arguments."""
    return (isinstance(call, dict) and call.get("tool") in PUBLIC_DATA_TOOLS
            and isinstance(call.get("args"), dict))


def merged_args(call: dict, changes) -> dict:
    """The recorded arguments with the changes over them, or ValueError. A change to None
    drops that argument (the tool's own default applies)."""
    if changes is None:
        changes = {}
    if not isinstance(changes, dict):
        raise ValueError("Changes are given as name: value.")
    out = dict(call.get("args") or {})
    for k, v in changes.items():
        if not isinstance(k, str) or not k or len(k) > 64 or not k.replace("_", "").isalnum():
            raise ValueError(f"{k!r} is not an argument name.")
        if v is None:
            out.pop(k, None)
        elif isinstance(v, (str, int, float, bool)) or (isinstance(v, list) and all(
                isinstance(x, (str, int, float)) for x in v)):
            out[k] = v
        else:
            raise ValueError(f"{k} takes a word, a number or a list of them.")
    if len(json.dumps(out)) > MAX_ARGS_BYTES:
        raise ValueError("Those arguments are too long.")
    return out


def describe_rerun(old_args: dict, new_args: dict) -> str:
    """The version's note: what was looked up differently, from the arguments alone."""
    changed = [f"{k}: {new_args[k]}" for k in new_args if old_args.get(k) != new_args[k]]
    dropped = [k for k in old_args if k not in new_args]
    if not changed and not dropped:
        return "Ran the lookup again"
    parts = changed + [f"without {k}" for k in dropped]
    return "Ran the lookup again with " + ", ".join(parts)[:400]
