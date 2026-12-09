"""/get/people/{pid} returns no row when the id matches none (Alix's full review 2026-11-10, M12).

It used to fall back to the FIRST row the name search returned, so a stale or wrong id
(or one with no name: the pattern is '%', any payroll row) showed someone else's agency
and pay. Dropping the fallback needs the ids to actually match: get_person hashed
civillist rows with an empty org and NULLs as 'None' while search_people (which mints
every link) hashed wegov-org-name and COALESCEd. These tests mint an id through
search_people and resolve it through get_person, both against a fake DB.
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import main  # noqa: E402


def _run(coro):
    return asyncio.run(coro)


def _fake_select(rows):
    async def select(sql, params=None):
        return {'rows': [dict(r) for r in rows]}
    return select


def _mint(monkeypatch, tbl, search_row):
    """search_people's perm-id for one row shaped as its SQL returns it."""
    monkeypatch.setattr(main, 'select', _fake_select([dict(search_row, tbl=tbl)]))
    return _run(main.search_people('x', tbl))['rows'][0]['perm-id']


def test_an_id_that_matches_no_row_returns_no_row(monkeypatch):
    other = {'First Name': 'ANN', 'Last Name': 'OTHER', 'Agency Start Date': '01/01/2020',
             'wegov-org-name': 'DEPT OF ELSEWHERE', 'Base Salary': '99999'}
    monkeypatch.setattr(main, 'select', _fake_select([other]))
    assert _run(main.get_person('pr1')) == {'rows': []}, 'never another person under this id'
    assert _run(main.get_person('cl1', name='ann-other')) == {'rows': []}


def test_an_id_search_minted_resolves_to_its_own_row_in_every_table(monkeypatch):
    cases = {
        # civillist: search hashes wegov-org-name (get used to hash '')
        'civillist': ({'fullname': 'J SMITH', 'date': 2024, 'wegov-org-name': 'DEPT OF X'},
                      {'EMPLOYEE NAME': 'J SMITH ', 'CALENDAR YEAR': 2024, 'wegov-org-name': 'DEPT OF X'},
                      {'EMPLOYEE NAME': 'J SMITH', 'CALENDAR YEAR': 2023, 'wegov-org-name': 'DEPT OF Y'}),
        'civillistactive': ({'fullname': 'J SMITH', 'date': '2026-01-01', 'wegov-org-name': 'POLICE'},
                            {'First Name': 'J', 'Last Name': 'SMITH', 'Published Date': '2026-01-01',
                             'List Agency Desc': 'POLICE'},
                            {'First Name': 'J', 'Last Name': 'SMITH', 'Published Date': '2026-01-01',
                             'List Agency Desc': 'FIRE'}),
        # greenbook with a NULL org: search COALESCEs it to ''
        'nycgreenbook': ({'fullname': 'J SMITH', 'date': '', 'wegov-org-name': ''},
                         {'First Name': 'J', 'Last Name': 'SMITH', 'wegov-org-name': None},
                         {'First Name': 'J', 'Last Name': 'SMITH', 'wegov-org-name': 'PARKS'}),
        # payroll with a NULL start date: search COALESCEs it to ''
        'payrolldata': ({'fullname': 'J SMITH', 'date': '', 'wegov-org-name': 'DOE'},
                        {'First Name': 'J', 'Last Name': 'SMITH', 'Agency Start Date': None,
                         'wegov-org-name': 'DOE'},
                        {'First Name': 'J', 'Last Name': 'SMITH', 'Agency Start Date': '05/05/2015',
                         'wegov-org-name': 'DOE'}),
    }
    for tbl, (search_row, target, decoy) in cases.items():
        pid = _mint(monkeypatch, tbl, search_row)
        # the decoy comes FIRST: the old fallback would have returned it
        monkeypatch.setattr(main, 'select', _fake_select([decoy, target]))
        got = _run(main.get_person(pid, name='j-smith'))['rows']
        assert len(got) == 1, f'{tbl}: the minted id must resolve'
        for k, v in target.items():
            if k != 'EMPLOYEE NAME':
                assert got[0][k] == v, f'{tbl}: resolved to the wrong row'
