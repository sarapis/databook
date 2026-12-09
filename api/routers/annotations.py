"""Volunteer annotations over HTTP (modules/annotate.py).

- `POST /annotate/contract/{contract_id}`: a signed-in, approved person
  contributes one field. Corrections and notes then wait in /review
  (`contract-annotations`); opinions are counted at once. A person TRUSTED for
  `contract-annotations` (annotate.trusted_for) publishes a correction or note at
  once; 1 in 10 is also listed there as a spot check (owner, 2026-10-08).
- `POST /annotate/solicitation/{epin}`: the same for an upcoming solicitation
  (its current contract, its category, a note; docs/UPCOMING-SOLICITATIONS-PLAN.md
  PR 3b). It waits in the same queue.
- `GET /annotate/mine`: that person's own contributions and their status.
- `GET /annotate/contracts?ids=`: what is PUBLIC about these contracts: accepted
  contributions, and opinion counts once enough people gave one.
- `GET /annotate/fields`: what may be contributed, for the form.
- `GET /annotate/opinions`, `POST /annotate/opinions/{void,restore}`: a reviewer
  moderates opinions after the fact (plan §5.3), one person at a time.

⚠ Every endpoint authenticates (`require_editor`: the app's machine credential),
as every router reading the review queue must
(`test_no_router_serves_the_review_queue_without_authenticating`).

⚠ A contribution needs a VERIFIED PERSON. `gate` lets a call with no user token
through on the legacy basic-auth path; that path has no person to credit and no
grant to check, so it is refused here outright.

⚠ Not under `/oce/`, so nothing here is edge-cached: an accept shows on the next
page load.
"""
import os
import sys

from fastapi import APIRouter, Body, HTTPException, Request

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "modules"))

try:
    import annotate
    import dbcreds
    import useridentity
    import workspaceprojects as wp
except ImportError:                                     # pragma: no cover
    from modules import annotate
    from modules import dbcreds
    from modules import useridentity
    from modules import workspaceprojects as wp

from routers.org_admin import actor_of, gate, require_editor

import asyncpg

from config import Config

router = APIRouter(prefix="/annotate", tags=["Volunteer annotations"])


async def _conn():
    return await asyncpg.connect(**dbcreds.settings(Config.db))


async def _contributor(request: Request):
    """The verified person, holding a grant that may contribute."""
    _, person = await gate(request, "volunteer")
    if person is None:
        raise HTTPException(401, "contributions need a signed-in, approved account")
    return person


@router.get("/fields")
async def fields(request: Request):
    await require_editor(request)
    return {"fields": [{"name": f.name, "kind": f.kind, "label": f.label,
                        "needs_source": f.needs_source}
                       for f in annotate.FIELDS.values()],
            "categories": list(annotate.CATEGORIES),
            "not_digital": annotate.NOT_DIGITAL,
            "solicitation_fields": [{"name": f.name, "kind": f.kind, "label": f.label,
                                     "needs_source": f.needs_source}
                                    for f in annotate.SOLICITATION_FIELDS.values()],
            "new_purchase": annotate.NEW_PURCHASE,
            "opinions": list(annotate.OPINIONS),
            "min_raters": annotate.MIN_RATERS}


async def _any_person(request: Request):
    """Any verified, signed-in person: context on the public review list is open to the
    vendor, the agency, researchers, anyone (owner, 2026-10-19), and is moderated before
    it is shown, so it needs an account but no approval."""
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(401, "adding context needs a signed-in account")
    return person


async def _submit(request: Request, target_id: str, payload: dict, target_kind: str):
    # ⚠ Who may send which: an approved volunteer for contracts and solicitations; any
    # signed-in person for review context, which is never published unmoderated.
    person = await (_any_person(request) if target_kind == "review" else _contributor(request))
    field_name = (payload.get("field") or "").strip()
    conn = await _conn()
    try:
        # ⚠ Trusted for THIS queue only (its grant names contract-annotations);
        # decided here from the verified person's grants, never from the payload.
        saved = await annotate.submit(conn, person.id, target_id, field_name, payload,
                                      target_kind=target_kind,
                                      trusted=(target_kind != "review"
                                               and annotate.trusted_for(person, target_kind)))
    except annotate.Invalid as exc:
        raise HTTPException(422, str(exc))
    except annotate.RateLimited as exc:
        raise HTTPException(429, str(exc))
    finally:
        await conn.close()
    effect = saved.get("effect") or {}
    if effect.get("accepted") and effect.get("field") == "category":
        # Published at once: the category is projected into the enrichment table
        # the Digital Services payloads cache for 24h (as a reviewer's accept).
        _refresh_digital_reform_soon()
    return {"ok": True, "submission": saved}


