"""Every owner ruling on what is NOT technology is a named pattern with test cases.

Group H, T3 (owner, 2026-10-20). Until then each ruling was applied one curated row
at a time, so its siblings stayed: JP Morgan's P-card programme was excluded on
2026-09-15 while DOE's six Citibank P-card masters ($76M) stayed technology. Now a
ruling is a rule in modules/techrules, applied to existing rows by apply_tech_rules.py
and to new verdicts by the classifiers' post-classification pass. This file fails:
  - a ruling with no rule, or a rule with no examples, or an example the rule misreads;
  - a curated exclusion that names neither a rule nor a reason;
  - a classifier that stops running the rule pass, or a dry run that writes.
"""
import csv
import importlib.util
import io
import os

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))

# The owner's rulings, by name. Adding a ruling = a rule here AND in techrules.RULES.
OWNER_RULINGS = {
    # 2026-09-15, recorded in contract_enrichment_curated.csv, now patterns
    "banking_card_facility", "interpretation_transcription", "lab_medical_supplies",
    # 2026-10-20, GROUP-H-CLASSIFIER-CURATION-PLAN.md §3: none of the seven is technology
    "classroom_av", "security_installation", "teacher_training_instructional_tech",
    "staffed_call_centre", "card_acceptance_payment_processing", "water_parking_meters",
    "educational_assessment_materials",
}


