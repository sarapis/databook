"""A project site's questions, beyond answering them (docs/QUESTIONS-ANSWER-FLOW-PLAN.md).

PR 3, resolution (§4.3): a MANAGER resolves a question in a sentence or two that may cite its
answers and the project's tasks, changes it, or reopens it (modules/siteresolve, the one write
path). Resolving tells everyone who answered (personnotices.question_resolved) and the people of
each open task waiting on it (site_tasks.question_moved). Every reader then sees it through the
live manifest (project_sites._live folds it in).

PR 4, recommending someone (§2 J3, §4.4–4.5, §5, §6, §8; modules/siterecommend, the one owner):
a signed-in reader names someone for a PUBLIC question and is told ONE thing whatever happens;
the app's `recommendations:send` asks `/_recommendations/due` what to email and reports back;
the email's links ("Not the right person?", "Don't email me suggestions", "Suggest someone
instead") work with the email's own key and no sign-in, through the app; the person is followed
to their answer, and their recommender is told (R3).

Every endpoint needs the app's machine credential; those a person uses need them signed in;
the sender's and the links' are machine-only (require_editor). Answers are `no-store` and live
under /project-sites, never the edge-cached /oce/.
"""
from __future__ import annotations

import logging
import os
import sys
from types import SimpleNamespace

import asyncpg
from fastapi import APIRouter, Body, HTTPException, Request, Response

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modules"))

try:
    import annotate
    import personnotices as pn
    import projectsites as ps
    import sitecomments as sc
    import siterecommend as sr
    import sitereplies as rp
    import siteresolve
    import sitetasks as st
    import useridentity
except ImportError:                                     # pragma: no cover
    from modules import annotate
    from modules import personnotices as pn
    from modules import projectsites as ps
    from modules import sitecomments as sc
    from modules import siterecommend as sr
    from modules import sitereplies as rp
    from modules import siteresolve
    from modules import sitetasks as st
    from modules import useridentity

from routers import project_sites as psr
from routers import site_tasks as sts
from modules.pgint import Int8Id
from routers.org_admin import gate, require_editor

router = APIRouter(prefix="/project-sites", tags=["Project sites: questions"])

logger = logging.getLogger(__name__)


async def _manager_site(request: Request, project: str, number: str, response: Response) -> dict:
    """The signed-in MANAGER, the question they name (as their view holds it), and what a
    resolution may cite. 401 signed out, 403 for anyone but a manager, 404 for no such question."""
    response.headers["Cache-Control"] = "no-store"
    project = psr._slug(project)
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(401, "this needs a signed-in person")
    access = ps.project_access(person, project)
    if not access["manager"]:
        raise HTTPException(403, "only this project's managers resolve its questions")
    _, manifest = await psr._live(project, access["member"])
    view = ps.for_viewer(project, manifest, {}, member=access["member"], manager=access["manager"])["manifest"]
    q = st._question(view, number)
    if q is None or q.get("hidden"):
        raise HTTPException(404, "no such question")
    return {"project": project, "person": person, "access": access, "manifest": manifest, "view": view,
            "q": q, "slug": sc.question_slug(q)}


async def _citable(conn, s: dict) -> tuple:
    """(answer ids, task numbers) a resolution of this question may cite: its published answers,
    and the project's tasks this manager may read."""
    await sc.ensure_schema(conn)
    answers = [r["id"] for r in await conn.fetch(
        "SELECT id FROM project_site_comment WHERE project = $1 AND target_kind = 'question' AND target_id = $2 "
        "AND status = 'published'", s["project"], s["slug"])]
    tasks: list = []
    if st.enabled(s["manifest"]):
        all_tasks = await st.tasks_of(conn, s["project"])
        hidden = await st.hidden_comments(conn, s["project"], all_tasks)
        tasks = [t["number"] for t in st.readable(all_tasks, s["person"], s["view"], True, hidden)]
    return answers, tasks


@router.post("/{project}/questions/{number}/resolution",
             summary="Resolve a question, or change its resolution (the project's managers)")
async def resolve(project: str, number: str, request: Request, response: Response, payload: dict = Body(...)):
    s = await _manager_site(request, project, number, response)
    conn = await psr._conn()
    try:
        answers, tasks = await _citable(conn, s)
        try:
            out = await siteresolve.resolve(conn, s["project"], s["slug"], s["person"].id, s["access"],
                                            payload.get("text"), payload.get("cites"), answers, tasks)
        except siteresolve.Invalid as e:
            raise HTTPException(422, str(e))
        except PermissionError as e:
            raise HTTPException(403, str(e))
        told = 0
        if out["first"]:
            event = await conn.fetchval(
                "SELECT max(id) FROM project_site_question_resolution_event WHERE project = $1 AND slug = $2 "
                "AND kind = 'resolved'", s["project"], s["slug"])
            try:
                recommenders = await sr.recommenders_of(conn, s["project"], s["slug"])
                told = await pn.question_resolved(conn, s["project"], s["slug"], event, s["person"].id, recommenders)
            except (OSError, asyncpg.PostgresError) as e:
                logger.error("[questions] telling %s/%s's answerers it was resolved failed: %s",
                             s["project"], s["slug"], type(e).__name__)
            await sts.question_moved(conn, s["project"], s["slug"], "resolved", s["person"].id)
    finally:
        await conn.close()
    row = out["row"]
    return {"ok": True, "question": int(s["q"]["number"]), "first": out["first"], "changed": out["changed"],
            "told": told, "resolution": {"text": row["text"], "cites": siteresolve.apply(
                {"questions": [s["q"]]}, [row])["questions"][0]["resolution"]["cites"]}}


