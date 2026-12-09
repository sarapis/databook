"""Where I work, the staff part of the Work tab (docs/WHERE-I-WORK-PLAN.md; api routers/work.py, the
pure shaping modules/yourwork.py; the app's /my/work).

What must hold: every part degrades on its own (never a 0 posing as "none"); only public keys reach
the page payload (a title code and an org id, never a name or a salary rate); the finder is for a
signed-in person, matches a WHOLE last name, takes it in a POST body, and never logs it; the three
headcounts stay three; each figure is the owning endpoint's, not recomputed.
"""
import importlib.util
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
API = os.path.join(ROOT, 'api')


def _read(*p):
    return io.open(os.path.join(ROOT, *p), encoding='utf-8').read()


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


YW = _load('_yourwork_test', 'modules/yourwork.py')

# Abridged from the live answers for 13632 at DSS (170010069), 2026-12-02.
PROFILE = {
    'available': True, 'title_code': '13632',
    'summary': {'title': 'COMPUTER SPECIALIST (SOFTWARE)', 'bargaining_unit': 'District Council 37', 'people': 1185,
                'people_agencies': 44, 'positions': 1051, 'levels': 4, 'band_min': 106071.0, 'band_max': 159151.0,
                'provisionals': 12, 'next_exam_open': None, 'next_exam_close': None, 'last_exam_close': '2025-01-28',
                'exam_windows_5y': 1, 'promo_windows_5y': 1, 'cl_year': 2025, 'ps_publication': '2026-05-12',
                'prov_date': '2026-08-31'},
    'agencies': [{'org_id': 170010069, 'agency': 'Department of Social Services', 'people': 263, 'positions': 244,
                  'positions_mean': 120716.59, 'provisionals': 1, 'open_postings': 1}],
    'spec': {'lines_of_promotion': 'From: Computer Associate To: Computer Systems (Software) (13631) Manager (M 10050)',
             'effective_date': '2015-05-20', 'source_file': '13632.pdf'},
    'promotes_to': [], 'promotes_from': [],
    'lists': [{'exam_no': '5056', 'established': '2025-05-28', 'names': 910},
              {'exam_no': '4021', 'established': '2024-02-01', 'names': 48}],
}
PAY = {'available': True, 'title_code': '13632', 'year': '2025', 'people': 1185,
       'yearly': {'count': 1183, 'min': 92460, 'max': 186398, 'median': 123259}, 'bands': []}
TTL = {'available': True, 'median_days': 120, 'joined': 3, 'closed_windows': 3, 'windows': []}
ORG = {'rows': [{'id': 170010069, 'name': 'Department of Social Services', 'type': 'Mayoral Agency',
                 'derived_head_name': None, 'derived_head_title': None}]}
BUDGET = {'available': True, 'fiscal_year': 2026, 'source': 'NYC OMB, Expense Budget',
          'stages': {'Preliminary': {'publication_date': '20250115', 'total': 11468645663.0, 'positions': 12043.0},
                     'Executive': {'publication_date': '20250501', 'total': 11739718873.0, 'positions': 12306.0},
                     'Adopted': {'publication_date': '20250630', 'total': 11974308439.0, 'positions': 12329.0}}}
WORKFORCE = {'available': True,
             'fiscal_years': [{'fiscal_year': 2025, 'people': 12213, 'ot': 74769534.28, 'gross': 753696279.93},
                              {'fiscal_year': 2026, 'people': 12134, 'ot': 80211645.54, 'gross': 772659520.53}],
             'civil_list': [{'calendar_year': 2025, 'people': 11867}]}
LIC = {'available': True, 'summary': {'contracts': 76, 'families': 56, 'vendors': 47}}
ESTATE = {'available': True, 'scan': {'scanned': '2026-11-01'}, 'hosts': [{'host': 'a069-access.nyc.gov'}] * 12}


# ── the parts ────────────────────────────────────────────────────────────────

def test_the_job_is_the_title_city_wide_and_this_agencys_row_of_it():
    j = YW.job(PROFILE, 170010069, PAY)
    assert j['available'] and j['title']['name'] == 'COMPUTER SPECIALIST (SOFTWARE)'
    assert j['here'] == {'people': 263, 'positions': 244, 'positions_mean': 120716.59, 'provisionals': 1, 'open_postings': 1}
    assert j['city']['people'] == 1185 and j['pay_city']['yearly']['median'] == 123259


