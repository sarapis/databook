from __future__ import annotations

"""
Shared utilities for Databook extractors.

Provides dynamic fiscal year calculation, S3 upload, and metadata tracking.
All extractors import from this module instead of duplicating these patterns.
"""

import datetime
import json
import logging
import os

import boto3
from modules.errfmt import exc_str

# A refused download is logged at ERROR (modules/applog: an event when Sentry is
# initialised, a level-named line in the job log otherwise), not only printed.
logger = logging.getLogger(__name__)


# =============================================================================
# S3 Configuration (reads from env, never hardcoded)
# =============================================================================

S3_BUCKET = os.environ.get("EXTRACTOR_S3_BUCKET", "databook2")
S3_PREFIX = os.environ.get("EXTRACTOR_S3_PREFIX", "pre-processed")


def get_current_fiscal_year() -> int:
    """
    Calculate the current NYC fiscal year dynamically.

    NYC fiscal year runs July 1 → June 30.
    If today is July 2026 or later, FY = 2027.
    If today is June 2026 or earlier, FY = 2026.
    """
    now = datetime.date.today()
    return now.year + 1 if now.month >= 7 else now.year


def upload_to_s3(file_path: str, s3_key: str) -> str | None:
    """
    Upload a local file to the databook2 S3 bucket.

    AWS credentials must be set via environment variables or IAM role,
    never hardcoded.

    Returns the public S3 URL on success, None on failure.
    """
    full_key = f"{S3_PREFIX}/{s3_key}" if S3_PREFIX else s3_key
    print(f"[extractor] Uploading {file_path} → s3://{S3_BUCKET}/{full_key}")

    try:
        s3 = boto3.client('s3')
        s3.upload_file(file_path, S3_BUCKET, full_key)
        url = f"https://{S3_BUCKET}.s3.amazonaws.com/{full_key}"
        print(f"[extractor] Upload OK: {url}")
        return url
    except Exception as e:
        print(f"[extractor] S3 upload failed: {exc_str(e)}")
        return None


def clean_text(text: str | None) -> str:
    """Sanitize a text value from XML/HTML sources."""
    if text:
        return text.replace('\n', ' ').replace('\r', '').strip()
    return ""


# =============================================================================
# CheckbookNYC API POST with retry + backoff
# =============================================================================

_CHECKBOOK_API_URL = "https://www.checkbooknyc.com/api"
# A stable, non-default User-Agent identifying the mirror.
_CHECKBOOK_UA = "DatabookBot/1.0 (+https://databook.nyc; NYC open-data mirror)"
# CheckbookNYC intermittently 403s a client under sustained/bursty load — a short
# WAF cooldown (~1-2 min) that then recovers. Retry those (+ 429/5xx) rather than
# dropping the page, which would silently TRUNCATE a fiscal year.
_CHECKBOOK_RETRY_STATUS = {403, 429, 500, 502, 503, 504}


# =============================================================================
# Provenance: every Checkbook page, hashed as fetched (Databook plan step 5)
# =============================================================================
# Checkbook is not a file: a fiscal year is hundreds of paged XML POSTs. The unit
# of evidence is therefore a PAGE (the request we sent + the bytes it returned),
# and a lake partition carries the ordered list of its pages plus one digest over
# them (write_page_manifest). checkbook_post records every page it returns, so
# every caller is covered; an extractor only decides where its manifest goes.
_PAGES: list = []


def _sha256(b: bytes) -> str:
    import hashlib
    return hashlib.sha256(b).hexdigest()


def _record_page(payload: str, resp, label: str) -> None:
    from datetime import datetime, timezone
    page = {"label": label, "request_sha256": _sha256(payload.encode("utf-8")),
            "response_sha256": _sha256(resp.content), "bytes": len(resp.content),
            "fetched_at": datetime.now(timezone.utc).isoformat()}
    _PAGES.append(page)
    # The page's bytes, keyed by the hash the manifest records (no-op until configured).
    from modules import rawarchive
    rawarchive.archive(resp.content, page["response_sha256"], source_url=_CHECKBOOK_API_URL,
                       label=label, request_sha256=page["request_sha256"], fetched_at=page["fetched_at"])


def take_pages() -> list:
    """The pages recorded since the last call, in fetch order; clears the list."""
    pages = list(_PAGES)
    _PAGES.clear()
    return pages


def pages_digest(pages: list) -> str:
    """One sha256 over the ordered (request, response) hash pairs: changes if any
    page's request or bytes change, or if pages are added, dropped or reordered."""
    return _sha256("\n".join(f"{p['request_sha256']}:{p['response_sha256']}" for p in pages).encode())


