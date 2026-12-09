""""Report a problem with this page", on rendered pages (docs/REPORT-A-PROBLEM-PLAN.md).

The pytest guards read SOURCE: that the one layout includes the control, that the
picker's order is right. This drives the PAGE: the control is on every page it visits
(exactly once), the panel opens and closes, "Point to it" outlines what is under the
pointer and a click picks it without following the link under it, a precise
`data-db-item` beats the fallback, Esc cancels, the send refuses a one-word report, a
signed-out reader is offered sign-in back to the page, `#report` opens the panel, and on
a phone the panel is a bottom sheet with no sideways scroll.

    python3 scripts/headless/verify_report_picker.py --url http://127.0.0.1:8591 \\
        --cookie-file <signed-in databook_session=...> --out <dir for screenshots>

⚠ Signed in needs a session cookie for a person in the app's accounts database (the
app trusts its own session; no api call is needed to RENDER). The SEND goes app → api,
which verifies the person's token with the IdP: with no IdP locally the last step's
answer is STUBBED in the browser (`--stub-send`, said so in the output). The real send
is proven against Postgres 17 by the api's own run (PR) and by the feature tests.
"""
import argparse
import json
import os
import sys

from playwright.sync_api import sync_playwright

ap = argparse.ArgumentParser()
ap.add_argument("--url", default="http://localhost:8580")
ap.add_argument("--cookie-file", required=True)
ap.add_argument("--out", default=".")
ap.add_argument("--org", default="170010841")
ap.add_argument("--title", default="12702")
ap.add_argument("--stub-send", action="store_true")
a = ap.parse_args()
os.makedirs(a.out, exist_ok=True)
name, _, value = open(a.cookie_file).read().strip().partition("=")
host = a.url.split("//", 1)[1].split("/", 1)[0].split(":")[0]

failures = []


def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what)
    if not ok:
        failures.append(what)


PAGES = ["/glossary", "/procurement/contracts", f"/o/{a.org}-x", f"/t/{a.title}/overview",
         "/sites/digital-services/vendors", "/finances"]