@router.delete("/{project}/questions/{number}/resolution", summary="Reopen a resolved question (the project's managers)")
async def reopen(project: str, number: str, request: Request, response: Response):
    s = await _manager_site(request, project, number, response)
    conn = await psr._conn()
    try:
        done = await siteresolve.reopen(conn, s["project"], s["slug"], s["person"].id, s["access"])
    finally:
        await conn.close()
    if not done:
        raise HTTPException(409, "this question is not resolved here: a question resolved in its passage is "
                                 "reopened by editing it in Manage site")
    return {"ok": True, "question": int(s["q"]["number"])}


# ── recommending someone (PR 4) ──────────────────────────────────────────────

def _public_question(project: str, manifest: dict, number) -> dict | None:
    """The question as a PUBLIC reader holds it, or None: only a question anyone may read is
    ever put in an email to an address outside the project (§6)."""
    view = ps.for_viewer(project, manifest, {}, member=False)["manifest"]
    q = st._question(view, str(number))
    if q is None or q.get("hidden") or q.get("audience") != "public":
        return None
    return q


@router.post("/{project}/questions/{number}/recommendations",
             summary="Suggest someone to answer a public question (signed in); one answer whatever happens")
async def recommend(project: str, number: str, request: Request, response: Response, payload: dict = Body(...)):
    response.headers["Cache-Control"] = "no-store"
    project = psr._slug(project)
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(401, "suggesting someone needs a signed-in account")
    if getattr(request.state, "viewing_as", False):
        raise HTTPException(403, "not while viewing as someone")
    _, manifest = await psr._live(project, False)
    q = _public_question(project, manifest, number)
    if q is None:
        raise HTTPException(404, "only a public question can be sent to someone outside the project")
    conn = await psr._conn()
    try:
        await sr.recommend(conn, project, {"slug": sc.question_slug(q), "number": q["number"]}, payload.get("email"),
                           payload.get("name"), payload.get("note"), person.id, getattr(person, "email", None))
    except sr.Invalid as e:
        raise HTTPException(422, str(e))
    except sr.OverCap as e:
        raise HTTPException(429, str(e))
    finally:
        await conn.close()
    return {"ok": True, "message": sr.RECOMMENDED}


@router.get("/{project}/questions/{number}/arrival",
            summary="Who suggested the signed-in person for this question (its welcome line); marks them arrived")
