#!/usr/bin/env python3
"""The shared table drawing, js/db-artifact.js (design study 2026-11-21, A2), in a real browser.

  python3 scripts/headless/verify_artifact.py [--shot /tmp/artifact.png]

Serves app/public with a fixture page that carries one <x-db.artifact> block (the component's
own markup) and loads js/ask.js beside it, then checks: the block is drawn (tiles, chart,
rows); sorting a money column puts the largest first; a link goes only to databook.nyc; a
hostile title stays text; the chat's DB_ASK_TEST still reaches drawTable and toCsv. Exits 1
on any failure. Fictional data only.
"""
from __future__ import annotations

import argparse
import functools
import json
import os
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PUBLIC = os.path.join(ROOT, "app", "public")
TABLE = {
    "kind": "table", "tool": "get_spending", "id": "t1", "title": "Sample: paid by vendor </script><b>x</b>",
    "columns": [{"key": "vendor", "label": "Vendor", "format": "link", "href_key": "url"},
                {"key": "paid", "label": "Paid", "format": "money"}],
    "rows": [{"vendor": "Harborline Carting", "vendor__text": "Harborline Carting", "url": "https://databook.nyc/v/1",
              "paid": 41200000, "paid__text": "$41.2M"},
             {"vendor": "Eastgate Recycling", "vendor__text": "Eastgate Recycling", "url": "https://evil.example/",
              "paid": 98700000, "paid__text": "$98.7M"},
             {"vendor": "Five Boro Fleet", "vendor__text": "Five Boro Fleet", "url": "https://databook.nyc/v/3",
              "paid": 19400000, "paid__text": "$19.4M"}],
    "tiles": [{"label": "Paid, FY2026", "text": "$159.3M"}], "total_rows": 3,
    "source_url": "https://databook.nyc/procurement", "note": "", "chart": {"kind": "bar", "label": "vendor", "value": "paid"},
}


def page() -> str:
    data = json.dumps(TABLE).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")   # as @json
    return f"""<!doctype html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="/css/databook-tokens.css"><link rel="stylesheet" href="/css/databook-components.css"></head>
<body><div id="ask"><h1 id="askGreeting"></h1><header id="askHead" hidden><h1 id="askTitle"></h1></header>
<img id="askSquirrel" hidden alt=""><ol id="askLog"></ol><div id="askExamples"></div>
<form id="askForm"><textarea id="askInput"></textarea><p id="askQuota"></p><button id="askSend"></button></form></div>
<aside id="askPanel" hidden></aside><button id="askPanelBackdrop" hidden></button>
<div class="db-artifact" data-db-artifact><script type="application/json">{data}</script></div>
<script src="/js/db-artifact.js"></script><script src="/js/ask.js"></script></body></html>"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--shot")
    args = ap.parse_args()

    class H(SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path == "/fixture":
                body = page().encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            super().do_GET()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(H, directory=PUBLIC))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    fails = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 900, "height": 900})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/fixture")
        box = pg.locator("[data-db-artifact]")
        check = lambda ok, what: None if ok else fails.append(what)
        check(not errors, f"page errors: {errors}")
        check(box.locator(".db-ask-art-tile").count() == 1, "one tile")
        check(box.locator(".db-ask-bar").count() == 3, "three bars")
        check(box.locator("tbody tr").count() == 3, "three rows")
        hrefs = box.locator("tbody a").evaluate_all("as => as.map(a => a.href)")
        check(hrefs == ["https://databook.nyc/v/1", "https://databook.nyc/v/3"], f"links only to databook.nyc: {hrefs}")
        check(pg.locator("b").count() == 0, "the hostile title is never markup")
        box.locator("th button").nth(1).click()
        first = box.locator("tbody tr").first.locator("td").first.inner_text()
        check(first == "Eastgate Recycling", f"money sorts largest first: {first}")
        api = pg.evaluate("() => { const T = window.DB_ASK_TEST || {}; return {a: typeof window.DBArtifact.drawTable, t: typeof T.drawTable,"
                          " c: T.toCsv ? T.toCsv({columns:[{key:'v',label:'V',format:'text'}],rows:[{v:'=1+1'}]}) : null}; }")
        check(api["a"] == "function" and api["t"] == "function", f"drawTable reachable: {api}")
        check(api["c"] == "V\r\n'=1+1\r\n", f"a formula cell is defused: {api['c']!r}")
        if args.shot:
            box.screenshot(path=args.shot)
        b.close()
    srv.shutdown()
    for f in fails:
        print("✗", f)
    print("db-artifact: all checks passed" if not fails else f"db-artifact: {len(fails)} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
