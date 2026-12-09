"""One row per CONTRACT out of `contracts`, which holds one row per AMENDMENT.

⚠⚠ WHY THIS EXISTS. `contracts` carries every amendment and change order as its
own row (55,806 rows for 38,967 contracts on prod, 2026-10-02), and each
amendment RESTATES the contract's total rather than adding to it. A bare
`count(*)` counts amendments as contracts, and a bare `SUM(award_amount)` adds
the same contract up once per amendment. The website has deduplicated this way
since #262 (`routers/oce.py` `_CONTRACT_KEY` and the vendor profile); the MCP
server never did, so an agent asking it "how many contracts does this vendor
hold, worth how much" got both numbers inflated (2026-10-02 audit).

The rule, kept here so a new reader cannot spell its own:
  - the KEY is `coalesce(contract_id, ctid)`, NEVER contract_id alone: 2,546
    rows carry no contract_id, and collapsing them would delete real contracts;
  - the surviving row is the one with the largest current amount, i.e. the
    contract's current state;
  - its VALUE is current-else-award (`digitalscope.value_sql`, derived mode).

Dependency-free on purpose, so tests load it by path.
"""

KEY = "coalesce(contract_id, 'row:' || ctid::text)"

# The same rule as digitalscope.value_sql("derived", alias), unaliased, and cast.
# ⚠⚠ `::float8::numeric`, BOTH STEPS. Both columns are float32 `real`:
#   - a Postgres SUM of `real` stays `real` (7 significant digits);
#   - `real::numeric` ROUNDS EACH VALUE to 6 significant digits, so a
#     $24,006,836 contract reads $24,006,800 (shipped in #553, fixed the next
#     hour, found on prod's ACCENTURE profile);
#   - `real::float8` is exact (every float32 is a float64), then `::numeric`
#     sums it exactly.
# Over every contract (local, 2026-10-02): SUM(real) $170,282,450,000;
# SUM(::numeric) $170,288,434,447.75; SUM(::float8::numeric) $170,288,438,765.99.
VALUE = "coalesce(current_amount, award_amount)::float8::numeric"


# ⚠⚠ A BASE ROW is the contract's own registration: it has an Award Amount AND is not
# a revision. PASSPort puts an Award Amount on some revision rows too, equal to that
# revision's own change (2026-10-19: 958 Amendment, 113 Construction Change Order and
# 2 Termination rows). Treating "has an award" as "is the base" let contracts whose
# file holds ONLY revisions escape the no-base-row rule (#628), so their value read as
# one change: a construction contract titled "CO26", $1.5M, beside $145M paid on it.
# One owner for the rule: the contracts loader, the Checkbook contract-values fetch and
# its refresh script all read it from here (test_base_row.py).
REVISION_METHODS = ("Amendment", "Construction Change Order", "Termination")
BASE_ROW = ("award_amount IS NOT NULL AND coalesce(procurement_method, '') NOT IN ("
            + ", ".join(f"'{m}'" for m in REVISION_METHODS) + ")")


def is_base_row(award_amount, procurement_method) -> bool:
    """The same rule as BASE_ROW, for a loaded record."""
    return award_amount is not None and (procurement_method or "") not in REVISION_METHODS


# ⚠⚠ REGISTERED, the site's rule (modules/pipelinevehicles): PASSPort assigns
# contract_id at REGISTRATION, so a row without one is a vehicle still IN APPROVAL
# (2,546 rows, $14.5B of ceilings on unsigned paper, #238). The website keeps those
# out of every total; #553 counted them as committed contracts, which is how SHI's
# $1.2B citywide IT vehicle read as "$1.2B committed" (found 2026-10-02 scoring the
# civic-AI test set). A predicate over the current row: `NOT (REGISTERED)` = in approval.
REGISTERED = "contract_id IS NOT NULL"


