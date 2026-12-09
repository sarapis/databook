"""The public community review of a contract (docs/RENEWAL-REVIEW-RESEARCH-PLAN.md PR 5):
accepted reviews only, totals from three people, published reviews only by their
author's choice, a signed summary anyone can recompute from the signed reviews it
lists, and an older summary superseded rather than removed."""
import ast
import importlib.util
import json
import os
import re

API = os.path.realpath(os.path.join(os.path.dirname(__file__), ".."))
ROOT = os.path.dirname(API)


def _load(name, *parts):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, *parts))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


tr = _load("typedrecords_summary_test", "modules", "typedrecords.py")


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


def _fn(src, name):
    tree = ast.parse(src)
    node = next(n for n in tree.body if isinstance(n, (ast.AsyncFunctionDef, ast.FunctionDef)) and n.name == name)
    return ast.get_source_segment(src, node)


SUMMARY = {"reviews": 3, "recommendations": {"rebid": 2, "replace": 1}}


# ── the signed summary ────────────────────────────────────────────────────────

def test_the_same_reviews_give_the_same_bytes_whatever_their_order_so_nothing_is_re_signed():
    a = tr.summary_bytes("CT1-1", SUMMARY, ["b" * 64, "a" * 64])
    b = tr.summary_bytes("CT1-1", SUMMARY, ["a" * 64, "b" * 64])
    assert a == b
    data = json.loads(a)
    assert data["reviews"] == ["a" * 64, "b" * 64] and "not proof" in data["note"]
    assert not any(k in data for k in ("created_at", "signed_at", "now"))


def test_the_record_lists_every_review_it_counts_so_it_can_be_recomputed():
    rec = tr.summary_input("CT1-1", ["b" * 64, "a" * 64], "t")
    assert [d["datasetId"] for d in rec["dataSources"]] == ["a" * 64, "b" * 64]


def test_a_summary_name_is_one_host_core_accepts_and_never_shared_by_two_summaries():
    import datetime as dt
    at = dt.datetime(2026, 10, 7, 23, 5)
    name = tr.summary_name("CT1-002-20268802000", at, "abcdef12" + "0" * 56)
    assert name == "review-summary-ct1-002-20268802000-202610072305-abcdef12"
    assert re.fullmatch(r"[A-Za-z0-9._-]+", name)      # host-core paths.ts NAME_SEGMENT
    # the same minute, different totals: different names
    assert tr.summary_name("CT1-002-20268802000", at, "12345678" + "0" * 56) != name
    assert name.startswith(tr.summary_prefix("CT1-002-20268802000"))


def test_a_newer_summary_supersedes_the_older_one():
    node = tr.supersedes_input("o" * 64, "n" * 64, "did:key:z6Mk")
    assert node["type"] == "attestation/supersedes/v1"
    assert node["targetNodeId"] == "o" * 64 and node["successorNodeId"] == "n" * 64


# ── the job ───────────────────────────────────────────────────────────────────

JOB = _read("api", "sign_typed_records.py")


def test_summaries_count_only_accepted_reviews_that_are_already_signed():
    src = _fn(JOB, "run_summaries")
    assert "JOIN typed_record t ON t.kind = 'review' AND t.subject = r.id::text" in src
    assert "WHERE r.status = 'accepted'" in src
    assert "cv.summarize(rs)" in src and "if summary is None:" in src


def test_an_unchanged_summary_is_not_signed_again_and_a_changed_one_supersedes():
    src = _fn(JOB, "run_summaries")
    assert 'prev[0]["content_sha256"] == tr.sha256_hex(data)' in src
    assert 'visibility="public"' in src
    assert "tr.supersedes_input(prev[\"envelope_hash\"], signed[\"envelopeHash\"], signer)" in src


def test_the_host_serves_records_carrying_their_lifecycle_never_the_nodes_as_records():
    assert "kind NOT IN ('supersession', 'withdrawal')" in _fn(JOB, "public_records")
    host = _fn(JOB, "run_host")
    assert "kind IN ('supersession', 'withdrawal')" in host and "target_hash = $1" in host
    assert '"attestations": attest' in _fn(JOB, "build_host")
    m = tr.host_manifest([{"name": "n", "signed": "s", "title": "t", "role": "summary", "attestations": ["a.json"]}], "c")
    assert m["records"][0]["attestations"] == ["a.json"]


def test_a_signed_summary_makes_the_nightly_rebuild_the_host():
    # PR 6: one rebuild when snapshots OR summaries changed (test_typed_signing.py).
    i = JOB.index('if args.what in ("summaries", "nightly"):')
    assert "public_changed = await run_summaries(args.apply) or public_changed" in JOB[i:i + 200]


# ── what the public page reads ────────────────────────────────────────────────

ROUTER = _read("api", "routers", "contract_review.py")


def test_the_public_view_reads_accepted_reviews_only_and_strips_what_is_private():
    src = _fn(ROUTER, "community")
    assert "status = 'accepted'" in src
    assert 'published = [r for r in rows if r["publish"]]' in src
    assert 'k not in ("evidence_ids", "status", "id")' in src
    assert 'names.get(r["person_id"], "a Databook User")' in src


def test_the_public_endpoint_checks_the_id_and_is_not_a_volunteer_endpoint():
    oce = _read("api", "routers", "oce.py")
    i = oce.index('@router.get("/digital-reform/review/{contract_id}/community")')
    fn = oce[i:oce.index("\n\n\n", i)]
    assert fn.index("_REVIEW_CONTRACT_ID.fullmatch") < fn.index("contract_review.community(cid)")
    assert "async def community" in ROUTER and '@router.get("/{contract_id}/community"' not in ROUTER


def test_the_public_page_shows_it_with_its_note_and_links_reviewing_only_for_the_signed_in():
    ctrl = _read("app", "app", "Http", "Controllers", "ProcurementController.php")
    fn = ctrl[ctrl.index("public function contractProfile"):]
    assert "'community' => $community," in fn
    view = _read("app", "resources", "views", "procurement", "partials", "community-review.blade.php")
    assert "Agreement among reviewers is not proof" in view
    assert "RenewalQueue::contractHref($contractId)" in view and "{!!" not in view
    assert "ceiling" not in view.lower()
    helper = _read("app", "app", "Custom", "RenewalQueue.php")
    fn = helper[helper.index("function contractHref"):]
    assert "if (!self::available()" in fn[:300]
    assert "@include('procurement.partials.community-review'" in _read(
        "app", "resources", "views", "procurement", "contract_profile.blade.php")
