"""One paged fetch, page by page: the evidence a manifest is made of.

A paged source (Socrata pages, Doing Business, the district copies, Checkbook
contract lookups) is many requests behind one table. Owner decision 2026-10-05:
ONE provenance record per fetch, with a MANIFEST. This builds it the way the
Checkbook extractors already do (extractors.write_page_manifest), so every paged
source shares one format and one verifier (provenance.manifest_source):

    log = PageLog("https://data.cityofnewyork.us", kind="socrata-pages")
    body = await resp.read()                       # the exact bytes, BEFORE parsing
    await log.add_async(url_with_params, body)     # hashes it and archives the page
    ...
    await log.record(conn, "doing_business_entities", status="success", rows=n)

Each page's bytes are archived under their own hash as they arrive (holding a
multi-gigabyte copy in memory is not an option); the manifest is archived under
its own hash when recorded.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class PageLog:
    def __init__(self, source_url: str, kind: str = "pages", archive: bool = True):
        self.source_url, self.kind, self.archive = source_url, kind, archive
        self.pages: list = []

    def _page(self, request: str, body: bytes, label: str) -> dict:
        if not isinstance(body, (bytes, bytearray)):
            raise TypeError("log the raw response bytes, not decoded text")
        page = {"label": label, "request_sha256": _sha(request.encode("utf-8")),
                "response_sha256": _sha(body), "bytes": len(body),
                "fetched_at": datetime.now(timezone.utc).isoformat(), "request": request}
        self.pages.append(page)
        return page

    def add(self, request: str, body: bytes, label: str = "") -> dict:
        """Log one page (sync callers). `request` is what was asked: the URL with
        its query, or the POST body, so the manifest says which page this was."""
        page = self._page(request, body, label)
        if self.archive:
            from modules import rawarchive
            rawarchive.archive(bytes(body), page["response_sha256"], source_url=self.source_url,
                               label=label, request_sha256=page["request_sha256"],
                               fetched_at=page["fetched_at"])
        return page

    async def add_async(self, request: str, body: bytes, label: str = "") -> dict:
        """Log one page from the event loop (the upload runs on the archive's pool)."""
        page = self._page(request, body, label)
        if self.archive:
            from modules import rawarchive
            await rawarchive.archive_async(bytes(body), page["response_sha256"], source_url=self.source_url,
                                           label=label, request_sha256=page["request_sha256"],
                                           fetched_at=page["fetched_at"])
        return page

    def manifest(self, **meta) -> bytes:
        """JSONL: a summary line, then one line per page, in fetch order. The digest
        is provenance.pages_digest's rule (and extractors.pages_digest's)."""
        if not self.pages:
            raise ValueError("no pages logged: nothing was fetched")
        digest = _sha("\n".join(f"{p['request_sha256']}:{p['response_sha256']}" for p in self.pages).encode())
        summary = {"kind": self.kind, "source_url": self.source_url, "pages": len(self.pages),
                   "bytes": sum(p["bytes"] for p in self.pages), "digest": digest,
                   "first_fetched_at": self.pages[0]["fetched_at"],
                   "last_fetched_at": self.pages[-1]["fetched_at"], **meta}
        return ("\n".join(json.dumps(x) for x in [summary] + self.pages) + "\n").encode("utf-8")

    async def record(self, conn, table_name: str, status: str = "success", rows=None, **meta) -> dict:
        """Archive the manifest and write ONE source_provenance row (kind 'pages').
        Returns the provenance source dict. Never raises on the write: like
        provenance.record, a missing record is logged at ERROR, the load stands."""
        from modules import provenance, rawarchive
        body = self.manifest(table=table_name, records=rows, **meta)
        src = provenance.manifest_source(body, archive=False)
        if self.archive:
            await rawarchive.archive_async(body, src["manifest_sha256"], source_url=self.source_url,
                                           kind="page-manifest", digest=src["sha256"], table=table_name)
        await provenance.record(conn, table_name, {"source": src, "status": status, "rows": rows})
        return src