def test_an_agency_without_the_title_is_a_fact_never_zeros():
    j = YW.job(PROFILE, 999, PAY)
    assert j['available'] and j['here'] is None


def test_every_part_degrades_on_its_own():
    assert YW.job(None, 1, None)['available'] is False
    assert YW.job(PROFILE, 1, None)['pay_city']['available'] is False
    assert YW.career(None, None) == {'available': False}
    assert YW.career(PROFILE, None)['time_to_list']['available'] is False
    a = YW.agency(1, None, None, None)
    assert a['budget']['available'] is False and a['head_read'] is False
    assert a['headcount'] == {'omb_adopted_positions': None, 'civil_list': None, 'payroll': None, 'workforce_read': False}
    s = YW.systems(None, {'available': False})
    assert s['licences']['available'] is False and s['web_estate']['available'] is False


def test_the_three_headcounts_stay_three_each_with_its_own_year():
    h = YW.agency(170010069, ORG, BUDGET, WORKFORCE)['headcount']
    assert h['omb_adopted_positions'] == {'fiscal_year': 2026, 'positions': 12329.0}
    assert h['civil_list'] == {'year': 2025, 'people': 11867}
    assert h['payroll']['fiscal_year'] == 2026 and h['payroll']['people'] == 12134


def test_no_head_on_record_is_said_not_guessed():
    a = YW.agency(170010069, ORG, BUDGET, WORKFORCE)
    assert a['head'] is None and a['head_read'] is True and a['name'] == 'Department of Social Services'


def test_career_shows_a_ladder_only_from_edges_and_the_specs_own_words_beside_it():
    c = YW.career(PROFILE, TTL)
    assert c['promotes_to'] == [] and c['spec']['lines_of_promotion'].startswith('From: Computer Associate')
    assert c['lists'] == {'active': 2, 'eligibles': 958, 'newest_established': '2025-05-28'}
    assert c['time_to_list']['median_days'] == 120 and c['exams']['last_close'] == '2025-01-28'


def test_systems_are_counts_and_the_ranking_stays_on_the_digital_tab():
    s = YW.systems(LIC, ESTATE)
    assert s['licences'] == {'available': True, 'contracts': 76, 'publishers': 56, 'vendors': 47}
    assert s['web_estate'] == {'available': True, 'hosts': 12, 'scanned': '2026-11-01'}


# ── the finder ───────────────────────────────────────────────────────────────

def test_a_last_name_is_letters_spaces_hyphens_and_apostrophes_only():
    ok = YW.last_name
    assert ok(' smith ') == 'SMITH' and ok("O'Brien") == "O'BRIEN" and ok('Garcia-Lopez') == 'GARCIA-LOPEZ'
    assert ok('Van  Dyke') == 'VAN DYKE'
    for bad in ('', 'a', '%', 'SM%TH', 'smith.*', "x' OR 1=1 --", '\\m', 'a' * 41, '12'):
        assert ok(bad) is None, bad


def test_the_finder_matches_a_whole_word_at_one_agency_in_one_year():
    sql = YW.find_sql('r')
    assert '"wegov-org-id" = $1' in sql and '"CALENDAR YEAR" = $2' in sql
    assert "'\\m' || $3 || '\\M'" in sql, 'a whole word, served by the name trigram index'
    assert f'LIMIT {YW.FIND_LIMIT + 1}' in sql


def test_the_finder_caps_its_rows_and_says_more_matched():
    rows = [{'name': f'A SMITH{i}', 'title_code': '10251', 'title': 'X', 'rate': 1, 'pay_class': 'ANNUAL'}
            for i in range(YW.FIND_LIMIT + 1)]
    out = YW.found(rows, '2025')
    assert len(out['rows']) == YW.FIND_LIMIT and out['more'] is True and out['year'] == '2025'


def test_the_finder_is_signed_in_posted_and_never_logs_the_name():
    src = _read('api', 'routers', 'work.py')
    find = src[src.index('async def find('):]
    assert '@router.post("/work/find"' in src
    assert 'gate(request, "person")' in find and 'person is None' in find
    assert not re.search(r'logger\.\w+\([^)]*name', find), 'the searched name is never in a log line'
    assert 'NO_STORE' in find


