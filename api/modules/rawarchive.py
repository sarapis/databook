"""The raw-file archive: the City's bytes, kept long enough to be pinned by an answer.

Provenance (modules/provenance) records the HASH of every City file as fetched;
the bytes are thrown away after loading. An agent answer that cites a table days
later can only be re-checked against the City's file if that file still exists,
and the City replaces many of its files (CROL daily). So every fetched file is
also put here, compressed, keyed by the same SHA-256, in a rolling BUFFER that a
bucket lifecycle rule expires after N days; an answer that cites a table PINS its
current file (copy out of the buffer; not built yet: it comes with the agent's
answer records). Owner decision 2026-10-03: buffer + pin, not keep-everything.

    s3://<bucket>/<prefix>/<sha[:2]>/<sha256>.gz     gzip of the exact bytes fetched

⚠ OFF until configured: every function is a no-op while RAW_ARCHIVE_S3_URI is
unset, so the code ships before the bucket exists (same pattern as HC_URL_*).
⚠ Best-effort: an archive failure never fails a load. It logs at ERROR, because a
missing file is evidence that is gone for good once the City replaces it.
⚠ The object is re-PUT on every fetch, even when it already exists: that resets
its age, so a file the City still serves never expires out of the buffer.
"""
from __future__ import annotations

import gzip
import logging
import os

from modules.errfmt import exc_str

logger = logging.getLogger(__name__)

ENV_URI = "RAW_ARCHIVE_S3_URI"          # s3://<bucket>/<prefix>
ENV_ENDPOINT = "RAW_ARCHIVE_S3_ENDPOINT"  # https://<account>.r2.cloudflarestorage.com
ENV_KEY = "RAW_ARCHIVE_AWS_ACCESS_KEY_ID"
ENV_SECRET = "RAW_ARCHIVE_AWS_SECRET_ACCESS_KEY"
ENV_VARS = (ENV_URI, ENV_ENDPOINT, ENV_KEY, ENV_SECRET)
# Pinned copies live beside the buffer in the same bucket. The bucket's expiry
# rule is scoped to the prefix "buffer" (owner, 2026-10-03), so nothing under
# PIN_PREFIX expires; it must never itself start with "buffer".
PIN_PREFIX = "pinned"

_client = None
_pool = None


def _executor():
    """Archive uploads and copies run on a pool of their OWN: the event loop's default
    executor is what asyncpg uses for DNS, and a 100 MB upload there can stall every
    database connection (the duckpool rule, test_duckpool.py, for the same reason)."""
    global _pool
    if _pool is None:
        from concurrent.futures import ThreadPoolExecutor
        _pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="rawarchive")
    return _pool


async def archive_async(body: bytes, sha256: str, **meta):
    import asyncio
    import functools
    return await asyncio.get_running_loop().run_in_executor(
        _executor(), functools.partial(archive, body, sha256, **meta))


async def pin_async(sha256: str):
    import asyncio
    return await asyncio.get_running_loop().run_in_executor(_executor(), pin, sha256)


def configured() -> bool:
    return bool(os.environ.get(ENV_URI))


def split_uri(uri: str):
    """'s3://bucket/some/prefix' -> ('bucket', 'some/prefix')."""
    if not uri.startswith("s3://"):
        raise ValueError(f"{ENV_URI} must be s3://bucket/prefix")
    bucket, _, prefix = uri[5:].partition("/")
    if not bucket:
        raise ValueError(f"{ENV_URI} has no bucket")
    return bucket, prefix.strip("/")


def key_for(prefix: str, sha256: str) -> str:
    if len(sha256) != 64 or any(c not in "0123456789abcdef" for c in sha256):
        raise ValueError("not a lowercase sha256")
    return f"{prefix + '/' if prefix else ''}{sha256[:2]}/{sha256}.gz"


def _ascii(v) -> str:
    """S3 metadata travels in headers: ASCII only, bounded."""
    return str(v).encode("ascii", "replace").decode("ascii")[:1024]


