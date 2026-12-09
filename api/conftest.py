"""Shared pytest fixtures for Databook API tests.

Uses httpx.AsyncClient with FastAPI's ASGI transport to test endpoints
without starting a real server or connecting to a database.

Strategy: We need to import main.py which has deep dependency chains
(postgrex -> config -> env.yaml, etc.). Rather than fighting those
imports, we install the API's dependencies and run from the api/ dir.
"""

import os
import sys
from unittest.mock import AsyncMock, patch, MagicMock

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

# ── A linear ast.get_source_segment for the source-scanning guard tests ──
# The stdlib version re-splits the WHOLE source into lines on every call, so a
# guard that asks for the segment of each string node in a big router is
# quadratic: measured 2026-11-04, two guards (test_committed_money_sums,
# test_contract_count_grain) spent 140s of the suite's 200s there (49,126 calls),
# and that was most of CI's billed minutes. Same result, lines split once per
# source — test_fast_source_segment.py pins it to the stdlib's output.
import ast as _ast  # noqa: E402
import functools as _functools  # noqa: E402

_STDLIB_GET_SOURCE_SEGMENT = _ast.get_source_segment


@_functools.lru_cache(maxsize=32)
def _source_lines(source):
    return tuple(_ast._splitlines_no_ff(source))


def _fast_get_source_segment(source, node, *, padded=False):
    try:
        if node.end_lineno is None or node.end_col_offset is None:
            return None
        lineno, end_lineno = node.lineno - 1, node.end_lineno - 1
        col_offset, end_col_offset = node.col_offset, node.end_col_offset
    except AttributeError:
        return None
    lines = _source_lines(source)
    if end_lineno == lineno:
        return lines[lineno].encode()[col_offset:end_col_offset].decode()
    padding = _ast._pad_whitespace(lines[lineno].encode()[:col_offset].decode()) if padded else ""
    first = padding + lines[lineno].encode()[col_offset:].decode()
    last = lines[end_lineno].encode()[:end_col_offset].decode()
    return "".join([first, *lines[lineno + 1:end_lineno], last])


_ast.get_source_segment = _fast_get_source_segment

# Ensure api/ is on sys.path so local modules resolve.
_api_dir = os.path.dirname(os.path.abspath(__file__))
if _api_dir not in sys.path:
    sys.path.insert(0, _api_dir)

# Stub out problematic modules that require external state (database,
# config files) before any app code is imported.
# This lets us test routes without env.yaml or a running Postgres.

# Create a mock Config module
_mock_config = MagicMock()
_mock_config.Config.fastapi = {"key": "test-secret-key"}
_mock_config.Config.db = {
    "user": "test",
    "pwd": "test",
    "dbname": "test",
    "host": "localhost",
}
sys.modules.setdefault("config", _mock_config)

# Create mock User module
_mock_user_mod = MagicMock()
sys.modules.setdefault("user", _mock_user_mod)

# Create mock autoload
_mock_autoload = MagicMock()
sys.modules.setdefault("modules", _mock_autoload)
sys.modules.setdefault("modules.autoload", _mock_autoload)

# Create mock postgrex with async model
_mock_postgrex = MagicMock()
_mock_postgrex.PostgresModelAsync.connect = AsyncMock()
_mock_postgrex.PostgresModelAsync.disconnect = AsyncMock()
_mock_postgrex.PostgresModelAsync.select = AsyncMock(return_value={"rows": []})
_mock_postgrex.PostgresModelAsync.select_safe = AsyncMock(return_value=[{"c": 0}])
_mock_postgrex.CsvDataset = MagicMock()
sys.modules.setdefault("postgrex", _mock_postgrex)
sys.modules.setdefault("modules.postgrex", _mock_postgrex)
sys.modules.setdefault("modules.postgrex.asyncmodel", _mock_postgrex)