def _refresh_digital_reform_soon():
    import asyncio
    from routers import oce
    asyncio.get_running_loop().create_task(oce.refresh_digital_reform_cache())


@router.post("/contract/{contract_id}")
async def contribute(contract_id: str, request: Request, payload: dict = Body(...)):
    return await _submit(request, contract_id, payload, "contract")


@router.post("/solicitation/{epin}")
async def contribute_solicitation(epin: str, request: Request, payload: dict = Body(...)):
    return await _submit(request, epin, payload, target_kind="solicitation")


@router.post("/review/{contract_id}")
async def contribute_review_context(contract_id: str, request: Request, payload: dict = Body(...)):
    """Context on a contract on the public review list. Always waits for a reviewer."""
    payload = {**payload, "field": "note"}
    return await _submit(request, contract_id, payload, target_kind="review")


@router.get("/mine")
async def my_contributions(request: Request):
    person = await _contributor(request)
    conn = await _conn()
    try:
        return {"contributions": await annotate.mine(conn, person.id)}
    finally:
        await conn.close()


@router.get("/contracts")
async def public_annotations(request: Request, ids: str = ""):
    """Accepted contributions only. Never a pending one, never an opinion below
    the minimum number of people."""
    await require_editor(request)
    wanted = [i.strip() for i in ids.split(",") if i.strip()][:500]
    conn = await _conn()
    try:
        try:
            pool = await useridentity._accounts()
            async with pool.acquire() as acc:
                data = await annotate.for_contracts(conn, wanted, acc)
        except (OSError, asyncpg.PostgresError):
            # No accounts database (identity not set up): everyone is credited
            # anonymously, which is also the default for everyone who did not opt in.
            data = await annotate.for_contracts(conn, wanted, None)
    finally:
        await conn.close()
    return {"contracts": data}


# ── moderating opinions (reviewers) ──────────────────────────────────────────

@router.get("/opinions")
async def opinions(request: Request):
    """Every counted or voided opinion, with who gave it: reviewers see names,
    and the reasons people gave, which are never public."""
    await _opinion_moderator(request)
    conn = await _conn()
    try:
        data = await annotate.opinions_for_review(conn)
    finally:
        await conn.close()
    names = {}
    try:
        pool = await useridentity._accounts()
        async with pool.acquire() as acc:
            for r in await acc.fetch(
                    "SELECT id, display_name FROM person WHERE id = ANY($1::bigint[])",
                    sorted({p["person_id"] for p in data["people"]})):
                names[r["id"]] = r["display_name"]
    except (OSError, asyncpg.PostgresError):
        pass                                            # ids still identify them
    for row in data["opinions"] + data["people"]:
        row["name"] = names.get(row["person_id"]) or f"person {row['person_id']}"
    return data


# Opinions are given on Renewal Review contracts: the Workspace unit `opinions`
# (modules/workspaceprojects), so a reviewer for its project moderates them too.
OPINIONS_UNIT = "opinions"


async def _opinion_moderator(request: Request):
    """Moderating opinions is content moderation (docs/ACCESS-MODEL-PLAN.md D1): a site
    Moderator, or a Manager of the project that governs opinions (admins are both). The
    legacy path (no person) is unchanged."""
    user, person = await gate(request, "person")
    if person is not None and not person.may("moderator", project=wp.project_of(OPINIONS_UNIT)):
        raise HTTPException(403, "this needs a Moderator or a Manager of the project that governs opinions")
    return user, person


async def _moderate(request: Request, payload: dict, counted: bool):
    user, person = await _opinion_moderator(request)
    actor = actor_of(user, person, payload)
    try:
        person_id = int(payload.get("person_id"))
    except (TypeError, ValueError):
        raise HTTPException(400, "person_id is required")
    contract_id = (payload.get("contract_id") or "").strip() or None
    conn = await _conn()
    try:
        changed = await annotate.set_opinions_counted(conn, person_id, counted, actor, contract_id)
    except annotate.Invalid as exc:
        raise HTTPException(400, str(exc))
    finally:
        await conn.close()
    return {"ok": True, "changed": changed, "person_id": person_id,
            "contract_id": contract_id, "actor": actor}


@router.post("/opinions/void")
async def void_opinions(request: Request, payload: dict = Body(...)):
    return await _moderate(request, payload, counted=False)


@router.post("/opinions/restore")
async def restore_opinions(request: Request, payload: dict = Body(...)):
    return await _moderate(request, payload, counted=True)
