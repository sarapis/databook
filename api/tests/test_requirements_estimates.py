"""Requirements contracts ranked by spending past their registered estimate (2026-10-18).

INFORMATION, never a finding: a requirements contract's registered amount is the agency's
estimate of need, not a cap (804 of 1,166 technology masters), so spending above it is how
these contracts work. The reconcile page's "spent above the limit" was removed for exactly
this; this table states the multiple in the glossary's words and draws no conclusion.
"""
import ast
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
LIC = io.open(os.path.join(ROOT, 'api', 'routers', 'licenses.py'), encoding='utf-8').read()
VIEW = io.open(os.path.join(ROOT, 'app', 'resources', 'views', 'procurement', 'digital-reform-agreements.blade.php'),
               encoding='utf-8').read()


def _fns():
    ns = {'NOMINAL_REGISTERED': 1000.0}
    for node in ast.parse(LIC).body:
        if isinstance(node, ast.FunctionDef) and node.name in ('requirements_contract', 'requirements_estimates'):
            exec(compile(ast.Module([node], []), 'licenses.py', 'exec'), ns)
    return ns


def _T(**cb):
    return {'cb': {k: v[0] for k, v in cb.items()}, 'ctype': {k: v[1] for k, v in cb.items()}}


def test_only_requirements_contracts_spent_past_their_estimate_are_listed_largest_beyond_first():
    f = _fns()['requirements_estimates']
    M = 1e6
    T = _T(CDW=({'found': True, 'amount': 645.3 * M, 'spent': 2640.0 * M}, 'DOITT-REQUIREMENTSCONTRACT(RC)'),
           SHI=({'found': True, 'amount': 100.0 * M, 'spent': 500.0 * M}, 'REQUIREMENTS-GOODS'),
           UNDER=({'found': True, 'amount': 100.0 * M, 'spent': 60.0 * M}, 'DOITT-REQUIREMENTSCONTRACT(RC)'),
           FIXED=({'found': True, 'amount': 10.0 * M, 'spent': 90.0 * M}, 'DOITT-CONSULTANT'),
           LOST=({'found': False, 'amount': 1.0 * M, 'spent': 9.0 * M}, 'REQUIREMENTS-GOODS'),
           NOLIST=({'found': True, 'amount': 1.0 * M, 'spent': 9.0 * M}, 'REQUIREMENTS-GOODS'),
           USBANK=({'found': True, 'amount': 1.0, 'spent': 191921015.0}, 'REQUIREMENTS-SERVICES'))
    tech = {k: {'contract_id': k} for k in ('CDW', 'SHI', 'UNDER', 'FIXED', 'LOST', 'USBANK')}
    out = f(T, tech)
    assert [r['normalized_contract_id'] for r in out['rows']] == ['CDW', 'SHI'], \
        'a non-requirements contract, one under its estimate, an unfound one, one off the list or a $1 placeholder never appears'
    assert out['rows'][0]['times_estimate'] == 4.1, 'CDW: $2.64B spent, 4.1 times its $645.3M estimate'
    assert (out['requirements'], out['with_spending'], out['past_estimate'], out['nominal']) == (4, 4, 2, 1)


def test_the_multiple_is_marked_calculated_from_the_payload():
    ep = LIC[LIC.index('async def requirements_estimates_endpoint('):]
    ep = ep[:ep.index('\n\n\n')]
    assert '"provenance": "derived"' in ep
    assert '<x-db.provenance-mark :tier="$reqEst[\'provenance\'] ?? \'derived\'" compact><dl><dt>How</dt>' in VIEW


def test_the_section_uses_the_glossarys_words_and_never_calls_it_an_overrun():
    sec = VIEW[VIEW.index('id="requirements-estimates"'):VIEW.index('AGREEMENTS IN THE PIPELINE')]
    text = re.sub(r'\{\{--.*?--\}\}', '', sec, flags=re.S)
    for slug in ('requirements-contract', 'registered-amount', 'spent-to-date'):
        assert f'<x-db.term slug="{slug}">' in text, slug
    assert 'not a finding' in text and 'not a cap' in text
    banned = re.compile(r'\bover(?:run|spent|spend)?\b|exceed|above the limit|ceiling', re.I)
    visible = re.sub(r'<[^>]+>', ' ', text)
    assert not banned.search(visible), f'wording the glossary rules out: {banned.search(visible).group(0)!r}'
