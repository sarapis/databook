"""Retention for two stores that only grew (review 2026-11-14 L12, owner ruling).

- Project site VERSIONS (project_site_version, up to 5 MB each, modules/projectsites): the
  newest SITE_VERSIONS_KEPT (50) per site are kept. An older one is deleted only when nothing
  points at it: never the live version, never a published one (project_site_publication, the
  Activity history), never one an answer cited (answer_record evidence `project-version`: its
  pin), never one a comment was made on (project_site_comment.version_id). What goes is the
  editor's unpublished builds and previews; a version a LIVE preview link names (D4: unrevoked,
  unexpired) is kept until the link ends.
  Site content REVISIONS (modules/sitecontent) are kept forever: no change.
- Connector CLIENTS (site_connector_client, open dynamic registration at /oauth/register,
  modules/siteconnect, which owns the rule): a client never used (no code issued: used_at, no code or connection
  row) is deleted UNUSED_CLIENT_DAYS (30) after it registered.

One daily run, from the follows digest's daily call (routers/follows.py `due`, mode digest;
scripts/follows-send.sh, cron 20 13 * * *, healthcheck "follows digest"), so no new cron.
`run(conn, apply=False)` is the dry run: it counts and deletes nothing.
By hand: `python3 site_retention.py` (dry run), `--apply` to delete. test_retention.py.
"""
from __future__ import annotations

SITE_VERSIONS_KEPT = 50
UNUSED_CLIENT_DAYS = 30

# Older than the newest N of its project, and nothing points at it (see above).
# {cited} / {commented}: clauses for the tables that exist (an install without them has nothing to keep).
OLD_VERSIONS_SQL = """
SELECT r.id, r.project FROM (
    SELECT id, project, row_number() OVER (PARTITION BY project ORDER BY id DESC) AS rn
    FROM project_site_version
) r
WHERE r.rn > $1
  AND NOT EXISTS (SELECT 1 FROM project_site_live l WHERE l.version_id = r.id)
  AND NOT EXISTS (SELECT 1 FROM project_site_publication p WHERE p.version_id = r.id)
  {cited}{commented}{previewed}
ORDER BY r.project, r.id
"""
CITED_CLAUSE = """
  AND NOT EXISTS (SELECT 1 FROM answer_record a
                  WHERE a.evidence @> jsonb_build_array(jsonb_build_object('kind', 'project-version', 'version_id', r.id)))"""
COMMENTED_CLAUSE = """
  AND NOT EXISTS (SELECT 1 FROM project_site_comment c WHERE c.version_id = r.id)"""
# D4: a site preview link still in use keeps the version it shows.
PREVIEWED_CLAUSE = """
  AND NOT EXISTS (SELECT 1 FROM preview_link pl WHERE pl.site_version_id = r.id
                  AND pl.revoked_at IS NULL AND pl.expires_at > now())"""
# Re-checked at delete time, under the project's site-content lock (a publish in between wins).
DELETE_VERSIONS_SQL = """
DELETE FROM project_site_version r WHERE r.project = $1 AND r.id = ANY($2::bigint[])
  AND NOT EXISTS (SELECT 1 FROM project_site_live l WHERE l.version_id = r.id)
  AND NOT EXISTS (SELECT 1 FROM project_site_publication p WHERE p.version_id = r.id)
  {cited}{commented}{previewed}
"""

EXISTS_SQL = "SELECT to_regclass($1) IS NOT NULL"


async def _exists(conn, table: str) -> bool:
    return bool(await conn.fetchval(EXISTS_SQL, f"public.{table}"))


async def old_site_versions(conn) -> list:
    """[(id, project)] of the site versions retention would delete."""
    if not await _exists(conn, "project_site_version"):
        return []
    sql = OLD_VERSIONS_SQL.format(**await _keep_clauses(conn))
    return [(r["id"], r["project"]) for r in await conn.fetch(sql, SITE_VERSIONS_KEPT)]


async def _keep_clauses(conn) -> dict:
    return {"cited": CITED_CLAUSE if await _exists(conn, "answer_record") else "",
            "commented": COMMENTED_CLAUSE if await _exists(conn, "project_site_comment") else "",
            "previewed": PREVIEWED_CLAUSE if await _exists(conn, "preview_link") else ""}


async def run(conn, apply: bool = False) -> dict:
    """Count (dry run) or delete. Returns {"site_versions": n, "connector_clients": n, "applied": bool}."""
    try:
        import projectsites as ps
        import siteconnect as sx
    except ImportError:                                 # pragma: no cover
        from modules import projectsites as ps
        from modules import siteconnect as sx
    out = {"site_versions": 0, "connector_clients": 0, "applied": bool(apply)}

    old = await old_site_versions(conn)
    by_project: dict = {}
    for vid, project in old:
        by_project.setdefault(project, []).append(vid)
    if not apply:
        out["site_versions"] = len(old)
    else:
        keep = await _keep_clauses(conn)
        for project, ids in by_project.items():
            async with conn.transaction():
                await ps.lock_project(conn, project, ps.LOCK_SITE_CONTENT)
                status = await conn.execute(DELETE_VERSIONS_SQL.format(**keep), project, ids)
            out["site_versions"] += int(str(status).split()[-1] or 0)

    if await _exists(conn, "site_connector_client"):
        # The connector's tables are siteconnect's: it owns the "never used" rule too.
        out["connector_clients"] = await sx.unused_clients(conn, UNUSED_CLIENT_DAYS, apply)
    return out
