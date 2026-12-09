#!/usr/bin/env python3
"""Ask Databook in a real browser: the rendered /ask page + js/ask.js against the
REAL chat service (docs/ASK-DATABOOK-PLAN.md, PR 3). A local-stack instrument,
like the other scripts here; it spends a few Gemini calls.

  1. Render the page (signed-in, open) with the scratch Laravel app:
       php render-ask.php http://127.0.0.1:8597 > ask-rendered.html
  2. Run the chat service with the gate off (laptop only), on prod's MCP:
       docker run -d --name askui -p 127.0.0.1:8592:8090 -e ASK_GATE=off \\
         -e DATABOOK_MCP_URL=https://api.databook.nyc/mcp -e GEMINI_API_KEY databook-agent
  3. python3 scripts/headless/verify_ask.py --html ask-rendered.html --public app/public \\
         --agent http://127.0.0.1:8592 --shot /tmp/ask.png

This serves the page and its assets, answers POST /ask/ticket with a dummy ticket
(the gate is off), and passes POST /ask/run through to the service as a stream.
"""
from __future__ import annotations

import argparse
import http.client
import json
import mimetypes
import os
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from playwright.sync_api import sync_playwright

PORT = 8597


def serve(html: str, public: str, agent: str, seen: list):
    agent_url = urllib.parse.urlsplit(agent)
    page = html.replace(f"https://127.0.0.1:{PORT}", f"http://127.0.0.1:{PORT}")

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            path = urllib.parse.urlsplit(self.path).path
            if path == "/ask":
                body, ctype = page.encode(), "text/html; charset=utf-8"
            else:
                f = os.path.realpath(os.path.join(public, path.lstrip("/")))
                if not f.startswith(os.path.realpath(public)) or not os.path.isfile(f):
                    self.send_response(404); self.end_headers(); return
                body = open(f, "rb").read()
                ctype = mimetypes.guess_type(f)[0] or "application/octet-stream"
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n) if n else b""
            if self.path == "/ask/ticket":
                body = json.dumps({"ticket": "t" * 43, "expires_in": 120, "questions_left": 18}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/ask/run":
                seen.append({"ticket": self.headers.get("X-Ask-Ticket"), "body": json.loads(raw or b"{}")})
                conn = http.client.HTTPConnection(agent_url.hostname, agent_url.port, timeout=120)
                conn.request("POST", "/ask/run", raw, {"Content-Type": "application/json",
                                                       "X-Ask-Ticket": self.headers.get("X-Ask-Ticket", "")})
                r = conn.getresponse()
                self.send_response(r.status)
                self.send_header("Content-Type", r.getheader("Content-Type", "application/x-ndjson"))
                self.end_headers()
                while True:
                    line = r.readline()
                    if not line:
                        break
                    self.wfile.write(line)
                    self.wfile.flush()
                return
            self.send_response(404); self.end_headers()

    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--html", required=True)
    ap.add_argument("--public", required=True)
    ap.add_argument("--agent", required=True)
    ap.add_argument("--shot")
    a = ap.parse_args()
    seen: list = []
    srv = serve(open(a.html, encoding="utf-8").read(), a.public, a.agent, seen)
    ok = True

    def check(cond, what):
        nonlocal ok
        print(("PASS " if cond else "FAIL ") + what)
        ok = ok and bool(cond)

    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1200, "height": 1000})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(f"http://127.0.0.1:{PORT}/ask")

        # The renderer escapes the model's HTML before adding any markup.
        out = pg.evaluate("""() => window.DB_ASK_TEST.renderMarkdown(
            '<img src=x onerror=alert(1)> **b** [x](javascript:alert(1)) see https://databook.nyc/a.\\n- one\\n2. two')""")
        # A javascript: "link" may survive as inert TEXT; it must never become an href.
        check("<img" not in out and "&lt;img" in out and 'href="javascript' not in out,
              "model HTML is escaped, no javascript: link")
        check('<a href="https://databook.nyc/a"' in out and "<strong>b</strong>" in out and "<li>one</li>" in out,
              "bold, lists and https links render")
        check(pg.evaluate("() => window.DB_ASK_TEST.stripRemovedNote('A.\\n\\n[1 statement(s) removed: their figures were not found in any tool result.]')") == "A.",
              "the grounding note is moved out of the answer text")

        # Turn 1: an example question, through the real service.
        pg.click(".db-ask-example >> nth=0")
        pg.wait_for_selector(".db-ask-steps li", timeout=60000)
        check(pg.locator("#askSquirrel.is-busy").count() == 1, "the squirrel is busy while it gathers")
        pg.wait_for_selector("css=.db-ask-turn:nth-child(1) .db-ask-a, .db-ask-turn:nth-child(1) .db-alert", timeout=90000)
        t1 = pg.locator(".db-ask-turn").nth(0)
        check(t1.locator(".db-ask-a").count() == 1, "turn 1 answered")
        steps = t1.locator(".db-ask-steps li")
        check(steps.count() >= 1 and t1.locator(".db-ask-steps li.is-running").count() == 0,
              f"turn 1 lists {steps.count()} finished lookup(s)")
        check("_" not in steps.all_inner_texts()[0], "steps read as plain English, not tool names")
        check(t1.locator(".db-ask-receipt").inner_text().startswith("Checked against"), "a receipt follows the answer")
        check(pg.locator("#askSquirrel.is-busy").count() == 0, "the squirrel rests after the answer")
        # Phase B: the first answer gives the conversation its own address (/ask/c/{id}).
        check("/ask/c/" in pg.evaluate("location.pathname"), "the conversation now has its own address")
        if a.shot:
            pg.screenshot(path=a.shot, full_page=True)

        # Turn 2: a follow-up carries the conversation id the first answer returned.
        pg.fill("#askInput", "Which vendor holds the most of those?")
        pg.press("#askInput", "Enter")
        pg.wait_for_selector("css=.db-ask-turn:nth-child(2) .db-ask-a, .db-ask-turn:nth-child(2) .db-alert", timeout=90000)
        check(seen[0]["body"]["conversation_id"] is None and bool(seen[1]["body"]["conversation_id"]),
              "the follow-up was sent in the same conversation")
        check(all(s["ticket"] == "t" * 43 for s in seen), "every question carried its ticket header")

        # Turn 3: out of scope gets the fixed reply with a working link.
        pg.fill("#askInput", "What is the average salary of an NYPD police officer?")
        pg.click("#askSend")
        pg.wait_for_selector("css=.db-ask-turn:nth-child(3) .db-ask-a", timeout=90000)
        t3 = pg.locator(".db-ask-turn").nth(2)
        check("https://databook.nyc/jobs" in t3.locator(".db-ask-a a").get_attribute("href"),
              "out of scope: the fixed reply links to the right part of the site")
        check(t3.locator(".db-ask-receipt").count() == 0, "out of scope: no receipt")
        check(not errors, f"no page errors {errors}")

        # Reduced motion: the squirrel is still.
        rm = b.new_page(reduced_motion="reduce")
        rm.goto(f"http://127.0.0.1:{PORT}/ask")
        rm.evaluate("() => document.getElementById('askSquirrel').classList.add('is-busy')")
        check(rm.evaluate("() => getComputedStyle(document.getElementById('askSquirrel')).animationName") == "none",
              "reduced motion: the squirrel does not bob")
        mobile = b.new_page(viewport={"width": 375, "height": 800})
        mobile.goto(f"http://127.0.0.1:{PORT}/ask")
        check(mobile.evaluate("() => document.documentElement.scrollWidth <= 375"), "no sideways scroll on a phone")
        b.close()
    srv.shutdown()
    print("ALL PASS" if ok else "SOME FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