# modules.duckpool is deliberately NOT mocked. It is pure stdlib (a dedicated
# ThreadPoolExecutor for DuckDB work — see modules/duckpool.py) with no external
# state, and tests/test_duckpool.py asserts its real thread behaviour, which is what
# keeps blocking Parquet scans off the executor asyncpg needs for DNS. The "modules"
# MagicMock above would otherwise swallow the import.
import importlib.util as _ilu  # noqa: E402

_duckpool_spec = _ilu.spec_from_file_location(
    "modules.duckpool", os.path.join(_api_dir, "modules", "duckpool.py")
)
_duckpool = _ilu.module_from_spec(_duckpool_spec)
_duckpool_spec.loader.exec_module(_duckpool)
sys.modules.setdefault("modules.duckpool", _duckpool)
# ...and hang it off the mocked "modules" package too, so `from modules import
# duckpool` resolves to the real module instead of a MagicMock attribute.
_mock_autoload.duckpool = _duckpool

# modules.orgfilter is NOT mocked either, for the same reason: pure stdlib
# (logging only — see modules/orgfilter.py) and its real behaviour IS the thing
# under test. It decides whether `AND retired_at IS NULL` is appended to every
# org query; get that wrong and org search silently returns nothing instead of
# erroring, so a MagicMock standing in for it would hide the very bug the tests
# exist to catch.
_orgfilter_spec = _ilu.spec_from_file_location(
    "modules.orgfilter", os.path.join(_api_dir, "modules", "orgfilter.py")
)
_orgfilter = _ilu.module_from_spec(_orgfilter_spec)
_orgfilter_spec.loader.exec_module(_orgfilter)
sys.modules.setdefault("modules.orgfilter", _orgfilter)
_mock_autoload.orgfilter = _orgfilter

# modules.mcpprivate is NOT mocked: it is the one REVOKE-and-prove step every private store
# runs (review 2026-11-23 Q1). A MagicMock would make every REVOKE a silent no-op under test,
# the very failure it exists to catch.
_mcpprivate_spec = _ilu.spec_from_file_location(
    "modules.mcpprivate", os.path.join(_api_dir, "modules", "mcpprivate.py")
)
_mcpprivate = _ilu.module_from_spec(_mcpprivate_spec)
_mcpprivate_spec.loader.exec_module(_mcpprivate)
sys.modules.setdefault("modules.mcpprivate", _mcpprivate)
_mock_autoload.mcpprivate = _mcpprivate

# modules.toolguide is NOT mocked: pure data (each MCP tool group's summary, each tool's "Use when..."
# line, #1617) that mcp_server.py puts in every tool's description; a MagicMock there would publish
# mocks as descriptions.
_toolguide_spec = _ilu.spec_from_file_location(
    "modules.toolguide", os.path.join(_api_dir, "modules", "toolguide.py")
)
_toolguide = _ilu.module_from_spec(_toolguide_spec)
_toolguide_spec.loader.exec_module(_toolguide)
sys.modules.setdefault("modules.toolguide", _toolguide)
_mock_autoload.toolguide = _toolguide

# modules.orgprivate is NOT mocked either: pure stdlib, and a MagicMock's strip()
# would replace every org payload with a mock (it removes the register's private
# columns from the public org endpoints; test_org_private_columns.py).
_orgprivate_spec = _ilu.spec_from_file_location(
    "modules.orgprivate", os.path.join(_api_dir, "modules", "orgprivate.py")
)
_orgprivate = _ilu.module_from_spec(_orgprivate_spec)
_orgprivate_spec.loader.exec_module(_orgprivate)
sys.modules.setdefault("modules.orgprivate", _orgprivate)
_mock_autoload.orgprivate = _orgprivate

# modules.orgname is NOT mocked either: pure stdlib; its SQL expression is spliced into
# org queries, and a MagicMock would put "<MagicMock ...>" into them (test_org_shown_name.py).
_orgname_spec = _ilu.spec_from_file_location(
    "modules.orgname", os.path.join(_api_dir, "modules", "orgname.py")
)
_orgname = _ilu.module_from_spec(_orgname_spec)
_orgname_spec.loader.exec_module(_orgname)
sys.modules.setdefault("modules.orgname", _orgname)
sys.modules.setdefault("orgname", _orgname)
_mock_autoload.orgname = _orgname