def _techrules():
    spec = importlib.util.spec_from_file_location('techrules_real', os.path.join(API, 'modules', 'techrules.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _code(name):
    src = io.open(os.path.join(API, name), encoding='utf-8').read()
    return '\n'.join(l for l in src.split('\n') if not l.lstrip().startswith('#'))


def test_a_named_system_goes_to_a_reviewer_never_decided_by_a_ruling():
    # Review 2026-10-21: each was DECIDED not technology (curated, never re-classified).
    tr = _techrules()
    for title in ("Civil Service Exam Management System", "Specimen Tracking System",
                  "Lockbox Processing System Maintenance", "Cash management system upgrade"):
        e = tr.evaluate({'contract_title': title})
        assert e['outcome'] == 'review', f'{title!r} must go to a reviewer, got {e}'


def test_every_owner_ruling_is_a_named_rule_with_its_source():
    tr = _techrules()
    assert set(tr.RULE_NAMES) == OWNER_RULINGS, \
        f'rulings without a rule: {OWNER_RULINGS - set(tr.RULE_NAMES)}; rules without a ruling: ' \
        f'{set(tr.RULE_NAMES) - OWNER_RULINGS}'
    for r in tr.RULES:
        for k in ('ruling', 'source', 'summary', 'match'):
            assert (r.get(k) or '').strip(), f"{r['name']}: no {k}"


def test_every_rule_has_examples_and_reads_each_one_as_stated():
    tr = _techrules()
    for r in tr.RULES:
        ex = r.get('examples') or {}
        assert ex.get('decide'), f"{r['name']}: no example it decides"
        assert ex.get('review') and ex.get('pass'), \
            f"{r['name']}: needs an example it sends to review AND one it leaves alone"
        for text in ex['decide']:
            e = tr.evaluate({'contract_title': text})
            assert (e['outcome'], e['rule']) == ('decided', r['name']), \
                f"{r['name']} should DECIDE {text!r}, got {e}"
        for text in ex['review']:
            e = tr.evaluate({'contract_title': text})
            assert e['outcome'] == 'review', f"{r['name']} should send {text!r} to REVIEW, got {e}"
        for text in ex['pass']:
            e = tr.evaluate({'contract_title': text})
            assert e['rule'] != r['name'] or e['outcome'] is None, \
                f"{r['name']} should leave {text!r} alone, got {e}"


def test_a_rule_reads_the_purchase_never_the_vendor_name_alone():
    tr = _techrules()
    # The vendor's name is low evidence: it may send a row to review, never decide it.
    e = tr.evaluate({'contract_title': 'First Data Amendment #1', 'vendor_name': 'FIRST DATA MERCHANT SERVICES'})
    assert e['outcome'] == 'review'
    # And the classifier's "Control TECHNOLOGIES" pull works the other way: no tech word
    # in a vendor name rescues a row the ruling names.
    e = tr.evaluate({'contract_title': 'TO PROCURE ELECTRONIC WATER METERS', 'vendor_name': 'ACME TECHNOLOGY'})
    assert e['outcome'] == 'decided'


def test_every_curated_exclusion_names_a_rule_or_a_reason():
    tr = _techrules()
    with io.open(os.path.join(API, 'seed', 'contract_enrichment_curated.csv'), encoding='utf-8') as fh:
        rows = list(csv.DictReader([l for l in fh if not l.lstrip().startswith('#')]))
    assert rows
    for r in rows:
        rule = (r.get('rule') or '').strip()
        assert not rule or rule in tr.RULE_NAMES, f"{r['contract_id']}: unknown rule {rule!r}"
        if (r.get('tech_relevant') or '').strip() == '0':
            assert rule or len((r.get('note') or '').strip()) >= 40, \
                f"{r['contract_id']}: an exclusion with neither a rule nor a stated reason"


def test_the_rules_run_on_existing_rows_and_on_every_new_verdict():
    job = _code('apply_tech_rules.py')
    main = job[job.index('async def main('):]
    assert 'write(' not in main[:main.index('if not args.apply')], 'the dry run must write nothing'
    assert 'return 2' in main, 'a run that evaluates nothing must fail'
    w = job[job.index('async def write('):job.index('async def rule_pass(')]
    assert 'curated = true' in w and 'curated_rule = $2' in w, 'a flip must be curated and name its rule'
    assert 'AND NOT coalesce(curated, false)' in w, 'a rule never overrides a person'
    for name in ('classify_digital_contracts.py', 'classify_checkbook_masters.py'):
        assert 'apply_tech_rules.rule_pass(' in _code(name), f'{name}: new verdicts skip the owner rulings'


def test_the_review_candidate_interface_is_the_documented_one():
    job = io.open(os.path.join(API, 'apply_tech_rules.py'), encoding='utf-8').read()
    ddl = job[job.index('CREATE TABLE IF NOT EXISTS classification_review_candidate'):]
    ddl = ddl[:ddl.index(')"""')]
    # The schema the review-queue PR (which owns the table) and the publisher track share.
    for col in ('kind text', 'item_key text', 'title text', 'value numeric', 'reason text',
                'rule text', 'source text', 'detected_at timestamptz DEFAULT now()',
                'PRIMARY KEY (kind, item_key)'):
        assert col in ddl, f'classification_review_candidate lost `{col}` — the review queue reads it'
    ins = job[job.index('INSERT INTO classification_review_candidate'):]
    ins = ins[:ins.index('"""')]
    assert '(kind, item_key, title, value, reason, rule, source, detected_at)' in ins
    assert 'ON CONFLICT (kind, item_key)' in ins
    assert "KIND = \"technology\"" in io.open(os.path.join(API, 'modules', 'techrules.py'), encoding='utf-8').read()


def test_a_referred_row_is_queued_until_a_reviewer_decides_it():
    """Owner 2026-10-20: CT1-072-20248805944 goes to the Tech-scope cases queue. The
    rules job replaces every technology candidate each run, so a referral lives in a
    seed and is re-queued every run; a decided (curated) row is never referred again."""
    tr = _techrules()
    refs = tr.load_referrals(os.path.join(API, 'seed', 'tech_review_referrals.csv'))
    assert 'CT1-072-20248805944' in refs
    rows = [{'contract_id': 'CT1-072-20248805944', 'curated': False},
            {'contract_id': 'CT1-000-1', 'curated': False}]
    got = tr.referral_candidates(rows, refs, taken_ids=set())
    assert [c['contract_id'] for c in got] == ['CT1-072-20248805944']
    assert got[0]['rule'] == tr.REFERRAL_RULE and 'referred to a reviewer' in got[0]['reason']
    assert tr.referral_candidates([dict(rows[0], curated=True)], refs, set()) == [], 'a decided row leaves the queue'
    assert tr.referral_candidates(rows, refs, {'CT1-072-20248805944'}) == [], 'never queued twice in one run'
    src = open(os.path.join(API, 'apply_tech_rules.py'), encoding='utf-8').read()
    assert src.count('decide(rows, techrules.load_referrals(REFERRALS))') == 2, 'both the full run and the rule pass refer'
