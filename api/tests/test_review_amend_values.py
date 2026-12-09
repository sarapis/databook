"""Each queue's amend values and comparison question are its OWN (owner audit,
2026-10-05). The item page offered program-names' nine kinds on every queue,
so amending a licence replacement would have recorded `program` as its
confidence; and "same entity?" sat between a licensed product and its
open-source substitute."""
import asyncio
import importlib.util
import os
import sys
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
for p in (ROOT, os.path.join(ROOT, 'modules')):
    if p not in sys.path:
        sys.path.insert(0, p)


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, rel))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


rq = _load('_reviewqueue_amend', 'modules/reviewqueue.py')


def test_every_queue_that_amends_says_with_what():
    # A fixed list of values, or (org-names: any org in the register) a lookup the
    # page searches plus a check of the chosen value where it is applied.
    for q in rq.REGISTRY.values():
        if rq.AMEND in q.verbs:
            fixed = len(tuple(q.amend_values)) >= 2
            looked_up = callable(getattr(q, "amend_lookup", None)) and (
                callable(getattr(q, "org_id_of", None)) or callable(getattr(q, "publisher_of", None))
                or callable(getattr(q, "line_of", None))      # assessment-rehome: a line
                or callable(getattr(q, "theme_of", None)))    # ask-feedback(-themes): an open theme
            # title-ladder: typed title codes, parsed and refused (on_decision) before they are recorded.
            typed = bool(getattr(q, "amend_text", None)) and callable(getattr(q, "parse_steps", None))
            assert q.amend_label and (fixed or looked_up or typed), q.name


def test_an_org_names_amend_must_name_an_org_id():
    q = rq.REGISTRY['org-names']
    assert q.org_id_of("Office of Criminal Justice \u00b7 170011021") == "170011021"
    assert q.org_id_of("170011021") == "170011021"
    for bad in ("Office of Criminal Justice", "", None, "Local 1"):
        with pytest.raises(ValueError):
            q.org_id_of(bad)


def test_a_licence_replacement_is_amended_to_a_confidence_not_a_kind():
    q = rq.REGISTRY['license-replacements']
    assert q.amend_label == 'Confidence'
    assert tuple(q.amend_values) == ('strong', 'partial', 'adjacent')
    assert 'program' not in q.amend_values


def test_program_names_amend_to_the_classifiers_own_kinds():
    from build_program_name_candidates import KINDS
    q = rq.REGISTRY['program-names']
    assert q.amend_label == 'Kind' and tuple(q.amend_values) == tuple(KINDS)


def test_every_comparison_queue_asks_its_own_question():
    pairs = {q.name: q.pair_question for q in rq.REGISTRY.values() if len(q.pair_labels) == 2}
    assert pairs and all(pairs.values()), pairs
    assert pairs['license-replacements'] != 'Same entity?'


def test_the_api_refuses_an_amend_this_queue_does_not_take():
    review = _load('_review_amend', 'routers/review.py')
    review.rq = rq
    lic = rq.REGISTRY['license-replacements']
    with pytest.raises(HTTPException) as e:
        review._check_amend_value(lic, 'amend', 'program')
    assert e.value.status_code == 400
    review._check_amend_value(lic, 'amend', 'partial')          # allowed
    review._check_amend_value(lic, 'reject', None)              # not an amend