def _s3():
    global _client
    if _client is None:
        import boto3
        from botocore.config import Config
        _client = boto3.client(
            "s3", endpoint_url=os.environ.get(ENV_ENDPOINT) or None,
            aws_access_key_id=os.environ.get(ENV_KEY), aws_secret_access_key=os.environ.get(ENV_SECRET),
            region_name="auto",
            # R2 rejects boto3's default extra checksums (same as the backup job).
            config=Config(request_checksum_calculation="when_required",
                          response_checksum_validation="when_required"))
    return _client


def archive(body: bytes, sha256: str, **meta) -> str | None:
    """Put `body` (the exact bytes fetched; `sha256` is their hash) in the buffer.
    Returns the object key, or None when not configured or on failure."""
    if not configured():
        return None
    try:
        bucket, prefix = split_uri(os.environ[ENV_URI])
        key = key_for(prefix, sha256)
        _s3().put_object(Bucket=bucket, Key=key, Body=gzip.compress(body, compresslevel=6),
                         ContentType="application/gzip",
                         Metadata={k: _ascii(v) for k, v in meta.items() if v is not None})
        return key
    except Exception as e:  # noqa: BLE001 - a load never fails on its evidence
        logger.error("raw archive: %s not stored (%s): %s", sha256[:12], meta.get("source_url", ""), exc_str(e))
        return None


def pin(sha256: str) -> tuple[str, str | None]:
    """Copy the buffered file `sha256` to the pinned prefix, where it never expires.
    Returns (status, pinned key): 'pinned', 'already-pinned', 'not-in-buffer' (the
    file was fetched before the archive existed, or has expired), 'archive-off',
    or 'error'. Copy happens inside the bucket; nothing is downloaded."""
    if not configured():
        return "archive-off", None
    try:
        bucket, prefix = split_uri(os.environ[ENV_URI])
        src, dst = key_for(prefix, sha256), key_for(PIN_PREFIX, sha256)
        s3 = _s3()
        try:
            s3.head_object(Bucket=bucket, Key=dst)
            return "already-pinned", dst
        except Exception as e:  # noqa: BLE001 - 404 is the normal case
            if "404" not in str(e) and "Not Found" not in str(e) and "NoSuchKey" not in str(e):
                raise
        try:
            s3.copy_object(Bucket=bucket, Key=dst, CopySource={"Bucket": bucket, "Key": src})
        except Exception as e:  # noqa: BLE001
            if "NoSuchKey" in str(e) or "404" in str(e) or "Not Found" in str(e):
                return "not-in-buffer", None
            raise
        return "pinned", dst
    except Exception as e:  # noqa: BLE001
        logger.error("raw archive: pin %s failed: %s", sha256[:12], exc_str(e))
        return "error", None


def read(sha256: str) -> bytes | None:
    """The archived bytes for `sha256` (pinned copy first, then the buffer),
    gunzipped; None when off, absent or on failure. Used to list a manifest's pages."""
    if not configured():
        return None
    bucket, prefix = split_uri(os.environ[ENV_URI])
    for key in (key_for(PIN_PREFIX, sha256), key_for(prefix, sha256)):
        try:
            return gzip.decompress(_s3().get_object(Bucket=bucket, Key=key)["Body"].read())
        except Exception as e:  # noqa: BLE001 - absent under this key: try the next
            if not any(t in str(e) for t in ("NoSuchKey", "404", "Not Found")):
                logger.error("raw archive: read %s failed: %s", sha256[:12], exc_str(e))
                return None
    return None


async def read_async(sha256: str) -> bytes | None:
    import asyncio
    return await asyncio.get_running_loop().run_in_executor(_executor(), read, sha256)


def presign_pinned(sha256: str, expires: int = 600) -> str | None:
    """A short-lived download link for a PINNED file (never the buffer: only what
    an answer cited is served). None when the archive is off or the key is bad."""
    if not configured():
        return None
    try:
        bucket, _ = split_uri(os.environ[ENV_URI])
        return _s3().generate_presigned_url(
            "get_object", Params={"Bucket": bucket, "Key": key_for(PIN_PREFIX, sha256)}, ExpiresIn=expires)
    except Exception as e:  # noqa: BLE001
        logger.error("raw archive: presign %s failed: %s", sha256[:12], exc_str(e))
        return None