# modules.orgtext is NOT mocked either: pure stdlib, and a MagicMock's clean() would replace
# every org payload with a mock (it makes the descriptions' literal \n real; test_org_text.py).
_orgtext_spec = _ilu.spec_from_file_location(
    "modules.orgtext", os.path.join(_api_dir, "modules", "orgtext.py")
)
_orgtext = _ilu.module_from_spec(_orgtext_spec)
_orgtext_spec.loader.exec_module(_orgtext)
sys.modules.setdefault("modules.orgtext", _orgtext)
_mock_autoload.orgtext = _orgtext

# modules.personid is NOT mocked either: pure stdlib; its hash IS a person page's id, minted
# by search_people, resolved by get_person and linked by the MCP (test_person_lookup_no_fallback.py).
_personid_spec = _ilu.spec_from_file_location(
    "modules.personid", os.path.join(_api_dir, "modules", "personid.py")
)
_personid = _ilu.module_from_spec(_personid_spec)
_personid_spec.loader.exec_module(_personid)
sys.modules.setdefault("modules.personid", _personid)
_mock_autoload.personid = _personid

# modules.cityday is NOT mocked either: pure stdlib; the exam endpoints and the title rollup
# take New York's date from it (test_review_lows_exams_2026_11_20.py).
_cityday_spec = _ilu.spec_from_file_location(
    "modules.cityday", os.path.join(_api_dir, "modules", "cityday.py")
)
_cityday = _ilu.module_from_spec(_cityday_spec)
_cityday_spec.loader.exec_module(_cityday)
sys.modules.setdefault("modules.cityday", _cityday)
_mock_autoload.cityday = _cityday

# modules.datetext is NOT mocked either: pure stdlib, and it IS the one date format a reader sees (owner, 2026-12-04);
# every module writing a sentence or label takes its dates from it (test_date_text.py, test_one_date_format.py).
_datetext_spec = _ilu.spec_from_file_location(
    "modules.datetext", os.path.join(_api_dir, "modules", "datetext.py")
)
_datetext = _ilu.module_from_spec(_datetext_spec)
_datetext_spec.loader.exec_module(_datetext)
sys.modules.setdefault("modules.datetext", _datetext)
sys.modules.setdefault("datetext", _datetext)
_mock_autoload.datetext = _datetext

# modules.examcontext is NOT mocked either: pure stdlib; /get/exams attaches each window's
# title figures with it (test_exam_context.py).
_examcontext_spec = _ilu.spec_from_file_location(
    "modules.examcontext", os.path.join(_api_dir, "modules", "examcontext.py")
)
_examcontext = _ilu.module_from_spec(_examcontext_spec)
_examcontext_spec.loader.exec_module(_examcontext)
sys.modules.setdefault("modules.examcontext", _examcontext)
_mock_autoload.examcontext = _examcontext

# modules.jobpostings is NOT mocked either: pure SQL text; the title rollup's open postings
# and a title's Job Opportunities tab both read it (test_title_jobs_tab.py).
_jobpostings_spec = _ilu.spec_from_file_location(
    "modules.jobpostings", os.path.join(_api_dir, "modules", "jobpostings.py")
)
_jobpostings = _ilu.module_from_spec(_jobpostings_spec)
_jobpostings_spec.loader.exec_module(_jobpostings)
sys.modules.setdefault("modules.jobpostings", _jobpostings)
_mock_autoload.jobpostings = _jobpostings

# modules.payspread is NOT mocked either: pure stdlib; a title's pay bands, City-wide and at
# one agency with the minimum cell rule (test_pay_spread_at_agency.py).
_payspread_spec = _ilu.spec_from_file_location(
    "modules.payspread", os.path.join(_api_dir, "modules", "payspread.py")
)
_payspread = _ilu.module_from_spec(_payspread_spec)
_payspread_spec.loader.exec_module(_payspread)
sys.modules.setdefault("modules.payspread", _payspread)
_mock_autoload.payspread = _payspread

