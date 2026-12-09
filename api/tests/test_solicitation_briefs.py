"""Briefs on upcoming technology solicitations (owner, 2026-10-08: Workspace only;
docs/UPCOMING-SOLICITATIONS-PLAN.md PR 2). The module loaded by path, the model and
the database stubbed; the real grounding check."""
import asyncio
import importlib.util
import json
import os
import sys
from types import SimpleNamespace

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, rel))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


sb = _load("solicitationbriefs_for_tests", "modules/solicitationbriefs.py")
grounding = _load("grounding_for_briefs", "modules/grounding.py")

SOL = {"epin": "83627Y0157", "name": "83627Y0157-SAP Secure Enterprise Maintenance and Support Licenses",
       "agency": "DEPARTMENT OF FINANCE", "status": "Released", "release_date": "2026-09-25",
       "due_date": "2026-10-09", "commodity": "Maintenance - Software", "industry": "Goods - IT Related",
       "method": "Small Purchase", "function_category": "ERP/financials", "license_product": "SAP"}


def test_the_name_loses_its_epin_and_its_filler_words():
    assert sb.name_tokens(SOL["name"]) == ["sap", "secure", "enterprise"]
    assert sb.name_tokens("84127Y0890-Laptops") == ["laptops"]
    assert sb.name_tokens("Maintenance and Support Services Renewal") == [], 'filler alone matches nothing'


def test_candidates_say_what_they_matched_on_and_the_product_ranks_first():
    rows = [
        {"contract_id": "CT1-836-1", "contract_title": "Enterprise printing", "vendor_name": "X", "agency": "DOF",
         "start_date": "01/01/2020", "end_date": "12/31/2025", "status": "Registered", "value": 1000, "license_product": ""},
        {"contract_id": "CT1-836-2", "contract_title": "SAP maintenance", "vendor_name": "SAP AMERICA", "agency": "DOF",
         "start_date": "07/01/2021", "end_date": "06/30/2026", "status": "Registered", "value": 2_500_000,
         "license_product": "SAP ERP"},
        {"contract_id": "CT1-836-3", "contract_title": "Office chairs", "vendor_name": "Y", "agency": "DOF",
         "start_date": "", "end_date": "", "status": "", "value": None, "license_product": ""},
    ]
    out = sb.rank_candidates(rows, ["sap", "secure", "enterprise"], "SAP")
    assert [c["contract_id"] for c in out] == ["CT1-836-2", "CT1-836-1"], 'a row sharing nothing is dropped'
    assert out[0]["matched_on"] == ["licence product SAP", '"sap"'] and out[1]["matched_on"] == ['"enterprise"']
    assert out[0]["value"] == 2_500_000.0


def test_a_contract_sharing_one_weak_word_is_dropped_when_better_ones_share_several():
    """Measured on prod: SAP Secure Enterprise also matched Puppet Enterprise renewals."""
    def c(cid, title, product=""):
        return {"contract_id": cid, "contract_title": title, "vendor_name": "V", "agency": "DOF",
                "start_date": "", "end_date": "12/30/2026", "status": "", "value": 1, "license_product": product}
    rows = [c("A", "SAP Secure Enterprise Maintenance", "SAP Secure Enterprise"),
            c("B", "SAP Secure Enterprise Renewal", "SAP"), c("C", "Puppet Enterprise Renewal", "Puppet Enterprise")]
    assert [x["contract_id"] for x in sb.rank_candidates(rows, ["sap", "secure", "enterprise"], "SAP")] == ["A", "B"]
    # with nothing better, a single shared word still counts
    assert [x["contract_id"] for x in sb.rank_candidates([c("C", "Puppet Enterprise Renewal")], ["enterprise"], "")] == ["C"]


