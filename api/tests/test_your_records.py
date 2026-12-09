"""Your records in City open data, on the Work tab (WORKSPACE-PLAN §4; modules/yourrecords.py,
routers/work.py /work/records/find and /work/records/read).

What must hold: an exact name only (never a fragment, never a guess); each row read back only by
the key the person picked, through an indexed name search; names in POST bodies, never logged;
nothing cached; a source that fails says so instead of reading as "no records".
"""
import importlib.util
import io
import json
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))


def _read(*p):
    return io.open(os.path.join(ROOT, *p), encoding='utf-8').read()


_spec = importlib.util.spec_from_file_location('_yourrecords_test', os.path.join(ROOT, 'api', 'modules', 'yourrecords.py'))
YR = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(YR)

PAY = {'fiscal_year': '2025', 'payroll_number': '056', 'agency': 'POLICE DEPARTMENT', 'org_id': '170010056', 'first': 'MARIA',
       'mi': 'L', 'last': 'SMITH', 'start_date': '01/02/2019', 'borough': 'BROOKLYN', 'title': 'POLICE OFFICER', 'leave_status': 'ACTIVE',
       'base_salary': '$85,292.00', 'pay_basis': 'per Annum', 'regular_gross': '84000.5', 'overtime': '12000', 'other_pay': '3000'}


def test_names_are_letters_spaces_hyphens_and_apostrophes():
    assert YR.name_part(' maria ') == 'MARIA' and YR.name_part("o'brien") == "O'BRIEN" and YR.name_part('J') == 'J'
    for bad in ('', '%', 'MAR.A', 'A*', "x' OR '1", '1', 'a' * 41):
        assert YR.name_part(bad) is None, bad


def test_the_patterns_match_the_whole_published_name_never_a_fragment():
    p = YR.patterns('MARIA', 'SMITH')
    full, cl = re.compile(p['full'], re.I), re.compile(p['civil_list'], re.I)
    assert full.search('MARIA SMITH') and full.search(' MARIA  SMITH ')
    assert not full.search('ANNA MARIA SMITH') and not full.search('MARIA SMITHSON') and not full.search('MARIAN SMITH')
    assert cl.search('M SMITH') and cl.search('M R SMITH') and cl.search('M   SMITH')
    assert not cl.search('J SMITH') and not cl.search('M SMITHERS') and not cl.search('AM SMITH')


def test_a_key_is_the_rows_own_columns_and_round_trips_to_one_name_search():
    k = YR.key_of('payroll', PAY)
    assert json.loads(k) == {'fiscal_year': '2025', 'payroll_number': '056', 'first': 'MARIA', 'last': 'SMITH',
                             'start_date': '01/02/2019', 'title': 'POLICE OFFICER'}
    assert YR.parse_key('payroll', k) and YR.parse_key('civil_list', k) is None, 'a key fits only its own source'
    for bad in ('{}', '[]', 'x', json.dumps({'fiscal_year': '2025'}), json.dumps({**json.loads(k), 'extra': '1'}), k[:-1]):
        assert YR.parse_key('payroll', bad) is None, bad
    groups = YR.read_groups([('payroll', k), ('payroll', k), ('nope', k)])
    assert list(groups) == [('payroll', (r'^\s*MARIA\s+SMITH\s*$',))] and groups[('payroll', (r'^\s*MARIA\s+SMITH\s*$',))] == {k}
    assert re.search(YR.pattern_of_key('civil_list', {'name': 'J   CANFIELD'}), ' J   CANFIELD ')


def test_shaping_reads_money_as_numbers_and_keeps_the_key():
    r = YR.shape('payroll', PAY)
    assert r['base_salary'] == 85292.0 and r['overtime'] == 12000.0 and r['key'] == YR.key_of('payroll', PAY)
    out = YR.found({'payroll': [PAY] * (YR.FIND_LIMIT + 1), 'civil_list': None, 'eligible_list': []})
    assert out['civil_list'] == {'available': False}, 'a failed source is said, never "no records"'
    assert out['eligible_list']['rows'] == [] and out['eligible_list']['available'] is True
    assert len(out['payroll']['rows']) == YR.FIND_LIMIT and out['payroll']['more'] is True
    assert out['payroll']['dataset'] == 'k397-673e'


