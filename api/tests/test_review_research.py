"""Research on one Renewal Review contract (docs/RENEWAL-REVIEW-RESEARCH-PLAN.md, PR 2):
AI-suggested questions made once per version of the facts and checked before they
show, evidence a person saves from Ask Databook, and evidence surviving "forget my
Ask history"."""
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


rr = _load("reviewresearch_under_test", "modules", "reviewresearch.py")


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


EXISTING = ["What do other City agencies pay for Monday.com, and how does that compare with the vendor's published prices?"]


def _raw(*items):
    return json.dumps({"questions": [{"group": g, "text": t} for g, t in items]})


# ── what the model returns, checked ───────────────────────────────────────────

def test_good_suggestions_become_ai_questions_with_stable_ids():
    out = rr.clean(_raw(("renewal", "Did the agency document why a small purchase was used again?"),
                        ("alternatives", "Does another agency already license a work-management tool OCS could share?")),
                   EXISTING)
    assert [q["id"] for q in out] == ["ai-1", "ai-2"]
    assert all(q["source"] == "ai" for q in out)


def test_a_suggestion_stating_a_figure_is_dropped():
    out = rr.clean(_raw(("value", "Why did the price rise by $71,342 in one year?"),
                        ("value", "Is 100% of the committed amount already paid?")), EXISTING)
    assert out == []


def test_a_suggestion_calling_a_limit_a_ceiling_or_carrying_a_link_is_dropped():
    out = rr.clean(_raw(("value", "Is the ceiling on this master agreement too high for its use?"),
                        ("alternatives", "Is https://example.org a viable replacement for this tool?")), EXISTING)
    assert out == []


def test_a_repeat_of_an_existing_question_is_dropped_even_reworded_in_case_and_punctuation():
    out = rr.clean(_raw(("value", EXISTING[0].upper().replace(",", ""))), EXISTING)
    assert out == []


def test_not_a_question_or_a_bad_group_is_dropped_and_at_most_three_are_kept():
    out = rr.clean(_raw(("value", "This contract should be rebid."), ("other", "Who approved the renewal of this?"),
                        *[("renewal", f"Was option number {n} considered by the agency before renewing?")
                          for n in ("one", "two", "three", "four")]), [])
    assert [q["text"] for q in out] == [f"Was option number {n} considered by the agency before renewing?"
                                       for n in ("one", "two", "three")]


def test_a_limit_is_spoken_of_only_for_a_master_agreement():
    # Measured 2026-10-07: on an ordinary committed contract the model asked about
    # "the increase in the registered amount".
    q = ("value", "Were amendments filed to explain the increase in the registered amount?")
    assert rr.clean(_raw(q), []) == []
    assert [x["text"] for x in rr.clean(_raw(q), [], master=True)] == [q[1]]
    router = _read("api", "routers", "contract_review.py")
    assert 'master=(row.get("amount_kind") == "ceiling")' in router


def test_unparseable_output_is_no_questions_not_an_error():
    assert rr.clean("not json", EXISTING) == [] and rr.clean(None, EXISTING) == []


def test_the_model_never_reads_the_word_ceiling_about_a_master_agreement():
    row = {"contract_title": "X", "amount_kind": "ceiling", "flags": [], "successor": None}
    assert "ceiling" not in json.dumps(rr.facts(row)).lower()
    assert "never a ceiling" in rr.INSTRUCTION and "never call it a limit" in rr.INSTRUCTION


def test_the_prompt_carries_the_existing_questions_so_it_does_not_repeat_them():
    assert EXISTING[0] in rr.prompt({"flags": []}, EXISTING)


# ── the router ────────────────────────────────────────────────────────────────

ROUTER = _read("api", "routers", "contract_review.py")


def _endpoint_nodes():
    tree = ast.parse(ROUTER)
    for node in tree.body:
        if isinstance(node, ast.AsyncFunctionDef) and any(
                isinstance(d, ast.Call) and getattr(d.func, "attr", "") in ("get", "post") for d in node.decorator_list):
            yield node


def _endpoints():
    for node in _endpoint_nodes():
        yield node.name, ast.get_source_segment(ROUTER, node)


