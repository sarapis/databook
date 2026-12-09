"""The PIN pass of the master-order job (api/refresh_master_orders.py).

A master's orders carry its PIN, and `pin` is a Checkbook search field, so one
paged search finds them all. But a PIN is not always one master's: measured
2026-10-16, OGS00 (DOE buying off State contracts) holds 613,013 records of which
4 in 2,000 sampled were a page master's orders, and R1151 is shared by ~84
masters. So a search is narrowed by the vendor's FMS code, and a PIN without one
is fetched whole only when it is small.
"""
import asyncio
import importlib.util
import io
import os
import sys
import types
from unittest import mock

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
JOB = io.open(os.path.join(API, 'refresh_master_orders.py'), encoding='utf-8').read()
VIDS = io.open(os.path.join(API, 'modules', 'vendorids.py'), encoding='utf-8').read()


def _load_job(pages=None):
    """The job, by path, with its database and Checkbook imports stubbed.
    `pages` replaces pin_page: {(pin, code): record_count}."""
    vspec = importlib.util.spec_from_file_location('_vendorids_pin', os.path.join(API, 'modules', 'vendorids.py'))
    vids = importlib.util.module_from_spec(vspec)
    vspec.loader.exec_module(vids)
    pg = mock.MagicMock()
    pg.select_safe = mock.AsyncMock(return_value=[])
    pg.execute = mock.AsyncMock()
    ex = types.ModuleType('extractors')
    ex.checkbook_post = mock.MagicMock()
    ex.take_pages = lambda: []
    stubs = {'postgrex': types.SimpleNamespace(PostgresModelAsync=pg), 'extractors': ex,
             'modules': types.SimpleNamespace(autoload=None, contractkind=mock.MagicMock(),
                                              spendgrain=mock.MagicMock(), vendorids=vids)}
    with mock.patch.dict(sys.modules, stubs):
        spec = importlib.util.spec_from_file_location('_master_orders_pin', os.path.join(API, 'refresh_master_orders.py'))
        job = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(job)
    calls = []
    if pages is not None:
        def fake(pin, code, start=1, size=job.PIN_PAGE):
            calls.append((pin, code, start, size))
            n = pages[(pin, code)]
            rows = [{'prime_contract_id': f'DO1-040-{pin}{code or ""}{i}', 'parent_contract_id': 'MA1-040-1',
                     'prime_vendor': 'V', 'prime_contracting_agency': 'Department of Education',
                     'prime_vendor_spent_to_date': '10'} for i in range(start, min(start + size, n + 1))]
            return n, rows
        job.pin_page = fake
    job.time = types.SimpleNamespace(sleep=lambda s: None, time=lambda: 0)
    return job, pg, calls


def test_a_shared_pin_is_narrowed_by_the_vendors_own_code_and_never_by_a_guess():
    job, _, _ = _load_job()
    fms = {'curriculum associates llc': '0000123'}
    keys, left = job.pin_keys([
        ('MA1', 'LAP00', ['Curriculum Associates LLC ', None]),     # folded like vendorids.key
        ('MA2', 'LAP00', ['ACME (two FMS codes)', 'ACME INC']),    # not in the unique map
        ('MA3', '-', ['Curriculum Associates LLC']),               # no PIN at all
        ('MA4', 'LAP00', [None, 'CURRICULUM ASSOCIATES LLC']),     # Checkbook's own name resolves too
    ], fms)
    assert keys == {('LAP00', '0000123'): ['MA1', 'MA4'], ('LAP00', None): ['MA2']}
    assert left == ['MA3']


def test_the_fms_map_keeps_only_names_with_exactly_one_code():
    sql = VIDS[VIDS.index('FMS_SQL = """'):]
    assert 'HAVING count(DISTINCT "FMS Vendor Code") = 1' in sql, \
        'without the guard an ambiguous name fetches another company\'s orders'
    assert "lower(trim(\"Vendor Name\"))" in sql, 'the folding must match vendorids.key'


