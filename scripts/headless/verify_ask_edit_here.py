#!/usr/bin/env python3
"""Editing a saved artifact from the chat it came from (design study 2026-11-21, E3), in a
real browser against js/ask.js.

  python3 scripts/headless/verify_ask_edit_here.py [--shot /tmp/edit.png]

Serves app/public with a fixture chat that has one answered turn whose answer is saved, and
stands in for POST /ask/ticket and the chat service's POST /ask/run. Checks: "Edit here"
puts an "Editing: …" chip in the composer; a question then asks for a ticket naming ONLY the
artifact and runs on the ARTIFACT's thread (from the ticket), never the chat's; its reply
links the new version; a second edit continues the same thread; after × the next question
goes to the chat again, on the chat's own conversation. Exits 1 on any failure. Fictional data.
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
CHAT = "Ch4tAbCdEfGhIjKlMnOpQr"
AID = "Ab3dEf6hIj9kLm2n"
THREAD = "Th3dEf6hIj9kLm2nQ1sTaa"

PAGE = f"""<!doctype html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="/css/databook-tokens.css"><link rel="stylesheet" href="/css/databook-components.css"></head>
<body><div class="db-chat"><main class="db-chat-main">
<div id="ask" data-conversation-id="{CHAT}" data-ticket-url="/ask/ticket" data-run-url="/ask/run" data-artifacts-url="/ask/artifacts">
<ol id="askLog"></ol>
<div id="askExamples" hidden></div>
<form id="askForm"><textarea id="askInput" placeholder="Ask about City contracts"></textarea>
<button type="submit" id="askSend">Send</button><span id="askQuota"></span></form>
</div></main></div>
<script type="application/json" id="askSaved">{json.dumps({"1:answer": AID})}</script>
<script type="application/json" id="askTranscript">{json.dumps([{"turn": 1, "question": "Which vendors did Sample Dept pay?",
    "answer": "Sample Carting was paid the most.", "tools": [], "artifacts": [], "sources": []}])}</script>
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
            if self.path.startswith("/fixture"):
                body = PAGE.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(body)
                return
            super().do_GET()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(H, directory=PUBLIC))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    fails, tickets, runs = [], [], []
    check = lambda ok, what: None if ok else fails.append(what)   # noqa: E731
    version = {"n": 4}

    def ticket_route(route):
        body = json.loads(route.request.post_data or "{}")
        tickets.append(body)
        out = {"ticket": "T" * 43}
        if body.get("artifact"):
            out["thread"] = THREAD
        route.fulfill(status=200, content_type="application/json", body=json.dumps(out))

    def run_route(route):
        body = json.loads(route.request.post_data or "{}")
        runs.append(body)
        if tickets and tickets[-1].get("artifact"):
            version["n"] += 1
            ev = {"type": "answer", "answer": "Sorted by Paid, highest first.", "artifact_version": version["n"],
                  "conversation_id": THREAD, "turn": 1, "questions_left": 50}
        else:
            ev = {"type": "answer", "answer": "Sample Salt was paid less.", "conversation_id": CHAT, "turn": 2,
                  "tools": [], "artifacts": [], "sources": [], "questions_left": 49}
        route.fulfill(status=200, content_type="application/x-ndjson", body=json.dumps(ev) + "\n")

    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1100, "height": 900})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.route("**/ask/ticket", ticket_route)
        pg.route("**/ask/run", run_route)
        pg.goto(base + "/fixture")

        check(pg.locator(".db-ask-edit-here").count() == 1, "the saved answer offers Edit here")
        pg.click(".db-ask-edit-here")
        check(pg.locator(".db-ask-editing").count() == 1, "Edit here puts a chip in the composer")
        check("Which vendors did Sample Dept pay?" in pg.inner_text(".db-ask-editing"), "the chip names the artifact")

        pg.fill("#askInput", "Sort by paid")
        pg.press("#askInput", "Enter")
        pg.wait_for_selector("text=Open version 5")
        check(tickets[-1] == {"artifact": AID}, f"the edit's ticket names only the artifact: {tickets[-1]}")
        check(runs[-1] == {"question": "Sort by paid", "conversation_id": THREAD},
              f"the first edit continues the artifact's thread the ticket names, never the chat's: {runs[-1]}")
        href = pg.get_attribute("text=Open version 5", "href")
        check(href == f"/ask/artifacts/{AID}", f"the reply links the artifact: {href}")

        pg.fill("#askInput", "Only Dept A")
        pg.press("#askInput", "Enter")
        pg.wait_for_selector("text=Open version 6")
        check(runs[-1] == {"question": "Only Dept A", "conversation_id": THREAD}, f"a second edit continues its thread: {runs[-1]}")

        pg.click(".db-ask-editing-x")
        check(pg.locator(".db-ask-editing").count() == 0, "× ends editing")
        check(pg.get_attribute("#askInput", "placeholder") == "Ask about City contracts", "the composer's own words come back")
        pg.fill("#askInput", "Who else?")
        pg.press("#askInput", "Enter")
        pg.wait_for_selector("text=Sample Salt was paid less.")
        check(tickets[-1] == {}, f"a chat question's ticket names no artifact: {tickets[-1]}")
        check(runs[-1] == {"question": "Who else?", "conversation_id": CHAT}, f"the chat keeps its own conversation: {runs[-1]}")
        check(not errors, f"page errors: {errors}")
        if args.shot:
            pg.screenshot(path=args.shot, full_page=True)
        b.close()
    srv.shutdown()
    for f in fails:
        print("✗", f)
    print("edit here: all checks passed" if not fails else f"edit here: {len(fails)} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
