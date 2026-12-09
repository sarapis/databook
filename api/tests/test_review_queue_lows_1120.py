"""Review queue lows from Alix's review of 2026-11-20 (L23, L24). Each test EXECUTES the
code (the real collect(), _in_text(), NychaVendorQueue, ContractReviewQueue._ensure)."""
import asyncio
import importlib.util
import logging
import os
import sys
import types
from types import SimpleNamespace

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
SRC = os.path.join(ROOT, 'export_review_decisions.py')
MOD = os.path.join(ROOT, 'modules', 'reviewqueue.py')

SEED = ('# the NYCHA seed\nnycha_vendor_name,passport_supplier_id,note\n'
        'MOVED CORP,1702378,reviewed\nSAME CORP,1702378,reviewed\nNO CORP,-,reviewed\n'
        'OLD CORP,1702378,reviewed\n')


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class _Gone:
    """The NYCHA queue after a rebuild applied the seed: no decided item is listed."""
    name = "nycha-vendors"

    def __init__(self, real):
        self.real = real

    async def fetch(self, conn, limit=50):
        return []

    def seed_path_for(self, verb, item_id=None):
        return self.real.seed_path_for(verb, item_id)

    def in_seed(self, item_id, verb, rows, want=None):
        return self.real.in_seed(item_id, verb, rows, want)

    def landed_rows(self, item_id, verb, seen):
        return self.real.landed_rows(item_id, verb, seen)


def _rows(text):
    import csv
    return [r for r in csv.reader(text.splitlines()) if r and not r[0].startswith('#')]


def test_a_landed_yes_counts_only_when_the_seed_names_the_supplier_its_decider_saw():
    """⚠ review 2026-11-20 L23. A YES decided on supplier 9999999 whose item is gone was
    marked LANDED because the seed held a YES row for the key (on 1702378): key and kind of
    answer, never the supplier. Now it is an orphan (reported, never marked); a YES on the
    supplier the seed names still lands, as do a NO and an unbound (pre-11-14) YES."""
    mod = _load(SRC, '_export_l23')
    rq = _load(MOD, '_rq_l23')
    decided = {
        "MOVED CORP": (rq.ACCEPT, "sig-a", "9999999"),   # the seed names another supplier
        "SAME CORP": (rq.ACCEPT, "sig-b", "1702378"),
        "NO CORP": (rq.REJECT, "sig-c", "5555555"),
        "OLD CORP": (rq.ACCEPT, "", None),               # recorded before 2026-11-14
    }

    async def decisions_for(conn, name):
        return {k: {"verb": v, "value": None, "note": "", "actor": "person:1", "exported": False,
                    "decided_at": "2026-11-20T00:00:00", "proposal_sig": sig, "seen": seen}
                for k, (v, sig, seen) in decided.items()}

    async def links_for(conn, name):
        return {}

    mod.rq = SimpleNamespace(
        REGISTRY={"nycha-vendors": _Gone(rq.NychaVendorQueue())}, decisions_for=decisions_for,
        links_for=links_for, Decision=rq.Decision, source_clauses=rq.source_clauses,
        seen_text=rq.seen_text, ACCEPT=rq.ACCEPT, _seed_rows_of=lambda rel: _rows(SEED),
        _can_tell=rq._can_tell)
    q, pending, skipped, orphans, landed = asyncio.run(mod.collect(None, "nycha-vendors"))
    assert orphans == ["MOVED CORP"], orphans
    assert sorted(p["item_id"] for p in landed) == ["NO CORP", "OLD CORP", "SAME CORP"]

    # The daily sync's mark check reads the same rows: the moved YES is never "in main".
    moved = {"item_id": "MOVED CORP", "verb": rq.ACCEPT, "rows": [],
             "want": rq.NychaVendorQueue().landed_rows("MOVED CORP", rq.ACCEPT, "9999999")}
    assert mod._in_text(q, moved, SEED) is False
    same = next(p for p in landed if p["item_id"] == "SAME CORP")
    assert mod._in_text(q, same, SEED) is True


def test_the_merged_queue_builds_its_sources_landed_rows():
    rq = _load(MOD, '_rq_l23_merged')
    q = rq.OrgMatchingQueue()
    assert q.landed_rows("nycha-vendors:X CORP", rq.ACCEPT, 123) == [["X CORP", "123", ""]]
    assert q.landed_rows("nycha-vendors:X CORP", rq.REJECT, None) == [["X CORP", "-", ""]]
    assert q.landed_rows("nycha-vendors:X CORP", rq.ACCEPT, None) is None
    assert q.landed_rows("no-such-source:X", rq.ACCEPT, 1) is None


# ── L24 ──────────────────────────────────────────────────────────────────────

class _Conn:
    async def execute(self, *a):
        return None

    async def fetch(self, *a):
        return []


def test_two_live_reviews_log_one_error_per_change_not_one_per_sidebar_render(monkeypatch, caplog):
    """⚠ review 2026-11-20 L24. ContractReviewQueue._ensure runs on every fetch (every
    sidebar render) and logged an ERROR (a Sentry event) each time while a person held two
    live reviews. Now: one ERROR when the set of pairs changes, a debug line otherwise."""
    rq = _load(MOD, '_rq_l24')
    dupes = [[(7, "CT1-1")]]

    async def ensure_one_live(fetch, execute):
        return dupes[0]
    monkeypatch.setitem(sys.modules, "contractreviews",
                        types.SimpleNamespace(DDL="", ensure_one_live=ensure_one_live))
    monkeypatch.setitem(sys.modules, "reviewresearch", types.SimpleNamespace(DDL=""))
    q = rq.ContractReviewQueue()
    caplog.set_level(logging.DEBUG, logger=rq.logger.name)

    def errors():
        return [r for r in caplog.records if r.levelno >= logging.ERROR]
    for _ in range(5):
        asyncio.run(q._ensure(_Conn()))
    assert len(errors()) == 1, 'five renders, one event'
    dupes[0] = [(7, "CT1-1"), (8, "CT1-2")]
    asyncio.run(q._ensure(_Conn()))
    assert len(errors()) == 2, 'a new pair is a new event'
    dupes[0] = []
    asyncio.run(q._ensure(_Conn()))
    dupes[0] = [(7, "CT1-1")]
    asyncio.run(q._ensure(_Conn()))
    assert len(errors()) == 3, 'cleared, then back: reported again'
