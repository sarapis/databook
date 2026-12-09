"""Answer records: what the civic-AI agent said, and the City files it rested on.

POST /provenance/answers takes one agent answer (question, grounded answer, model,
the tools it called), resolves the tools to their data sources (modules/answersources),
and for each source records its evidence:

  city-file       a table loaded from a City file: the file's SHA-256, URL and fetch
                  time (source_provenance), PINNED in the raw archive so it outlives
                  the 60-day buffer and the City replacing it
  checkbook-pages a lake domain: each fiscal-year partition's page-manifest digest,
                  with every page it lists pinned
  pages           a table loaded from a PAGED fetch (source_provenance kind 'pages'):
                  the pages' digest, and the manifest pinned (downloadable) with
                  every page it lists
  no-file-hash    a City dataset whose file was never hashed (loaded before
                  provenance, or by a path that does not hash yet)
  derived         a table Databook builds from other sources (enrichment, crosswalks)
  external        the govoss.cat catalogue: the version Databook last pulled
  project-version a project site's document, question or page a project chat cited: the
                  site version it read (a CITED version is never deleted: retention keeps
                  it, modules/retention.py, so the version IS the pin) with its SHA-256,
                  and the cited section's link
  web             a web page a chat with web search cited (docs/CHAT-WEB-SEARCH-PLAN.md W1):
                  its address and the SHA-256 of the text the chat read from it; the page
                  itself is not kept yet (W3), so its pin reads "not kept"

The record and its evidence are stored in answer_record. Owner decision 2026-10-03:
keep the City files an answer cites (buffer + pin), not every file.

⚠ Auth is a key of its own (AGENT_RECORD_KEY), accepted here and nowhere else: the
shared machine key can replace any table through /import-csv, and the agent runs on
a laptop. Unset = the endpoint refuses everything (fail closed).
"""
from __future__ import annotations

import json
import logging
import os
import re
from typing import List, Optional

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Path
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from modules import answersources, apikey, provenance, rawarchive
from modules.errfmt import exc_str
from postgrex import PostgresModelAsync

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/provenance", tags=["Provenance"])

KEY_ENV = "AGENT_RECORD_KEY"
LAKE_BASE_ENV = "SPENDING_DATA_BASE"
MANIFEST = "_provenance.jsonl"

DDL = """
CREATE TABLE IF NOT EXISTS answer_record (
    id          BIGSERIAL PRIMARY KEY,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    question    TEXT NOT NULL,
    answer      TEXT NOT NULL,
    model       TEXT NOT NULL,
    tools       JSONB NOT NULL,
    evidence    JSONB NOT NULL,
    client      TEXT
);
CREATE TABLE IF NOT EXISTS pinned_object (
    sha256     CHAR(64) PRIMARY KEY,
    pinned_key TEXT NOT NULL,
    pinned_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Ask Databook (routers/ask.py): a chat answer belongs to the person who asked and
-- is PRIVATE until they publish it (owner, 2026-10-05). Eval records keep the
-- default, public. Added in place (IF NOT EXISTS), so the first _ensure on a
-- deploy adds them before any read below names them.
ALTER TABLE answer_record ADD COLUMN IF NOT EXISTS person_id BIGINT;
ALTER TABLE answer_record ADD COLUMN IF NOT EXISTS visibility TEXT NOT NULL DEFAULT 'public';
ALTER TABLE answer_record ADD COLUMN IF NOT EXISTS conversation_id TEXT;
ALTER TABLE answer_record ADD COLUMN IF NOT EXISTS turn INT;
ALTER TABLE answer_record ADD COLUMN IF NOT EXISTS removed JSONB;
ALTER TABLE answer_record ADD COLUMN IF NOT EXISTS cost_usd NUMERIC(10, 6);
CREATE INDEX IF NOT EXISTS answer_record_person ON answer_record (person_id) WHERE person_id IS NOT NULL;
"""
_ensured = False


class AnswerIn(BaseModel):
    question: str = Field(..., max_length=4000)
    answer: str = Field(..., max_length=100_000)
    model: str = Field(..., max_length=200)
    tools: List[str] = Field(default_factory=list, max_length=200)
    client: Optional[str] = Field(None, max_length=200)


async def _ensure():
    global _ensured
    if not _ensured:
        await PostgresModelAsync.execute(DDL)
        _ensured = True