def test_the_candidate_query_is_one_row_per_contract_at_the_same_agency():
    sql = sb.candidates_sql("SELECT * FROM contracts WHERE agency = $1", "v")
    assert "c.contract_id IS NOT NULL" in sql and "c.contract_title ~* $2" in sql
    assert "e.license_product ILIKE '%' || $3 || '%'" in sql and "LIMIT 200" in sql


class _Client:
    def __init__(self, raw=None, exc=None):
        self.raw, self.exc, self.seen = raw, exc, []

        async def gen(model, contents, config):
            self.seen.append((model, contents, config))
            if self.exc:
                raise self.exc
            return SimpleNamespace(text=json.dumps(self.raw))
        self.aio = SimpleNamespace(models=SimpleNamespace(generate_content=gen))


CTX = {"notices": [{"date": "2026-09-25", "type": "Intent to Award", "title": "SAP maintenance"}],
       "contracts": [{"contract_id": "CT1-836-2", "contract_title": "SAP maintenance", "vendor_name": "SAP AMERICA",
                      "start_date": "07/01/2021", "end_date": "06/30/2026", "status": "Registered",
                      "value": 2500000.0, "matched_on": ["licence product SAP"]}],
       "family": {"family": "SAP", "slug": "sap", "contracts": 41}}


def test_a_figure_not_in_the_facts_is_removed_and_the_rest_kept():
    c = _Client({"summary": "Finance is renewing SAP support. It possibly replaces a $2,500,000 contract. "
                            "SAP costs the City $9,000,000 a year.",
                 "checks": ["Confirm CT1-836-2 is the contract being renewed."],
                 "questions": ["Why is this a small purchase?"]})
    d = asyncio.run(sb.draft(SOL, CTX, grounding.ground, client=c))
    assert "$9,000,000" not in d["summary"] and "$2,500,000" in d["summary"]
    assert len(d["removed"]) == 1 and "$9,000,000" in d["removed"][0]
    assert d["checks"] == ["Confirm CT1-836-2 is the contract being renewed."]
    model, contents, config = c.seen[0]
    assert model == "gemini-3.1-flash-lite" and "Possible current contract CT1-836-2" in contents
    assert "Licence family: SAP (41 City contracts carry it)" in contents


def test_a_failed_or_empty_draft_raises_so_nothing_is_cached():
    for client in (_Client(exc=RuntimeError("quota")), _Client({"summary": "", "checks": [], "questions": []})):
        try:
            asyncio.run(sb.draft(SOL, CTX, grounding.ground, client=client))
        except Exception:
            continue
        raise AssertionError("a failure must raise, never return something to cache")


def test_the_draft_is_remade_only_when_the_facts_change():
    h = sb.input_hash(SOL, CTX)
    assert sb.input_hash(dict(SOL), dict(CTX)) == h
    assert sb.input_hash(SOL, {**CTX, "notices": []}) != h, 'a new notice is new facts'


ROUTER = open(os.path.join(API, "routers", "solicitation_briefs.py"), encoding="utf-8").read()


def test_the_briefs_sit_behind_a_person_and_the_draft_behind_a_volunteer():
    assert 'APIRouter(prefix="/solicitation-briefs"' in ROUTER, 'never /oce (edge-cached) or /review (the queues)'
    for fn in ("async def list_briefs", "async def get_brief"):
        body = ROUTER[ROUTER.index(fn):]
        assert 'await _person(request, "person")' in body[:300], fn
    body = ROUTER[ROUTER.index("async def make_draft"):]
    assert 'await _person(request, "volunteer")' in body[:300], 'the model call costs money: a volunteer'
    assert "if person is None:" in ROUTER and "status_code=403" in ROUTER


def test_a_failed_draft_is_not_cached_and_one_draft_is_made_at_a_time():
    body = ROUTER[ROUTER.index("async def make_draft"):]
    fail = body[body.index("except Exception"):body.index("removed = d.pop")]
    assert "INSERT" not in fail and '"unavailable": True' in fail
    assert "async with lock:" in body and "hit = await _cached(epin, sha)" in body, \
        'a second request waits for the first and reads its draft, never pays twice'
    assert "ON CONFLICT (epin, input_sha256) DO NOTHING" in body


