"""The org register's private columns (internal_notes, airtable_id) never reach a public
payload (modules/orgprivate). Found 2026-11-14: /get/orgs/all served both to anyone,
because the public org endpoints read `wegov_orgs` with SELECT * / org.*."""
import importlib.util
import os
import re

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("_orgprivate", os.path.join(API, "modules", "orgprivate.py"))
op = importlib.util.module_from_spec(spec)
spec.loader.exec_module(op)


def test_the_private_columns_are_dropped_from_every_payload_shape():
    row = {"id": 1, "name": "Office of Equity", "internal_notes": "editor note", "airtable_id": "recX"}
    assert op.strip({"rows": [dict(row)]}) == {"rows": [{"id": 1, "name": "Office of Equity"}]}
    assert op.strip([dict(row)]) == [{"id": 1, "name": "Office of Equity"}]
    assert op.strip(dict(row)) == {"id": 1, "name": "Office of Equity"}
    assert op.strip(None) is None
    assert set(op.PRIVATE_COLUMNS) >= {"internal_notes", "airtable_id"}


# Every public handler whose SQL takes every column of the register.
_ALL_COLUMNS = re.compile(r"SELECT \*\s+FROM wegov_orgs|SELECT org\.\*[^\"']*FROM wegov_orgs org|_base = \"SELECT org\.\*")


def _handlers(path):
    src = open(path, encoding="utf-8").read()
    return re.split(r"\n(?=@(?:app|router)\.(?:get|post|put|delete)\()", src)


def test_no_public_handler_serves_every_register_column_without_stripping():
    files = [os.path.join(API, "main.py")] + [
        os.path.join(API, "routers", f) for f in sorted(os.listdir(os.path.join(API, "routers")))
        if f.endswith(".py") and f != "org_admin.py"]            # /admin/orgs is gated: editors see notes
    offenders, seen = [], 0
    for path in files:
        for h in _handlers(path):
            if _ALL_COLUMNS.search(h):
                seen += 1
                # main.py's _org_payload strips first, then adds the shown name (modules/orgname).
                if "orgprivate.strip(" not in h and "_org_payload(" not in h:
                    offenders.append(f"{os.path.basename(path)}: {h.strip().splitlines()[0][:90]}")
    main = open(os.path.join(API, "main.py"), encoding="utf-8").read()
    assert "return orgname.annotate(orgtext.clean(orgprivate.strip(out)))" in main, "_org_payload no longer strips"
    assert seen >= 7, f"the scan found only {seen} handlers: it no longer sees the org endpoints"
    assert not offenders, "public org endpoints that publish internal_notes/airtable_id:\n" + "\n".join(offenders)