MANIFEST_SUFFIX = ".provenance.jsonl"
# Inside a lake partition. Readers glob `*.parquet`, so this is never read as data,
# and it moves with the partition in oce-refresh.sh's directory swap.
PARTITION_MANIFEST = "_provenance.jsonl"


def manifest_path(csv_path: str) -> str:
    return csv_path + MANIFEST_SUFFIX


def write_page_manifest(path: str, pages: list, **meta) -> dict:
    """JSONL: a summary line (source, digest, totals, `meta`), then one line per page."""
    import json
    summary = {"kind": "checkbook-pages", "source_url": _CHECKBOOK_API_URL, "pages": len(pages),
               "bytes": sum(p["bytes"] for p in pages), "digest": pages_digest(pages),
               "first_fetched_at": pages[0]["fetched_at"] if pages else None,
               "last_fetched_at": pages[-1]["fetched_at"] if pages else None, **meta}
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(summary) + "\n")
        for p in pages:
            fh.write(json.dumps(p) + "\n")
    return summary


# Each download also leaves a year-keyed copy here, so a builder in the same
# container finds every FY's manifest even after the next FY overwrote the
# fixed-name CSV beside it (oce-refresh.sh loops FYs through one /tmp path).
PROVENANCE_DIR = "/tmp/checkbook_provenance"


def records_pages(domain: str):
    """Decorate a `download_X(year=None, dry_run=False) -> (csv_path|None, n)` so the
    pages it fetched become a manifest beside its CSV and under PROVENANCE_DIR."""
    import functools
    import inspect
    import shutil

    def wrap(fn):
        sig = inspect.signature(fn)

        @functools.wraps(fn)
        def inner(*args, **kwargs):
            b = sig.bind(*args, **kwargs)
            b.apply_defaults()
            year = b.arguments.get("year") or get_current_fiscal_year()
            take_pages()                      # this download's pages only
            result = fn(*args, **kwargs)
            pages = take_pages()
            path, n = result
            if path:
                mpath = manifest_path(path)
                write_page_manifest(mpath, pages, domain=domain, fiscal_year=int(year), records=n,
                                    dry_run=bool(b.arguments.get("dry_run")))
                keyed = os.path.join(PROVENANCE_DIR, domain, f"FY{int(year)}.jsonl")
                os.makedirs(os.path.dirname(keyed), exist_ok=True)
                shutil.copyfile(mpath, keyed)
            return result
        return inner
    return wrap


def read_manifest(path: str) -> dict:
    """{'summary': first line, 'pages': the rest} of a page manifest."""
    import json
    with open(path, encoding="utf-8") as fh:
        lines = [json.loads(l) for l in fh if l.strip()]
    return {"summary": lines[0], "pages": lines[1:]} if lines else {}


def carry_manifest(csv_path: str, out_dir: str, counts: dict) -> bool:
    """Copy a download's manifest into the ONE partition a partitioned builder made
    (fiscal_year=FY/_provenance.jsonl). Never for a multi-FY CSV."""
    import shutil
    src = manifest_path(csv_path)
    if len(counts) != 1 or not os.path.exists(src):
        return False
    (fy,) = counts
    shutil.copyfile(src, os.path.join(out_dir, f"fiscal_year={fy}", PARTITION_MANIFEST))
    print(f"[build] FY{fy}: page manifest -> {PARTITION_MANIFEST}")
    return True


def checkbook_post(payload: str, timeout: int = 90, max_attempts: int = 6,
                   base_delay: int = 15, label: str = "checkbook"):
    """POST to the CheckbookNYC XML API, retrying the SAME request with escalating
    backoff on transient throttling (403/429/5xx). Retries the identical offset so
    a mid-fiscal-year cooldown never truncates data. Raises after max_attempts.

    Shared by every checkbook_* extractor, so it protects the weekly refresh
    (scripts/oce-refresh.sh) and all ingests. Backoff 15→30→60→120→120s
    (~6 min total) comfortably outlasts an observed cooldown."""
    import time
    import requests
    import xml.etree.ElementTree as ET

    delay = base_delay
    last_exc = None
    resp = None
    for attempt in range(1, max_attempts + 1):
        try:
            resp = requests.post(_CHECKBOOK_API_URL, data=payload, timeout=timeout,
                                 headers={"User-Agent": _CHECKBOOK_UA})
            if resp.status_code in _CHECKBOOK_RETRY_STATUS and attempt < max_attempts:
                print(f"[{label}] HTTP {resp.status_code} (attempt {attempt}/{max_attempts}) "
                      f"— backoff {delay}s")
                time.sleep(delay)
                delay = min(delay * 2, 120)
                continue
            resp.raise_for_status()
            # Throttling also shows up as a 200 with a NON-XML body (an error/slow-down
            # page). Downstream ET.fromstring would then raise and the extractor would
            # break its page loop — SILENTLY TRUNCATING the fiscal year. So validate the
            # body parses and retry a bad one as transient (same as a 403/5xx).
            try:
                ET.fromstring(resp.content)
            except ET.ParseError:
                if attempt < max_attempts:
                    print(f"[{label}] HTTP 200 but non-XML body ({len(resp.content)} bytes) "
                          f"(attempt {attempt}/{max_attempts}) — backoff {delay}s")
                    time.sleep(delay)
                    delay = min(delay * 2, 120)
                    continue
                # exhausted — surface it; the caller treats ParseError as a hard stop
                raise
            _record_page(payload, resp, label)
            return resp
        except requests.exceptions.RequestException as e:
            last_exc = e
            if attempt < max_attempts:
                print(f"[{label}] {type(e).__name__} (attempt {attempt}/{max_attempts}) "
                      f"— backoff {delay}s")
                time.sleep(delay)
                delay = min(delay * 2, 120)
                continue
            raise
    if last_exc:
        raise last_exc
    return resp