def test_only_orders_of_the_pages_masters_are_kept_and_ids_are_normalized():
    job, _, _ = _load_job()
    kids = job.children_of([
        {'prime_contract_id': 'DO1-040-111', 'parent_contract_id': 'MA1-040-1'},
        {'prime_contract_id': 'DO1-040-222', 'parent_contract_id': 'MA1-040-9'},   # another master
        {'prime_contract_id': 'MA1-040-1', 'parent_contract_id': '-'},             # the master itself
    ], {'MA10401'})
    assert list(kids) == ['DO1040111'] and kids['DO1040111']['parent'] == 'MA10401'


def test_a_large_pin_without_a_vendor_code_is_counted_never_fetched():
    job, _, calls = _load_job({('OGS00', None): 613013, ('R1', 'C1'): 3})
    job.pin_keys = lambda mp, fms: ({('OGS00', None): ['MA10401'], ('R1', 'C1'): ['MA10401']}, [])
    args = types.SimpleNamespace(apply=False, sample=20, delay=0, wait_hours=0)
    resolved, fetched, searched, left = asyncio.run(job.pin_pass([('MA10401', 'x', [])], args, 0))
    assert ('OGS00', None, 1, 1) in calls, 'the shared PIN must be sized with a one-record request'
    assert not [c for c in calls if c[0] == 'OGS00' and c[3] > 1], 'the shared PIN was fetched whole'
    assert left == ['MA10401'] and searched == 1 and fetched == 3 and len(resolved) == 3


def test_a_search_is_paged_to_its_record_count():
    job, _, calls = _load_job({('R1', 'C1'): 45000})
    job.pin_keys = lambda mp, fms: ({('R1', 'C1'): ['MA10401']}, [])
    args = types.SimpleNamespace(apply=False, sample=20, delay=0, wait_hours=0)
    resolved, fetched, _, _ = asyncio.run(job.pin_pass([('MA10401', 'x', [])], args, 0))
    assert [c[2] for c in calls] == [1, 20001, 40001] and fetched == 45000 and len(resolved) == 45000


def test_the_dry_run_pin_pass_writes_nothing_and_apply_writes_one_batch():
    job, pg, _ = _load_job({('R1', 'C1'): 3})
    job.pin_keys = lambda mp, fms: ({('R1', 'C1'): ['MA10401']}, [])
    dry = types.SimpleNamespace(apply=False, sample=20, delay=0, wait_hours=0)
    asyncio.run(job.pin_pass([('MA10401', 'x', [])], dry, 0))
    assert pg.execute.await_count == 0, 'the dry run wrote to Postgres'
    asyncio.run(job.pin_pass([('MA10401', 'x', [])], types.SimpleNamespace(**{**vars(dry), 'apply': True}), 0))
    sql, params = pg.execute.await_args_list[0].args
    assert sql == job.UPSERT_PIN_ORDERS and params[0] == ['DO1040R1C11', 'DO1040R1C12', 'DO1040R1C13']
    assert params[1] == ['MA10401'] * 3 and params[4] == ['10.0'] * 3


def test_the_upsert_never_blanks_the_per_order_lookups_purpose():
    set_clause = JOB[JOB.index('UPSERT_PIN_ORDERS = ('):JOB.index('async def pin_pass(')]
    assert 'purpose=' not in set_clause


def test_the_pass_records_one_manifest_and_a_broken_search_fails_the_run():
    body = JOB[JOB.index('async def pin_pass('):JOB.index('def _fy_of(')]
    assert 'take_pages()' in body and 'write_page_manifest(' in body
    assert body.count('provenance.record(') == 1 and '"status": "incremental"' in body
    main = JOB[JOB.index('async def main('):]
    assert main.index('await pin_pass(') < main.index('todo = [k for k, _ in orders if k not in by_pin'), \
        'the per-order lookup must run only on what the PIN pass left'
    assert 'if pin_searched and pin_fetched == 0:' in main and 'sys.exit(4)' in main


