"""PASSPort is fetched on the box (contracts, solicitations, vendors).

2026-10-04: `contracts` and `solicitations` had loaded S3 files nothing had written
since 2026-02-01 (the same 55,806 rows "succeeded" daily for eight months while
PASSPort served 62,776). These pin the replacement: live fetch, the City's bytes
hashed and archived, agencies through modules/agencyalias, PASSPort's split-title
rows repaired, and the solicitations columns org profiles key on kept."""
import asyncio
import hashlib
import os
import re

import pytest

import data_scheduler as s

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
HEADER = ["CTR-ID", "EPIN", "Contract ID", "Contract Title", "Agency", "Vendor", "Program", "Procurement Method",
          "Contract Type", "Status", "Award Amount", "Current Contract Amount", "Total Encumbered Amount",
          "Total Paid Amount", "Contract Start Date", "Contract End Date", "Contract Registration Date",
          "Industry", "Unknown_18", "Certification Type", "Corporate Structure", "Ethnicity"]


def _row(title="Software", agency="DEPARTMENT OF SANITATION", cid="CT1-827-20268800001"):
    return ["1", "82726X0001", cid, title, agency, "ACME", "", "Competitive", "CT1", "Registered",
            "$1,000.00", "$2,000.00", "", "", "07/01/2026", "06/30/2029", "", "Services", "", "", "", ""]


def test_a_split_title_is_rejoined_and_a_normal_row_untouched():
    split = _row()[:3] + ["FY25 Amendment ", " Term Reduction ", " Funding Reduction"] + _row()[4:]
    rows, fixed = s.repair_split_titles([_row(), split], len(HEADER))
    assert fixed == 1 and rows[0] == _row()
    assert rows[1][3] == "FY25 Amendment, Term Reduction, Funding Reduction"
    assert rows[1][4] == "DEPARTMENT OF SANITATION" and len(rows[1]) == len(HEADER)


def test_contract_records_take_the_agency_from_agencyalias_not_a_normalizer_column():
    recs = s.contracts_records(HEADER, [_row(), _row(agency="UNKNOWN AGENCY")],
                               {"DEPARTMENT OF SANITATION": ("170010001", "Department of Sanitation")})
    cols = dict(zip(s._CONTRACTS_COLS, recs[0]))
    assert cols["agency_id"] == "170010001" and cols["contract_id"] == "CT1-827-20268800001"
    assert cols["award_amount"] == 1000.0 and cols["current_amount"] == 2000.0 and cols["end_date"] == "06/30/2029"
    assert dict(zip(s._CONTRACTS_COLS, recs[1]))["agency_id"] is None
    assert s.contracts_records(HEADER + ["wegov-org-id"], [_row(agency="X") + ["170099999"]], {})[0][5] == "170099999"


class FakeConn:
    def __init__(self):
        self.swaps = []

    async def fetch(self, sql, *a):
        if "FROM wegov_orgs" in sql and "ANY($1::int[])" in sql:
            return [{"id": 170010001, "name": "Department of Sanitation"}]
        return []


@pytest.fixture
def fakes(monkeypatch):
    monkeypatch.delenv("PASSPORT_SPOOL", raising=False)
    from extractors import passport_mocs
    from modules import agencyalias, rawarchive
    body = b"var public_ctr_data = [[...]];"
    archived = []

    def fetch_records(ds):
        rows = [_row(), _row()[:3] + ["A ", " B"] + _row()[4:]] if ds["name"] == "PASSPort Contracts" \
            else [["R1", "B1", "", "", "E1", "Proc", "DEPARTMENT OF SANITATION", "Open", "", "", "", "RFP"]]
        hdr = HEADER if ds["name"] == "PASSPort Contracts" else \
            ["RFP-ID", "BPM-ID", "Program", "Industry", "EPIN", "Procurement Name", "Agency", "RFx Status",
             "Release Date", "Due Date", "Main Commodity", "Procurement Method"]
        return {"header": hdr, "rows": rows, "bytes": body, "url": "https://a0333-passportpublic.nyc.gov/x.js"}

    async def resolve_many(pg, names, logger=None):
        return {n: 170010001 for n in names if n == "DEPARTMENT OF SANITATION"}

    async def archive_async(b, sha, **meta):
        archived.append((sha, meta))

    async def swap_in(conn, table, ddl, cols, rows):
        conn.swaps.append((table, ddl, cols, rows))
        return {"status": "success", "rows": len(rows)}
    monkeypatch.setattr(passport_mocs, "fetch_records", fetch_records)
    monkeypatch.setattr(agencyalias, "resolve_many", resolve_many)
    monkeypatch.setattr(rawarchive, "archive_async", archive_async)
    monkeypatch.setattr(s, "_swap_in", swap_in)
    return body, archived