def test_only_a_title_code_and_an_org_id_reach_the_page_payload():
    src = _read('api', 'routers', 'work.py')
    assert '@router.get("/get/work/{title_code}/{org_id}"' in src
    page = src[src.index('def _keys('):src.index('# ── the finder')]
    assert 'salary' not in page.lower() and 'rate' not in re.sub(r'\w*rate\w*\(', '', page.lower()).split(), \
        'the page payload takes no rate: the person\'s pay never comes to the api'


def test_a_degraded_page_is_never_cached():
    src = _read('api', 'routers', 'work.py')
    body = src[src.index('async def work('):src.index('# ── the finder')]
    assert 'if _complete(out):' in body


def test_the_app_never_sends_the_rate_or_the_name_in_a_url():
    ctl = _read('app', 'app', 'Http', 'Controllers', 'MyWork.php')
    assert "adminReq('/work/find', 'post'" in ctl
    # The page's one burst: every URL is built from the title code ($c) and the org id ($o) alone.
    burst = ctl[ctl.index('$c = rawurlencode((string) $work[\'title_code\']);'):ctl.index('self::TIMEOUT);', ctl.index('reqOCEMany([\'work\''))]
    urls = re.findall(r'"(/get/[^"]+)"', burst)
    assert urls == ['/get/work/$c/$o', '/get/titles/$c/pay-spread?org=$o', '/get/titles/$c/payroll', '/get/titles/$c/payroll?org=$o']
    assert 'salary_rate' not in burst and 'rate' not in ''.join(urls)


def test_a_first_initial_narrows_the_finder_only_when_given():
    assert YW.initial(' j ') == 'J' and YW.initial('Jo') == 'J'
    for bad in ('', None, '%', '1', 'é'):
        assert YW.initial(bad) is None, bad
    assert '$4' not in YW.find_sql('r') and 'upper(left(ltrim("EMPLOYEE NAME"), 1)) = $4' in YW.find_sql('r', True)
    src = _read('api', 'routers', 'work.py')
    assert 'yw.initial((body or {}).get("first_initial"))' in src


def test_each_ladder_step_says_where_it_came_from():
    up = YW.step({"title_code": "70235", "title": "SERGEANT", "people": 4064, "next_exam_close": "2026-10-27",
                  "source": "notice", "source_url": "https://a856-exams.nyc.gov/OASysWeb/noe/20222538000.pdf"}, True)
    assert up == {"title_code": "70235", "title": "SERGEANT", "people": 4064, "source": "notice",
                  "source_url": "https://a856-exams.nyc.gov/OASysWeb/noe/20222538000.pdf", "next_exam_close": "2026-10-27"}
    down = YW.step({"title_code": "71012", "title": "X", "people": 9}, False)
    assert down["source"] == "spec" and down["source_url"] is None, "a table built before the rank steps reads as a spec line"
    assert "next_exam_close" not in down


def test_every_endpoint_the_page_calls_directly_gets_each_query_default_spelled_out():
    # Called as a plain function, an endpoint's `x = Query(None)` default is the Query OBJECT, not
    # None: get_title_pay_spread(code) took its at-agency branch and every Work page read "Pay could
    # not be read just now" (design review 2026-12-03, M16). Each call from routers/work.py passes
    # every parameter whose default is Query/Body/Header/Path.
    import ast
    trees = {f: ast.parse(_read('api', f)) for f in ('main.py', 'routers/budget_stages.py',
                                                     'routers/licenses.py', 'routers/oce.py')}
    marked = {}
    for tree in trees.values():
        for fn in ast.walk(tree):
            if isinstance(fn, ast.AsyncFunctionDef):
                args = fn.args.args
                defaults = [None] * (len(args) - len(fn.args.defaults)) + list(fn.args.defaults)
                for i, (a, d) in enumerate(zip(args, defaults)):
                    if isinstance(d, ast.Call) and getattr(d.func, 'id', '') in ('Query', 'Body', 'Header', 'Path'):
                        marked.setdefault(fn.name, i)
    work = ast.parse(_read('api', 'routers', 'work.py'))
    checked = 0
    for call in ast.walk(work):
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id in marked:
            checked += 1
            assert len(call.args) + len(call.keywords) > marked[call.func.id], \
                f'{call.func.id}(…) at routers/work.py:{call.lineno} leaves a Query default to FastAPI'
    assert checked >= 2, 'the guard found the direct calls (pay spread, budget)'
