"""Server-side pages for the org profile's large section tabs (performance #1142).

The generic section endpoint sends up to 10,000 rows (~10 MB) per tab and the browser sorts and searches
them, so for an agency with more rows a sort or search covered the first 10,000 only, silently: Payroll
holds 3,509,622 rows for its largest agency, Civil List 670,161, Expense Budget 127,988 (prod 2026-11-22).
Here Postgres does the sort, search and filters over ALL of an org's rows and sends one page (25-100).

Every column the client names is checked against the table's real columns, every value is a bound
parameter, and the sort expression comes from a fixed set (`SORT_AS`), so nothing the client sends is
pasted into SQL except a validated, quoted identifier.
"""
import re

# The tabs that pass 10,000 rows for some org (measured 2026-11-22). Every other tab stays client-side.
TABLES = frozenset({
    'payrolldata', 'civillist', 'civillistactive', 'expensebudgetonnycopendata',
    'council_discretionary_public', 'govpublist', 'budgetrequestsregister',
})

MAX_LENGTH = 100
MAX_START = 10_000_000
MAX_VALUES = 2000

_NUM = r"'^-?[0-9]+(\.[0-9]+)?$'"


def _num(c: str) -> str:
    # "$ 67,372.00" (civillist) and "16150.98" both sort as numbers; anything else sorts last.
    stripped = f"regexp_replace({c}, '[$, ]', '', 'g')"
    return f"(CASE WHEN {stripped} ~ {_NUM} THEN {stripped}::numeric END)"


def _mdy(c: str) -> str:
    # MM/DD/YYYY text sorts by month as text; this sorts by date (blank and malformed last).
    return (f"(CASE WHEN {c} ~ '^[0-9]{{2}}/[0-9]{{2}}/[0-9]{{4}}' "
            f"THEN substr({c}, 7, 4) || substr({c}, 1, 2) || substr({c}, 4, 2) END)")


SORT_AS = {
    'text': lambda c: c,
    'num': _num,
    'mdy': _mdy,
}


class BadRequest(ValueError):
    """A parameter the endpoint refuses (400), never a query it runs."""


def ident(name: str, columns: set) -> str:
    if name not in columns:
        raise BadRequest(f'unknown column {name!r}')
    return '"' + name.replace('"', '""') + '"'


def _like(q: str) -> str:
    return '%' + q.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'


def where(org: str, columns: set, q: str = '', qcols=(), filters=None):
    """(sql, params) for one org's rows matching the search and the exact-value filters."""
    clauses, params = ['"wegov-org-id" = $1'], [org]
    for col, val in sorted((filters or {}).items()):
        c = ident(col, columns)
        # Both sides trimmed (review 2026-11-22 C11): the browser offers each choice trimmed
        # (db-tables.js), and source text is often padded, so an exact match on the raw column
        # found no row for a value the org has. The org-id index still picks the rows.
        params.append(str(val).strip())
        clauses.append(f'trim({c}::text) = ${len(params)}')
    q = (q or '').strip()
    if q:
        cols = [ident(c, columns) for c in qcols]
        if not cols:
            raise BadRequest('a search needs the columns to search')
        params.append(_like(q))
        n = len(params)
        clauses.append('(' + ' OR '.join(f"{c} ILIKE ${n} ESCAPE '\\'" for c in cols) + ')')
    return ' AND '.join(clauses), params


def page_sql(tbl: str, columns: set, org: str, *, start=0, length=25, order=None, order_as='text',
             direction='asc', q='', qcols=(), filters=None):
    """(page_sql, count_sql, params). ctid ends every order, so OFFSET pages neither repeat nor skip."""
    if tbl not in TABLES:
        raise BadRequest('not a server-paged table')
    start, length = int(start), int(length)
    if not (0 <= start <= MAX_START) or not (1 <= length <= MAX_LENGTH):
        raise BadRequest('start or length out of range')
    if order_as not in SORT_AS:
        raise BadRequest('unknown sort type')
    d = 'DESC' if str(direction).lower() == 'desc' else 'ASC'
    w, params = where(org, columns, q, qcols, filters)
    by = f'{SORT_AS[order_as](ident(order, columns))} {d} NULLS LAST, ' if order else ''
    rel = '"' + tbl + '"'
    page = f'SELECT * FROM {rel} WHERE {w} ORDER BY {by}ctid LIMIT {length} OFFSET {start}'
    count = f'SELECT count(*) AS n FROM {rel} WHERE {w}'
    return page, count, params


def values_sql(tbl: str, columns: set, col: str):
    """The distinct non-blank values of one column for one org (a filter's choices), capped."""
    if tbl not in TABLES:
        raise BadRequest('not a server-paged table')
    c = ident(col, columns)
    return (f'SELECT DISTINCT {c} AS v FROM "{tbl}" WHERE "wegov-org-id" = $1 '
            f"AND nullif(trim({c}), '') IS NOT NULL ORDER BY 1 LIMIT {MAX_VALUES}")


_FILTER_KEY = re.compile(r'^f\[(.+)\]$')


def filters_from_query(items) -> dict:
    """`f[Fiscal Year]=2025` query pairs → {column: value}; blank values are no filter."""
    out = {}
    for k, v in items:
        m = _FILTER_KEY.match(k)
        if m and v != '':
            out[m.group(1)] = v
    return out