async def _pin(sha: str, pinned: set) -> dict:
    """Pin one archived file, once: pinned_object remembers what is already pinned."""
    if sha in pinned:
        return {"pin": "already-pinned"}
    status, key = await rawarchive.pin_async(sha)
    if status in ("pinned", "already-pinned"):
        await PostgresModelAsync.execute(
            "INSERT INTO pinned_object (sha256, pinned_key) VALUES ($1, $2) ON CONFLICT DO NOTHING", [sha, key])
        pinned.add(sha)
    return {"pin": status, **({"pinned_key": key} if key else {})}


def _lake_manifests(domain: str) -> list:
    """Summary line of every partition manifest of a lake domain, newest FY first."""
    base = os.environ.get(LAKE_BASE_ENV, "")
    root = None
    if base and not base.startswith(("http://", "https://")):
        # ⚠ On prod SPENDING_DATA_BASE is /data/spending: it already IS the spending
        # domain, so base/domain (/data/spending/spending) does not exist, and every
        # answer citing the lake said "no page manifest yet" until 2026-10-07 (15 records).
        # A base that is a parent of the domain (/data) works as before.
        root = base.rstrip("/") if os.path.basename(base.rstrip("/")) == domain else os.path.join(base, domain)
    out = []
    if root and os.path.isdir(root):
        for d in sorted(os.listdir(root), reverse=True):
            path = os.path.join(root, d, MANIFEST)
            if d.startswith("fiscal_year=") and os.path.exists(path):
                with open(path, encoding="utf-8") as fh:
                    lines = [json.loads(line) for line in fh if line.strip()]
                if lines:
                    out.append({"partition": d, "summary": lines[0], "pages": lines[1:]})
    return out


async def pin_all(shas: list, pinned: set) -> dict:
    """Pin many files (a lake partition's pages); returns {status: count}."""
    counts: dict = {}
    for sha in shas:
        st = (await _pin(sha, pinned))["pin"]
        counts[st] = counts.get(st, 0) + 1
    return counts


async def resolve(sources: list, pinned: set, deferred: Optional[list] = None) -> list:
    """Evidence for each source (see the module docstring for the kinds). A lake
    partition's pages are appended to `deferred` (pinned after the response: a
    first answer citing the lake can be over a thousand copies) when given."""
    tables = {r["t"] for r in await PostgresModelAsync.select_safe(
        "SELECT lower(c.relname) AS t FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm')")}
    registered = {r["t"] for r in await PostgresModelAsync.select_safe(
        "SELECT lower(table_name) AS t FROM dataset_registry WHERE source_type <> 'internal'")}
    files = {}
    exists = await PostgresModelAsync.select_safe(provenance.EXISTS_SQL)
    if exists and exists[0].get("ok"):
        files = provenance.latest_by_table(await PostgresModelAsync.select_safe(provenance.LATEST_SQL))
    out = []
    for src in sources:
        if src.startswith("lake:"):
            domain = src.split(":", 1)[1]
            mans = _lake_manifests(domain)      # a few small local files
            if not mans:
                out.append({"source": src, "kind": "checkbook-pages", "status": "no page manifest yet"})
            for m in mans:
                shas = [p["response_sha256"] for p in m["pages"]]
                todo = [s for s in shas if s not in pinned]
                ev = {"source": f"{src}/{m['partition']}", "kind": "checkbook-pages",
                      "digest": m["summary"].get("digest"), "pages": len(shas),
                      "first_fetched_at": m["summary"].get("first_fetched_at")}
                if deferred is None:
                    ev["pins"] = await pin_all(todo, pinned)
                else:
                    deferred.extend(todo)
                    ev["pins"] = {"already-pinned": len(shas) - len(todo), "queued": len(todo)}
                out.append(ev)
        elif src.startswith("external:"):
            meta = await PostgresModelAsync.select_safe(
                "SELECT generated_at, entries FROM license_catalogue_meta WHERE id = 1") \
                if "license_catalogue_meta" in tables else []
            out.append({"source": src, "kind": "external",
                        **({"version": str(meta[0]["generated_at"]), "entries": meta[0]["entries"]} if meta else {})})
        elif src not in tables:
            continue                     # a word from a docstring, not a table
        elif src in files and files[src].get("kind") == "pages":
            f = files[src]
            # `sha256` is the MANIFEST's (what downloads); `digest` is the pages'.
            ev = {"source": src, "kind": "pages", "digest": f["sha256"], "pages": f.get("pages"),
                  "url": f["source_url"], "bytes": f["bytes"], "fetched_at": str(f["fetched_at"])}
            msha = f.get("manifest_sha256")
            if msha:
                ev.update(sha256=msha, **await _pin(msha, pinned))
                body = await rawarchive.read_async(msha)
                shas = []
                if body:
                    shas = [json.loads(l)["response_sha256"] for l in body.decode("utf-8").splitlines()[1:]
                            if l.strip()]
                todo = [s_ for s_ in shas if s_ not in pinned]
                if deferred is None:
                    ev["pins"] = await pin_all(todo, pinned)
                else:
                    deferred.extend(todo)
                    ev["pins"] = {"already-pinned": len(shas) - len(todo), "queued": len(todo)}
            out.append(ev)
        elif src in files:
            f = files[src]
            out.append({"source": src, "kind": "city-file", "sha256": f["sha256"], "url": f["source_url"],
                        "bytes": f["bytes"], "fetched_at": str(f["fetched_at"]), **await _pin(f["sha256"], pinned)})
        elif src in registered:
            out.append({"source": src, "kind": "no-file-hash",
                        "status": "City dataset; no hash of its file recorded yet"})
        else:
            out.append({"source": src, "kind": "derived", "status": "built by Databook from other sources"})
    return out


