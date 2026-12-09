"""A solicitation's resulting contracts are matched on the EPIN PREFIX.

2026-10-05: the solicitation page joined `contracts.epin = solicitations."EPIN"`.
A solicitation's EPIN is 10 characters; a contract's is that plus an award
suffix, so it matched 0 of 12,379 solicitations and every page read
"Resulting Contracts 0". modules/solicitationlink owns the relation."""
import importlib.util
import os

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
ROOT = os.path.dirname(API)
_spec = importlib.util.spec_from_file_location("solicitationlink", os.path.join(API, "modules", "solicitationlink.py"))
sl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sl)


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def test_the_relation_is_the_ten_character_prefix():
    for contract_epin, sol in (("83627W0007001", "83627W0007"), ("85023B0063001C011", "85023B0063"),
                               ("84120B8203KXLC007", "84120B8203")):
        assert contract_epin[:sl.PREFIX_LEN] == sol
    assert sl.contracts_where("$1") == "left(epin, 10) = $1" and sl.KEY == "left(epin, 10)"
    assert sl.contracts_where("$1", "c") == "left(c.epin, 10) = $1"


def test_the_index_is_spelled_exactly_like_the_query():
    """An expression index the query spells differently is ignored by the planner."""
    import data_scheduler as s
    assert ("idx_contracts_solicitation_epin", sl.KEY) in s.TABLE_INDEXES["contracts"]


def test_the_page_and_the_tool_use_the_relation_never_equality():
    src = _read("api/routers/oce.py")
    fn = src[src.index("async def get_solicitation("):src.index("@router.get", src.index("async def get_solicitation("))]
    assert "solicitationlink.contracts_where(" in fn and "WHERE epin = $1" not in fn
    assert "contractgrain.current_sql(where)" in fn, "one row per contract"
    mcp = _read("api/mcp_server.py")
    blk = mcp[mcp.index("# Check for resulting contracts"):][:900]
    assert 'solicitationlink.contracts_where("$1", "c")' in blk and "LIKE" not in blk
    view = _read("app/resources/views/procurement/solicitation_profile.blade.php")
    assert "ContractAmount::cell(" in view and "number_format($c['award_amount'] ?? 0)" not in view