# modules.orgcore is NOT mocked either: pure stdlib (collections only) and its
# real behaviour is under test — it assembles the normalizer's matching
# dictionary, where a MagicMock would happily "emit" a feed that orphans 2,588
# manual match rows.
_orgcore_spec = _ilu.spec_from_file_location(
    "modules.orgcore", os.path.join(_api_dir, "modules", "orgcore.py")
)
_orgcore = _ilu.module_from_spec(_orgcore_spec)
_orgcore_spec.loader.exec_module(_orgcore)
sys.modules.setdefault("modules.orgcore", _orgcore)
_mock_autoload.orgcore = _orgcore

# modules.sourcedupes is NOT mocked either: pure stdlib (a dict and two string
# builders) and its real return value IS the SQL. It decides whether a query
# reads `schoollocations` raw — which the City publishes with 59 duplicate rows,
# doubling every joined figure — or through `SELECT DISTINCT *`. A MagicMock
# would interpolate its repr into the FROM clause, which is both invalid SQL and
# indistinguishable, to a test, from the un-deduped table it exists to replace.
_sourcedupes_spec = _ilu.spec_from_file_location(
    "modules.sourcedupes", os.path.join(_api_dir, "modules", "sourcedupes.py")
)
_sourcedupes = _ilu.module_from_spec(_sourcedupes_spec)
_sourcedupes_spec.loader.exec_module(_sourcedupes)
sys.modules.setdefault("modules.sourcedupes", _sourcedupes)
_mock_autoload.sourcedupes = _sourcedupes

# modules.spendgrain is NOT mocked either: three strings and a function, and the
# strings ARE the SQL that keeps a prime-reported sub-vendor payment out of every
# City-paid figure. A MagicMock would interpolate its repr into the WHERE clause.
_spendgrain_spec = _ilu.spec_from_file_location(
    "modules.spendgrain", os.path.join(_api_dir, "modules", "spendgrain.py")
)
_spendgrain = _ilu.module_from_spec(_spendgrain_spec)
_spendgrain_spec.loader.exec_module(_spendgrain)
sys.modules.setdefault("modules.spendgrain", _spendgrain)
_mock_autoload.spendgrain = _spendgrain

# modules.masterfigures is NOT mocked either: stdlib only, and `as_of` takes the
# database as an argument and never raises. Its real `sql_registered` IS the SQL that
# keeps a contract still in approval out of a "registered" count, and a MagicMock
# `as_of` cannot be awaited, so every Products endpoint (which dates its master
# figures with it) would fail under a mock.
_masterfigures_spec = _ilu.spec_from_file_location(
    "modules.masterfigures", os.path.join(_api_dir, "modules", "masterfigures.py")
)
_masterfigures = _ilu.module_from_spec(_masterfigures_spec)
_masterfigures_spec.loader.exec_module(_masterfigures)
sys.modules.setdefault("modules.masterfigures", _masterfigures)
_mock_autoload.masterfigures = _masterfigures

# modules.procmethod is NOT mocked either: one dict and a function, and its real
# return value IS the route a contract is grouped and filtered under. A MagicMock
# returns one shared object for every method, so every row would "match" every
# route filter — exactly the drill-down/slice disagreement it exists to prevent.
_procmethod_spec = _ilu.spec_from_file_location(
    "modules.procmethod", os.path.join(_api_dir, "modules", "procmethod.py")
)
_procmethod = _ilu.module_from_spec(_procmethod_spec)
_procmethod_spec.loader.exec_module(_procmethod)
sys.modules.setdefault("modules.procmethod", _procmethod)
_mock_autoload.procmethod = _procmethod

# modules.titlenames is NOT mocked either (2026-10-27): dependency-free, and its async
# full_names() is awaited by the title endpoints, search and MCP; a MagicMock cannot be
# awaited. Its real lookup returns {} whenever the (mocked) database gives no rows.
_titlenames_spec = _ilu.spec_from_file_location(
    "modules.titlenames", os.path.join(_api_dir, "modules", "titlenames.py")
)
_titlenames = _ilu.module_from_spec(_titlenames_spec)
_titlenames_spec.loader.exec_module(_titlenames)
sys.modules.setdefault("modules.titlenames", _titlenames)
_mock_autoload.titlenames = _titlenames

