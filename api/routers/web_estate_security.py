"""The web-estate SECURITY posture, for one agency. Restricted.

⚠⚠ THE ONE READER OF `web_estate_host_security` (besides the loader that writes
it). A per-host security posture — which City hosts send no CSP, HSTS or
X-Frame-Options, publish no security.txt, and what server software (sometimes
with its version) each one discloses — is a target list. Decided 2026-09-24: it
is served only behind a password, never on a public route and never to the
read-only MCP role (tests/test_web_estate_loader.py::test_no_public_route_reads_the_security_table
names this file as the one allowed reader).

Three layers, because each alone has failed somewhere in this repo:
  1. every endpoint requires the app's credential (`org_admin.require_editor`)
     AND a signed-in PERSON who is a MANAGER (or Project admin) of Databook Ops, or a
     site admin (`_reader`: their verified token, `org_admin.gate(request, "manager",
     project="ops")`). ⚠ Owner, 2026-11-24 (docs/WORKSPACE-REGROUP-PLAN.md §4): changed
     on purpose from admins only (2026-10-07) when Security analysis moved into the Ops
     project. Members of Ops do NOT read it. The machine key alone never reads it;
  2. the pages that call it (`/sites/ops/security`, `/sites/ops/security/{id}`) are
     behind the app's own gate for the same people (`project-member:ops,manager`);
     their old `/admin/security` addresses 301 there;
  3. the path is NOT under `/oce/`, which Cloudflare edge-caches for 600s keyed
     on the URL alone — a cached copy would be served to the next anonymous
     caller. Every response also says `Cache-Control: private, no-store`.
"""

import logging

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from postgrex import PostgresModelAsync
from modules.errfmt import exc_str
from routers.org_admin import gate, require_editor
from modules.pgint import Int4Id

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/restricted/web-estate", tags=["Web estate security (restricted)"])

NO_STORE = {"Cache-Control": "private, no-store", "X-Robots-Tag": "noindex"}

# The public host fields shown beside the posture, so the page needs one call.
_HOST_COLS = "h.host, h.host_kind, h.page_kind, h.http_status, h.title"
_SEC_COLS = ("s.has_csp, s.has_hsts, s.has_xfo, s.has_security_txt, s.server, "
             "s.powered_by, s.header_details, s.versions")


def _summary(hosts):
    """Counts over hosts that ANSWERED: a host that sent no response cannot be
    said to lack a header, so it is excluded from every 'missing' count."""
    answered = [h for h in hosts if h.get("http_status")]

    def missing(k):
        return sum(1 for h in answered if h.get(k) is False)

    return {
        "hosts": len(hosts),
        "answered": len(answered),
        "no_csp": missing("has_csp"),
        "no_hsts": missing("has_hsts"),
        "no_xfo": missing("has_xfo"),
        "no_security_txt": missing("has_security_txt"),
        "discloses_server": sum(1 for h in answered if h.get("server") or h.get("powered_by")),
        "discloses_version": sum(1 for h in answered if h.get("versions")),
    }


# Who reads it: a Manager or Project admin of this project, or a site admin (modules/access.may).
READER_PROJECT = "ops"


async def _reader(request: Request):
    """A signed-in Manager of Databook Ops (admins included), verified from their own token;
    anything else is a 403. (gate() lets a call with NO person through, for the legacy path:
    not here.)"""
    _, person = await gate(request, "manager", project=READER_PROJECT)
    if person is None:
        raise HTTPException(status_code=403, detail="the security posture is for a signed-in Manager of Databook Ops")
    return person


@router.get("/agencies", summary="Every agency with hosts, and its posture in counts")
async def agencies_security(request: Request):
    await require_editor(request)
    await _reader(request)
    try:
        rows = await PostgresModelAsync.select_safe(
            f"SELECT h.org_id, {_HOST_COLS}, {_SEC_COLS}, o.name AS org_name FROM web_estate_host h "
            "LEFT JOIN web_estate_host_security s ON s.host = h.host "
            "LEFT JOIN wegov_orgs o ON o.id::text = h.org_id::text "
            "WHERE h.org_id IS NOT NULL ORDER BY h.org_id")
        scan = await PostgresModelAsync.select_safe(
            "SELECT scanned, loaded_at::text AS loaded_at FROM web_estate_scan")
    except Exception as exc:  # noqa: BLE001 - tables absent until the first load
        logger.warning(f"[web-estate-security] unavailable: {exc_str(exc)}")
        return JSONResponse({"available": False}, headers=NO_STORE)
    by_org: dict = {}
    for r in rows or []:
        by_org.setdefault(r["org_id"], {"name": r.get("org_name"), "hosts": []})["hosts"].append(r)
    agencies = [{"org_id": oid, "org_name": v["name"], **_summary(v["hosts"])} for oid, v in by_org.items()]
    agencies.sort(key=lambda a: (-a["hosts"], str(a["org_name"] or "")))
    return JSONResponse({"available": True, "scan": (scan or [{}])[0], "agencies": agencies}, headers=NO_STORE)


@router.get("/agency/{org_id}", summary="One agency's hosts with their security posture")
async def agency_security(org_id: Int4Id, request: Request):
    await require_editor(request)
    await _reader(request)
    try:
        hosts = await PostgresModelAsync.select_safe(
            f"SELECT {_HOST_COLS}, {_SEC_COLS} FROM web_estate_host h "
            "LEFT JOIN web_estate_host_security s ON s.host = h.host "
            "WHERE h.org_id = $1 ORDER BY h.host_kind, h.host", [org_id])
        scan = await PostgresModelAsync.select_safe(
            "SELECT scanned, loaded_at::text AS loaded_at FROM web_estate_scan")
    except Exception as exc:  # noqa: BLE001 - tables absent until the first load
        logger.warning(f"[web-estate-security] unavailable: {exc_str(exc)}")
        return JSONResponse({"available": False}, headers=NO_STORE)
    hosts = hosts or []
    return JSONResponse({
        "available": True,
        "org_id": org_id,
        "scan": (scan or [{}])[0],
        "hosts": hosts,
        "summary": _summary(hosts),
    }, headers=NO_STORE)