# ---- order PINs (2026-10-16): Mythics' orders sit under PINs that are not its own ----

def test_order_pins_come_from_this_run_stored_pins_and_at_most_three_lookups_per_master():
    job, pg, _ = _load_job()
    pg.select_safe = mock.AsyncMock(return_value=[
        {'m': 'M1', 'o': 'DO1', 'pin': 'P-STORED'},
        {'m': 'M1', 'o': 'DO2', 'pin': None}, {'m': 'M1', 'o': 'DO3', 'pin': None},
        {'m': 'M1', 'o': 'DO4', 'pin': None}, {'m': 'M1', 'o': 'DO5', 'pin': None},   # 4th unknown: not asked
        {'m': 'M1', 'o': 'DO9', 'pin': None},                                        # found this run: not asked
    ])
    asked = []
    job._record = lambda oid, d, a: asked.append(oid) or {'prime_contract_pin': f'P-{oid}', 'parent_contract_id': 'M1'}
    resolved = {'DO9': {'parent': 'M1', 'prime_contract_pin': 'P-RUN'}}
    args = types.SimpleNamespace(apply=True, sample=20, delay=0, wait_hours=0)
    learned, extra = asyncio.run(job.order_pins({'M1'}, resolved, {'P-RUN'}, args, 0))
    assert asked == ['DO2', 'DO3', 'DO4'], 'ORDER_PIN_SAMPLE caps the lookups per master, largest first'
    assert learned == {'DO2': 'P-DO2', 'DO3': 'P-DO3', 'DO4': 'P-DO4'}
    assert set(extra) == {'P-STORED', 'P-DO2', 'P-DO3', 'P-DO4'}, 'an already-searched PIN is not searched again'
    assert extra['P-STORED'] == ['M1']


def test_a_small_order_pin_is_fetched_whole_so_orders_under_an_old_vendor_name_are_found():
    """Mythics: most orders were paid to "MYTHICS INC", a name (and code) the master no longer has."""
    job, pg, calls = _load_job({('OWN', 'C1'): 2, ('ORDERPIN', None): 5})
    job.pin_keys = lambda mp, fms: ({('OWN', 'C1'): ['MA10401']}, [])

    async def fake_order_pins(page_ids, resolved, searched, args, deadline):
        assert searched == {'OWN'}
        return {}, {'ORDERPIN': ['MA10401']}
    job.order_pins = fake_order_pins
    args = types.SimpleNamespace(apply=False, sample=20, delay=0, wait_hours=0)
    resolved, fetched, searched, _ = asyncio.run(job.pin_pass([('MA10401', 'OWN', [])], args, 0))
    assert ('ORDERPIN', None, 1, 1) in calls and ('ORDERPIN', None, 1, job.PIN_PAGE) in calls, \
        'a small order PIN must be sized, then fetched whole (no vendor code)'
    assert searched == 2 and len(resolved) == 7


def test_a_stored_pin_is_never_blanked_and_the_per_order_lookup_stores_it():
    assert 'pin=coalesce(EXCLUDED.pin, checkbook_order_parent.pin)' in JOB
    main = JOB[JOB.index('async def main('):]
    assert 'cb_spent_to_date, pin, checked_at) VALUES ($1,$2,$3,$4,$5,$6,$7,$8, now())' in main
    assert '"ALTER TABLE checkbook_order_parent ADD COLUMN IF NOT EXISTS pin text"' in JOB