# ── research: evidence (PR 3a) ──────────────────────────────────────────────

def test_a_question_keeps_its_id_across_a_redraft():
    d1 = {"summary": "s", "checks": ["Confirm the contract."], "questions": ["Why a small purchase?"]}
    d2 = {"summary": "other", "checks": ["Something new.", "Confirm the contract."], "questions": []}
    q1, q2 = sb.questions(d1), sb.questions(d2)
    assert [q["kind"] for q in q1] == ["check", "question"]
    assert q1[0]["id"] == q2[1]["id"] and q1[0]["id"].startswith("s-"), 'evidence outlives a redraft'


class _PG:
    """The router's database: an answer record, a draft, and what was inserted."""
    def __init__(self, own=True):
        self.own, self.inserted = own, []

    async def select_safe(self, sql, params=None):
        if "FROM answer_record WHERE id = $1 AND person_id = $2" in sql:
            return [{"id": params[0]}] if self.own else []
        if "SELECT draft FROM solicitation_brief" in sql:
            return [{"draft": {"summary": "s", "checks": ["Confirm the contract."], "questions": []}}]
        if "FROM solicitation_evidence e" in sql:
            return []
        return []

    async def execute(self, sql, params=None):
        if "INSERT INTO solicitation_evidence" in sql:
            self.inserted.append(params)


def _router(monkeypatch, pg, role_ok=True):
    import pytest
    from fastapi import HTTPException
    pytest.importorskip("fastapi")
    r = _load("solicitation_briefs_router_for_tests", "routers/solicitation_briefs.py")
    monkeypatch.setattr(r, "sb", sb)
    monkeypatch.setattr(r, "PostgresModelAsync", pg)
    monkeypatch.setattr(r, "_ensured", True)
    seen = []

    async def gate(request, role, scope=None):
        seen.append(role)
        if not role_ok:
            raise HTTPException(status_code=403, detail="no")
        return {"email": "svc"}, SimpleNamespace(id=7, may=lambda role, scope=None, project=None: True)
    monkeypatch.setattr(r, "gate", gate)
    import routers.answers as answers
    monkeypatch.setattr(answers, "_ensured", True)
    return r, seen


def _call(c):
    from fastapi import HTTPException
    try:
        return asyncio.run(c)
    except HTTPException as e:
        return e


def test_evidence_is_saved_only_for_the_persons_own_answer_and_a_drafted_question(monkeypatch):
    qid = sb.question_id("Confirm the contract.")
    pg = _PG()
    r, seen = _router(monkeypatch, pg)
    out = _call(r.save_evidence(r.EvidenceIn(record_id=5, question_id=qid), None, "83627Y0157"))
    assert out == {"evidence": []} and seen == ["person"], "a signed-in person, then Digital Services membership (_person)"
    assert pg.inserted == [[7, "83627Y0157", qid, "Confirm the contract.", 5]]
    assert _call(r.save_evidence(r.EvidenceIn(record_id=5, question_id="s-" + "0" * 12), None, "83627Y0157")).status_code == 404
    r, _ = _router(monkeypatch, _PG(own=False))
    assert _call(r.save_evidence(r.EvidenceIn(record_id=5, question_id=qid), None, "83627Y0157")).status_code == 404, \
        "someone else's answer reads like a missing one"


def test_every_evidence_route_needs_a_volunteer():
    for fn in ("async def list_evidence", "async def save_evidence", "async def remove_evidence"):
        body = ROUTER_NOW()[ROUTER_NOW().index(fn):]
        assert 'await _person(request, "volunteer")' in body[:400], fn


def ROUTER_NOW():
    return open(os.path.join(API, "routers", "solicitation_briefs.py"), encoding="utf-8").read()