async def file_answer(question: str, answer: str, model: str, tools: list, client: Optional[str],
                      background: BackgroundTasks, *, person_id: Optional[int] = None,
                      visibility: str = "public", conversation_id: Optional[str] = None,
                      turn: Optional[int] = None, removed: Optional[list] = None,
                      cost_usd: Optional[float] = None, also: Optional[list] = None) -> dict:
    """Store one answer with its evidence (and pin the files it cites). The one
    writer of answer_record: the eval's POST below and the chat's settle
    (routers/ask.py) both come through here. `also`: evidence the caller resolved itself
    (a project chat's cited document versions, ask.project_evidence), kept after the tools'."""
    assert visibility in ("public", "private"), visibility
    await _ensure()
    pinned = {r["sha256"] for r in await PostgresModelAsync.select_safe("SELECT sha256 FROM pinned_object")}
    deferred: list = []
    try:
        evidence = await resolve(answersources.sources_for(tools), pinned, deferred)
    except Exception as e:  # noqa: BLE001 - the record is still worth keeping
        logger.error("answer record: evidence not resolved: %s", exc_str(e))
        evidence = [{"kind": "error", "status": exc_str(e)}]
    evidence = evidence + list(also or [])
    rows = await PostgresModelAsync.select_safe(
        "INSERT INTO answer_record (question, answer, model, tools, evidence, client, person_id, visibility, "
        "conversation_id, turn, removed, cost_usd) "
        "VALUES ($1, $2, $3, $4::jsonb, $5::jsonb, $6, $7, $8, $9, $10, $11::jsonb, $12) RETURNING id, created_at",
        [question, answer, model, json.dumps(tools), json.dumps(evidence), client, person_id, visibility,
         conversation_id, turn, json.dumps(removed) if removed is not None else None, cost_usd])
    if deferred:
        background.add_task(pin_all, sorted(set(deferred)), pinned)
    return {"id": rows[0]["id"], "created_at": str(rows[0]["created_at"]), "evidence": evidence}


@router.post("/answers", summary="Record an agent answer and pin the City files it rests on")
async def record_answer(body: AnswerIn, background: BackgroundTasks,
                        x_agent_key: str = Header(None, alias="X-Agent-Key")):
    if not apikey.ok(x_agent_key, None, os.environ.get(KEY_ENV, "")):
        raise HTTPException(status_code=401, detail="agent record key required")
    return await file_answer(body.question, body.answer, body.model, body.tools, body.client, background)


# ── answers from people's own AI tools, through the MCP server ─────────────────
#
# Owner, 2026-10-07: an answer someone's OWN model wrote through Databook's MCP
# server, filed by that server's file_answer tool after it checked the figures
# against the session's own tool results (grounding.py). Private to the person whose
# key filed it, like a chat answer, and theirs to publish or delete. A key of its own
# (MCP_RECORD_KEY), accepted here and nowhere else; unset = refuse everything.
MCP_KEY_ENV = "MCP_RECORD_KEY"
MCP_CLIENT_PREFIX = "mcp:"


def mcp_daily_answers() -> int:
    return int(os.environ.get("MCP_DAILY_ANSWERS", "100"))


class McpAnswerIn(BaseModel):
    question: str = Field(..., max_length=4000)
    answer: str = Field(..., max_length=30_000)
    model: str = Field("", max_length=200)
    tools: List[str] = Field(default_factory=list, max_length=200)
    removed: list = Field(default_factory=list, max_length=200)
    checked: int = Field(0, ge=0, le=100_000)
    person_id: int = Field(..., ge=1, le=9_223_372_036_854_775_807)
    key_id: int = Field(..., ge=1, le=9_223_372_036_854_775_807)


