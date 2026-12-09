"""Build a project site from its rows (PROJECT-SITES-PLAN decision 37).

The rows (modules/sitecontent) are written out as the file tree git used to hold,
compiled by the site-compiler service (the vendored compiler, project-site/), and
stored through the same projectsites.store_version CI used. So a site built from the
database and the same content built from git carry one digest: the cutover from git
is measured by that equality, not assumed.

A build refuses, rather than stores, when:
  - the compiler reports an error (an anchor no document declares, a bad round, ...);
  - the compiler would NUMBER questions differently from the rows. Numbers are given
    when a question row is created; a build that renumbered would silently change
    what "Q12" means in every email and answer that cites it;
  - projectsites.validate refuses the payload.
"""
import os

import httpx

try:
    from modules import projectsites as ps
    from modules import sitecontent as sc
    from modules import sitefigures as sf
except ImportError:                                     # pragma: no cover
    import projectsites as ps
    import sitecontent as sc
    import sitefigures as sf

COMPILER_URL = os.environ.get("SITE_COMPILER_URL", "http://site-compiler:8095")
TIMEOUT = 60


class BuildError(RuntimeError):
    def __init__(self, project, errors):
        self.project, self.errors = project, list(errors)
        super().__init__(f"{project}: " + "; ".join(self.errors))


async def compile_files(files, url=None):
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        r = await client.post(f"{(url or COMPILER_URL).rstrip('/')}/compile", json={"files": files})
    if r.status_code not in (200, 422):
        raise RuntimeError(f"site-compiler answered {r.status_code}: {r.text[:300]}")
    return r.json()


async def build(conn, project, url=None, model=None):
    """The compiled payload for a project's current rows ({manifest, fragments, sources,
    sha256}), or for `model` when given: a preview of an unsaved edit."""
    model = model if model is not None else await sc.load(conn, project)
    if model is None:
        raise BuildError(project, ["no content rows: import the project first (site_content_import.py)"])
    files = sc.render_files(model)
    r = await compile_files(files, url)
    if not r.get("ok"):
        raise BuildError(project, r.get("errors") or ["the compiler refused the tree"])
    if r.get("lockText") != files["content/questions.lock"]:
        raise BuildError(project, ["the compiler would renumber questions "
                                   f"(assigned {r.get('assigned')}, retired {r.get('retiredNow')}); "
                                   "every question row must carry its number before a build"])
    # The compiler keeps only the front-matter keys it knows; a document's status (decision
    # 38) is stamped onto the manifest here, from the rows, and only when it is not the
    # default, so an all-published site's digest is unchanged.
    status = {d["slug"]: d["status"] for d in model["documents"]}
    for d in r["manifest"].get("docs") or []:
        st = status.get(d.get("slug"))
        if st and st != "published":
            d["status"] = st
    errors = ps.validate(project, r["manifest"], r["fragments"], r["sources"])
    # D2: an artifact page's `restricted` flag is checked against the body the site stored, so a
    # hand edit or an import that flips it to false cannot make members-only material public
    # (review 2026-11-23, finding 7). A body stored as restricted stays restricted.
    shas = [p["artifact"]["sha256"] for p in model["pages"]
            if isinstance(p.get("artifact"), dict) and p["artifact"].get("restricted") is False]
    if shas and await conn.fetchval("SELECT to_regclass('project_site_artifact') IS NOT NULL"):
        flipped = await conn.fetch("SELECT sha256 FROM project_site_artifact WHERE project = $1 AND restricted "
                                   "AND sha256 = ANY($2::text[])", project, shas)
        errors += [f"an artifact page's body {r['sha256'][:12]} holds members-only material but its page says it does not"
                   for r in flipped]
    # The figures gate (decision 50): a marked number must equal its measurement.
    errors += sf.drifted(r["manifest"].get("figures") or [], await sf.known(conn, project, r["manifest"]))
    if errors:
        raise BuildError(project, errors)
    return {"manifest": r["manifest"], "fragments": r["fragments"], "sources": r["sources"],
            "sha256": ps.digest(r["manifest"], r["fragments"], r["sources"])}


async def lock(conn, project):
    """The project's site-content lock (projectsites.LOCK_SITE_CONTENT), held to the end of
    the transaction. A writer that loads rows, changes them and publishes takes it as the
    FIRST statement of its transaction, before the load."""
    await ps.lock_project(conn, project, ps.LOCK_SITE_CONTENT)


async def stamp(conn, project):
    """When the project's content rows last changed (None when it has none): a tool that
    read the rows before taking the lock compares this under it, and stops if it moved."""
    return await conn.fetchval(
        "SELECT max(t) FROM (SELECT updated_at t FROM project_site_content WHERE project = $1 "
        "UNION ALL SELECT updated_at FROM project_site_document WHERE project = $1 "
        "UNION ALL SELECT updated_at FROM project_site_question WHERE project = $1) x", project)


async def label(conn, project):
    """What stands in for a git commit on a version built from rows: when they last changed."""
    at = await stamp(conn, project)
    return "database@" + (at.strftime("%Y-%m-%dT%H:%M:%SZ") if at else "unknown")


async def publish(conn, project, live=None, url=None):
    """Build from the rows and store; with `live`, make it the live version.
    Returns {id, sha256, published, unchanged}: `unchanged` when the live version
    already had these bytes (a no-op publish adds no Activity row).

    `live=None` (every caller that does not decide: the owner's scripts, the figures save)
    follows the site's own setting: a site that reviews before publishing (D5) is stored, not
    made live. Only a deliberate Publish, the admin's rebuild and an editor's save that the
    router has judged (routers/project_sites._change) pass True or False."""
    async with conn.transaction():
        # The project's site lock, first: two publishes (or a publish and an edit) each
        # building from rows without the other's change would leave the live site missing
        # one while both report published. Re-entrant, so a caller that took it to load and
        # change the rows (routers/project_sites._change) holds it already.
        await lock(conn, project)
        if live is None:
            cfg = await conn.fetchval("SELECT config FROM project_site_content WHERE project = $1", project)
            import json as _json
            live = ps.publishes_on_save({"config": _json.loads(cfg) if isinstance(cfg, str) else (cfg or {})})
        out = await build(conn, project, url)
        before = await conn.fetchval(
            "SELECT v.sha256 FROM project_site_live l JOIN project_site_version v ON v.id = l.version_id "
            "WHERE l.project = $1", project)
        vid, sha = await ps.store_version(conn, project, await label(conn, project), out["manifest"],
                                          out["fragments"], out["sources"], live)
    return {"id": vid, "sha256": sha, "published": live, "unchanged": before == sha}
