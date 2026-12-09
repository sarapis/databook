"""Every extractor load records its fetch (2026-10-05).

The scheduler's extractor path recorded provenance only for PASSPort; the generic
branch (the Parks capital tracker today) loaded daily with no record. And the Parks
importer decoded its feed with resp.text() before anything could hash it, then put
the FEED NAME under result["source"], the key provenance.record reads.
"""
import os

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def test_the_generic_extractor_branch_records_provenance():
    src = open(os.path.join(API, "data_scheduler.py"), encoding="utf-8").read()
    body = src[src.index("async def process_extractor_dataset("):src.index("async def _after_extractor_load(")]
    generic = body[body.index("# For extractor datasets, download from their S3 location"):]
    assert "await provenance.record(conn, table_name, result)" in generic
    assert generic.index("provenance.record") < generic.index("_after_extractor_load(")


def test_the_parks_feed_is_hashed_before_decoding_and_reported_as_the_fetch():
    src = open(os.path.join(API, "extractors", "parks_capital_tracker.py"), encoding="utf-8").read()
    fetch = src[src.index("async def fetch("):src.index("async def _digest(")]
    assert "resp.text()" not in fetch and fetch.count("raw = await resp.read()") == 2
    assert fetch.count("await _digest(raw,") == 2
    assert '"source": fetched, "feed": source' in src
    assert "rawarchive.archive_async(" in src and "rawarchive.archive(" not in src
