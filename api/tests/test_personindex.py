"""Which person pages search engines may list (owner, 2026-12-04): modules/personindex."""
import asyncio
import importlib.util
import os

_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location('personindex', os.path.join(_HERE, 'modules', 'personindex.py'))
pi = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pi)

# title_summary rows filed under ELECTED OFFICIALS, as find_titles listed them on 2026-12-04.
ELECTED = [{'title_code': '12995', 'title': 'MAYOR'}, {'title_code': '30177', 'title': 'COUNCIL MEMBER'},
           {'title_code': '94449', 'title': 'SPEAKER/MAJORITY LEADER (CITY'}, {'title_code': '41095', 'title': 'COMPTROLLER'}]


def _titles():
    pi._cache.update(at=0.0, codes=set(), names=set())

    async def select(sql, args):
        assert 'union_description' in sql and args == ('ELECTED OFFICIALS',)
        return {'rows': ELECTED}
    return asyncio.run(pi.elected_titles(select))


def test_the_green_book_and_elected_titles_are_indexed_and_nobody_else():
    codes, names = _titles()
    d = lambda pid, tbl, row: pi.decide(tbl, row, codes, names)
    assert d('gb1', 'nycgreenbook', {}) == (True, 'greenbook')
    assert d('pr1', 'payrolldata', {'Title Description': 'MAYOR'}) == (True, 'elected')
    assert d('pr2', 'payrolldata', {'Title Description': 'SPEAKER/MAJORITY LEADER'}) == (True, 'elected'), 'the list cuts the name off'
    assert d('cl1', 'civillist', {'TITLE CODE': '030177'}) == (True, 'elected')
    for title in ('MAYORAL AIDE', 'DEPUTY COMPTROLLER', 'CLERICAL ASSOCIATE', '', None):
        assert d('pr3', 'payrolldata', {'Title Description': title}) == (False, ''), title
    # An exam-list row is never elected, whatever the name: the decision is per record.
    assert d('cla1', 'civillistactive', {'First Name': 'ERIC', 'Last Name': 'ADAMS'}) == (False, '')


def test_the_titles_are_read_once_and_a_failed_read_raises_for_the_caller_to_serve_noindex():
    _titles()
    calls = []

    async def boom(sql, args):
        calls.append(1)
        raise RuntimeError('down')
    assert asyncio.run(pi.elected_titles(boom))[1], 'cached: no second query'
    assert not calls
    pi._cache.update(at=0.0, codes=set(), names=set())
    try:
        asyncio.run(pi.elected_titles(boom))
        assert False, 'should raise'
    except RuntimeError:
        pass


def test_nobody_is_labelled_public_by_hand():
    # Retired 2026-12-04: the Green Book and the elected titles are the only routes to an indexed page.
    assert not os.path.exists(os.path.join(_HERE, 'seed', 'public_people.json'))
    src = open(os.path.join(_HERE, 'modules', 'personindex.py')).read()
    assert 'labelled' not in src.split('"""', 2)[2] and 'manual_ids' not in src


def test_get_person_marks_every_record_it_returns():
    src = open(os.path.join(_HERE, 'main.py')).read()
    body = src[src.index("async def get_person("):src.index("# ================ Chatbot")]
    assert "row['db-indexable'], row['db-indexable-why'] = ok, why" in body
    assert 'personindex.decide(tbl, row' in body
    assert 'ok, why = False, ' in body, 'a failure serves noindex'
