import os
import re
import psycopg
from psycopg.rows import dict_row
from config import Config

# Credential resolution lives in one place — see modules/dbcreds.py.
try:
    import dbcreds
except ImportError:  # when imported as part of the modules package
    from modules import dbcreds


# ⚠⚠ WHY THIS IS psycopg 3 AND NOT py-postgresql ANY MORE. py-postgresql's pq3
# driver supports only MD5, crypt, plaintext and trust authentication. Postgres 17
# authenticates TCP connections with scram-sha-256, and the api crashed at import
# (modules/user.py opens this connection at startup) — found by the 2026-09-28
# upgrade rehearsal (docs/POSTGRES-17-UPGRADE.md). The interface below is
# unchanged, so no caller had to change except user.py's one raw `.prepare()`.

_DOLLAR = re.compile(r"\$(\d+)")


def translate(sql, params=None):
    """Our SQL uses Postgres-native `$1` placeholders; psycopg uses `%s`.

    Returns (sql, params) for psycopg. `$n` may repeat or appear out of order, so
    the params are REBUILT in occurrence order rather than passed through. With
    params, every literal `%` is doubled first (psycopg would read `LIKE 'a%'` as
    a placeholder); without params psycopg sends the SQL as-is, so it is left alone.
    """
    if not params:
        return sql, None
    order = [int(n) for n in _DOLLAR.findall(sql)]
    if not order:
        raise ValueError("parameters given but the SQL has no $n placeholder")
    if max(order) > len(params):
        raise ValueError(f"SQL references ${max(order)} but only {len(params)} parameter(s) given")
    return _DOLLAR.sub("%s", sql.replace("%", "%%")), [params[n - 1] for n in order]


def _clean(row):
    return {k: (v.strip() if isinstance(v, str) else v) for k, v in row.items()}


class PostgresModel:
    db = None

    def __init__(self):
        # Built from the environment rather than env.yaml's `addr:` DSN.
        #
        # `addr` was a third copy of the credential (`pq://user:pass@host/db`)
        # alongside `user` and `pwd`, and the rotation script only ever rewrote
        # `pwd` — so `addr` silently kept a stale password. The password is passed
        # as a keyword, never interpolated into a DSN, so it cannot leak into a
        # connection string that ends up in a log or traceback.
        user = os.environ.get('POSTGRES_USER') or Config.db.get('user')
        pwd = dbcreds.password(Config.db.get('pwd') or '')
        host = os.environ.get('POSTGRES_HOST') or Config.db.get('host')
        name = os.environ.get('POSTGRES_DB') or Config.db.get('dbname')
        port = os.environ.get('POSTGRES_PORT', '5432')
        # ⚠ autocommit: py-postgresql ran each statement outside a transaction, and
        # the callers rely on that (DDL + TRUNCATE in csvdataset, one-off updates in
        # user.py). psycopg's default would hold them all open in one transaction.
        self.db = psycopg.connect(host=host, port=port, user=user, password=pwd,
                                  dbname=name, autocommit=True, row_factory=dict_row)

    def _fetch(self, sql, params=None):
        q, p = translate(sql, params)
        with self.db.cursor() as cur:
            cur.execute(q, p)
            return cur.fetchall() if cur.description else []

    def select(self, sql, idx: int, simplify=False):
        rr = self._fetch(sql)
        if not rr:
            return None if simplify else {}
        try:
            row = _clean(rr[idx])
            return next(iter(row.values())) if simplify else row
        except Exception:
            return None if simplify else {}

    def bselect(self, sql):
        for row in self._fetch(sql):
            yield _clean(row)

    def bselect_safe(self, sql, dd=[]):
        for row in self._fetch(sql, list(dd)):
            yield _clean(row)

    def execute(self, sql, *params):
        """A parameterised statement (`$1`…); returns any rows it produced."""
        return self._fetch(sql, list(params))

    def q(self, sql):
        with self.db.cursor() as cur:
            cur.execute(sql)

    def schema(self, tbl):
        return [r for r in self.bselect_safe(
            "SELECT column_name, data_type, character_maximum_length FROM information_schema.columns WHERE table_name = $1", [tbl])]

    def tables(self):
        return [r['table_name'] for r in self.bselect("SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'")]