# =============================================================================
# One page of a paged Checkbook download, refused rather than truncated
# =============================================================================
# A paged download that stops on a failed page and returns the rows it has
# writes a PARTIAL fiscal year as if it were whole. Every paged extractor reads
# its pages through checkbook_page, which raises on a transport failure, an
# unparseable body or a non-success <status><result>, and writes its CSV inside
# removed_on_failure, so a refused year leaves no CSV for a builder to pick up.
# `python -m extractors.X` then exits non-zero and the refresh script keeps the
# live data (checkbook_spending.SpendingIncomplete is the same rule) — review
# 2026-11-14 M18.

class CheckbookIncomplete(RuntimeError):
    """A page of the download failed: the fiscal year is incomplete, write nothing."""


def checkbook_page(payload: str, label: str, where: str, **kw):
    """POST one page and return its parsed root; raise CheckbookIncomplete on any
    failure instead of letting the caller end the year early."""
    import requests
    import xml.etree.ElementTree as ET
    try:
        resp = checkbook_post(payload, label=label, **kw)
        root = ET.fromstring(resp.content)
    except (requests.exceptions.RequestException, ET.ParseError) as e:
        why = f"[{label}] {where}: {type(e).__name__}: {exc_str(e)}"
        logger.error("[extractors] Checkbook download refused, nothing written: %s", why)
        raise CheckbookIncomplete(why) from e
    result = root.findtext(".//status/result")
    if result is not None and result.strip().lower() != "success":
        msg = " ".join((e.text or "").strip() for e in root.iter() if e.tag in ("description", "message"))
        why = f"[{label}] {where}: Checkbook answered {result.strip()!r}: {msg[:300]}"
        logger.error("[extractors] Checkbook download refused, nothing written: %s", why)
        raise CheckbookIncomplete(why)
    return root


def checkbook_last_page(root, first: int, got: int, page_size: int) -> bool:
    """Was this page (records `first`..`first + got - 1`, 1-based) the year's last?

    A short page is. A FULL page is the last too when Checkbook's own `record_count` (the
    whole match, not the page) says nothing follows it (review 2026-11-20 L33): a year whose
    row count is an exact multiple of the page size used to ask for one page past the end,
    and if Checkbook answers that with `<result>failure</result>` rather than an empty
    success, checkbook_page refuses it and that year could never load. Only the EXACT end
    stops early: a count that is missing, unreadable or smaller than what has arrived is not
    trusted (stopping on a short count would write a partial year as whole), and the paging
    goes on as before. Never on the FIRST page: there a count equal to the page could be the
    page's own count rather than the year's (Checkbook's documentation does not say for every
    type of data), so a year of exactly one full page still asks for a second."""
    if got < page_size:
        return True
    try:
        total = int((root.findtext(".//record_count") or "").strip())
    except ValueError:
        return False
    return first > 1 and total == first - 1 + got


def configure_cli_logging() -> None:
    """`python -m extractors.X`: the one log format (modules/applog), so a refused
    download reads `ERROR [extractors] ...` in the refresh script's log."""
    from modules import applog
    applog.configure()


def removed_on_failure(path: str):
    """Context manager: if the block raises, delete `path` (a half-written CSV) and re-raise."""
    import contextlib

    @contextlib.contextmanager
    def _cm():
        try:
            yield
        except BaseException:
            if os.path.exists(path):
                os.remove(path)
            raise
    return _cm()