@router.post("/mcp-answers", summary="File an answer from someone's own AI tool (the MCP server only)")
async def record_mcp_answer(body: McpAnswerIn, background: BackgroundTasks,
                            x_mcp_record_key: str = Header(None, alias="X-MCP-Record-Key")):
    if not apikey.ok(x_mcp_record_key, None, os.environ.get(MCP_KEY_ENV, "")):
        raise HTTPException(status_code=401, detail="MCP record key required")
    from routers import ask, mcp_keys
    await mcp_keys._ensure()
    await _ensure()
    # The key must still be this person's and in force: a key revoked a moment ago
    # (the MCP server caches keys for a minute) files nothing.
    key = await PostgresModelAsync.select_safe(
        "SELECT shown FROM mcp_key WHERE id = $1 AND person_id = $2 AND revoked_at IS NULL",
        [body.key_id, body.person_id])
    if not key:
        raise HTTPException(status_code=403, detail="no such active key for that person")
    # 100 a day per person (owner), New York's day, as the chat counts its questions.
    day = ask.today()
    used = await PostgresModelAsync.select_safe(
        "SELECT count(*)::int AS n FROM answer_record WHERE person_id = $1 AND client LIKE 'mcp:%' "
        "AND created_at >= ($2::date)::timestamp AT TIME ZONE 'America/New_York'", [body.person_id, day])
    limit = mcp_daily_answers()
    if used and used[0]["n"] >= limit:
        raise HTTPException(status_code=429, detail=(
            f"You have filed {limit} answers today, the most a day. Filing opens again at midnight, "
            f"New York time. Nothing was filed."))
    filed = await file_answer(
        body.question, body.answer, body.model or "your own AI tool", body.tools,
        MCP_CLIENT_PREFIX + key[0]["shown"], background,
        person_id=body.person_id, visibility="private", removed=body.removed)
    logger.info("mcp answer %s filed for person %s (key %s, %s checked, %s removed)",
                filed["id"], body.person_id, body.key_id, body.checked, len(body.removed))
    return filed


# ── where a page's data came from (public, read-only) ──────────────────────────
#
# Owner, 2026-10-07: a "Where this came from" panel on contract, vendor and dataset
# pages. For each table the page rests on: the City file it was last loaded from, when,
# its SHA-256, the City's own URL, and whether the exact bytes are downloadable here
# (only PINNED files are served, the 2026-10-03 decision: an answer's cited files are
# kept, not every file). It never pins anything: reading is not citing.
SOURCES_MAX = 20
_SOURCE_NAME = re.compile(r"^(lake:)?[a-z][a-z0-9_]{0,62}$")


async def sources_for_tables(names: list) -> dict:
    """{name: evidence} for each name with a recorded fetch; a name with none is absent.
    `names=None`: every table with a recorded file (no lake domains)."""
    every = names is None
    if not every:
        names = [n.lower() for n in names if _SOURCE_NAME.match(n.lower())][:SOURCES_MAX]
        if not names:
            return {}
    pinned = set()
    if await _table_exists("pinned_object"):
        pinned = {r["sha256"] for r in await PostgresModelAsync.select_safe("SELECT sha256 FROM pinned_object")}
    out: dict = {}
    files = {}
    exists = await PostgresModelAsync.select_safe(provenance.EXISTS_SQL)
    if exists and exists[0].get("ok"):
        files = provenance.latest_by_table(await PostgresModelAsync.select_safe(provenance.LATEST_SQL))
    if every:
        names = sorted(files)
    for n in names:
        if n.startswith("lake:"):
            mans = _lake_manifests(n.split(":", 1)[1])
            if mans:
                m = mans[0]                                     # the newest fiscal year
                out[n] = {"kind": "checkbook-pages", "partition": m["partition"],
                          "digest": m["summary"].get("digest"), "pages": len(m["pages"]),
                          "fetched_at": str(m["summary"].get("first_fetched_at") or ""),
                          "partitions": len(mans)}
            continue
        f = files.get(n)
        if not f:
            continue
        sha = f.get("manifest_sha256") if f.get("kind") == "pages" else f["sha256"]
        out[n] = {"kind": f.get("kind") or "file", "source_url": f["source_url"], "sha256": sha,
                  "digest": f["sha256"] if f.get("kind") == "pages" else None, "pages": f.get("pages"),
                  "bytes": f["bytes"], "fetched_at": str(f["fetched_at"]),
                  "downloadable": bool(sha and sha in pinned)}
    return out


