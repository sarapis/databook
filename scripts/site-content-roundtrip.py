#!/usr/bin/env python3
"""Prove the database model loses nothing: git tree -> model -> tree, compiled twice.

For every projects/<slug>/ (or the ones named), this
  1. parses the tree into the model api/modules/sitecontent.py stores,
  2. renders the model back to a fresh tree,
  3. compiles BOTH with project-site/scripts/publish.mjs --out (the real publish path),
  4. digests both payloads with api/modules/projectsites.digest, the hash a stored
     version carries,
and exits 1 unless every pair matches. With --live it also compares against the
sha256 of the version each site serves now: equality there means a site compiled
from the database is the site on databook.nyc, byte for byte.

    python3 scripts/site-content-roundtrip.py [--live https://api.databook.nyc] [slug ...]
"""
import argparse
import glob
import importlib.util
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


sc = _load("sitecontent", "api/modules/sitecontent.py")


def _digest(payload):
    # projectsites imports nothing heavier than hashlib/json for digest(); load by path.
    ps = _load("projectsites", "api/modules/projectsites.py")
    return ps.digest(payload["manifest"], payload["fragments"], payload["sources"])


def _payload(tree, tmp):
    out = os.path.join(tmp, "payload-%d.json" % abs(hash(tree)))
    env = {**os.environ, "GIT_COMMIT": "roundtrip"}
    r = subprocess.run(["node", "scripts/publish.mjs", tree, f"--out={out}"],
                       cwd=os.path.join(ROOT, "project-site"), env=env, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"compile failed for {tree}:\n{r.stderr}")
    with open(out, encoding="utf-8") as f:
        return json.load(f)


def _live_sha(api, slug):
    # curl, not urllib: a python.org build on macOS ships without a CA bundle.
    r = subprocess.run(["curl", "-fsS", "-A", "databook-site-roundtrip/1",
                        f"{api.rstrip('/')}/project-sites/{slug}"], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"could not read the live version of {slug}: {r.stderr.strip()}")
    body = json.loads(r.stdout)
    return body.get("sha256") or (body.get("version") or {}).get("sha256")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("slugs", nargs="*")
    ap.add_argument("--live", help="api base URL: also compare with the live version's sha256")
    args = ap.parse_args()
    roots = sorted(os.path.dirname(p) for p in glob.glob(os.path.join(ROOT, "projects/*/site.config.yml")))
    if args.slugs:
        roots = [r for r in roots if os.path.basename(r) in args.slugs]
    if not roots:
        raise SystemExit("no projects found")
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        for root in roots:
            slug = os.path.basename(root)
            model = sc.parse_tree(root)
            # Through JSON, as the database stores it: a value only Python can hold
            # (a date object) must not make the round trip look better than it is.
            model = json.loads(json.dumps(model, default=str))
            back = os.path.join(tmp, "export", slug)
            sc.render_tree(model, back)
            a, b = _digest(_payload(root, tmp)), _digest(_payload(back, tmp))
            line = (f"{slug}: {len(model['documents'])} documents, "
                    f"{sum(q['status'] != 'retired' for q in model['questions'])} questions, "
                    f"{len(model['pages'])} pages | git {a[:12]} | database {b[:12]}")
            if a != b:
                ok = False
                line += "  MISMATCH"
            if args.live:
                live = _live_sha(args.live, slug)
                line += f" | live {(live or 'none')[:12]}"
                if live != b:
                    ok = False
                    line += "  DIFFERS FROM LIVE"
            print(line)
    print("ROUND TRIP: " + ("identical" if ok else "FAILED"))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
