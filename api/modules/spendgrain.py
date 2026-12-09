"""Which Checkbook spending rows are money the City paid: the one owner of the rule.

⚠⚠ A SUB-VENDOR ROW IS NOT A CITY PAYMENT. Checkbook's Spending feed mixes two
kinds of row, and the lake keeps both (`build_spending_parquet.py`):

  - `sub_vendor = 'No'`: a City disbursement to the payee (a prime vendor, an
    employee, a fund). It carries a City payment document (`...-DSB-EFT`).
  - `sub_vendor = 'Yes'`: a payment the PRIME reports having made to its
    subcontractor, out of money the City already paid the prime. It carries no
    City document (`document_id = 'N/A'` on all 199,600 such rows), no
    department, and `associated_prime_vendor` names the prime.

The prime's own rows already contain the sub's money, so summing every row counts
it twice. Sources: NYC MOCS, "Subcontracting in PASSPort" (tier-1 subs are
"directly hired and paid by the prime vendor"; the prime records the payment,
the sub and the agency validate it),
https://www.nyc.gov/site/mocs/passport/articles/sc-overview.page ; the
Comptroller's 2017 release launching the data ("entered by prime vendors"),
https://comptroller.nyc.gov/newsroom/comptroller-stringer-announces-new-transparency-tool-for-checkbook-nyc .

Measured on prod 2026-10-08: Checkbook's own per-contract figure
(`checkbook_contract_value.spent_to_date`, its Contracts API's
`prime_vendor_spent_to_date`) matches the PRIME-ONLY lake sum to the cent on 388
of the 775 contracts that have sub rows, and prime + subs on 0. Summing both made
607 registered contracts read paid > committed; 32 do without the sub rows
(CT1-826-20238805276: $438.1M "paid" of $356.2M committed; $299.9M prime-only).

So:
  - every figure of money the City PAID sums `CITY_PAYMENT` rows only;
  - sub-vendor money is a separate figure, labelled as reported by the prime
    and included in the prime's payments, never added to paid (`SUB_REPORTED`);
  - `tests/test_spendgrain.py` fails on any SUM of `check_amount` over the lake
    in `api/` that applies neither predicate.

⚠ Both are predicates on the RAW column, so the Parquet row-group statistics can
still prune (never wrap the column in a function: CLAUDE.md, the spending lake).
Every lake file carries `sub_vendor` (it is one of the base columns the extractor
has always written; measured: all 246 files FY2010-FY2027, no NULLs), and
`IS DISTINCT FROM` keeps a NULL as a City payment rather than dropping it.
"""

# Money the City paid: every row that is not a prime-reported sub-vendor payment.
CITY_PAYMENT = "sub_vendor IS DISTINCT FROM 'Yes'"

# Payments a prime reports having made on to its sub-vendors. Already inside the
# prime's City payments: state it beside paid, never add it to paid.
SUB_REPORTED = "sub_vendor = 'Yes'"

# The words a page or tool uses for a SUB_REPORTED figure.
SUB_REPORTED_LABEL = ("reported by the prime as paid on to sub-vendors: part of the prime's "
                      "payments, not added to paid")


def payment_type(sub_vendor) -> str:
    """The predicate for the Spending explorer's "Payment type" filter.

    The default (no choice, or 'No', the old "Direct only") is City payments; only an
    explicit 'Yes' reads the sub-vendor rows, and then ONLY them, so a total never
    mixes the two kinds."""
    return SUB_REPORTED if str(sub_vendor or "").strip() == "Yes" else CITY_PAYMENT