def test_contracts_are_fetched_hashed_archived_repaired_and_swapped(fakes):
    body, archived = fakes
    conn = FakeConn()
    r = asyncio.run(s._passport_import(conn, "contracts"))
    assert r["status"] == "success" and r["source"]["sha256"] == hashlib.sha256(body).hexdigest()
    assert archived and archived[0][0] == r["source"]["sha256"] and archived[0][1]["table"] == "contracts"
    table, ddl, cols, rows = conn.swaps[0]
    assert table == "contracts" and cols == s._CONTRACTS_COLS and len(rows) == 2
    assert rows[1][3] == "A, B" and rows[1][5] == "170010001", "split row repaired and its agency resolved"


def test_solicitations_keep_the_org_columns_profiles_key_on(fakes):
    conn = FakeConn()
    r = asyncio.run(s._passport_import(conn, "solicitations"))
    table, ddl, cols, rows = conn.swaps[0]
    assert cols[-2:] == ["wegov-org-name", "wegov-org-id"] and r["status"] == "success"
    assert rows[0][-2:] == ("Department of Sanitation", "170010001")


def test_the_three_passport_tables_route_to_the_live_fetch_and_record_provenance():
    src = open(os.path.join(API, "data_scheduler.py"), encoding="utf-8").read()
    assert set(s.PASSPORT_DIRECT) == {"contracts", "solicitations", "vendors"}
    body = src[src.index("async def process_extractor_dataset("):src.index("async def _after_extractor_load(")]
    route = body.index("if table_name in PASSPORT_DIRECT:")
    assert route < body.index("source_url = ds.get('source_url')"), "the frozen S3 path must not be reached first"
    blk = body[route:route + 600]
    assert "_passport_import(conn, table_name)" in blk and "provenance.record(conn, table_name, result)" in blk


def test_passport_is_asked_with_a_named_user_agent():
    src = open(os.path.join(API, "extractors", "passport_mocs.py"), encoding="utf-8").read()
    gets = re.findall(r"requests\.get\([^)]*\)", src)
    assert gets and all('headers={"User-Agent": UA}' in g for g in gets), gets


# ── The spool (2026-10-04, after #596 deployed): PASSPort refuses the box's IPv4
# address whatever the User-Agent and answers its IPv6 one; the api container has
# no IPv6 route. A host-network one-off container downloads the exact bytes into a
# spool and the api loads them from there.

PAGE = b'<table><thead><tr><th>CTR-ID</th><th>Agency</th></tr></thead></table><script src="js/contractData.js"></script>'
DATA = b'var public_ctr_data = [["1", "DEPARTMENT OF SANITATION"]];'


def _ds():
    from extractors import passport_mocs
    return next(d for d in passport_mocs.DATASETS if d["name"] == "PASSPort Contracts")


def _dl():
    return {"page": PAGE, "page_url": "https://a0333-passportpublic.nyc.gov/contracts.html",
            "data": DATA, "data_url": "https://a0333-passportpublic.nyc.gov/js/contractData.js"}


def test_parse_hashes_the_data_file_not_the_page_around_it():
    from extractors import passport_mocs
    got = passport_mocs.parse(_ds(), _dl())
    assert got["bytes"] == DATA and got["url"].endswith("contractData.js")
    assert got["header"] == ["CTR-ID", "Agency"] and got["rows"] == [["1", "DEPARTMENT OF SANITATION"]]


def test_the_spool_returns_the_exact_bytes_with_the_fetch_time(tmp_path):
    from datetime import datetime, timezone
    from extractors import passport_mocs
    m = passport_mocs.spool_write(str(tmp_path), _ds(), _dl())
    assert m["data"]["sha256"] == hashlib.sha256(DATA).hexdigest()
    got, fetched_at = passport_mocs.spool_read(str(tmp_path), _ds())
    assert got == _dl() and fetched_at == datetime.fromisoformat(m["fetched_at"])
    assert fetched_at.tzinfo is not None and (datetime.now(timezone.utc) - fetched_at).total_seconds() < 60
    assert not [p for p in os.listdir(tmp_path) if p.endswith(".tmp")]


def test_a_stale_tampered_or_missing_spool_is_refused_never_loaded(tmp_path):
    from datetime import datetime, timedelta, timezone
    from extractors import passport_mocs
    assert passport_mocs.spool_read(str(tmp_path), _ds())[0] is None
    passport_mocs.spool_write(str(tmp_path), _ds(), _dl())
    later = datetime.now(timezone.utc) + timedelta(hours=passport_mocs.SPOOL_MAX_AGE_HOURS + 1)
    got, why = passport_mocs.spool_read(str(tmp_path), _ds(), now=later)
    assert got is None and "stale" in why
    data = [p for p in os.listdir(tmp_path) if p.endswith(".data")][0]
    (tmp_path / data).write_bytes(DATA + b" ")
    got, why = passport_mocs.spool_read(str(tmp_path), _ds())
    assert got is None and "hash" in why