def test_a_masters_own_shared_pin_without_a_code_is_fetched_whole_up_to_the_shared_cap():
    """Apex, Voyager Sopris, Follett (2026-10-17): no FMS code, own PIN LAP00 or B2172."""
    job, _, calls = _load_job({('LAP00', None): 152746, ('OGS00', None): 613013})
    job.pin_keys = lambda mp, fms: ({('LAP00', None): ['MA10401'], ('OGS00', None): ['MA10401']}, [])

    async def no_order_pins(*a):
        return {}, {}
    job.order_pins = no_order_pins
    args = types.SimpleNamespace(apply=False, sample=20, delay=0, wait_hours=0)
    resolved, fetched, searched, left = asyncio.run(job.pin_pass([('MA10401', 'x', [])], args, 0))
    assert [c[2] for c in calls if c[0] == 'LAP00' and c[3] > 1] == [1, 20001, 40001, 60001, 80001, 100001, 120001, 140001]
    assert not [c for c in calls if c[0] == 'OGS00' and c[3] > 1], 'OGS00 is above the shared cap'
    assert fetched == 152746 and searched == 1
    assert job.SHARED_PIN_WHOLE_MAX < 613013 and job.PIN_WHOLE_MAX == 20000


# ---- CTA task orders (2026-10-17): Gartner's and Dataminr's masters buy only through them ----

def test_cta_task_orders_are_candidates_and_their_agency_is_read_after_any_prefix():
    import re as _re
    job, _, _ = _load_job()
    assert _re.match(job.ORDER_ID, 'CTA1857201234567') and _re.match(job.ORDER_ID, 'DO1040201234567')
    assert not _re.match(job.ORDER_ID, 'CT1017201234567'), 'an ordinary contract is never an order'
    for oid, ag in (('DO1-040-20201234567', '040'), ('PON1040201234567', '040'),
                    ('CTA1-017-20201234567', '017'), ('CTA1857201234567', '857'), ('MMA1-857-20146201066', '857')):
        assert job._agency_of(oid) == ag, oid
        if not oid.startswith('MMA'):
            assert _re.match(job.ORDER_AGENCY_RE, job._norm(oid)).group(1) == ag, oid


# ---- per-master totals (2026-10-17): the job totals, the api only reads ----

def test_master_totals_count_city_payments_by_year_agency_payee_and_order(tmp_path):
    import importlib.util as iu
    duckdb = __import__('pytest').importorskip('duckdb')
    job, _, _ = _load_job()
    sg = iu.spec_from_file_location('_sg_tot', os.path.join(API, 'modules', 'spendgrain.py'))
    spendgrain = iu.module_from_spec(sg); sg.loader.exec_module(spendgrain)
    job.spendgrain = spendgrain
    rows = [  # contract_id, issue_date, amount, payee, sub_vendor, fiscal_year
        ('DO1', '2024-08-15', 100.0, 'DELL', 'No', 2025),
        ('DO1', '2025-09-20', 250.0, 'DELL', 'No', 2026),
        ('DO1', '2025-10-10', 400.0, 'A SUB INC', 'Yes', 2026),      # sub-vendor: never City paid
        ('DO2', '2025-09-01', 30.0, 'SHI', 'No', 2026),
        ('DO9', '2025-09-01', 999.0, 'NOT LINKED', 'No', 2026),       # not an order of a traced master
    ]
    base = tmp_path / 'spending'
    con = duckdb.connect()
    for fy in (2025, 2026):
        d = base / f'fiscal_year={fy}'
        d.mkdir(parents=True)
        vals = ', '.join("('%s','%s',%s,'%s','%s',%s)" % r for r in rows if r[5] == fy)
        con.execute(f"COPY (SELECT * FROM (VALUES {vals}) AS t(contract_id, issue_date, check_amount, payee_name, "
                    f"sub_vendor, fiscal_year)) TO '{d}/chunk_0001.parquet' (FORMAT PARQUET)")
    con.close()
    links = [('DO1', 'MA1', 'Fire Department'), ('DO2', 'MA1', 'Police Department'), ('DO3', 'MA2', 'DOE')]
    job.time = __import__('time')          # _load_job's stub has no strftime
    t, stats = job.compute_master_totals(links, lake=str(base))
    total = {r[0]: r for r in t['master_paid_total']}
    assert total['MA1'][1:4] == (380.0, 2, 2), 'City payments only: 100 + 250 + 30, never the 400 sub row'
    assert total['MA2'][1:4] == (0, 0, 1), 'a linked order with no payment counts as linked, paid 0'
    assert sorted(t['master_paid_year']) == [('MA1', 2025, 100.0, 1), ('MA1', 2026, 280.0, 2)]
    assert sorted(t['master_paid_agency']) == [('MA1', 'Fire Department', 1, 350.0), ('MA1', 'Police Department', 1, 30.0)]
    assert sorted(t['master_paid_payee']) == [('MA1', 'DELL', 1, 350.0), ('MA1', 'SHI', 1, 30.0)]
    assert [r[1] for r in sorted(t['master_top_orders'], key=lambda r: r[5])] == ['DO1', 'DO2']
    assert not any(r[0] == 'MA1' and r[1] == 'A SUB INC' for r in t['master_paid_payee'])
    assert stats['links'] == 3 and stats['as_of'] == '2025-10-10', stats


