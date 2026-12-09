#!/usr/bin/env python3
"""Rating an answer in the chat (docs/ASK-FEEDBACK-PLAN.md F2), in a real browser against js/ask.js.

  python3 scripts/headless/verify_ask_rate.py [--shot /tmp/rate.png]

Serves app/public with a fixture chat of two answered turns, the first already rated 👍, and
stands in for POST /ask/rate. Checks: every answer has 👍 / 👎 and the rated one is pressed; a
thumb opens a form that says, before anything is sent, that sending shares the answer with the
reviewers; only a 👎 asks what went wrong; the request carries the conversation, the turn, the
rating, the reasons and the comment, never the answer's text; a refusal is said; Cancel sends
nothing. Exits 1 on any failure. Fictional data.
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

PAGE = f"""<!doctype html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="/css/databook-tokens.css"><link rel="stylesheet" href="/css/databook-components.css"></head>
<body><div class="db-chat"><main class="db-chat-main">
<div id="ask" data-conversation-id="{CHAT}" data-ticket-url="/ask/ticket" data-run-url="/ask/run"
     data-rate-url="/ask/rate" data-my-feedback-url="/my/feedback">
<ol id="askLog"></ol>
<div id="askExamples" hidden></div>
<form id="askForm"><textarea id="askInput"></textarea><button type="submit" id="askSend">Send</button><span id="askQuota"></span></form>
</div></main></div>
<script type="application/json" id="askRated">{json.dumps({"1": "up"})}</script>
<script type="application/json" id="askTranscript">{json.dumps([
    {"turn": 1, "question": "Which vendors did Sample Dept pay?", "answer": "Sample Carting was paid the most.", "tools": [], "artifacts": [], "sources": []},
    {"turn": 2, "question": "And the least?", "answer": "Sample Salt was paid the least.", "tools": [], "artifacts": [], "sources": []}])}</script>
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
    fails, sent = [], []
    check = lambda ok, what: None if ok else fails.append(what)   # noqa: E731
    mode = {"refuse": False}

    def rate_route(route):
        sent.append({"body": json.loads(route.request.post_data or "{}"), "csrf": route.request.headers.get("x-csrf-token")})
        if mode["refuse"]:
            route.fulfill(status=429, content_type="application/json", body=json.dumps({"detail": "Sample: the day's limit."}))
        else:
            route.fulfill(status=200, content_type="application/json", body=json.dumps({"ok": True, "rating": "down"}))

    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1100, "height": 900})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.route("**/ask/rate", rate_route)
        pg.goto(base + "/fixture")

        rates = pg.locator(".db-ask-rate")
        check(rates.count() == 2, f"every answer has a rating control: {rates.count()}")
        check(rates.nth(0).locator("[aria-label=Useful]").get_attribute("aria-pressed") == "true", "the rated answer's 👍 is pressed")
        check(rates.nth(1).locator("[aria-label=Useful]").get_attribute("aria-pressed") == "false", "the other is not")

        second = rates.nth(1)
        second.locator("[aria-label=Useful]").click()
        check(second.locator(".db-ask-rate-form").is_visible(), "a thumb opens the form")
        check(not second.locator(".db-ask-rate-why").is_visible(), "a 👍 asks no reasons")
        check("shares this question and answer" in second.locator(".db-ask-rate-note").inner_text(), "it says what sending shares, first")
        second.locator("button:has-text('Cancel')").click()
        check(not sent, "Cancel sends nothing")

        second.locator("[aria-label='Not useful']").click()
        check(second.locator(".db-ask-rate-why").is_visible(), "a 👎 asks what went wrong")
        second.locator("label:has-text('Wrong figure') input").check()
        second.locator("label:has-text('Too slow') input").check()
        second.locator("textarea").fill("The least is Sample Ferry.")
        second.locator("button:has-text('Send')").click()
        pg.wait_for_selector(".db-ask-rate >> nth=1 >> text=sent to Databook's reviewers")
        check(sent and sent[-1] == {"body": {"conversation_id": CHAT, "turn": 2, "rating": "down",
                                             "reasons": ["wrong_figure", "too_slow"], "comment": "The least is Sample Ferry."},
                                    "csrf": "csrf-sample"}, f"the request names what is rated, never the answer: {sent[-1:]}")
        check(second.locator("[aria-label='Not useful']").get_attribute("aria-pressed") == "true", "its 👎 is pressed")

        mode["refuse"] = True
        first = rates.nth(0)
        first.locator("[aria-label='Not useful']").click()
        first.locator("button:has-text('Send')").click()
        pg.wait_for_selector("text=Sample: the day's limit.")
        check(not errors, f"page errors: {errors}")
        if args.shot:
            pg.screenshot(path=args.shot, full_page=True)
        b.close()
    srv.shutdown()
    for f in fails:
        print("✗", f)
    print("ask rate: all checks passed" if not fails else f"ask rate: {len(fails)} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
