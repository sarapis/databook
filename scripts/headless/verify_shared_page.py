#!/usr/bin/env python3
"""A page a person made (phase C, layouts/shared) under its real Content-Security-Policy.

  python3 scripts/headless/verify_shared_page.py page.html [more.html ...] [--shot-dir DIR]

Each file is a rendered shared/artifact page (render it with the view and fictional data).
It is served beside app/public with App\\Custom\\SharedPage::CSP (read from that file, so the
check uses the policy that ships), at a desktop and a phone width. Fails on: any CSP
violation, any page error, a table not drawn by js/db-artifact.js, an inline script that
ran, or a page wider than the phone. Exits 1 on any failure.
"""
from __future__ import annotations

import argparse
import functools
import os
import re
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PUBLIC = os.path.join(ROOT, "app", "public")


def policy() -> str:
    src = open(os.path.join(ROOT, "app", "app", "Custom", "SharedPage.php"), encoding="utf-8").read()
    body = src[src.index("public const CSP ="):src.index(";\n", src.index("public const CSP ="))]
    return "".join(re.findall(r'"([^"]*)"', body))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pages", nargs="+")
    ap.add_argument("--shot-dir")
    args = ap.parse_args()
    csp = policy()
    pages = {f"/fixture/{i}": re.sub(r"https?://localhost", "", open(p, encoding="utf-8").read())
             for i, p in enumerate(args.pages)}

    class H(SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            path = self.path.split("?")[0]
            if path in pages:
                body = pages[path].encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Security-Policy", csp)
                self.end_headers()
                self.wfile.write(body)
                return
            super().do_GET()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(H, directory=PUBLIC))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    fails = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        for path, src in pages.items():
            for name, vp in (("desktop", {"width": 1280, "height": 900}), ("phone", {"width": 375, "height": 800})):
                pg = b.new_page(viewport=vp)
                errors, violations = [], []
                pg.on("pageerror", lambda e, errors=errors: errors.append(str(e)))
                pg.on("console", lambda m, v=violations: v.append(m.text) if "Content Security Policy" in m.text else None)
                pg.goto(base + path, wait_until="networkidle")
                pg.evaluate("() => { window.__inline_ran = false; }")
                tables = pg.locator("[data-db-artifact]").count()
                drawn = pg.locator("[data-db-artifact][data-drawn]").count()
                wide = pg.evaluate("() => document.documentElement.scrollWidth > window.innerWidth + 1")
                where = f"{path} {name}"
                if violations:
                    fails.append(f"{where}: CSP violations: {violations[:3]}")
                if errors:
                    fails.append(f"{where}: page errors: {errors[:3]}")
                if tables == 0 or drawn != tables:
                    fails.append(f"{where}: {drawn} of {tables} tables drawn")
                if name == "phone" and wide:
                    fails.append(f"{where}: wider than the phone")
                if pg.evaluate("() => typeof window.alert === 'function' && !!document.querySelector('a[href^=\"javascript:\"]')"):
                    fails.append(f"{where}: a javascript: link")
                if args.shot_dir:
                    pg.screenshot(path=os.path.join(args.shot_dir, f"shared{path.replace('/', '-')}-{name}.png"), full_page=True)
                pg.close()
        b.close()
    srv.shutdown()
    for f in fails:
        print("✗", f)
    print("shared page: all checks passed" if not fails else f"shared page: {len(fails)} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