# modules.errfmt is NOT mocked either: pure stdlib and its real behaviour is
# exactly what is under test. It exists because `print(f"...error: {e}")` logged
# an EMPTY message for every timeout (str(TimeoutError()) == ''), so a MagicMock —
# whose str() is a cheerful non-empty repr — would make the empty-message bug
# untestable by papering over the one property that matters.
_errfmt_spec = _ilu.spec_from_file_location(
    "modules.errfmt", os.path.join(_api_dir, "modules", "errfmt.py")
)
_errfmt = _ilu.module_from_spec(_errfmt_spec)
_errfmt_spec.loader.exec_module(_errfmt)
sys.modules.setdefault("modules.errfmt", _errfmt)
_mock_autoload.errfmt = _errfmt

# modules.provenance is NOT mocked: it hashes the raw City bytes the scheduler
# fetched, and a MagicMock digest would let a load "carry" a hash of nothing
# (tests/test_provenance.py). Stdlib only, apart from errfmt (loaded above).
_provenance_spec = _ilu.spec_from_file_location(
    "modules.provenance", os.path.join(_api_dir, "modules", "provenance.py")
)
_provenance = _ilu.module_from_spec(_provenance_spec)
_provenance_spec.loader.exec_module(_provenance)
sys.modules.setdefault("modules.provenance", _provenance)
_mock_autoload.provenance = _provenance

# modules.rawarchive likewise: a MagicMock `configured()` is truthy, so every load
# would "archive" into a mock and no test could see what is stored.
_rawarchive_spec = _ilu.spec_from_file_location(
    "modules.rawarchive", os.path.join(_api_dir, "modules", "rawarchive.py")
)
_rawarchive = _ilu.module_from_spec(_rawarchive_spec)
_rawarchive_spec.loader.exec_module(_rawarchive)
sys.modules.setdefault("modules.rawarchive", _rawarchive)
_mock_autoload.rawarchive = _rawarchive

# modules.pagelog likewise (stdlib, archiving through the real rawarchive above): a
# MagicMock PageLog cannot be awaited, so a paged incremental Socrata load would fail
# under it (tests/test_scheduler_registry_truth.py).
_pagelog_spec = _ilu.spec_from_file_location(
    "modules.pagelog", os.path.join(_api_dir, "modules", "pagelog.py")
)
_pagelog = _ilu.module_from_spec(_pagelog_spec)
_pagelog_spec.loader.exec_module(_pagelog)
sys.modules.setdefault("modules.pagelog", _pagelog)
_mock_autoload.pagelog = _pagelog

# modules.answersources: its tool -> source map IS what answer records rest on.
_answersources_spec = _ilu.spec_from_file_location(
    "modules.answersources", os.path.join(_api_dir, "modules", "answersources.py")
)
_answersources = _ilu.module_from_spec(_answersources_spec)
_answersources_spec.loader.exec_module(_answersources)
sys.modules.setdefault("modules.answersources", _answersources)
_mock_autoload.answersources = _answersources

# ⚠ modules.apikey MUST NOT be mocked, and this is the strongest case of the
# three. It is pure stdlib (secrets + logging) and it decides AUTHENTICATION: a
# MagicMock's `.ok()` returns a truthy Mock, so every caller is authorised, and
# `require_editor` waves through an unauthenticated request. That is not a
# hypothetical — mocking it turned test_org_admin's
# `test_every_write_route_is_gated` green-adjacent (400 instead of 401, i.e. past
# auth and into validation) and made `test_a_reader_scope_may_not_edit` stop
# raising. A stub that FAILS OPEN in an auth test is worse than no test.
_apikey_spec = _ilu.spec_from_file_location(
    "modules.apikey", os.path.join(_api_dir, "modules", "apikey.py")
)
_apikey = _ilu.module_from_spec(_apikey_spec)
_apikey_spec.loader.exec_module(_apikey)
sys.modules.setdefault("modules.apikey", _apikey)
_mock_autoload.apikey = _apikey

