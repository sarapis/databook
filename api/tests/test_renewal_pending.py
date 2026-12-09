"""Renewal pending stays in the queue, marked (owner, 2026-10-05).

A contract whose registered term has ended, or that has no registered term, while
an amendment awaiting registration would run it past today, is RENEWAL PENDING:
in the Renewal Review Queue, in its own calendar bucket, and never "ends in -97
days". Its unregistered amount is never committed money (data_scheduler)."""
import importlib.util
import os

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
ROOT = os.path.dirname(API)
_spec = importlib.util.spec_from_file_location("licensewindow", os.path.join(API, "modules", "licensewindow.py"))
lw = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lw)
TODAY = "2026-10-05"


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def test_an_ended_term_with_a_pending_renewal_is_in_the_window():
    """CT1-056-20211413877 (Kofax): registered to 06/30/2026, in progress to 06/30/2027."""
    assert lw.is_renewal_pending("06/30/2026", "06/30/2027", TODAY)
    assert lw.is_expiring("06/30/2026", TODAY, "06/30/2027")
    assert not lw.is_expiring("06/30/2026", TODAY), "ended and nothing pending: out"


def test_no_registered_term_with_a_pending_amendment_is_in_the_window():
    assert lw.is_renewal_pending(None, "06/30/2031", TODAY), "a renewal in approval, whatever end it proposes"


def test_a_running_contract_or_a_stale_pending_date_is_not_renewal_pending():
    assert not lw.is_renewal_pending("06/30/2028", "06/30/2029", TODAY), "still running: the ordinary window"
    assert lw.is_expiring("06/30/2028", TODAY, "06/30/2029")
    assert not lw.is_renewal_pending("06/30/2026", "12/30/2022", TODAY), "a pending date already past"
    assert not lw.is_renewal_pending("06/30/2026", "", TODAY)


def test_the_sql_window_carries_the_same_branch():
    sql = lw.sql_clause("c")
    assert lw.sql_renewal_pending("c") in sql and "c.pending_end_date" in sql and " OR " in sql


def test_the_calendar_counts_renewal_pending_as_its_own_bucket_and_in_the_queue_total():
    src = _read("api/routers/oce.py")
    fn = src[src.index("acc, missing = {}, 0"):src.index('"horizon": licensewindow.HORIZON,', src.index("acc, missing = {}, 0"))]
    assert 'if r.get("renewal_pending"):' in fn and "queue_c += 1" in fn.split('if r.get("renewal_pending"):')[1][:600]
    assert '+ pend["contracts"]' in fn, "the four buckets still add up to the contract count"


def test_the_pages_and_the_tool_never_print_negative_days_for_a_renewal_pending_row():
    # (The queue's own page went with Opportunities step 6: an entry's decision line says
    # "renewal pending: in approval now", from modules/opportunities.renewal_entry.)
    for view in ("app/resources/views/procurement/digital-reform-expiring.blade.php",):
        v = _read(view)
        assert "renewal_pending" in v and "Renewal pending" in v and "Not registered" in v, view
    mcp = _read("api/mcp_server.py")
    assert 'if r.get("renewal_pending"):' in mcp and "value not registered" in mcp


def test_the_agency_profile_tool_marks_renewal_pending_in_its_soonest_list():
    """2026-10-05: NYPD's list read "ends 05/14/2026" for a contract whose renewal is in approval."""
    mcp = _read("api/mcp_server.py")
    block = mcp[mcp.index('out.append("\\n**Expiring soonest:**")'):][:1200]
    assert 'r.get("renewal_pending")' in block and "RENEWAL PENDING" in block and "value not registered" in block


def test_the_renewal_pending_bar_links_to_a_queue_that_is_not_empty():
    """The by-year chart links each bar with its label as expiring_year; the queue's
    year filter must understand the "Renewal pending" label, not compare it to a year."""
    src = _read("api/routers/oce.py")
    i = src.index("if expiring_year == licensewindow.RENEWAL_PENDING_LABEL:")
    assert "e.get('renewal_pending')" in src[i:i + 200]