def test_every_endpoint_needs_a_signed_in_volunteer_first():
    """A page endpoint checks the signed-in volunteer; an MCP one (PR 7) checks the MCP
    server's key, the person's active personal key and their volunteer grant. First."""
    names = []
    for node in _endpoint_nodes():
        names.append(node.name)
        body = [n for n in node.body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))]
        first = ast.get_source_segment(ROUTER, body[0])
        gate = "await _mcp_person(x_mcp_record_key, call)" if node.name.startswith("mcp_") else "await _reviewer(request)"
        assert gate in first, f"{node.name} must check the person first, not: {first}"
    assert len(names) == 10, names    # PR 2's five, PR 3's two, PR 7's three MCP ones
    mcp = ROUTER[ROUTER.index("async def _mcp_person"):]
    mcp = mcp[:mcp.index("\n\n\n")]
    assert "apikey.ok(key_header" in mcp and "revoked_at IS NULL" in mcp and 'person.may("member", project=PROJECT)' in mcp
    # Renewal reviews are Digital Services' task: its Members (docs/ACCESS-MODEL-PLAN.md §4.2).
    assert 'person.may("member", project=PROJECT)' in ROUTER[ROUTER.index("async def _reviewer"):]
    assert 'PROJECT = "digital-services"' in ROUTER


def test_the_router_is_not_under_the_review_queues_prefix_or_the_edge_cached_one():
    prefix = re.search(r'APIRouter\(prefix="([^"]+)"', ROUTER).group(1)
    assert prefix == "/contract-review"


def _core(name):
    node = next(n for n in ast.parse(ROUTER).body if isinstance(n, ast.AsyncFunctionDef) and n.name == name)
    return ast.get_source_segment(ROUTER, node)


def test_the_model_is_called_only_on_a_cache_miss_keyed_by_the_signed_bytes():
    src = _core("_ai_questions_for")      # shared by the page and MCP (PR 7)
    assert "typedrecords.snapshot_bytes(row)" in src
    assert src.index("FROM review_question_ai") < src.index("await _generate(")
    assert "if cached:" in src and "return" in src[src.index("if cached:"):src.index("await _generate(")]


def test_a_failed_model_call_caches_nothing():
    src = _core("_ai_questions_for")
    failure = src[src.index("except Exception"):src.index("INSERT INTO review_question_ai")]
    assert "return" in failure, "a failure must return before the INSERT"


def test_only_ones_own_answer_can_be_saved_as_evidence():
    src = _core("_save_evidence")
    assert "WHERE id = $1 AND person_id = $2" in src


def test_main_registers_the_router():
    main = _read("api", "main.py")
    assert "app.include_router(contract_review_router)" in main


# ── forgetting ────────────────────────────────────────────────────────────────

ASK = _read("api", "routers", "ask.py")


def _forget():
    i = ASK.index("async def forget_person")
    return ASK[i:ASK.index("\n\n\n", i)]


def test_clearing_ask_history_keeps_answers_saved_as_evidence():
    f = _forget()
    assert "FROM review_evidence WHERE person_id = $1 AND removed_at IS NULL" in f
    # ...and the answers saved for solicitation research (2026-10-08) alike
    assert "FROM solicitation_evidence WHERE person_id = $1 AND removed_at IS NULL" in f
    # both the delete and the unlink skip them, or the reviewer could not read their own evidence
    assert f.count("NOT (id = ANY($2::bigint[]))") == 2


def test_deleting_an_account_deletes_the_evidence_first():
    f = _forget()
    assert "if account:" in f
    branch = f[f.index("if account:"):f.index("else:", f.index("if account:"))]
    assert "DELETE FROM review_evidence WHERE person_id = $1" in branch
    assert "DELETE FROM solicitation_evidence WHERE person_id = $1" in branch
    assert f.index("DELETE FROM review_evidence") < f.index("DELETE FROM answer_record")
    assert f.index("DELETE FROM solicitation_evidence") < f.index("DELETE FROM answer_record")


def test_the_account_page_says_evidence_is_kept():
    assert "saved as evidence for a contract review" in _read("app", "resources", "views", "my", "account.blade.php")


# ── the site ──────────────────────────────────────────────────────────────────

def test_the_post_routes_are_signed_in_only():
    routes = _read("app", "routes", "web.php")
    for name in ("review.renewals.evidence", "review.renewals.evidence.remove", "review.renewals.feedback"):
        i = routes.index(f"->name('{name}')")
        assert routes[i:routes.index(";", i)].endswith("->middleware('workspace:person')"), name


def test_the_chat_builds_the_review_buttons_from_text_only():
    js = _read("app", "public", "js", "ask.js")
    i = js.index("function reviewActions(")
    body = js[i:js.index("\n    }\n", i)]
    assert "innerHTML" not in body
    assert "'X-CSRF-TOKEN': window.DB_ASK_CSRF" in body