# modules.jwtsecret is NOT mocked either: it picks the secret that SIGNS every login
# token (review 2026-11-14 L2). A MagicMock would hand LoginManager a Mock as its
# secret, and the split check would read as "split" because a Mock != the key.
_jwtsecret_spec = _ilu.spec_from_file_location(
    "modules.jwtsecret", os.path.join(_api_dir, "modules", "jwtsecret.py")
)
_jwtsecret = _ilu.module_from_spec(_jwtsecret_spec)
_jwtsecret_spec.loader.exec_module(_jwtsecret)
sys.modules.setdefault("modules.jwtsecret", _jwtsecret)
_mock_autoload.jwtsecret = _jwtsecret

# modules.vendorhq is NOT mocked: pure stdlib, and its real return values ARE the
# behaviour under test — which source wins for a vendor's HQ (review decision ->
# hand edit -> research -> PASSPort), which vendors the review queue flags, and
# what a reviewer may save. A MagicMock would "resolve" every vendor to a Mock.
_vendorhq_spec = _ilu.spec_from_file_location(
    "modules.vendorhq", os.path.join(_api_dir, "modules", "vendorhq.py")
)
_vendorhq = _ilu.module_from_spec(_vendorhq_spec)
_vendorhq_spec.loader.exec_module(_vendorhq)
sys.modules.setdefault("modules.vendorhq", _vendorhq)
_mock_autoload.vendorhq = _vendorhq

# modules.pgint is NOT mocked: it declares the Path/Query BOUNDS on every id
# parameter, and a MagicMock in an annotation would either break route
# registration or, worse, accept any value — the very bug it exists to stop
# (an out-of-int4 id reaching asyncpg, DATABOOK-API-3F). test_int_id_range.py.
_pgint_spec = _ilu.spec_from_file_location(
    "modules.pgint", os.path.join(_api_dir, "modules", "pgint.py")
)
_pgint = _ilu.module_from_spec(_pgint_spec)
_pgint_spec.loader.exec_module(_pgint)
sys.modules.setdefault("modules.pgint", _pgint)
_mock_autoload.pgint = _pgint

# Now import the app — all dependency chains are short-circuited.
from main import app  # noqa: E402


@pytest_asyncio.fixture
async def client():
    """Yield an async HTTP client wired to the FastAPI app."""
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest.fixture
def mock_select():
    """Patch PostgresModelAsync.select to return controlled data.

    Usage in tests:
        def test_example(mock_select):
            mock_select.return_value = {"rows": [{"id": 1}]}
    """
    with patch("main.select", new_callable=AsyncMock) as mocked:
        yield mocked


# ⚠⚠ pytest >= 9.2's monkeypatch reads an attribute's "old value" from the target's
# __dict__. A MagicMock's child (`modules.agencyalias.group_by_org`) is not in
# __dict__, so the UNDO deletes it, and the mock then marks the name deleted for good:
# every later test that reaches it fails with "has no attribute" (measured on CI,
# Python 3.14 + pytest 9.2.0, 2026-10-27: 11 failures in 6 files, order-dependent, so
# main passed by luck). pytest is unpinned in CI. After each test, clear those markers
# from the shared module mocks, so a test can never leave a name deleted for the next.
def _undelete_mock_children(m, depth=3):
    from unittest import mock as _m
    kids = m.__dict__.get("_mock_children") if isinstance(m, _m.NonCallableMock) else None
    if not isinstance(kids, dict):
        return
    for name, child in list(kids.items()):
        if child is _m._deleted:
            del kids[name]
        elif depth:
            _undelete_mock_children(child, depth - 1)


@pytest.fixture(autouse=True)
def _shared_module_mocks_keep_their_names():
    yield
    for shared in (_mock_autoload, _mock_config, _mock_user_mod, _mock_postgrex):
        _undelete_mock_children(shared)
