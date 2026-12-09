#!/usr/bin/env python3
"""The artifact page's menus (js/ask-list.js) in a real browser: re-review 2026-11-23 A1.

  python3 scripts/headless/verify_share_panel.py

A Share panel that holds a link shown ONCE (data-keep-open) opens with the link focused and stays
open through Tab and a click outside; only Esc closes it. Any other menu still closes when focus
or a click leaves it (review 2026-11-22 A2). Exits 1 on any failure. Fictional data.
"""
from __future__ import annotations

import functools
import os
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PUBLIC = os.path.join(ROOT, "app", "public")

PAGE = """<!doctype html><html><head><meta charset="utf-8"></head><body>
<a href="#main" id="skip">Skip to content</a>
<details class="db-chat-menu" id="versions"><summary>Versions</summary><div><a href="#v1">Version 1</a></div></details>
<details class="db-chat-menu" id="share" {keep}><summary>Share</summary>
  <div><input id="artShareLink" type="text" readonly data-fresh-link value="https://databook.nyc/artifact/SampleKeyOnly">
  <button type="button" id="copy">Copy</button></div></details>
<main id="main"><button type="button" id="other">Agency</button></main>
<script src="/js/ask-list.js"></script></body></html>"""


def main() -> int:
    class H(SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path.startswith("/fixture"):
                keep = "open data-keep-open" if "fresh" in self.path else ""
                body = PAGE.replace("{keep}", keep).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(body)
                return
            super().do_GET()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(H, directory=PUBLIC))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    fails = []
    check = lambda ok, what: None if ok else fails.append(what)   # noqa: E731
    is_open = lambda pg, i: pg.evaluate(f"document.getElementById('{i}').open")   # noqa: E731

    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.goto(base + "/fixture?fresh")
        check(pg.evaluate("document.activeElement.id") == "artShareLink", "the fresh link takes the focus")
        pg.keyboard.press("Tab")
        check(is_open(pg, "share"), "Tab keeps the panel with the link open")
        pg.click("#other")
        check(is_open(pg, "share"), "a click outside keeps it open")
        pg.click("#versions summary")
        check(is_open(pg, "share"), "opening another menu keeps it open")
        pg.focus("#copy")
        pg.keyboard.press("Escape")
        check(not is_open(pg, "share"), "Esc closes it")

        pg.goto(base + "/fixture")
        pg.click("#share summary")
        check(is_open(pg, "share"), "an ordinary Share opens")
        pg.click("#other")
        check(not is_open(pg, "share"), "an ordinary menu closes on a click outside (A2)")
        pg.click("#versions summary")
        pg.focus("#other")
        check(not is_open(pg, "versions"), "an ordinary menu closes when focus leaves (A2)")
        b.close()
    srv.shutdown()
    for f in fails:
        print("✗", f)
    print("share panel: all checks passed" if not fails else f"share panel: {len(fails)} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
