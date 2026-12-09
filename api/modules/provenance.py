"""Provenance stage 1: what the City published, hashed as fetched.

One owner for the chain of custody from a City source file to a Databook table.
Normalization renames columns, dedupes rows and conforms values, so a hash taken
after it describes Databook's version, not the City's. The hash here is over the
response BYTES, before any decoding or parsing; `source_provenance` records it
beside the table it was loaded into, so any figure can be traced to the exact
raw file it came from (owner's plan, step 5).

    fetched = provenance.digest(body, str(resp.url))   # at fetch time, before parsing
    ...
    await provenance.record(conn, table_name, result)  # after the load, with its outcome

⚠ Coverage is per fetch path, not global. Wired today: the scheduler's direct
Socrata loads (full_replace_import, incremental_append), and the normalizer path:
sarapis/normalizer-py hashes the City file as it downloads it and sends the hash
with /import-csv (`from_params`), because this repo only ever sees the
normalizer's OUTPUT CSV. NOT yet: the extractors and Checkbook pages behind the
Parquet lake, district copies, govoss.cat. A table with no row here has NO
recorded provenance -- absence is not "unchanged".

⚠ A failed load is recorded too (status 'fail'): the bytes were fetched and the
City published them. The table's current source is its newest 'success' row.

TWO KINDS of fetch (owner decision 2026-10-05: one record per fetch, a manifest
for a paged source):
  file   one City file. sha256 = the file's hash; it is archived under that hash.
  pages  a paged API (Checkbook, Doing Business, Socrata pages): many requests,
         one table. sha256 = the DIGEST over the ordered (request, response) page
         hashes (extractors.pages_digest); `pages` = how many; each page's bytes are
         archived under their own hash; the MANIFEST (a JSONL summary line, then one
         line per page) is archived under `manifest_sha256`, so a reader downloads
         one file, re-hashes the pages it lists and recomputes the digest.
"""
from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone

from modules.errfmt import exc_str

logger = logging.getLogger(__name__)

TABLE = "source_provenance"

DDL = f"""
CREATE TABLE IF NOT EXISTS {TABLE} (
    id          BIGSERIAL PRIMARY KEY,
    table_name  TEXT        NOT NULL,
    source_url  TEXT        NOT NULL,
    sha256      CHAR(64)    NOT NULL,
    bytes       BIGINT      NOT NULL,
    fetched_at  TIMESTAMPTZ NOT NULL,
    status      TEXT        NOT NULL,
    row_count   INTEGER,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS {TABLE}_table_fetched ON {TABLE} (table_name, fetched_at DESC);
ALTER TABLE {TABLE} ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'file';
ALTER TABLE {TABLE} ADD COLUMN IF NOT EXISTS pages INTEGER;
ALTER TABLE {TABLE} ADD COLUMN IF NOT EXISTS manifest_sha256 CHAR(64);
"""
KINDS = ("file", "pages")

_ensured = False

# The newest SUCCESSFUL fetch per table: the City file the table now holds. Guarded
# by to_regclass because the table is created on the first recorded fetch, so an
# environment that has never recorded one (CI's empty stack, a fresh box) has none.
LATEST_SQL = f"""
    SELECT DISTINCT ON (lower(table_name)) lower(table_name) AS t,
           source_url, sha256, bytes, fetched_at, kind, pages, manifest_sha256
    FROM {TABLE} WHERE status = 'success'
    ORDER BY lower(table_name), id DESC
"""
EXISTS_SQL = f"SELECT to_regclass('public.{TABLE}') IS NOT NULL AS ok"


def latest_by_table(rows) -> dict:
    """{lowercased table name: {source_url, sha256, bytes, fetched_at}}."""
    out = {}
    for r in rows or []:
        out[r["t"]] = {"source_url": r["source_url"], "sha256": r["sha256"],
                       "bytes": r["bytes"], "fetched_at": r["fetched_at"],
                       "kind": r.get("kind") or "file", "pages": r.get("pages"),
                       "manifest_sha256": r.get("manifest_sha256")}
    return out


def digest(body: bytes, url: str) -> dict:
    """The fetch as evidence: sha256 and length of the raw bytes, where and when."""
    if not isinstance(body, (bytes, bytearray)):
        raise TypeError("hash the raw response bytes, not decoded text")
    return {"url": url, "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body),
            "fetched_at": datetime.now(timezone.utc)}


