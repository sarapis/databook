"""Every review queue declares what KIND of task it is (owner, 2026-10-02).

The workspace sidebar groups queues into "Data Tasks" (a person decides
something about the data, which most people can) and "Moderation Tasks" (a
person checks what OTHER people contributed, an admin-like job). The queue
registry owns the kind and /review/queues serves it, so the app never guesses
from a queue's name.
"""
import ast
import os
import re

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
SRC = open(os.path.join(API, "modules", "reviewqueue.py")).read()
ROUTER = open(os.path.join(API, "routers", "review.py")).read()


def _queue_classes():
    tree = ast.parse(SRC)
    out = {}
    for node in tree.body:
        # a queue is a Queue, or a MatchQueue (the standard match queue, 2026-10-08)
        if isinstance(node, ast.ClassDef) and node.name != "MatchQueue" and any(
                getattr(b, "id", "") in ("Queue", "MatchQueue") for b in node.bases):
            attrs = {t.id: v.value for n in node.body if isinstance(n, ast.Assign)
                     for t in n.targets if isinstance(t, ast.Name) and isinstance(n.value, ast.Constant)
                     for v in [n.value]}
            out[attrs.get("name")] = attrs.get("kind", "data")
    return out


def test_every_queue_has_a_known_kind_and_volunteer_submissions_are_moderation():
    kinds = _queue_classes()
    assert len(kinds) >= 5, kinds
    assert set(kinds.values()) <= {"data", "moderation"}, kinds
    assert kinds["contract-annotations"] == "moderation"
    for q in ("nycha-vendors", "program-names", "org-vendors", "org-matching", "license-replacements"):
        assert kinds[q] == "data", (q, kinds[q])


def test_the_queue_list_serves_the_kind_on_both_paths():
    # Built by _queue_rows, shared by /queues (the sidebar) and /dashboard.
    body = ROUTER[ROUTER.index("async def _queue_rows"):ROUTER.index('@router.get("/queues/{name}/items")')]
    assert body.count('"kind": getattr(q, "kind", "data")') == 2, "the kind must be served for a broken queue too"


def test_the_review_glossary_is_served_publicly_for_the_one_glossary():
    # One glossary (docs/ONE-MENU-PLAN.md step 3): /glossary shows the review terms, so the
    # api serves them with no sign-in, from reviewqueue.glossary (never a copy), and the
    # gated /review/glossary is gone.
    assert "async def glossary" not in ROUTER, "the review terms have one endpoint, the public one"
    main = open(os.path.join(API, "main.py")).read()
    body = main[main.index("@app.get('/get/glossary/review'"):]
    body = body[:body.index("@app.", 1)]
    assert "reviewqueue.glossary()" in body and "gate(" not in body
