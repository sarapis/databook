"""Technology vendors are ranked on COMMITTED money; ceilings are shown apart.

2026-10-05 (eval V01): the vendors list summed a master agreement's authorized
limit into each vendor's "awarded" figure, so CDW led at $3,007.0M on one $3.0B
master (MA1-858-20268807651) that is headroom, not money."""
import os

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
ROOT = os.path.dirname(API)


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def _vendors_fn():
    src = _read("api/routers/oce.py")
    return src[src.index("    async def _vendors():"):src.index("    async def _contracts():")]


def test_the_ranking_and_the_figure_exclude_master_agreements():
    fn = _vendors_fn()
    assert "contractkind.sql_is_master('c.contract_id')" in fn
    assert "AND NOT ({master})), 0) AS tech_committed" in fn and "AND ({master})), 0) AS tech_ceiling" in fn
    assert "sort_col = ('tech_committed' if vendor_sort == 'amount'" in fn
    assert "'total_awarded': float(r['tech_committed'] or 0)" in fn and "'total_ceiling':" in fn


def test_every_vendor_table_and_the_tool_say_committed_and_show_the_limit_apart():
    for v in ("app/resources/views/procurement/digital-reform-vendors.blade.php",
              "app/resources/views/procurement/partials/vendors-book.blade.php",
              "app/resources/views/org_digital_services.blade.php"):
        t = _read(v)
        assert "total_ceiling" in t and "registered amount" in t and "Committed" in t, v
    mcp = _read("api/mcp_server.py")
    assert "committed {_ds_m(r.get('total_awarded'))}" in mcp and "never added" in mcp


def test_how_vendors_get_in_counts_committed_money_and_shows_ceilings_apart():
    src = _read("api/routers/oce.py")
    fn = src[src.index("    async def _vendor_methods():"):][:4000]
    assert "FILTER (WHERE NOT ({m})), 0) AS v" in fn and "FILTER (WHERE {m}), 0) AS ceil" in fn
    assert "ORDER BY vendor_name, v DESC, ceil DESC, pm" in fn, "dominance by committed, ceiling only as fallback"
    assert '"ceiling": float(r["ceiling"] or 0)' in fn
