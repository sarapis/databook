"""What Sentry may never receive (review 2026-11-23, M1).

The SDK's defaults send every stack frame's local variables. A failure inside the reads of
a shared or preview link (routers/artifact_share.py: POST /ask/shared/artifact, /ask/shared/preview)
would carry the link's KEY in a local (`body.token`), and the default scrubber matches
variable NAMES, not this one. So an event from those routes keeps its exception type and
where it happened, and loses every frame's variables and the request's body, query and
headers. main.py passes `before_send` to sentry_sdk.init.

Dependency-free, so tests load it by path.
"""
from __future__ import annotations

# Every route whose body or locals carry a link's key: a shared artifact's and its preview's
# (routers/artifact_share.py), and a site's preview (routers/project_sites.py, D4; review finding 4).
KEY_ROUTES = ("/ask/shared/", "/project-sites/_preview")


def _from_key_route(event: dict) -> bool:
    url = str(((event.get("request") or {}).get("url")) or "")
    return any(r in url for r in KEY_ROUTES) or any(
        r in str(event.get("transaction") or "") for r in KEY_ROUTES)


def before_send(event, hint=None):
    """The event, with nothing from a key route's frames or request kept."""
    if not isinstance(event, dict) or not _from_key_route(event):
        return event
    for exc in ((event.get("exception") or {}).get("values") or []):
        for frame in ((exc.get("stacktrace") or {}).get("frames") or []):
            frame.pop("vars", None)
    for thread in ((event.get("threads") or {}).get("values") or []):
        for frame in ((thread.get("stacktrace") or {}).get("frames") or []):
            frame.pop("vars", None)
    req = event.get("request")
    if isinstance(req, dict):
        for k in ("data", "query_string", "headers", "cookies", "env"):
            req.pop(k, None)
    event.pop("breadcrumbs", None)
    return event