async def arrival(project: str, number: str, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    project = psr._slug(project)
    _, person = await gate(request, "person")
    if person is None or not getattr(person, "email", None):
        return {"suggested_by": []}
    access = ps.project_access(person, project)
    _, manifest = await psr._live(project, access["member"])
    view = ps.for_viewer(project, manifest, {}, member=access["member"], manager=access["manager"])["manifest"]
    q = st._question(view, number)
    if q is None or q.get("hidden"):
        raise HTTPException(404, "no such question")
    slug = sc.question_slug(q)
    conn = await psr._conn()
    try:
        recs = await sr.for_viewer(conn, project, slug, person.email)
        if recs and not getattr(request.state, "viewing_as", False):
            await sr.arrived(conn, project, slug, person.id, person.email)
        names = await _credits([r["recommender_id"] for r in recs])
        parents = await _parent_names(conn, [r["parent_id"] for r in recs if r["recommender_id"] is None])
    finally:
        await conn.close()
    return {"suggested_by": [{"by": names.get(r["recommender_id"]) if r["recommender_id"] is not None
                              else parents.get(r["parent_id"]) or "Someone we asked first",
                              "note": r["note"]} for r in recs]}


async def _credits(ids) -> dict:
    """{person_id: public credit}: a name only for those who chose public credit (annotate)."""
    ids = [i for i in ids if i is not None]
    if not ids:
        return {}
    try:
        pool = await useridentity._accounts()
        async with pool.acquire() as acc:
            return await annotate.credits(acc, ids)
    except (OSError, asyncpg.PostgresError) as e:
        logger.warning("[recommend] credits unreadable: %s", type(e).__name__)
        return {}


async def _parent_names(conn, ids) -> dict:
    """A passed-on recommendation (E6) is credited to the person it was passed on BY: the name
    their own recommender gave them, or nothing."""
    ids = sorted({int(i) for i in ids if i is not None})
    if not ids:
        return {}
    return {r["id"]: r["name"] for r in await conn.fetch(
        "SELECT id, name FROM project_site_recommendation WHERE id = ANY($1::bigint[]) AND name IS NOT NULL", ids)}


async def after_answer(conn, project: str, slug: str, person, comment_id: int, private: bool = False) -> int:
    """After an answer is published: the recommendations of this question to this person are
    `answered`, and their recommenders are told (R3). Every path that publishes an answer calls
    it (with site_tasks.first_answer). A failure to tell is logged, never raised.
    ⚠ A PRIVATE answer (R2) still marks them answered (the managers' view, and the sign-in link then
    only opens the page), but its recommender is NOT told: that someone answered, privately, is the
    project team's to know."""
    try:
        recs = await sr.answered(conn, project, slug, person.id, getattr(person, "email", None), comment_id)
        if not recs or private:
            return 0
        return await pn.recommendation_answered(conn, project, slug, comment_id,
                                                [r["recommender_id"] for r in recs], person.id)
    except (OSError, asyncpg.PostgresError) as e:
        logger.error("[recommend] following %s/%s's answer to its recommenders failed: %s", project, slug, type(e).__name__)
        return 0


# ── private answers (§9 R2: "Send privately to the project team") ─────────────

async def may_answer_privately(conn, project: str, access: dict, person, slug: str) -> bool:
    """Who may send an answer privately (R2, decided: suggested people and members): the project's
    members (managers included), and anyone suggested for THIS question."""
    if access.get("member") or access.get("manager"):
        return True
    email = getattr(person, "email", None)
    return bool(email) and bool(await sr.for_viewer(conn, project, slug, email))


@router.get("/{project}/questions/{number}/private-answers",
            summary="The private answers to one question: every one for its managers, your own for you (signed in)")
async def private_answers(project: str, number: str, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    project = psr._slug(project)
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(401, "sign in first")
    access = ps.project_access(person, project)
    _, manifest = await psr._live(project, access["member"])
    view = ps.for_viewer(project, manifest, {}, member=access["member"], manager=access["manager"])["manifest"]
    q = st._question(view, number)
    if q is None or q.get("hidden"):
        raise HTTPException(404, "no such question")
    slug = sc.question_slug(q)
    conn = await psr._conn()
    try:
        answers = await sc.for_team(conn, project, slug, person.id, access["manager"],
                                    lambda ids: sts._names(ids, True))
        may = await may_answer_privately(conn, project, access, person, slug)
    finally:
        await conn.close()
    return {"answers": answers, "may_send": may, "manager": bool(access["manager"])}


# ── the sender (the app's recommendations:send; machine only) ────────────────

async def _email_question(conn, project: str, number: int, cache: dict) -> dict | None:
    """What the email says of one question, as a PUBLIC reader may see it (tasks by number, title
    and status, as its page shows them signed out: owner, 2026-11-16; pages by name), or None
    when it is no longer public.

    ⚠ `cache` is the caller's, one per request: every read here is made once per PROJECT (the
    manifest, its tasks and hidden comments, its answer counts) and each question's result once, so
    a list of up to 200 rows costs a few queries per project, not several per row (My Questions'
    two lists ran them per row behind the app's 10-second timeout: review 2026-11-20 L6)."""
    key = ("question", project, int(number))
    if key in cache:
        return cache[key]
    if project not in cache:
        try:
            _, manifest = await psr._live(project, False)
        except HTTPException:
            manifest = None
        cache[project] = manifest
    manifest = cache[project]
    if manifest is None:
        return None
    q = _public_question(project, manifest, number)
    if q is None:
        cache[key] = None
        return None
    slug = sc.question_slug(q)
    pkey = ("project", project)
    if pkey not in cache:
        view = ps.for_viewer(project, manifest, {}, member=False)["manifest"]
        visible = []
        if st.enabled(manifest):
            tasks = await st.tasks_of(conn, project)
            hidden = await st.hidden_comments(conn, project, tasks)
            visible = sorted((t for t in tasks if st.visible(t, view, False, hidden)), key=lambda t: t["number"])
        await sc.ensure_schema(conn)
        answers = {r["target_id"]: int(r["n"]) for r in await conn.fetch(
            "SELECT target_id, count(*) AS n FROM project_site_comment WHERE project = $1 AND target_kind = 'question' "
            "AND status = 'published' GROUP BY target_id", project)}
        cache[pkey] = {"tasks": visible, "answers": answers}
    moves, affects = [], []
    for t in cache[pkey]["tasks"]:
        if slug in st.waiting_slugs(t) or slug in st.question_slugs(t):
            if t["status"] not in st.CLOSED and len(moves) < 3:
                moves.append({"ref": f"T{t['number']}", "title": t["title"], "status_label": st.STATUS_LABELS[t["status"]],
                              "waits": slug in st.waiting_slugs(t)})
            page = st.affects(t.get("outcome_url"), project)
            if page and page["label"] not in [a["label"] for a in affects]:
                affects.append(page)
    addressees = manifest.get("addressees") or {}
    cache[key] = {"number": int(q["number"]), "slug": slug, "html": q.get("body") or "",
                  "for": [(addressees.get(k) or {}).get("name") or k for k in (q.get("to") or [])],
                  "resolution": (q.get("resolution") or {}).get("text"),
                  "site": (manifest.get("project") or {}).get("name") or project,
                  "moves": moves, "affects": [a["label"] for a in affects],
                  "answers": cache[pkey]["answers"].get(slug, 0)}
    return cache[key]


@router.get("/_recommendations/due", summary="What recommendations to email now (the app's command; machine only)")
async def recommendations_due(request: Request, response: Response, limit: int = 50):
    await require_editor(request)
    response.headers["Cache-Control"] = "no-store"
    conn = await psr._conn()
    try:
        await sr.clear_old_addresses(conn)        # C6, every run: cheap, and never forgotten
        entries = await sr.due(conn, max(1, min(int(limit), 200)))
        cache: dict = {}
        out, gone = [], []
        names = await _credits({i["recommender_id"] for e in entries for i in e["items"]})
        for e in entries:
            items = []
            for i in e["items"]:
                q = await _email_question(conn, i["project"], i["number"], cache)
                if q is None:
                    gone.append(i["id"])              # no longer public: never sent
                    continue
                parent = None
                if i["recommender_id"] is None and i["parent_id"] is not None:
                    parent = await conn.fetchval("SELECT name FROM project_site_recommendation WHERE id = $1", i["parent_id"])
                items.append({"id": i["id"], "project": i["project"], "token": i["token"], "name": i["name"], "note": i["note"],
                              "by": names.get(i["recommender_id"]) if i["recommender_id"] is not None else (parent or "Someone we asked"),
                              "passed_on": i["recommender_id"] is None, "question": q})
            if items:
                out.append({"email": e["email"], "items": items})
        if gone:
            await conn.execute("UPDATE project_site_recommendation SET state = 'held', held_reason = 'not_public', "
                               "state_at = now() WHERE id = ANY($1::bigint[])", gone)
    finally:
        await conn.close()
    return {"people": out}


@router.post("/_recommendations/sent", summary="Mark recommendations sent, or failed (the app's command; machine only)")
async def recommendations_sent(request: Request, payload: dict = Body(...)):
    await require_editor(request)
    ids = [i for i in (payload.get("ids") or []) if isinstance(i, int)]
    inv = payload.get("invitation_id")
    conn = await psr._conn()
    try:
        return {"marked": await sr.mark_sent(conn, ids, payload.get("ok") is True, inv if isinstance(inv, int) else None)}
    finally:
        await conn.close()


# ── the account page's list of one-click sign-in links (§8: the email is forwarded) ──

@router.get("/_my/sign-in-links", summary="The signed-in person's one-click sign-in links that still work (the account page)")
async def my_sign_in_links(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(401, "sign in first")
    conn = await psr._conn()
    try:
        rows = await sr.active_links(conn, getattr(person, "email", None))
        cache: dict = {}
        out = []
        for r in rows:
            q = await _email_question(conn, r["project"], r["number"], cache)
            out.append({"id": r["id"], "project": r["project"], "number": r["number"],
                        "site": q["site"] if q else None, "sent_at": r["sent_at"], "expires_at": r["expires_at"]})
    finally:
        await conn.close()
    return {"links": out}


@router.get("/_my/suggested-questions", summary="Every question suggested to the signed-in person by email (My Questions)")
async def my_suggested_questions(request: Request, response: Response):
    """The "My Questions" page (owner, 2026-11-16): each question emailed to this person's
    address, once, with everyone who referred them and their notes, newest first. A question is
    shown as a PUBLIC reader holds it (_email_question, the email's own view), so one no longer
    public drops out. `status`: answered (they answered it from a suggestion), declined (they
    said not for me), else open; `resolved` from the question itself."""
    response.headers["Cache-Control"] = "no-store"
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(401, "sign in first")
    conn = await psr._conn()
    try:
        rows = await sr.sent_to(conn, getattr(person, "email", None))
        names = await _credits({r["recommender_id"] for r in rows if r["recommender_id"] is not None})
        parents = await _parent_names(conn, [r["parent_id"] for r in rows if r["recommender_id"] is None])
        cache: dict = {}
        out: dict = {}
        for r in rows:                       # newest first: a question's first row is its latest send
            key = (r["project"], int(r["number"]))
            if key not in out:
                q = await _email_question(conn, r["project"], r["number"], cache)
                if q is None:
                    continue
                out[key] = {"project": r["project"], "number": q["number"], "site": q["site"], "html": q["html"],
                            "for": q["for"], "resolution": q["resolution"], "moves": q["moves"], "answers": q["answers"],
                            "sent_at": r["sent_at"], "states": [], "referrers": []}
            item = out[key]
            item["states"].append(r["state"])
            by = names.get(r["recommender_id"]) if r["recommender_id"] is not None \
                else parents.get(r["parent_id"]) or "Someone we asked"
            item["referrers"].append({"by": by or None, "note": r["note"], "passed_on": r["recommender_id"] is None})
    finally:
        await conn.close()
    questions = []
    for item in out.values():
        states = item.pop("states")
        item["status"] = "answered" if "answered" in states else ("declined" if all(s == "declined" for s in states) else "open")
        questions.append(item)
    return {"questions": questions}


@router.get("/_my/waiting-suggestions", summary="Per project the signed-in person manages: suggestions waiting for an OK or held (Tasks)")
async def my_waiting_suggestions(request: Request, response: Response):
    """Tasks (owner, 2026-12-03): a project's Managers decide its suggestions, so each of them sees how many wait
    (`queued`, a City address needing an OK) or are held. Counts only, and only for projects this person manages
    (ps.project_access); the suggestions themselves stay on Manage site › Questions."""
    response.headers["Cache-Control"] = "no-store"
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(401, "sign in first")
    conn = await psr._conn()
    try:
        counts = await sr.waiting_counts(conn)
    finally:
        await conn.close()
    return {"projects": {p: c for p, c in counts.items() if ps.project_access(person, p)["manager"]}}


@router.get("/_my/referrals", summary="The people the signed-in person suggested, and which answered (My Questions)")
async def my_referrals(request: Request, response: Response):
    """The referrals list on "My Questions" (owner, 2026-11-16): whom this person suggested, for
    which question, when, and whether it led to a published answer. Nothing else about a referral
    is ever said (the form's privacy rule: sr.sent_by)."""
    response.headers["Cache-Control"] = "no-store"
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(401, "sign in first")
    conn = await psr._conn()
    try:
        await sc.ensure_schema(conn)
        rows = await sr.sent_by(conn, person.id)
        cache: dict = {}
        out = []
        for r in rows:
            q = await _email_question(conn, r["project"], r["number"], cache)
            out.append({"project": r["project"], "number": r["number"], "site": q["site"] if q else None,
                        "question": q["html"] if q else None, "name": r["name"], "email": r["email"], "note": r["note"],
                        "created_at": r["created_at"], "answered": r["answered_publicly"],
                        "answer_id": r["answer_comment_id"]})
    finally:
        await conn.close()
    return {"referrals": out}


@router.post("/_my/sign-in-links/{rid}/revoke", summary="Stop one of the signed-in person's one-click sign-in links")
async def revoke_my_sign_in_link(rid: Int8Id, request: Request):
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(401, "sign in first")
    if getattr(request.state, "viewing_as", False):
        raise HTTPException(403, "viewing as someone else: nothing is changed")
    conn = await psr._conn()
    try:
        ok = await sr.revoke_link(conn, getattr(person, "email", None), int(rid))
    finally:
        await conn.close()
    if not ok:
        raise HTTPException(404, "no such link of yours, or it already stopped working")
    return {"ok": True}


# ── the email's links (no sign-in; the app holds the token and calls these) ──

async def _by_token(conn, token) -> dict:
    r = await sr.by_token(conn, str(token or ""))
    if r is None:
        raise HTTPException(404, "this link is not one we sent, or it was replaced by a newer email")
    return r


@router.post("/_recommendations/link", summary="What one email's link is about (machine only)")
async def recommendation_link(request: Request, payload: dict = Body(...)):
    await require_editor(request)
    conn = await psr._conn()
    try:
        r = await _by_token(conn, payload.get("token"))
        q = await _email_question(conn, r["project"], r["number"], {})
    finally:
        await conn.close()
    return {"project": r["project"], "number": r["number"], "state": r["state"], "public": q is not None,
            "site": q["site"] if q else None, "email": r["email"]}


@router.post("/_recommendations/answer-link", summary="Who a one-click sign-in link (§8.1) is for, while it works (machine only)")
async def recommendation_answer_link(request: Request, payload: dict = Body(...)):
    """The app's /a/{token}: the address it may sign in and the question it opens, or 404 (an
    unknown, expired, declined or revoked link). The app checks the account itself (it alone
    reads accounts): an admin is never signed in by it."""
    await require_editor(request)
    conn = await psr._conn()
    try:
        r = await sr.answer_link(conn, str(payload.get("token") or ""))
        q = await _email_question(conn, r["project"], r["number"], {}) if r else None
    finally:
        await conn.close()
    if r is None:
        raise HTTPException(404, "this link has expired or was replaced")
    return {"project": r["project"], "number": r["number"], "email": r["email"], "sign_in": r["sign_in"] and q is not None,
            "public": q is not None}


@router.post("/_recommendations/decline", summary="\"Not the right person?\": this question is not sent to them again (machine only)")
async def recommendation_decline(request: Request, payload: dict = Body(...)):
    await require_editor(request)
    conn = await psr._conn()
    try:
        await _by_token(conn, payload.get("token"))
        r = await sr.decline(conn, str(payload.get("token")))
    finally:
        await conn.close()
    return {"ok": True, "project": r["project"], "number": r["number"]}


@router.post("/_recommendations/optout", summary="Never email this address a suggestion again (machine only)")
async def recommendation_optout(request: Request, payload: dict = Body(...)):
    """By an email's link (`token`), or by address (`email`, `source` complaint or bounce: the
    Resend webhook)."""
    await require_editor(request)
    conn = await psr._conn()
    try:
        if payload.get("token"):
            r = await _by_token(conn, payload.get("token"))
            email, source = r["email"], "link"
            if not email:
                h = r["email_hash"]
                await sr.opt_out(conn, None, "link", h=h)    # held too, whatever their state (M4)
                return {"ok": True}
        else:
            email, source = str(payload.get("email") or ""), str(payload.get("source") or "")
            if source not in ("complaint", "bounce"):
                raise HTTPException(422, "source is complaint or bounce")
            try:
                email = sr.clean_email(email)
            except sr.Invalid as e:
                raise HTTPException(422, str(e))
        await sr.opt_out(conn, email, source)
    finally:
        await conn.close()
    return {"ok": True}


@router.post("/_recommendations/pass-on", summary="\"Suggest someone instead\" from the email, no sign-in (E6; machine only)")
async def recommendation_pass_on(request: Request, payload: dict = Body(...)):
    """The person we wrote to names someone better: an ordinary recommendation FROM them, under
    every cap (counted by their address's hash), with the same one answer."""
    await require_editor(request)
    conn = await psr._conn()
    try:
        r = await _by_token(conn, payload.get("token"))
        if not r["email"]:
            raise HTTPException(410, "this suggestion is too old to pass on")
        _, manifest = await psr._live(r["project"], False)
        q = _public_question(r["project"], manifest, r["number"])
        if q is None:
            raise HTTPException(404, "this question is no longer open to the public")
        try:
            await sr.recommend(conn, r["project"], {"slug": sc.question_slug(q), "number": q["number"]},
                               payload.get("email"), payload.get("name"), payload.get("note"), None, r["email"], parent_id=r["id"])
        except sr.Invalid as e:
            raise HTTPException(422, str(e))
        except sr.OverCap as e:
            raise HTTPException(429, str(e))
        await sr.decline(conn, str(payload.get("token")))
    finally:
        await conn.close()
    return {"ok": True, "message": sr.RECOMMENDED}


# ── answering by reply (PR 5, §10; modules/sitereplies, the one path) ────────

async def _reply_rec(conn, rid: int) -> dict:
    r = await conn.fetchrow("SELECT id, project, slug, number, email, state, recommender_id FROM project_site_recommendation "
                            "WHERE id = $1", int(rid))
    if r is None:
        raise HTTPException(404, "no such suggestion")
    return dict(r)


async def _post_answer(conn, rec: dict, person_id: int, email: str, answer: str) -> dict:
    """Post a reply as the person's answer through the form's own path (sitecomments.submit, via
    'email'), and follow it as any answer: the waiting tasks' people, the recommender."""
    row, manifest = await psr._live(rec["project"], False)
    q = _public_question(rec["project"], manifest, rec["number"])
    if q is None:
        raise rp_NotPublic()
    view = ps.for_viewer(rec["project"], manifest, {}, member=False)["manifest"]
    saved = await sc.submit(conn, int(person_id), rec["project"], view, row["id"], "question", sc.question_slug(q), answer,
                            via="email")
    person = SimpleNamespace(id=int(person_id), email=email)
    await sts.first_answer(conn, rec["project"], saved["target_id"], saved["id"], person.id)
    await after_answer(conn, rec["project"], saved["target_id"], person, saved["id"])
    return {"comment_id": saved["id"], "site": (manifest.get("project") or {}).get("name") or rec["project"]}


class rp_NotPublic(Exception):
    """The question stopped being public between the reply and its posting."""


@router.post("/_replies/received", summary="What happens to one reply to a suggestion email (the app's webhook; machine only)")
async def reply_received(request: Request, payload: dict = Body(...)):
    """The app verified Resend's signed webhook and fetched the message: {message_id, from, to, cc,
    headers, text, html}. Decides (sitereplies.decide), holds what is not posted, and says what to
    do: `post` (the app finds or makes the person for the address, E1, then calls /_replies/post),
    `hold`, `ignore` or `drop`, with the receipt to send and to whom."""
    await require_editor(request)
    to = list(payload.get("to") or []) + list(payload.get("cc") or [])
    found = rp.parse_address(to)
    conn = await psr._conn()
    try:
        await sr.ensure_schema(conn)
        await rp.ensure_schema(conn)
        rec = await rp.find(conn, *found) if found else None
        public, site = False, None
        if rec:
            try:
                _, manifest = await psr._live(rec["project"], False)
                public = _public_question(rec["project"], manifest, rec["number"]) is not None
                site = (manifest.get("project") or {}).get("name") or rec["project"]
            except HTTPException:
                public = False
        fwd = await rp.forwarded_count(conn, rec["id"]) if rec else 0
        d = rp.decide(payload, rec, public, fwd)
        if d["action"] == "hold" and await rp.hold(conn, rec, d, payload) is None and payload.get("message_id"):
            # Held already: the webhook came again (Resend redelivers what the app answered 5xx,
            # review 2026-11-20 M3). One hold, one receipt.
            logger.info("[replies] a reply held before: duplicate")
            return {"action": "duplicate", "reason": None, "receipt": None, "receipt_to": None, "answer": None,
                    "recommendation_id": rec["id"] if rec else None, "project": None, "number": None, "site": None}
    finally:
        await conn.close()
    logger.info("[replies] a reply: %s (%s)", d["action"], d["reason"])
    return {"action": d["action"], "reason": d["reason"], "receipt": d["receipt"], "receipt_to": d["receipt_to"],
            "answer": d["answer"] if d["action"] in ("post", "hold") else None,
            "recommendation_id": rec["id"] if rec else None, "project": rec["project"] if rec else None,
            "number": rec["number"] if rec else None, "site": site}


_REPLY_POST_LOCK = 7_310_419


@router.post("/_replies/post", summary="Post a checked reply as the person's answer (the app's webhook; machine only)")
async def reply_post(request: Request, payload: dict = Body(...)):
    await require_editor(request)
    pid, answer = payload.get("person_id"), str(payload.get("answer") or "")
    if not isinstance(pid, int) or not answer.strip():
        raise HTTPException(422, "person_id and answer are required")
    conn = await psr._conn()
    try:
        rec = await _reply_rec(conn, payload.get("recommendation_id") or 0)
        mid = str(payload.get("message_id") or "")[:300]
        await rp.ensure_schema(conn)
        if mid:
            # One post per message, even when a redelivery (review 2026-11-20 M3: the app answers 5xx
            # so Resend tries again) arrives while the first is still posting: the check and the post
            # run under the message's lock, held by this connection until it closes.
            await conn.execute("SELECT pg_advisory_lock($1, hashtext($2))", _REPLY_POST_LOCK, mid)
        if mid and await conn.fetchval("SELECT 1 FROM project_site_reply WHERE message_id = $1", mid):
            return {"action": "duplicate"}              # Resend delivered the webhook twice: posted once
        try:
            out = await _post_answer(conn, rec, pid, rec["email"] or "", answer)
        except (sc.RateLimited, sc.Suspended) as e:
            reason = "limit" if isinstance(e, sc.RateLimited) else "suspended"
            # Only a reply decide() said to post comes here, and that needs the sender to be the address
            # we wrote to with DMARC passing: so held as verified (L4: the managers see which are not).
            await rp.hold(conn, rec, {"sender": rec["email"] or "?", "reason": reason, "answer": answer, "dmarc": True},
                          {"message_id": payload.get("message_id"), "text": answer, "headers": {}})
            return {"action": "hold", "reason": reason, "receipt": "held"}
        except (rp_NotPublic, sc.Invalid):
            return {"action": "hold", "reason": "not_public", "receipt": "not_public"}
        token = sr.new_token()
        await rp.posted(conn, rec, rec["email"] or "", answer, out["comment_id"], payload.get("message_id"), token)
    finally:
        await conn.close()
    return {"action": "posted", "comment_id": out["comment_id"], "takedown_token": token, "project": rec["project"],
            "number": rec["number"], "site": out["site"]}


@router.post("/_replies/hold", summary="Hold a checked reply no person could be found for (the app's webhook; machine only)")
async def reply_hold(request: Request, payload: dict = Body(...)):
    """decide() said `post`, but the app could make no person for the address we wrote to (its
    account is disabled, or two people hold it: People::forReplyAddress). That will not change on a
    retry, so the reply is held for the project's managers with reason `no_person`, once per
    message, instead of being retried until Resend gives up (review 2026-11-22 C9). Only a reply
    decide() said to post comes here, so its sender is the address we wrote to, DMARC passing."""
    await require_editor(request)
    answer = str(payload.get("answer") or "")
    if not answer.strip():
        raise HTTPException(422, "answer is required")
    conn = await psr._conn()
    try:
        rec = await _reply_rec(conn, payload.get("recommendation_id") or 0)
        held_id = await rp.hold(conn, rec, {"sender": rec["email"] or "?", "reason": "no_person", "answer": answer,
                                            "dmarc": True},
                                {"message_id": payload.get("message_id"), "text": answer, "headers": {}})
    finally:
        await conn.close()
    if held_id is None and payload.get("message_id"):
        return {"action": "duplicate", "reason": None}
    logger.info("[replies] a reply held: no person for its address")
    return {"action": "hold", "reason": "no_person"}


@router.post("/_replies/takedown", summary="\"Take it down\" from a receipt: hide the answer, no sign-in (machine only)")
async def reply_takedown(request: Request, payload: dict = Body(...)):
    await require_editor(request)
    conn = await psr._conn()
    try:
        r = await rp.by_takedown(conn, str(payload.get("token") or ""))
        if r is None:
            raise HTTPException(404, "this answer is already down, or the link is not one we sent")
        async with conn.transaction():
            await sc.set_status(conn, int(r["comment_id"]), "hidden", "its author, from the receipt email")
            await rp.taken_down(conn, r["id"])
    finally:
        await conn.close()
    return {"ok": True, "project": r["project"]}


_REPLY_DECIDE_LOCK = 7_310_420


def _approvable(dmarc, from_email, wrote_to) -> bool:
    """Whether a manager may post a held reply (owner, 2026-11-20, review L4 option a): its sender
    passed DMARC, or it came from the address we wrote to. ONE rule, for the decision and the view."""
    return bool(dmarc) or (from_email or "").lower() == (wrote_to or "").lower()


@router.post("/{project}/replies/{reply_id}/{action}", summary="Approve or decline a held reply (the project's managers)")
async def reply_decide(project: str, reply_id: Int8Id, action: str, request: Request, response: Response,
                       payload: dict = Body(default={})):
    """Approve: posted under the sender's own person (the app found or made it, E1: `person_id`), and
    recorded as a suggestion from the person we wrote to, so the chain shows; the app sends the
    receipt. Decline: nothing posted; the app sends one line, only if the sender's domain passed DMARC."""
    response.headers["Cache-Control"] = "no-store"
    project = psr._slug(project)
    _, person = await gate(request, "person")
    if person is None or not ps.project_access(person, project)["manager"]:
        raise HTTPException(403, "only this project's managers decide held replies")
    if action not in ("approve", "decline"):
        raise HTTPException(404, "no such action")
    conn = await psr._conn()
    try:
        await rp.ensure_schema(conn)
        # ⚠ One decision per held reply (review 2026-11-20 L3): two approvals at once (a double click,
        # two managers) each read it `held` and each posted it. The read, the post and the mark run
        # under the reply's lock, held by this connection (its own, psr._conn) until it closes; the
        # second then finds it decided.
        await conn.execute("SELECT pg_advisory_lock($1, ($2::bigint % 2147483647)::int)", _REPLY_DECIDE_LOCK, reply_id)
        row = await conn.fetchrow("SELECT * FROM project_site_reply WHERE id = $1 AND project = $2 AND state = 'held'",
                                  reply_id, project)
        if row is None:
            raise HTTPException(409, "that reply is not waiting on a decision")
        if action == "decline":
            await rp.decided(conn, project, reply_id, False, person.id)
            return {"ok": True, "to": row["from_email"] if row["dmarc"] else None, "number": row["number"]}
        pid = payload.get("person_id")
        if not isinstance(pid, int) or not row["answer"] or row["recommendation_id"] is None:
            raise HTTPException(422, "an approved reply needs its answer, its suggestion and the sender's person")
        rec = await _reply_rec(conn, row["recommendation_id"])
        if not _approvable(row["dmarc"], row["from_email"], rec["email"]):
            # Owner, 2026-11-20 (review L4, option a): a reply from someone other than the address we
            # wrote to, whose domain failed DMARC, names a sender nobody verified: it is never posted
            # (it would be credited to, and make a person for, whatever From claimed). Decline only.
            raise HTTPException(409, "not posted: it was not sent by the person we wrote to, and its sender "
                                     "could not be verified, so it can only be declined")
        try:
            out = await _post_answer(conn, rec, pid, row["from_email"], row["answer"])
        except (sc.RateLimited, sc.Suspended, sc.Invalid, rp_NotPublic) as e:
            raise HTTPException(409, f"not posted: {e}" if str(e) else "not posted: the question is no longer public")
        await rp.decided(conn, project, reply_id, True, person.id, out["comment_id"])
        token = sr.new_token()
        await conn.execute("UPDATE project_site_reply SET takedown_hash = $2 WHERE id = $1", reply_id, rp.token_hash(token))
        if row["from_email"] != (rec["email"] or ""):
            # §10.4: recorded as a suggestion from the person we wrote to, so Sam → Jordan → Pat shows.
            await conn.execute(
                "INSERT INTO project_site_recommendation (project, slug, number, recommender_hash, parent_id, email, email_hash, "
                "state, token_hash, answer_comment_id) VALUES ($1, $2, $3, $4, $5, $6, $7, 'answered', $8, $9)",
                rec["project"], rec["slug"], rec["number"], sr.email_hash(rec["email"] or row["from_email"]), rec["id"],
                row["from_email"], sr.email_hash(row["from_email"]), sr.token_hash(sr.new_token()), out["comment_id"])
    finally:
        await conn.close()
    return {"ok": True, "comment_id": out["comment_id"], "to": row["from_email"], "takedown_token": token,
            "number": rec["number"], "site": out["site"]}


# ── managers: the workspace view (PR 6, J5) and the City queue (C4) ───────────

@router.get("/{project}/questions/overview", summary="Each question's answers, suggestions and waiting tasks (the project's managers)")
async def overview(project: str, request: Request, response: Response):
    """The workspace Questions tab (§2 J5): per question its published answers, its suggestions
    (sent · joined · answered, and the rest), the tasks waiting on it and whether it is
    resolved; and the suggestions waiting on a manager (a City address, C4) or held."""
    response.headers["Cache-Control"] = "no-store"
    project = psr._slug(project)
    _, person = await gate(request, "person")
    if person is None or not ps.project_access(person, project)["manager"]:
        raise HTTPException(403, "only this project's managers see this")
    _, manifest = await psr._live(project, True)
    view = ps.for_viewer(project, manifest, {}, member=True, manager=True)["manifest"]
    conn = await psr._conn()
    try:
        rec = await sr.overview(conn, project)
        await sc.ensure_schema(conn)
        answers = {r["target_id"]: r["n"] for r in await conn.fetch(
            "SELECT target_id, count(*) AS n FROM project_site_comment WHERE project = $1 AND target_kind = 'question' "
            "AND status = 'published' GROUP BY target_id", project)}
        waits: dict = {}
        if st.enabled(manifest):
            for t in await st.tasks_of(conn, project):
                for slug in st.waiting_slugs(t):
                    waits.setdefault(slug, []).append({"number": t["number"], "status_label": st.STATUS_LABELS[t["status"]],
                                                       "closed": t["status"] in st.CLOSED})
    finally:
        await conn.close()
    conn = await psr._conn()
    try:
        replies = await rp.held(conn, project)               # the held replies (PR 5, §10.3–10.4)
    finally:
        await conn.close()
    names = await _credits({w["recommender_id"] for w in rec["waiting"]})
    numbers = {sc.question_slug(q): q.get("number") for q in view.get("questions") or []}
    questions = {}
    for q in view.get("questions") or []:
        slug = sc.question_slug(q)
        questions[slug] = {"number": q.get("number"), "answers": int(answers.get(slug, 0)),
                           "suggestions": rec["counts"].get(slug, {}), "waiting_tasks": waits.get(slug, []),
                           "resolved": bool(q.get("resolved")), "resolution": (q.get("resolution") or {}).get("text")}
    return {"project": project, "questions": questions,
            "waiting": [{**{k: w[k] for k in ("id", "number", "email", "name", "note", "state", "held_reason", "passed_on",
                                              "created_at")},
                         "by": names.get(w["recommender_id"]) if w["recommender_id"] is not None else "Passed on by the person we asked",
                         "question": numbers.get(w["slug"], w["number"])}
                        for w in rec["waiting"]],
            # `verified`: whether the sender's domain passed DMARC, whatever the reason it is held (L4): an
            # approval posts it under `from`, so a manager must see when that address is only claimed.
            "replies": [{"id": r["id"], "question": r["number"], "from": r["from_email"], "wrote_to": r["wrote_to"],
                         "reason": r["reason"], "answer": r["answer"], "created_at": r["created_at"],
                         "verified": bool(r["dmarc"]), "approvable": _approvable(r["dmarc"], r["from_email"], r["wrote_to"])}
                        for r in replies]}


# ── managers: the City queue (C4) ────────────────────────────────────────────

@router.post("/{project}/recommendations/{rid}/{action}", summary="Approve or revoke a recommendation (the project's managers)")
async def recommendation_decide(project: str, rid: Int8Id, action: str, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    project = psr._slug(project)
    _, person = await gate(request, "person")
    if person is None or not ps.project_access(person, project)["manager"]:
        raise HTTPException(403, "only this project's managers approve or revoke suggestions")
    if action not in ("approve", "revoke"):
        raise HTTPException(404, "no such action")
    conn = await psr._conn()
    try:
        done = await (sr.approve(conn, project, rid, person.id) if action == "approve" else sr.revoke(conn, project, rid))
    finally:
        await conn.close()
    if not done:
        raise HTTPException(409, "that suggestion is not waiting on a decision")
    return {"ok": True}