def test_the_totals_swap_in_one_transaction_and_only_on_apply():
    body = JOB[JOB.index('async def write_master_totals('):JOB.index('def _pgtype(')]
    assert 'f"BEGIN; {swap}; COMMIT"' in body and '_new' in body
    main = JOB[JOB.index('async def main('):]
    i = main.index('await write_master_totals(totals)')
    assert 'if args.apply:' in main[i - 60:i], 'the dry run must write no totals'
    assert 'if links and paid_masters == 0:' in main and 'sys.exit(5)' in main


def test_no_city_payment_matched_exits_before_the_totals_are_swapped_in():
    # The exit-5 guard ran AFTER the swap: the pages read "$0 paid" for every master.
    main = JOB[JOB.index('async def main('):]
    assert main.index('sys.exit(5)') < main.index('await write_master_totals(totals)')


def _write(job, pg, live, new_rows):
    """write_master_totals against a live master_paid_total of `live` (None: no table)."""
    pg.select_safe = mock.AsyncMock(side_effect=[[{'t': live is not None}]] + ([[live]] if live else []))
    pg.execute.reset_mock()
    totals = {'master_paid_total': [(f'MA{i}', p, 1, 1, '2026-10-01') for i, p in enumerate(new_rows)]}
    asyncio.run(job.write_master_totals(totals))


def test_a_totals_set_that_shrinks_the_live_one_is_refused_before_anything_is_written():
    import pytest
    job, pg, _ = _load_job()
    # The masters list came back unavailable: 346 masters' totals against 1,166 live.
    with pytest.raises(SystemExit, match='refusing to swap'):
        _write(job, pg, {'n': 1166, 'paid': 900e6}, [2e6] * 346)
    assert not pg.execute.called
    # The lake join broke: every master's paid is 0.
    with pytest.raises(SystemExit, match='refusing to swap'):
        _write(job, pg, {'n': 1166, 'paid': 900e6}, [0] * 1166)
    assert not pg.execute.called
    # A normal month, and a first run with no live table, swap.
    _write(job, pg, {'n': 1166, 'paid': 900e6}, [0.8e6] * 1170)
    assert any('COMMIT' in c.args[0] for c in pg.execute.call_args_list)
    _write(job, pg, None, [1.0] * 3)
    assert any('COMMIT' in c.args[0] for c in pg.execute.call_args_list)


def test_an_unavailable_masters_list_stops_the_run_instead_of_tracing_the_page_alone():
    import json
    import pytest
    job, _, _ = _load_job()

    def answer(payload):
        resp = mock.MagicMock()
        resp.__enter__.return_value = io.BytesIO(json.dumps(payload).encode())
        return mock.patch.object(job.urllib.request, 'urlopen', return_value=resp)

    for payload in ({'available': False}, {'available': True, 'rows': []}):
        with answer(payload), pytest.raises(SystemExit, match='masters list'):
            job.masters_from_list()
    with answer({'available': True, 'rows': [{'contract_id': 'MA1-040-1'}]}):
        assert [m['normalized_contract_id'] for m in job.masters_from_list()] == ['MA10401']