def manifest_source(body: bytes, archive: bool = True) -> dict:
    """A paged fetch as `digest`'s shape, from its manifest's exact bytes (a JSONL
    summary line with source_url, digest, pages, bytes, first_fetched_at; then one
    line per page with response_sha256). Archives the manifest under its own hash,
    so the record's manifest_sha256 is downloadable once pinned. Raises on a
    manifest that does not check out: a digest that is not the pages' digest is
    evidence of nothing. `archive=False` for an async caller, which then awaits
    rawarchive.archive_async(body, src["manifest_sha256"]) itself (a sync S3 put
    on the event loop stalls every request)."""
    import json
    if not isinstance(body, (bytes, bytearray)):
        raise TypeError("hash the manifest's bytes, not decoded text")
    lines = [json.loads(l) for l in body.decode("utf-8").splitlines() if l.strip()]
    if not lines:
        raise ValueError("empty manifest")
    summary, pages = lines[0], lines[1:]
    if summary.get("pages") != len(pages):
        raise ValueError(f"manifest says {summary.get('pages')} pages, lists {len(pages)}")
    if pages_digest(pages) != summary.get("digest"):
        raise ValueError("manifest digest does not match its pages")
    when = datetime.fromisoformat(str(summary["first_fetched_at"]))
    msha = hashlib.sha256(body).hexdigest()
    if archive:
        from modules import rawarchive
        rawarchive.archive(bytes(body), msha, source_url=summary.get("source_url"), kind="page-manifest",
                           digest=summary["digest"], fetched_at=summary.get("first_fetched_at"))
    return {"url": summary["source_url"], "sha256": summary["digest"], "bytes": int(summary.get("bytes") or 0),
            "fetched_at": when, "kind": "pages", "pages": len(pages), "manifest_sha256": msha}


def pages_digest(pages: list) -> str:
    """One sha256 over the ordered (request, response) hash pairs; the same rule as
    extractors.pages_digest, kept here so this module stays dependency-free
    (test_provenance_manifest pins the two together)."""
    return hashlib.sha256("\n".join(f"{p['request_sha256']}:{p['response_sha256']}"
                                     for p in pages).encode()).hexdigest()


def from_params(url, sha256, size, fetched_at):
    """A fetch reported by the normalizer (/import-csv query params) as `digest`'s
    shape, or None when none was sent or it is malformed. Malformed is logged at
    ERROR: the sender is our own normalizer, so a bad hash is a bug, not noise."""
    if not (url or sha256 or size or fetched_at):
        return None
    try:
        sha = (sha256 or "").strip().lower()
        if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
            raise ValueError("source_sha256 is not 64 hex characters")
        n = int(size)
        if n < 0:
            raise ValueError("source_bytes is negative")
        when = datetime.fromisoformat(str(fetched_at))
        if when.tzinfo is None:
            raise ValueError("source_fetched_at has no timezone")
        if not url:
            raise ValueError("source_url is empty")
        return {"url": str(url), "sha256": sha, "bytes": n, "fetched_at": when}
    except Exception as e:  # noqa: BLE001
        logger.error("normalizer sent unusable provenance (%s): %s", url, exc_str(e))
        return None


async def record(conn, table_name: str, result: dict) -> bool:
    """Write the fetch behind `result` (an import's result dict) against its table.

    Returns False when the import fetched nothing (no `source`) or the write
    failed. The load itself never fails on provenance: the data is still the
    City's, but the missing record is an ERROR, because silence here is a table
    whose chain of custody quietly stops.
    """
    global _ensured
    src = (result or {}).get("source")
    if not src:
        return False
    try:
        if not _ensured:
            await conn.execute(DDL)
            _ensured = True
        kind = src.get("kind") or "file"
        if kind not in KINDS:
            raise ValueError(f"unknown provenance kind {kind!r}")
        await conn.execute(
            f"INSERT INTO {TABLE} (table_name, source_url, sha256, bytes, fetched_at, status, row_count,"
            " kind, pages, manifest_sha256) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)",
            table_name, src["url"], src["sha256"], src["bytes"], src["fetched_at"],
            result.get("status") or "unknown", result.get("rows"),
            kind, src.get("pages"), src.get("manifest_sha256"))
        return True
    except Exception as e:  # noqa: BLE001
        logger.error("provenance not recorded for %s (%s): %s", table_name, src.get("sha256"), exc_str(e))
        return False


async def ensure_schema(execute) -> bool:
    """Create the table and add the columns, once per process, BEFORE any reader
    runs (the api calls this at startup). `execute` is an awaitable taking SQL.
    LATEST_SQL reads `kind`, so a reader that ran before the ALTER would fail on a
    missing column, the #607 class (an 18-minute 500). False on failure, logged."""
    global _ensured
    try:
        await execute(DDL)
        _ensured = True
        return True
    except Exception as e:  # noqa: BLE001
        logger.error("provenance schema not ensured: %s", exc_str(e))
        return False
