#!/usr/bin/env python3
"""Save from the chat (design study 2026-11-21, A4) in a real browser.

  python3 scripts/headless/verify_artifact_save.py [--shot /tmp/save.png]

Serves app/public with a fixture chat page (the markup ask/show.blade.php gives js/ask.js: a
saved conversation's transcript, what it has saved, the Save url) and stands in for the
app's POST /ask/artifacts. Checks: a table saved before reads "Saved · Open" on load; Save
sends ONLY the conversation, the turn and the table's id, then becomes "Saved · Open" and
the Artifacts count goes up; "Save as document" sends "answer" and shows the app's refusal
in words; the fourth table's row stays behind "and 1 more table" with its Save. Exits 1 on
any failure. Fictional data only.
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
CID = "Kq3xVb9_Zr2-Lm8wPq1sTa"


def table(i: int) -> dict:
    return {"kind": "table", "tool": "get_spending", "id": f"sp{i}", "title": f"Sample table {i}",
            "columns": [{"key": "vendor", "label": "Vendor", "format": "text"}],
            "rows": [{"vendor": "Sample Carting"}], "tiles": [], "total_rows": 1, "source_url": "", "note": ""}


TRANSCRIPT = [{"turn": 1, "question": "Who did Sanitation pay?", "answer": "Sample Carting was paid $100.",
               "tools": ["get_spending"], "record_id": 412, "artifacts": [table(i) for i in range(1, 5)], "sources": []}]
SAVED = {"1:sp2": "Ab3dEf6hIj9kLm2n"}


def page() -> str:
    j = lambda v: json.dumps(v).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")   # as @json
    return f"""<!doctype html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="/css/databook-tokens.css"><link rel="stylesheet" href="/css/databook-components.css"></head>
<body><a class="db-chat-artlink" href="/ask/artifacts">Artifacts <span class="db-chat-artlink-n" data-art-count>1</span></a>
<div class="db-ask" id="ask" data-ticket-url="/ask/ticket" data-run-url="/ask/run" data-answer-url="/answers"
 data-new-url="/ask" data-conversation-url="/ask/c/__ID__" data-conversation-id="{CID}" data-sign-in-url="/sign-in"
 data-artifacts-url="/ask/artifacts">
<h1 id="askGreeting" hidden></h1><header id="askHead"><h1 id="askTitle"></h1></header>
<img id="askSquirrel" hidden alt=""><ol class="db-ask-log" id="askLog"></ol>
<script type="application/json" id="askTranscript">{j(TRANSCRIPT)}</script>
<script type="application/json" id="askSaved">{j(SAVED)}</script>
<div id="askExamples"></div>
<form id="askForm"><textarea id="askInput"></textarea><p id="askQuota"></p><button id="askSend"></button></form></div>
<aside id="askPanel" hidden></aside><button id="askPanelBackdrop" hidden></button>
<script>window.DB_ASK_CSRF = "csrf-sample";</script>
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
    fails, posts = [], []
    check = lambda ok, what: None if ok else fails.append(what)

    def save_route(route):
        req = route.request
        body = json.loads(req.post_data or "{}")
        posts.append({"body": body, "csrf": req.headers.get("x-csrf-token")})
        if body.get("item") == "answer":
            route.fulfill(status=429, content_type="application/json",
                          body=json.dumps({"detail": "You have 500 saved artifacts. Delete some to save more."}))
        else:
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps({"id": "Nw3dEf6hIj9kLm2n", "created": True, "url": "/ask/artifacts/Nw3dEf6hIj9kLm2n"}))

    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1000, "height": 900})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.route("**/ask/artifacts", save_route)
        pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/fixture")
        turn = pg.locator(".db-ask-turn").first
        check(not errors, f"page errors: {errors}")

        rows = turn.locator(".db-ask-art-row")
        check(rows.count() == 4, f"each table has its row: {rows.count()}")
        saved = rows.nth(1).locator("a.db-ask-save.is-saved")
        check(saved.count() == 1 and saved.get_attribute("href") == "/ask/artifacts/Ab3dEf6hIj9kLm2n"
              and "Saved · Open" in saved.inner_text(), "a table saved before reads Saved · Open on load")

        rows.nth(0).locator("button.db-ask-save").click()
        pg.wait_for_selector(".db-ask-art-row >> nth=0 >> a.is-saved")
        check(posts and posts[0]["body"] == {"conversation_id": CID, "turn": 1, "item": "sp1"},
              f"Save sends only the conversation, the turn and the item: {posts[:1]}")
        check(posts and posts[0]["csrf"] == "csrf-sample", "with the page's CSRF token")
        link = rows.nth(0).locator("a.is-saved")
        check(link.get_attribute("href") == "/ask/artifacts/Nw3dEf6hIj9kLm2n", "Save becomes Saved · Open")
        check(pg.locator("[data-art-count]").inner_text() == "2", "the Artifacts count goes up")

        doc = turn.locator(".db-ask-receipt button.db-ask-save-doc")
        check(doc.count() == 1 and "Save as document" in doc.inner_text(), "the receipt line has Save as document")
        doc.click()
        pg.wait_for_function("() => (document.querySelector('.db-ask-receipt .db-ask-save-note') || {}).textContent")
        check(posts[-1]["body"] == {"conversation_id": CID, "turn": 1, "item": "answer"}, f"it sends answer: {posts[-1]}")
        note = turn.locator(".db-ask-receipt .db-ask-save-note").inner_text()
        check("500 saved artifacts" in note, f"a refusal is said in words: {note!r}")
        check(not doc.is_disabled(), "and the button works again")

        check(rows.nth(3).is_hidden(), "the fourth table waits behind 'and 1 more'")
        turn.locator(".db-ask-art-more-btn").click()
        check(rows.nth(3).is_visible() and rows.nth(3).locator("button.db-ask-save").count() == 1,
              "shown with its Save")
        check(not errors, f"page errors: {errors}")
        if args.shot:
            turn.screenshot(path=args.shot)
        b.close()
    srv.shutdown()
    for f in fails:
        print("✗", f)
    print("artifact save: all checks passed" if not fails else f"artifact save: {len(fails)} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
