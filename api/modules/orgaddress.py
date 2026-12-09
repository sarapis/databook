"""The ONE address an org page shows, and where it came from.

⚠⚠ THE DEFECT (measured 2026-10-27). `wegov_orgs.main_address` is a static seed
from a 2021-22 web lookup by NAME, and the profile preferred it over the City's
own Green Book address (`agency_contact_enrichment`, re-derived from
`nycgreenbook` after every daily ingest, api/enrich_agency.py). A lookup by name
picks up any body with a similar name:

    170010133 Equal Employment Practices Commission
              seed  "131 M St NE Washington, District of Columbia"  <- the US EEOC
              Green Book  253 Broadway, New York, NY 10007
    170019010 Rent Guidelines Board
              seed  "621 Degraw St Brooklyn"  <- the Fifth Avenue Committee
    170010010 Manhattan Borough President
              seed  "Borough President of New York, New York, United States, Democrat"

Of the 44 agencies with both addresses, 17 disagreed; in every one the Green Book
was the right or the current address (CCRB, DOI, SBS, EDC, HRA, FISA and HDC have
all moved since the seed). The wrong address reached four surfaces: the profile's
address line, its map icon, the page's schema.org JSON-LD and the MCP tool
`get_organization_profile`.

THE RULE, in order:
  1. an address an editor SET in the register (a `wegov_orgs_audit` update of
     `main_address`, routers/org_admin.py) -- a person's correction beats any
     source;
  2. the Green Book's address -- the City's own directory, refreshed daily;
  3. the seed -- for the orgs the Green Book does not list (most non-agencies).

Every surface reads `choose()`'s answer (the profile endpoint's `address` and
`address_source`), never `main_address` itself -- test_org_address.py.
"""
import logging

logger = logging.getLogger("modules.orgaddress")

# Where an address came from: shown to the reader, and kept in one place.
SOURCES = {
    "register": "Set by a Databook editor",
    "greenbook": "From the NYC Green Book (the address most of its entries for this agency list)",
    "seed": "From Databook's original directory",
}


def clean(value) -> str:
    """Whitespace and the wrapping double quotes the seed import left on 35 rows."""
    return str(value or "").strip().strip('"').strip()


def choose(seed, greenbook, edited: bool = False):
    """(address, source) by THE RULE above; ('', None) when there is none."""
    seed, greenbook = clean(seed), clean(greenbook)
    if edited and seed:
        return seed, "register"
    if greenbook:
        return greenbook, "greenbook"
    if seed:
        return seed, "seed"
    return "", None


async def edited(pg, org_id) -> bool:
    """Whether an editor set this org's address in the register.

    `pg` has `select_safe(sql, params)`. The audit table is created on the first
    register edit, so it can be absent; any failure answers False, and the rule
    then prefers the Green Book -- the safe direction, since the seed is the
    value an edit would have been correcting."""
    try:
        rows = await pg.select_safe(
            "SELECT 1 FROM wegov_orgs_audit WHERE org_id = $1 AND action = 'update' "
            "AND field = 'main_address' LIMIT 1", [int(org_id)])
        return bool(rows)
    except Exception as e:  # noqa: BLE001 -- the fallback is the Green Book
        logger.warning("[orgaddress] register audit unreadable, using the Green Book: %s",
                       f"{type(e).__name__}: {e}")
        return False
