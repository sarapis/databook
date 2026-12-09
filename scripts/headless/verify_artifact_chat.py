#!/usr/bin/env python3
"""An artifact's own chat (design study 2026-11-21, B2b) in a real browser.

  python3 scripts/headless/verify_artifact_chat.py [--shot /tmp/chat.png]

Serves app/public with a fixture of the chat column ask/partials/artifact-chat.blade.php
draws, and stands in for the app's POST /ask/ticket and the chat service's POST /ask/run.
Checks: the ticket names ONLY the artifact, with the page's CSRF token; the run carries the
ticket in X-Ask-Ticket and only the question and the thread id; the step label shows while
it works; an answer reloads the page; a refusal is said in words and the question is put
back; a suggestion asks itself. Exits 1 on any failure. Fictional data only.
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
AID = "Ab3dEf6hIj9kLm2n"
THREAD = "Th3dEf6hIj9kLm2nQ1sTaa"


def page(thread: str) -> str:
    return f"""<!doctype html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="/css/databook-tokens.css"><link rel="stylesheet" href="/css/databook-components.css"></head>
<body><div class="db-art-layout has-chat">
<aside class="db-art-chat" id="artChat" data-ticket-url="/ask/ticket" data-run-url="/ask/run"
       data-artifact="{AID}" data-thread="{thread}">
<ol class="db-art-thread" id="artThread"></ol>
<div class="db-art-suggest" id="artSuggest"><button type="button" data-suggest="Sort by Paid, highest first">Sort by Paid, highest first</button></div>
<p class="db-art-chat-status" id="artChatStatus" hidden><span id="artChatStep">Changing the table…</span></p>
<p class="db-art-chat-error" id="artChatError" hidden></p><p id="artChatLive" role="status"></p>
<form class="db-art-composer" id="artChatForm"><textarea id="artChatInput"></textarea>
<button type="submit" id="artChatSend">Send</button></form></aside><div class="db-art-body">table</div></div>
<script>window.DB_ASK_CSRF = "csrf-sample";</script>
<script src="/js/ask-artifact-chat.js"></script></body></html>"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--shot")
    args = ap.parse_args()
    loads = {"n": 0}

    class H(SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path.startswith("/fixture"):
                loads["n"] += 1
                body = page(THREAD if "thread" in self.path else "").encode()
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
    check = lambda ok, what: None if ok else fails.append(what)
    mode = {"ticket": "ok", "run": "answer"}

    def ticket_route(route):
        r = route.request
        tickets.append({"body": json.loads(r.post_data or "{}"), "csrf": r.headers.get("x-csrf-token")})
        if mode["ticket"] == "refused":
            route.fulfill(status=429, content_type="application/json",
                          body=json.dumps({"code": "quota_exhausted", "detail": "You have used today's questions."}))
        else:
            route.fulfill(status=200, content_type="application/json", body=json.dumps({"ticket": "T" * 43}))

    def run_route(route):
        r = route.request
        runs.append({"body": json.loads(r.post_data or "{}"), "ticket": r.headers.get("x-ask-ticket")})
        evs = [{"type": "start", "conversation_id": THREAD, "turn": 1},
               {"type": "step", "phase": "start", "tool": "set_view", "label": "Changing the table…"},
               {"type": "answer", "answer": "Sorted by Paid, highest first.", "artifact_version": 4}]
        route.fulfill(status=200, content_type="application/x-ndjson", body="\n".join(json.dumps(e) for e in evs) + "\n")

    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1100, "height": 800})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.route("**/ask/ticket", ticket_route)
        pg.route("**/ask/run", run_route)

        # a first question, from a suggestion, on a new thread: answered, the page reloads
        pg.goto(base + "/fixture")
        before = loads["n"]
        pg.click("[data-suggest]")      # review 2026-11-22 U6: a suggestion fills the box, sends nothing
        check(pg.input_value("#artChatInput") == "Sort by Paid, highest first" and not tickets, "a suggestion only fills the box")
        with pg.expect_navigation():
            pg.press("#artChatInput", "Enter")
        check(loads["n"] == before + 1, "an answer reloads the page")
        check(pg.inner_text("#artChatLive") == "Changed. The newest version is shown.", "A8: the change is announced after the reload")
        check(tickets and tickets[0] == {"body": {"artifact": AID}, "csrf": "csrf-sample"},
              f"the ticket names only the artifact, with CSRF: {tickets[:1]}")
        check(runs and runs[0] == {"body": {"question": "Sort by Paid, highest first", "conversation_id": None},
                                   "ticket": "T" * 43}, f"the run carries only the question and the thread: {runs[:1]}")

        # a follow-up continues its thread
        pg.goto(base + "/fixture?thread")
        pg.fill("#artChatInput", "only Dept A")
        with pg.expect_navigation():
            pg.press("#artChatInput", "Enter")
        check(runs[-1]["body"] == {"question": "only Dept A", "conversation_id": THREAD}, f"follow-up: {runs[-1]}")

        # a refusal is said in words; the question comes back; nothing reloads
        mode["ticket"] = "refused"
        pg.goto(base + "/fixture?thread")
        before = loads["n"]
        pg.fill("#artChatInput", "hide agency")
        pg.click("#artChatSend")
        pg.wait_for_selector("#artChatError:not([hidden])")
        check("used today's questions" in pg.inner_text("#artChatError"), "the refusal is said")
        check(pg.input_value("#artChatInput") == "hide agency", "the question is put back")
        check(pg.locator(".db-art-turn.is-pending").count() == 0, "no half turn is left")
        check(pg.is_hidden("#artChatStatus") and not pg.is_disabled("#artChatSend"), "and it can be sent again")
        check(loads["n"] == before, "nothing reloaded")
        check(not errors, f"page errors: {errors}")
        if args.shot:
            pg.screenshot(path=args.shot)
        b.close()
    srv.shutdown()
    for f in fails:
        print("✗", f)
    print("artifact chat: all checks passed" if not fails else f"artifact chat: {len(fails)} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