def current_sql(where: str = "", with_key: bool = False) -> str:
    """A subquery yielding each contract's current row.

    `where` is a full `WHERE ...` clause (or empty) applied to the AMENDMENT rows
    BEFORE deduplication. ⚠ Only filter there on a column every amendment of a
    contract shares (contract_id, vendor_name): a filter on one an amendment can
    change (status, title, amount) would pick a stale amendment as the survivor.
    Filter those OUTSIDE: `SELECT ... FROM (current_sql()) c WHERE c.status ...`.

    `with_key` adds the KEY as `contract_key`: the subquery has no ctid, and a paged
    list needs a unique last ORDER BY term (test_pg_and_socrata_results_are_deterministic)."""
    key = f", {KEY} AS contract_key" if with_key else ""
    return (f"SELECT DISTINCT ON ({KEY}) *{key} FROM contracts {where} "
            f"ORDER BY {KEY}, current_amount DESC NULLS LAST, award_amount DESC NULLS LAST")


def money_columns(is_master_sql: str) -> str:
    """The aggregate columns every "how many contracts, worth how much" figure needs,
    over `current_sql()` rows (one per contract): REGISTERED contracts only;
    committed money and master-agreement registered amounts kept APART.

        contract_count, committed, ceiling, ceiling_count

    ⚠ Callers pass `contractkind.sql_is_master('contract_id')` (this module stays
    dependency-free). Before this (2026-10-05) the citywide vendors list, the agency
    summary, an org's vendor activity and a solicitation's total each counted
    AMENDMENT rows as contracts and summed every row's award, ceilings included.
    """
    m = f"({is_master_sql})"
    return (f"COUNT(*) FILTER (WHERE {REGISTERED}) AS contract_count, "
            f"COALESCE(SUM({VALUE}) FILTER (WHERE {REGISTERED} AND NOT {m}), 0) AS committed, "
            f"COALESCE(SUM({VALUE}) FILTER (WHERE {REGISTERED} AND {m}), 0) AS ceiling, "
            f"COUNT(*) FILTER (WHERE {REGISTERED} AND {m}) AS ceiling_count")


# ── registrations in a window (the organization follow's weekly line, docs/FOLLOWING-EXPANSION-PLAN.md §5a) ──
# The one place that reads AMENDMENT rows for WHEN things were registered (never for amounts: an
# amount is always the current row's, current_sql). `reg` is the registration date as SQL
# (contractterm.sql_date("registration_date"); this module stays dependency-free).
AMENDMENT_METHODS = ("Amendment", "Construction Change Order", "Termination")


def first_registered_sql(reg: str) -> str:
    """Each registered contract of the agencies in $1 (org ids) first registered in [$2, $3): its
    agency id and current row's id, title, vendor and value (current-else-award)."""
    return (f"WITH r AS (SELECT DISTINCT ON (contract_id) agency_id, contract_id, {reg} AS first_reg FROM contracts "
            f"WHERE agency_id = ANY($1::text[]) AND contract_id IS NOT NULL ORDER BY contract_id, {reg} ASC NULLS LAST) "
            f"SELECT r.agency_id, c.contract_id, c.contract_title, c.vendor_name, "
            f"coalesce(c.current_amount, c.award_amount)::float8 AS value "
            f"FROM r JOIN ({current_sql('WHERE agency_id = ANY($1::text[])')}) c USING (contract_id) "
            f"WHERE r.first_reg >= $2 AND r.first_reg < $3")


def amended_count_sql(reg: str) -> str:
    """How many distinct contracts of each agency in $1 had an amendment row registered in [$2, $3)
    ($4: AMENDMENT_METHODS). Counts contracts, never rows."""
    return (f"SELECT agency_id, count(DISTINCT contract_id) AS n FROM contracts "
            f"WHERE agency_id = ANY($1::text[]) AND contract_id IS NOT NULL AND procurement_method = ANY($4::text[]) "
            f"AND {reg} >= $2 AND {reg} < $3 GROUP BY 1")