def test_every_search_is_an_indexed_name_match_scoped_optionally_to_one_agency():
    for src in ('civil_list', 'payroll', 'eligible_list'):
        sql = YR.find_sql(src, False)
        assert '~* $1' in sql and '$2' not in sql
        assert '"wegov-org-id" = $2' in YR.find_sql(src, True)
        assert f'LIMIT {YR.READ_SCAN}' in YR.find_sql(src, False, YR.READ_SCAN)
    # The expressions the name trigram indexes are built on (prod pg_indexes, 2026-12-02).
    assert '("First Name" || \' \' || "Last Name") ~* $1' in YR.find_sql('payroll', False)
    assert '("First Name" || \' \' || "Last Name") ~* $1' in YR.find_sql('eligible_list', False)
    assert '"EMPLOYEE NAME" ~* $1' in YR.find_sql('civil_list', False)


def test_the_records_endpoints_are_a_signed_in_persons_posted_and_log_no_name():
    src = _read('api', 'routers', 'work.py')
    part = src[src.index('# ── your records'):]
    assert '@router.post("/work/records/find"' in part and '@router.post("/work/records/read"' in part
    assert part.count('await _signed_in(request)') == 2
    assert not re.search(r'logger\.\w+\([^)]*(first|last|name|key|pat)\b', part), 'no name or key in a log line'
    assert 'type(exc).__name__' in part, 'a failure logs its type only'
    assert '_cache' not in part, 'records are never cached'
    assert part.count('headers=NO_STORE') == 2


NOTICE = {'request_id': '176586', 'published': '2015-12-31', 'agency': 'HRA/DEPT OF SOCIAL SERVICES', 'org_id': '170010069',
          'body': 'Effective Date: 12/06/2015; Provisional Status: Yes; Title Code: 10050; Reason For Change: INCREASE; '
                  'Salary: 139776.00; Employee Name: MALDONADO,WILLIAM  .'}


def test_a_personnel_notice_is_read_into_fields_and_its_text_never_leaves_the_api():
    r = YR.shape('personnel_notice', NOTICE)
    assert 'body' not in r, 'the notice text is never passed on, only its fields'
    assert r['reason'] == 'INCREASE' and r['title_code'] == '10050' and r['salary'] == 139776.0
    assert r['effective'] == '12/06/2015' and r['provisional'] == 'Yes' and r['name'] == 'MALDONADO,WILLIAM  .'
    assert json.loads(r['key']) == {'request_id': '176586', 'name': 'MALDONADO,WILLIAM  .'}
    assert YR.notice_fields('Title Code: 702; Employee Name: X,Y')['title_code'] == '00702'
    assert YR.notice_fields(None)['name'] is None


def test_the_personnel_finder_matches_the_published_name_exactly_and_reads_back_by_it():
    p = YR.patterns('WILLIAM', 'MALDONADO')
    pat = re.compile(p['personnel'].replace('\\M', r'\b'), re.I)   # Postgres \M is a word end
    assert pat.search(NOTICE['body']) and pat.search('Employee Name: MALDONADO, WILLIAM')
    assert not pat.search('Employee Name: MALDONADO,WILLIAMS') and not pat.search('Employee Name: SMITH,WILLIAM MALDONADO')
    assert not pat.search('Employee Name: DE MALDONADO,WILLIAM'), 'the last name starts right after the label'
    assert YR.find_params('personnel_notice', p, None) == (p['personnel'], 'MALDONADO WILLIAM')
    assert YR.find_params('personnel_notice', p, '1')[2] == '1' and YR.find_params('payroll', p, '1') == (p['full'], '1')
    key = json.loads(YR.shape('personnel_notice', NOTICE)['key'])
    back, words = YR.params_of_key('personnel_notice', key)
    assert re.search(back.replace('(;|$)', '(;|$)'), NOTICE['body']) and words.split() == ['MALDONADO', 'WILLIAM']
    assert not re.search(back, NOTICE['body'].replace('WILLIAM  .', 'WILLIAM  JR.'))


def test_the_personnel_search_is_served_by_the_full_text_index():
    sql = YR.find_sql('personnel_notice', False)
    # idx_crol_body_fts's own expression (prod pg_indexes): any other spelling scans 981k notices.
    assert "to_tsvector('simple', COALESCE(\"AdditionalDescription1\", '')) @@ plainto_tsquery('simple', $2)" in sql
    assert "\"SectionName\" = 'Changes in Personnel'" in sql and '~* $1' in sql and '$3' not in sql
    assert '"wegov-org-id" = $3' in YR.find_sql('personnel_notice', True)