@router.get("/sources", summary="Where tables' data came from: file, fetch time, SHA-256 (public)")
async def get_sources(tables: str = ""):
    """`?tables=contracts,vendors,lake:spending` (at most 20). Read-only: pins nothing."""
    names = [t.strip() for t in tables.split(",") if t.strip()]
    if names == ["*"]:                       # every table with a recorded file (the tables page)
        try:
            return JSONResponse({"available": True, "sources": await sources_for_tables(None)},
                                headers={"Cache-Control": "public, max-age=600"})
        except Exception as e:  # noqa: BLE001 - a page renders without the column, never 500s
            logger.warning("sources: unavailable: %s", exc_str(e))
            return JSONResponse({"available": False, "sources": {}}, headers={"Cache-Control": "no-store"})
    if not names or len(names) > SOURCES_MAX:
        raise HTTPException(status_code=422, detail=f"name 1 to {SOURCES_MAX} tables")
    try:
        found = await sources_for_tables(names)
    except Exception as e:  # noqa: BLE001 - a page renders without the panel, never 500s
        logger.warning("sources: unavailable: %s", exc_str(e))
        return JSONResponse({"available": False, "sources": {}}, headers={"Cache-Control": "no-store"})
    return JSONResponse({"available": True, "sources": found}, headers={"Cache-Control": "public, max-age=600"})


async def _table_exists(name: str) -> bool:
    rows = await PostgresModelAsync.select_safe(f"SELECT to_regclass('public.{name}') IS NOT NULL AS ok")
    return bool(rows and rows[0].get("ok"))


@router.get("/answers/{record_id}", summary="One agent answer and the evidence it rested on (public)")
async def get_answer(record_id: int = Path(..., ge=1, le=2_147_483_647)):
    """Read-only. Answers are about public City data and are written only by the
    agent's own key; reading one is how a reader checks it."""
    if not await _table_exists("answer_record"):
        raise HTTPException(status_code=404, detail="no such answer")
    await _ensure()     # the visibility column, on the first read after a deploy
    # ⚠ PUBLIC records only. A private chat answer reads exactly like a missing one
    # here (no oracle); its asker reads it through /ask/answers/{id}.
    rows = await PostgresModelAsync.select_safe(
        "SELECT id, created_at, question, answer, model, tools, evidence, client FROM answer_record "
        "WHERE id = $1 AND visibility = 'public'", [record_id])
    if not rows:
        raise HTTPException(status_code=404, detail="no such answer")
    return await render(rows[0])


async def render(r: dict) -> dict:
    """One record as readers get it: evidence marked downloadable when pinned."""
    pinned = set()
    if await _table_exists("pinned_object"):
        pinned = {p["sha256"] for p in await PostgresModelAsync.select_safe("SELECT sha256 FROM pinned_object")}
    evidence = json.loads(r["evidence"]) if isinstance(r["evidence"], str) else (r["evidence"] or [])
    for e in evidence:
        if e.get("sha256"):
            e["downloadable"] = e["sha256"] in pinned
    return {"id": r["id"], "created_at": str(r["created_at"]), "question": r["question"], "answer": r["answer"],
            "model": r["model"], "tools": json.loads(r["tools"]) if isinstance(r["tools"], str) else r["tools"],
            "evidence": evidence,
            # Who wrote it: an answer filed from someone's own AI tool says so on its page.
            "source": "own-ai-tool" if str(r.get("client") or "").startswith(MCP_CLIENT_PREFIX) else "databook"}


@router.get("/files/{sha256}", summary="Download a pinned City file by its SHA-256 (public)")
async def get_file(sha256: str = Path(..., pattern="^[0-9a-f]{64}$")):
    """302 to a 10-minute link to the exact bytes the City served, gzipped. Only
    PINNED files (cited by an answer) are served, never the whole buffer."""
    known = await _table_exists("pinned_object") and await PostgresModelAsync.select_safe(
        "SELECT 1 FROM pinned_object WHERE sha256 = $1", [sha256])
    if not known:
        raise HTTPException(status_code=404, detail="not a pinned file")
    url = rawarchive.presign_pinned(sha256)
    if not url:
        raise HTTPException(status_code=503, detail="archive unavailable")
    return RedirectResponse(url, status_code=302, headers={"Cache-Control": "no-store"})
