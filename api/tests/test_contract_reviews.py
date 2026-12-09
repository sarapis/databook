"""A person's review of a Renewal Review contract (docs/RENEWAL-REVIEW-RESEARCH-PLAN.md
§4.4, PR 3): what a review must hold, totals that stay private below three people,
nobody seeing others' reviews before submitting their own, a resubmission replacing
the first, and moderation for everyone not trusted with the queue."""
import ast
import importlib.util
import os
import re

import pytest

API = os.path.realpath(os.path.join(os.path.dirname(__file__), ".."))
ROOT = os.path.dirname(API)


def _load(name, *parts):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, *parts))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cv = _load("contractreviews_under_test", "modules", "contractreviews.py")


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


GOOD = {"recommendation": "rebid", "value_for_money": "2", "oss_opportunity": 3, "confidence": "medium",
        "rationale": "Paid every year with no rebid, and an open-source tool covers the use.",
        "evidence_ids": [11, 12], "oss_alternative": "Taiga", "oss_link": "https://govoss.cat/entry/sill-taiga-back",
        "publish": True}


# ── what a review must hold ───────────────────────────────────────────────────

def test_a_complete_review_is_stored_as_given():
    r = cv.validate(GOOD, {11, 12, 13})
    assert r["recommendation"] == "rebid" and r["value_for_money"] == 2 and r["oss_opportunity"] == 3
    assert r["evidence_ids"] == [11, 12] and r["publish"] is True


@pytest.mark.parametrize("change, says", [
    ({"recommendation": "keep-forever"}, "recommendation"),
    ({"value_for_money": 0}, "value for money"),
    ({"oss_opportunity": "six"}, "oss opportunity"),
    ({"confidence": "certain"}, "confident"),
    ({"rationale": "bad"}, "why"),
    ({"evidence_ids": []}, "at least one"),
    ({"oss_link": "javascript:alert(1)"}, "https"),
    ({"oss_link": "http://example.org"}, "https"),
])
def test_an_incomplete_review_is_refused_saying_what_to_fix(change, says):
    with pytest.raises(cv.Invalid) as e:
        cv.validate({**GOOD, **change}, {11, 12})
    assert says in str(e.value)


def test_evidence_must_be_the_persons_own_for_this_contract():
    with pytest.raises(cv.Invalid):
        cv.validate({**GOOD, "evidence_ids": [11, 99]}, {11, 12})


# ── totals ────────────────────────────────────────────────────────────────────

def _r(pid, rec="rebid", v=2, o=3, status="accepted"):
    return {"person_id": pid, "recommendation": rec, "value_for_money": v, "oss_opportunity": o, "status": status}


def test_totals_stay_private_until_three_people_and_count_only_accepted_reviews():
    assert cv.summarize([_r(1), _r(2), _r(2), _r(3, status="pending")]) is None   # two people, not three
    s = cv.summarize([_r(1, v=1), _r(2, v=2, rec="replace"), _r(3, v=4), _r(4, status="rejected", v=5)])
    assert s["reviews"] == 3 and s["value_for_money"]["median"] == 2
    assert s["recommendations"]["rebid"] == 2 and s["recommendations"]["replace"] == 1
    assert s["value_for_money"]["counts"] == [1, 1, 0, 1, 0]


def test_the_threshold_is_the_annotations_one():
    src = _read("api", "modules", "annotate.py")
    assert int(re.search(r"^MIN_RATERS = (\d+)", src, re.M).group(1)) == cv.MIN_RATERS


# ── the router ────────────────────────────────────────────────────────────────

ROUTER = _read("api", "routers", "contract_review.py")


def _fn(name):
    tree = ast.parse(ROUTER)
    node = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == name)
    return ast.get_source_segment(ROUTER, node)


def test_nobody_sees_others_reviews_before_submitting_their_own():
    src = _fn("my_review")
    gate = src.index('if mine and mine[0]["status"] in ("pending", "accepted", "rejected"):')
    assert src.index("FROM contract_review WHERE contract_id = $1 AND status = 'accepted'") > gate
    assert src.index("others = None") < gate


def test_published_reviews_shown_are_accepted_others_credited_only_by_choice():
    src = _fn("my_review")
    assert "r[\"publish\"] and r[\"person_id\"] != person.id" in src
    assert "names.get(r[\"person_id\"], \"a Databook User\")" in src
    assert "if r[\"public_attribution\"]:" in _fn("_credits")


def test_a_review_needs_the_persons_own_evidence_and_replaces_their_last_in_one_statement():
    src = _fn("_submit")                 # shared by the page and MCP (PR 7)
    assert "own = {e[\"id\"] for e in await _evidence(person.id, row[\"contract_id\"])}" in src
    assert "cv.validate(body, own)" in src
    assert "WITH old AS (" in src and "SET status = 'superseded'" in src and "INSERT INTO contract_review" in src


def test_only_the_trusted_reviewers_and_admins_skip_moderation():
    src = ROUTER[ROUTER.index("def _counts_directly"):]
    src = src[:src.index("\n\n\n")]
    assert 'person.may("trusted", cv.QUEUE) or person.may("reviewer", cv.QUEUE)' in src
    assert 'status = "accepted" if _counts_directly(person) else "pending"' in _fn("_submit")


# ── the moderation queue ──────────────────────────────────────────────────────

RQ = _read("api", "modules", "reviewqueue.py")


def _queue():
    i = RQ.index("class ContractReviewQueue(Queue):")
    return RQ[i:RQ.index("\nclass ", i + 10) if "\nclass " in RQ[i + 10:] else RQ.index("REGISTRY = ", i)]


def test_the_queue_is_registered_public_safe_and_shows_the_evidence_inline():
    q = _queue()
    assert 'name = "contract-reviews"' in q and "accepts_public = True" in q and "safe_by_construction = True" in q
    assert re.search(r"ContractReviewQueue\(\)[,)]", RQ), 'registered' 
    assert "JOIN answer_record a ON a.id = e.answer_record_id" in q
    assert 'cv.QUEUE' in ROUTER and 'QUEUE = "contract-reviews"' in _read("api", "modules", "contractreviews.py")


def test_a_replaced_review_is_never_decided():
    q = _queue()
    assert "WHERE id = $1 AND status IN ('pending', 'accepted', 'rejected', 'dismissed') RETURNING id" in q
    assert "raise ValueError" in q[q.index("async def on_decision"):]


# ── the site ──────────────────────────────────────────────────────────────────

def test_existing_reviews_stay_readable_in_the_opportunities_dossier_and_no_page_posts_the_old_form():
    """Opportunities plan step 6: the Workspace's one form is the entry's "Add to this
    entry"; the structured reviews already stored (contract_review) stay readable in the
    renewal entry's dossier, read through its owner's endpoint (OpportunityDossier)."""
    routes = _read("app", "routes", "web.php")
    assert "->name('review.renewals.review')" not in routes, "the old review form's route is back"
    dossier = _read("app", "app", "Custom", "OpportunityDossier.php")
    assert "'/contract-review/' . rawurlencode($cid) . '/review', 'get'" in dossier
    view = _read("app", "resources", "views", "review", "opportunity.blade.php")
    assert "@if ($kind === 'renewal' && $review)" in view and "$review['mine']" in view and "$review['others']" in view
    assert "{!!" not in view
