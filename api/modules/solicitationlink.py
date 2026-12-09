"""Which contracts resulted from a solicitation: ONE owner of the EPIN relation.

⚠⚠ A solicitation's EPIN is 10 characters (`84126P0001`); each contract awarded
from it carries that EPIN plus an award suffix (`83627W0007001`, and longer forms
such as `85023B0063001C011` and `84120B8203KXLC007`). The solicitation page joined
the two with `epin = $1`, which can never be true: on prod 2026-10-05 it matched
0 of 12,379 solicitations, so every solicitation page showed "Resulting Contracts
0". `left(epin, 10)` matches 2,984 solicitation rows (2,326 distinct EPINs), and
2,324 of those 2,326 share the contract's agency (the other two are one agency
under two spellings).

The index `idx_contracts_solicitation_epin` (data_scheduler.TABLE_INDEXES) is on
this exact expression; an expression index the query spells differently is
ignored by the planner.

Dependency-free on purpose, so tests load it by path.
"""

PREFIX_LEN = 10

# The expression on `contracts` that equals the solicitation's EPIN.
KEY = f"left(epin, {PREFIX_LEN})"


def contracts_where(placeholder: str = "$1", alias: str = "") -> str:
    """`WHERE`-clause body: the contract rows awarded from solicitation <placeholder>."""
    col = f"{alias}.epin" if alias else "epin"
    return f"left({col}, {PREFIX_LEN}) = {placeholder}"