def test_with_a_spool_the_import_loads_it_and_records_the_fetch_time(tmp_path, monkeypatch, fakes):
    from extractors import passport_mocs

    def no_network(ds):
        raise AssertionError("with PASSPORT_SPOOL set the api must not fetch PASSPort itself")
    monkeypatch.setattr(passport_mocs, "fetch_records", no_network)
    real = passport_mocs.parse
    monkeypatch.setattr(passport_mocs, "parse", lambda ds, dl: {**real(ds, dl), "header": HEADER, "rows": [_row()]})
    m = passport_mocs.spool_write(str(tmp_path), _ds(), _dl())
    monkeypatch.setenv("PASSPORT_SPOOL", str(tmp_path))
    r = asyncio.run(s._passport_import(FakeConn(), "contracts"))
    assert r["status"] == "success" and r["source"]["sha256"] == m["data"]["sha256"]
    assert r["source"]["fetched_at"].isoformat() == m["fetched_at"], "stamped with the host fetch, not the import"


def test_with_a_stale_spool_the_import_fails_loudly(tmp_path, monkeypatch, fakes):
    monkeypatch.setenv("PASSPORT_SPOOL", str(tmp_path))
    r = asyncio.run(s._passport_import(FakeConn(), "contracts"))
    assert r["status"] == "fail" and "nothing spooled" in r["error"]


def test_the_fetch_job_is_host_network_never_started_by_up_and_publishes_nothing():
    import yaml
    with open(os.path.join(os.path.dirname(API), "docker-compose.yml"), encoding="utf-8") as f:
        svc = yaml.safe_load(f)["services"]
    job = svc["passport-fetch"]
    assert job["network_mode"] == "host" and job["profiles"] == ["jobs"] and "ports" not in job
    assert job["image"] == svc["api"]["image"] and "--spool" in job["command"]
    assert "PASSPORT_SPOOL" in svc["api"]["environment"]


# ── _clean_money (2026-10-04): the sign was stripped and blank read as 0.0.

@pytest.mark.parametrize("raw,want", [
    ("$586,840,920.00", 586840920.0), ("$(2,354,003.00)", -2354003.0), ("(32,760.00)", -32760.0),
    ("-150000", -150000.0), ("$-1,000.50", -1000.5), ("$0.00", 0.0), ("1000", 1000.0),
    ("", None), ("   ", None), (None, None), ("$", None), ("n/a", None),
])
def test_money_keeps_the_sign_and_blank_is_null_not_zero(raw, want):
    assert s._clean_money(raw) == want


def test_a_blank_current_amount_lets_the_money_rule_fall_back_to_the_award():
    row = _row()
    row[HEADER.index("Current Contract Amount")] = ""
    row[HEADER.index("Award Amount")] = "$(5,000.00)"
    cols = dict(zip(s._CONTRACTS_COLS, s.contracts_records(HEADER, [row], {})[0]))
    assert cols["current_amount"] is None and cols["award_amount"] == -5000.0


def test_a_contract_with_only_reductions_is_unknown_never_negative():
    """Its base row is not in PASSPort's file, so no row states its value."""
    cur = HEADER.index("Current Contract Amount")
    base, cut = _row(cid="CT1-A"), _row(cid="CT1-A", title="Decrease")
    base[cur], cut[cur] = "$15,000.00", "$(60,000.00)"
    alone = _row(cid="CT1-B", title="Termination #1")
    alone[cur] = "$(11,640,727.00)"
    recs = [dict(zip(s._CONTRACTS_COLS, r)) for r in s.contracts_records(HEADER, [base, cut, alone], {})]
    assert [r["current_amount"] for r in recs] == [15000.0, -60000.0, None]
    a = max((r for r in recs if r["contract_id"] == "CT1-A"), key=lambda r: r["current_amount"])
    assert a["current_amount"] == 15000.0, "the base row's running total survives, not the reduction"



def test_change_orders_with_no_base_row_keep_the_largest_increase_not_the_reduction():
    """Narrow on purpose: base-less contracts are a separate question (see the rule)."""
    cur, aw = HEADER.index("Current Contract Amount"), HEADER.index("Award Amount")
    co1, co2 = _row(cid="CT1-S", title="CO 001"), _row(cid="CT1-S", title="CO 002")
    co1[cur], co2[cur] = "$439,767.25", "$(15,321,055.00)"
    co1[aw] = co2[aw] = ""
    recs = [dict(zip(s._CONTRACTS_COLS, r)) for r in s.contracts_records(HEADER, [co1, co2], {})]
    assert [r["current_amount"] for r in recs] == [439767.25, -15321055.0]