with sync_playwright() as p:
    b = p.chromium.launch()
    out = b.new_context(viewport={"width": 1280, "height": 860})
    ctx = b.new_context(viewport={"width": 1280, "height": 860})
    ctx.add_cookies([{"name": name, "value": value, "domain": host, "path": "/"}])
    errors = []

    # ── signed out ──
    pg = out.new_page()
    pg.goto(a.url + "/procurement/contracts", wait_until="networkidle")
    pg.click("[data-db-report-open]")
    href = pg.get_attribute("#dbReportPanel a.db-btn", "href") or ""
    check("return=%2Fprocurement%2Fcontracts%23report" in href, f"signed out: sign-in returns to the page ({href})")
    check(pg.locator("[data-db-report-form]").count() == 0, "signed out: no form")
    pg.screenshot(path=os.path.join(a.out, "1-signed-out-panel.png"))

    # ── every page carries it once ──
    pg = ctx.new_page()
    pg.on("pageerror", lambda e: errors.append(str(e)))
    for path in PAGES:
        r = pg.goto(a.url + path, wait_until="networkidle")
        n = pg.locator("[data-db-report-open]").count()
        check(r.status == 200 and n == 1 and pg.is_hidden("#dbReportPanel"),
              f"{path}: {r.status}, control x{n}, panel closed")
        check(pg.get_attribute("#dbReportPanel", "data-signed-in") == "1", f"{path}: signed in")

    # ── the foot of the page ──
    pg.goto(a.url + "/procurement/contracts", wait_until="networkidle")
    pg.locator(".db-report-bar").scroll_into_view_if_needed()
    pg.screenshot(path=os.path.join(a.out, "2-control-at-the-foot.png"))

    # ── pick a table row (the fallback) ──
    pg.click("[data-db-report-open]")
    check(pg.is_visible("#dbReportPanel") and pg.is_visible("[data-db-report-form]"), "the panel opens with its form")
    pg.screenshot(path=os.path.join(a.out, "3-panel-open.png"))
    before = pg.url
    pg.click("[data-db-report-point]")
    check(pg.is_visible("#dbReportPickbar") and pg.is_hidden("#dbReportPanel"), "Point to it: the bar shows, the panel steps aside")
    row = pg.locator("table tbody tr").nth(2)
    row.scroll_into_view_if_needed()
    link = row.locator("a").first
    link.hover()
    check(row.evaluate("e => e.classList.contains('db-report-hover')"), "hover outlines the ROW under the pointer")
    pg.screenshot(path=os.path.join(a.out, "4-picking-a-row.png"))
    link.click()
    pg.wait_for_timeout(300)
    check(pg.url == before, "the pick does not follow the link it was made on")
    text = pg.inner_text("[data-db-report-target-text]")
    check(text.startswith("Row “") and " in “" in text and "(column “" in text, f"the row is described: {text}")
    check(pg.is_hidden("[data-db-report-target-id]"), "a fallback pick shows no id")
    pg.screenshot(path=os.path.join(a.out, "5-row-picked.png"))
    pg.click("[data-db-report-clear]")
    check(pg.inner_text("[data-db-report-target-text]") == "This whole page", "Clear goes back to the whole page")

    # Esc cancels a pick
    pg.click("[data-db-report-point]")
    pg.keyboard.press("Escape")
    check(pg.is_hidden("#dbReportPickbar") and pg.is_visible("#dbReportPanel")
          and pg.inner_text("[data-db-report-target-text]") == "This whole page", "Esc cancels the pick")

    # a one-word report is refused in the page
    pg.fill("#dbReportMessage", "wrong")
    pg.click("[data-db-report-send]")
    check("at least 10" in pg.inner_text("[data-db-report-error]"), "a too-short report is refused before sending")

    # ── a precise item beats the fallback (the org's heading) ──
    pg.goto(a.url + f"/o/{a.org}-x", wait_until="networkidle")
    pg.click("[data-db-report-open]")
    pg.click("[data-db-report-point]")
    h1 = pg.locator("h1[data-db-item]")
    h1.hover()
    pg.screenshot(path=os.path.join(a.out, "6-picking-a-precise-item.png"))
    h1.click()
    check(pg.inner_text("[data-db-report-target-id]") == f"org:{a.org}", "the org heading is picked by its id")
    # keyboard: Tab reaches a precise item while picking, Enter picks it
    pg.click("[data-db-report-clear]")
    pg.click("[data-db-report-point]")
    focused = pg.evaluate("document.activeElement && document.activeElement.getAttribute('data-db-item')")
    pg.keyboard.press("Enter")
    check(focused == f"org:{a.org}" and pg.inner_text("[data-db-report-target-id]") == f"org:{a.org}",
          "keyboard: the first precise item takes focus and Enter picks it")
    check(pg.evaluate("[...document.querySelectorAll('[data-db-item][tabindex]')].length") == 0,
          "the items lose their temporary tabindex afterwards")

    # ── the title page's own code ──
    pg.goto(a.url + f"/t/{a.title}/overview", wait_until="networkidle")
    pg.click("[data-db-report-open]")
    pg.click("[data-db-report-point]")
    pg.locator("h1[data-db-item]").click()
    check(pg.inner_text("[data-db-report-target-id]") == f"title:{a.title}", "the title page's heading is title:<code>")
    pg.fill("#dbReportMessage", "The series also includes 12704, which is missing here.")
    pg.screenshot(path=os.path.join(a.out, "7-title-report-ready.png"))
    if a.stub_send:
        sent = {}

        def answer(route):
            sent["body"] = json.loads(route.request.post_data or "{}")
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps({"ok": True, "project_label": "Civil Service Reform"}))
        pg.route("**/report-a-problem", answer)
        pg.click("[data-db-report-send]")
        pg.wait_for_selector("[data-db-report-done]:not([hidden])")
        body = sent.get("body", {})
        check(body.get("target_kind") == "title" and body.get("target_id") == a.title
              and body.get("page_path") == f"/t/{a.title}/overview" and body.get("category") == "wrong-figure",
              f"the send carries the page and the picked target (STUBBED answer): {body}")
        check("Civil Service Reform" in pg.inner_text("[data-db-report-done-who]"), "the panel says whose reviewers")
        pg.screenshot(path=os.path.join(a.out, "8-sent-STUBBED-answer.png"))

    # ── #report opens the panel (the way back from sign-in) ──
    pg.goto(a.url + "/glossary#report", wait_until="networkidle")
    check(pg.is_visible("#dbReportPanel"), "#report opens the panel on load")

    # ── a phone ──
    ph = b.new_context(viewport={"width": 375, "height": 740}, is_mobile=True, has_touch=True)
    ph.add_cookies([{"name": name, "value": value, "domain": host, "path": "/"}])
    m = ph.new_page()
    m.goto(a.url + "/procurement/contracts#report", wait_until="networkidle")
    box = m.locator("#dbReportPanel").bounding_box()
    check(box and box["x"] == 0 and abs(box["x"] + box["width"] - 375) < 1 and box["y"] + box["height"] <= 741,
          f"phone: a bottom sheet the width of the screen ({box})")
    check(m.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "phone: no sideways scroll")
    m.screenshot(path=os.path.join(a.out, "9-phone.png"))

    check(not errors, f"no uncaught JS errors ({errors[:3]})")
    b.close()

print(f"\n{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
