"""/pipeline/sync-check is retired (review 2026-11-14 L5, owner): it called the deleted
Lightsail normalizer at a hardcoded IP address (port 8090). No route, and no code or
operator doc in the repo names that address (dated handoffs and archives record history)."""
import asyncio
import os

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
LEGACY = "3.208." + "92.214"           # split, so this file does not find itself
# Where a live caller or an operator instruction could hide.
SCAN = ("api", "agent", "app/app", "app/routes", "app/resources", "app/public/js", "scripts",
        ".agents", ".github", "deploy", "nginx")
SKIP_DIRS = {"node_modules", "vendor", "__pycache__", ".git"}
TEXT = (".py", ".php", ".js", ".sh", ".yml", ".yaml", ".md", ".conf", ".json")


def test_no_sync_check_route():
    from routers import data_pipeline as dp
    paths = {getattr(r, "path", "") for r in dp.router.routes}
    assert not any(p.endswith("/sync-check") for p in paths), paths
    assert not hasattr(dp, "sync_check")


def test_nothing_names_the_legacy_normalizer_address():
    hits = []
    for top in SCAN:
        base = os.path.join(ROOT, top)
        for d, dirs, files in os.walk(base):
            dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
            for f in files:
                if not f.endswith(TEXT):
                    continue
                p = os.path.join(d, f)
                try:
                    if LEGACY in open(p, encoding="utf-8", errors="ignore").read():
                        hits.append(os.path.relpath(p, ROOT))
                except OSError:
                    pass
    for f in (".instructions",):
        p = os.path.join(ROOT, f)
        if os.path.exists(p) and LEGACY in open(p, encoding="utf-8").read():
            hits.append(f)
    assert hits == [], hits


def test_auto_populate_has_no_default_normalizer(monkeypatch):
    from routers import data_pipeline as dp
    monkeypatch.delenv("NORMALIZER_URL", raising=False)

    async def _select(*a, **k):
        raise AssertionError("refused before reading the registry")
    monkeypatch.setattr(dp, "_select", _select)
    r = asyncio.run(dp.auto_populate())
    assert r.status_code == 503
