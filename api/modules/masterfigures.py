"""One owner for WHERE a master agreement's figures come from, and how old they are.

⚠⚠ NEW DATA, OLD READERS (audit 2026-10-20, M1/M4). Order tracing (#832-#861) added
`checkbook_master_spent` (Checkbook's own amount and spent-to-date for EVERY master on the
list, re-checked by refresh_master_orders.py) and `master_paid_total` (payments on the orders
traced to each master). The Master agreements list kept reading the superseded sources —
`checkbook_contract_meta` (a per-contract import that holds few masters) and the one-off
09-30 `checkbook_masters` snapshot — and published "986 of 1,167, $7,431.8M" while Checkbook
had a figure for 1,155 ($14.53B). `test_master_sources.py` fails any reader of the
superseded columns, and any endpoint serving a batch figure without its as-of date.

⚠ `checkbook_masters` itself is NOT superseded: it is the list of masters Checkbook holds
outside PASSPort (ids, purpose, agency, dates, contract type). Only its AMOUNT and SPENT
columns are: they were written once, on 2026-09-30, and never refreshed.
"""
import re

# The batch tables a page figure can be built from, and the column that dates each.
# Every endpoint that serves a figure from one of them returns `as_of`, and the page
# that renders the figure prints it (test_master_sources.py).
BATCH_TABLES = {
    "checkbook_master_spent": "checked_at",
    "master_paid_total": "computed_at",
    "master_paid_year": "computed_at",
    "master_paid_agency": "computed_at",
    "master_paid_payee": "computed_at",
    "master_top_orders": "computed_at",
}

# The superseded columns: {table: columns no page or endpoint may read}.
SUPERSEDED = {
    "checkbook_masters": ("spent_to_date", "current_amount", "original_amount"),
    "checkbook_contract_meta": ("spent_to_date",),
}

# PASSPort's status for a registered contract. A count labelled "registered" filters on it.
REGISTERED = "Registered"


def sql_registered(alias: str) -> str:
    """The predicate for a REGISTERED contract row. ⚠ An agreement still in approval
    (In Progress, Pending …) has no end date, so without this it was counted as ENDED
    and its amount added to "registered" totals (M3: 10 of 1,167, $29.7M)."""
    return f"{alias}.status = '{REGISTERED}'"


def norm_id(contract_id) -> str:
    """The key checkbook_master_spent and master_paid_total use: uppercase alphanumerics."""
    return re.sub(r"[^A-Z0-9]", "", str(contract_id or "").upper())


def _day(v):
    """A timestamp or date as YYYY-MM-DD text, or None."""
    if v is None or v == "":
        return None
    s = v.isoformat() if hasattr(v, "isoformat") else str(v)
    return s[:10] or None


async def as_of(pg, ids=None) -> dict:
    """How old the master figures are, for the page to print beside them.

    `checkbook`: the oldest and newest date Checkbook was asked about these masters (a
    settled master is re-checked less often, so the two differ). `orders_lake`: the date of
    the City payment records the order totals were summed from; `orders_computed`: when the
    job summed them. Values are None where a table is missing; never raises."""
    out = {"checkbook_from": None, "checkbook_to": None,
           "orders_lake": None, "orders_computed": None}
    try:
        if ids is not None:
            r = await pg.select_safe(
                "SELECT min(checked_at) AS a, max(checked_at) AS b FROM checkbook_master_spent "
                "WHERE found AND master_id = ANY($1::text[])", [list(ids)])
        else:
            r = await pg.select_safe(
                "SELECT min(checked_at) AS a, max(checked_at) AS b FROM checkbook_master_spent WHERE found")
        if r:
            out["checkbook_from"], out["checkbook_to"] = _day(r[0]["a"]), _day(r[0]["b"])
    except Exception:  # noqa: BLE001 - an absent table is an unknown date, never a failure
        pass
    try:
        r = await pg.select_safe(
            "SELECT max(lake_as_of) AS l, max(computed_at) AS c FROM master_paid_total")
        if r:
            out["orders_lake"], out["orders_computed"] = _day(r[0]["l"]), _day(r[0]["c"])
    except Exception:  # noqa: BLE001
        pass
    return out