# ── The contract's current term (2026-10-05): end_date on every row is the end on
# its most recently REGISTERED row; row_end_date keeps the row's own.

def _reg_row(cid, ctr, end, reg, title="Row"):
    r = _row(cid=cid, title=title)
    r[HEADER.index("CTR-ID")], r[HEADER.index("Contract End Date")] = ctr, end
    r[HEADER.index("Contract Registration Date")] = reg
    return r


def _by_ctr(recs):
    return {x["ctr_id"]: x for x in (dict(zip(s._CONTRACTS_COLS, r)) for r in recs)}


def test_the_latest_registered_row_sets_the_term_even_when_it_cuts_an_extension_back():
    """CT1-816-20238800291: base to 2025, extended to 2031 (2023), cut back to 2025 (2026)."""
    rows = [_reg_row("CT1-V", "4686787", "06/30/2025", "07/27/2022", "Base"),
            _reg_row("CT1-V", "4827049", "06/30/2031", "06/13/2023", "Allowance Amendment"),
            _reg_row("CT1-V", "5484522", "06/30/2025", "01/13/2026", "Decrease, time reduction")]
    out = _by_ctr(s.contracts_records(HEADER, rows, {}))
    assert {k: v["end_date"] for k, v in out.items()} == {"4686787": "06/30/2025", "4827049": "06/30/2025",
                                                          "5484522": "06/30/2025"}
    assert out["4827049"]["row_end_date"] == "06/30/2031", "the row's own date is kept"


def test_an_extension_reaches_every_row_and_an_unregistered_row_does_not_count():
    rows = [_reg_row("CT1-E", "100", "06/30/2022", "07/01/2020", "Base"),
            _reg_row("CT1-E", "200", "06/30/2023", "02/02/2023", "Extension"),
            _reg_row("CT1-E", "300", "06/30/2040", "", "Pending amendment")]
    out = _by_ctr(s.contracts_records(HEADER, rows, {}))
    assert {v["end_date"] for v in out.values()} == {"06/30/2023"}
    assert out["100"]["row_end_date"] == "06/30/2022" and out["300"]["row_end_date"] == "06/30/2040"



def _pending(r, status="In Progress"):
    r[HEADER.index("Status")], r[HEADER.index("Contract Registration Date")] = status, ""
    return r


def test_an_unregistered_rows_money_is_pending_never_committed():
    """Owner, 2026-10-05: totals stay with the registered number."""
    base = _reg_row("CT1-K", "5508436", "06/30/2026", "09/09/2025", "Amendment #5")
    base[HEADER.index("Current Contract Amount")] = "$69,203.37"
    nxt = _pending(_reg_row("CT1-K", "5799659", "06/30/2027", "", "Amendment #6"))
    nxt[HEADER.index("Current Contract Amount")] = "$86,905.60"
    out = _by_ctr(s.contracts_records(HEADER, [base, nxt], {}))
    assert out["5799659"]["current_amount"] is None and out["5799659"]["award_amount"] is None
    assert out["5799659"]["pending_amount"] == 86905.60
    assert out["5508436"]["current_amount"] == 69203.37 and out["5508436"]["pending_amount"] is None
    assert {v["end_date"] for v in out.values()} == {"06/30/2026"}, "the registered term"
    assert {v["pending_end_date"] for v in out.values()} == {"06/30/2027"}, "on every row"


def test_a_contract_with_no_registered_row_has_no_term_and_no_value_only_a_pending_one():
    """CT1-841-20201406714: the file holds only its in-progress amendment."""
    r = _pending(_reg_row("CT1-P", "5834220", "06/30/2027", ""))
    rec = _by_ctr(s.contracts_records(HEADER, [r], {}))["5834220"]
    assert rec["end_date"] is None and rec["pending_end_date"] == "06/30/2027"
    assert rec["current_amount"] is None and rec["award_amount"] is None and rec["pending_amount"] == 2000.0
    assert rec["row_end_date"] == "06/30/2027"


def test_a_superseded_draft_is_not_pending_and_a_vehicle_in_approval_is_untouched():
    """CT1-002-20201419773: a 2022 Draft (4781144) predates the registered 4817087."""
    reg = _reg_row("CT1-D", "4817087", "06/30/2023", "02/02/2023")
    draft = _pending(_reg_row("CT1-D", "4781144", "12/30/2022", ""), status="Draft")
    vehicle = _pending(_row(cid=""), status="Pending Comptroller Approval")
    out = s.contracts_records(HEADER, [reg, draft, vehicle], {})
    d = _by_ctr(out[:2])
    assert {v["pending_end_date"] for v in d.values()} == {None}
    veh = dict(zip(s._CONTRACTS_COLS, out[2]))
    assert veh["current_amount"] == 2000.0 and veh["pending_amount"] is None, "pipeline vehicles keep their figure"
