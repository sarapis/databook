"""ONE definition of "expiring" AND of "has ended", shared by every Digital Services page.

⚠ "HAS ENDED" LIVES HERE TOO (audit 2026-10-20, C9/P10): the Contracts tiles said
3,735 ended and the calendar beside them 3,706 (the 29 renewal-pending contracts
counted once as ended, once as their own bucket), and the Products page decided
"ended" by YEAR (1,296 vs 1,552 by date). One rule now: a usable end date already
past, and NOT renewal pending — `sql_ended` / `is_ended`. No other code compares an
end date or year with today to decide "ended": test_one_owner_of_has_ended.py.

⚠⚠ WHY THIS EXISTS. Two pages count the same thing — licence contracts that end
in the future but before the horizon — through two different mechanisms: the
queue filters in SQL, the Licenses page filters in Python after loading its rows.
Same semantics, written twice, with the horizon typed as a literal in each. That
is the shape of every drift this codebase has paid for: nothing fails, the two
figures just stop agreeing, and neither page can tell you which one is wrong.

The horizon lives here once. Both mechanisms are still two mechanisms — a unit
test cannot prove a SQL string and a Python predicate agree — so what this module
buys is narrower and worth stating plainly: **the boundary cannot drift**, and a
guard can prove neither page defines its own.

⚠ The "counts agree" property itself is checked at RUNTIME against both payloads
by scripts/digital-licence-count-check.sh, because that is the only place the two
row sets actually exist.
"""

# ⚠ EXCLUSIVE upper bound, and the queue's copy was `< DATE '2030-01-01'` while
# the Licenses page's was `< "2030-01-01"` on an ISO string. Both exclusive, which
# is why they agreed; a future edit to one of them is what this constant prevents.
HORIZON = "2030-01-01"

# How a renewal-pending contract is labelled where a year would be (charts,
# calendars). Sorts after every year, so it lands last.
RENEWAL_PENDING_LABEL = "Renewal pending"


def sql_clause(alias: str, col: str = "end_date") -> str:
    """The window as a SQL predicate over an MM/DD/YYYY text column: ends in the
    future but before HORIZON, OR is renewal pending (`sql_renewal_pending`).

    ⚠ The LENGTH check is part of the definition, not defensive noise: `contracts`
    carries blank and short end_date values, and `TO_DATE` on those either raises
    or invents a date. The Python side refuses the same rows for the same reason.
    """
    c = f"{alias}.{col}"
    return (f"(({c} IS NOT NULL AND LENGTH({c}) = 10"
            f" AND TO_DATE({c}, 'MM/DD/YYYY') >= CURRENT_DATE"
            f" AND TO_DATE({c}, 'MM/DD/YYYY') < DATE '{HORIZON}')"
            f" OR ({sql_renewal_pending(alias, col)}))")


def sql_renewal_pending(alias: str, col: str = "end_date") -> str:
    """RENEWAL PENDING: the registered term has ended (or there is no registered
    term) and an amendment not yet registered would run it past today.

    ⚠ Owner, 2026-10-05: such a contract stays in the Renewal Review Queue, marked,
    rather than dropping out while its renewal is in approval. `pending_end_date`
    is written by the loader (data_scheduler._current_term) on every row, only for
    an amendment created after the registration in effect. Its horizon is not
    checked: a renewal in approval is up for review now, whatever end it proposes.
    """
    c, p = f"{alias}.{col}", f"{alias}.pending_end_date"
    return (f"{p} IS NOT NULL AND LENGTH({p}) = 10"
            f" AND TO_DATE({p}, 'MM/DD/YYYY') >= CURRENT_DATE"
            f" AND NOT ({c} IS NOT NULL AND LENGTH({c}) = 10"
            f" AND TO_DATE({c}, 'MM/DD/YYYY') >= CURRENT_DATE)")


def sql_ended(alias: str, col: str = "end_date") -> str:
    """HAS ENDED, as a SQL predicate: a usable end date already past, and not renewal
    pending (`sql_renewal_pending` is its own bucket: in the queue, never "ended").

    ⚠ A POSITIVE test: an unusable or missing end date is "not known to have ended",
    never ended, so a page's ended count is a floor and its live count is not shrunk
    by a guess. `is_ended` is the Python twin; a row and its page's totals agree.
    """
    c = f"{alias}.{col}"
    return (f"(({c} IS NOT NULL AND LENGTH({c}) = 10"
            f" AND TO_DATE({c}, 'MM/DD/YYYY') < CURRENT_DATE)"
            f" AND NOT ({sql_renewal_pending(alias, col)}))")


def is_ended(end_date, today, pending_end_date=None) -> bool:
    """The Python twin of sql_ended. `today` is an ISO date string.

    ⚠ Compares the FULL DATE, never the year: a year test put contracts that ended
    earlier this year among the future ones (Products, 2026-10-20: 1,296 ended by
    year against 1,552 by date)."""
    iso = _iso(end_date)
    return bool(iso and iso < today) and not is_renewal_pending(end_date, pending_end_date, today)


def _iso(v):
    if not v or len(str(v).strip()) != 10:
        return None
    try:
        mm, dd, yy = str(v).strip().split("/")
    except ValueError:
        return None
    return f"{yy}-{mm}-{dd}"


def is_renewal_pending(end_date, pending_end_date, today) -> bool:
    """The Python twin of sql_renewal_pending. `today` is an ISO date string."""
    pend, end = _iso(pending_end_date), _iso(end_date)
    return bool(pend) and pend >= today and not (end and end >= today)


def is_expiring(end_date, today, pending_end_date=None) -> bool:
    """Ends in the future but before HORIZON, or is renewal pending. `today` is an
    ISO date string.

    Compares ISO strings rather than dates on purpose: the source column is text,
    and a parse step here would be a second place for a timezone to creep in.
    """
    iso = _iso(end_date)
    return bool(iso and today <= iso < HORIZON) or is_renewal_pending(end_date, pending_end_date, today)
