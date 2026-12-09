"""The Renewal Review Queue, by agency and by vendor. One owner (2026-10-02).

Computed over the SAME filtered rows the queue summary counts (routers/oce.py
`/digital-reform/all`), so the two always reconcile, and served in that summary
as `by_agency` / `by_vendor`. The civic-AI test set asked "which agency / vendor
has the most contracts in the queue" and no consumer could answer.

⚠ Not an agency CHART: it merges rows already in hand, after every filter and
before any cap, so the SQL-fed chart guards in test_agency_grouping do not apply;
test_mcp_digital_services pins this one.
"""
from modules import agencyalias, contractkind
from modules.errfmt import exc_str


async def breakdowns(rows, pg, logger):
    """`by_agency` and `by_vendor` over Renewal Review Queue rows, largest count first.

    ⚠ Committed money and master-agreement limits stay apart (contractkind), as in
    the summary. ⚠ An agency published under two spellings is ONE agency: merged on
    org id (agencyalias.group_by_org), the website's rule. ⚠ A vendor is keyed on
    its supplier id where the name resolves to exactly one (vendorids), else on the
    name, so two companies sharing a name are never presented as one id.
    """
    def _bucket(key_of, label_of, extra_of):
        groups = {}
        for e in rows:
            k = key_of(e)
            g = groups.setdefault(k, {"count": 0, "committed": 0.0, "ceiling": 0.0, "masters": 0,
                                      **label_of(e), **extra_of(e)})
            v = float(e.get("value") or 0)
            g["count"] += 1
            if contractkind.is_master(e.get("contract_id")):
                g["ceiling"] += v
                g["masters"] += 1
            else:
                g["committed"] += v
        return list(groups.values())

    agencies = _bucket(lambda e: (e.get("agency") or "").strip(),
                       lambda e: {"agency": (e.get("agency") or "").strip()}, lambda e: {})
    try:
        agencies = await agencyalias.group_by_org(
            pg, agencies, "agency", ["count", "committed", "ceiling", "masters"], logger)
    except Exception as exc:  # noqa: BLE001 - unmerged rows are still correct per spelling
        logger.warning(f"[oce] queue by-agency merge unavailable: {exc_str(exc)}")
    for g in agencies:   # group_by_org sums as floats; these are counts
        g["count"], g["masters"] = int(g["count"]), int(g["masters"])
    vendors = _bucket(lambda e: e.get("vendor_id") or f"name:{(e.get('vendor_name') or '').strip()}",
                      lambda e: {"vendor_name": e.get("vendor_name")},
                      lambda e: {"vendor_id": e.get("vendor_id")})
    order = lambda r: (-r["count"], -(r["committed"] + 0.0), (r.get("agency") or r.get("vendor_name") or ""))
    return {"by_agency": sorted(agencies, key=order), "by_vendor": sorted(vendors, key=order)}
