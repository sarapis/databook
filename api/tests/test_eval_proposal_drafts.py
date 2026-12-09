"""Drafted test-question proposals for #857's rename (2026-10-18).

The drafts live in api/seed/eval-proposal-drafts/ and publish nothing: each reaches the
test set only as a Workspace proposal approved by a second reviewer (test_eval_review.py).
These tests hold the drafts to their brief: wording only, every figure kept, no old name.
"""
import csv
import importlib.util
import json
import os
import re
from collections import Counter

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
DRAFTS = os.path.join(ROOT, 'seed', 'eval-proposal-drafts', '2026-10-18-registered-amount.json')
CSV = os.path.join(ROOT, 'seed', 'eval_test_set.csv')

# the old name, and the words that call a registered amount a cap
# Questions that name the old term ON PURPOSE, to say it was renamed (reviewed 2026-12-08: M04, the glossary's
# "registered amount" entry, "Databook called it the 'authorized limit' until October 2026").
NAMES_THE_OLD_TERM = {'M04'}
OLD = re.compile(r'authori[sz]ed limits?|headroom|ceiling|most (?:that )?(?:may|agencies may) b(?:e bought|uy)', re.I)
# figures, ids and dates: anything with a digit
FIGURE = re.compile(r'[A-Z]*[\d][\w.,/$%-]*')


def _er():
    spec = importlib.util.spec_from_file_location('evalreview_real', os.path.join(ROOT, 'modules', 'evalreview.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _rows():
    with open(CSV, newline='', encoding='utf-8') as f:
        return {r['id']: r for r in csv.DictReader(f)}


def _drafts():
    with open(DRAFTS, encoding='utf-8') as f:
        return json.load(f)


def test_every_question_with_the_old_wording_has_a_draft():
    rows, drafts = _rows(), _drafts()['proposals']
    hit = {qid for qid, r in rows.items()
           if qid not in NAMES_THE_OLD_TERM and OLD.search(' '.join(r.get(k) or '' for k in _er().EDITABLE))}
    assert hit, 'the probe found nothing: it must find the 22 rows (2026-10-18)'
    assert hit <= set(drafts), f'no draft for {sorted(hit - set(drafts))}'


def test_each_draft_changes_wording_only_and_keeps_every_figure():
    rows, drafts = _rows(), _drafts()['proposals']
    for qid, fields in drafts.items():
        for col, new in fields.items():
            old = rows[qid][col]
            assert not OLD.search(new), f'{qid}.{col} still says {OLD.search(new).group(0)!r}'
            assert Counter(FIGURE.findall(old)) == Counter(FIGURE.findall(new)), \
                f'{qid}.{col}: a figure, id or date changed'


def test_the_api_would_accept_each_draft_as_a_proposal():
    er, rows, d = _er(), _rows(), _drafts()
    assert d['reason'].strip()
    for qid, fields in d['proposals'].items():
        assert er.proposal_error(rows, qid, False, fields) is None, qid
