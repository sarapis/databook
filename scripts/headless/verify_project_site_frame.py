"""The project site's frame around Digital Services, as RENDERED (docs/PROJECT-SITES-PLAN.md
decisions 21, 25, 28). Each check is a defect the source-reading tests passed:

  1. Tools labels cut off while the box opens ("Get involver"): the column widens over
     .18s and the labels appeared at once. Sampled DURING the animation.
  2. The story (its own page since 2026-10-12) ends on "Where to go next", with every
     analysis page and About linked. Its old last beat was a 560vh sticky stage that the
     frame's overflow:hidden broke (~4.5 screens of empty navy); the CSS guard for that
     stays in SiteArtifactTest.
  3. Home's site cards ("The project") fell OUT of the main column into the 48px Tools
     column, because the Overview closed one </div> more than it opened.
  4. No horizontal page scroll.

  python3 scripts/headless/verify_project_site_frame.py [--url http://localhost:8590]

Exits non-zero on any failure. Runs in headless Chromium, where animations tick (the
desktop app's browser pane freezes them while it is hidden).
"""
import sys

from playwright.sync_api import sync_playwright

BASE = "http://localhost:8590"
if "--url" in sys.argv:
    BASE = sys.argv[sys.argv.index("--url") + 1].rstrip("/")
SITE = BASE + "/sites/digital-services"

failures = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        failures.append(what)


CLIPPED_LABELS = """() => [...document.querySelectorAll('.ps-tools-link .ps-tools-label')]
    .filter(l => parseFloat(getComputedStyle(l).opacity) > 0.05
                 && l.parentElement.scrollWidth > l.parentElement.clientWidth)
    .map(l => l.textContent.trim())"""

with sync_playwright() as p:
    b = p.chromium.launch()

    # 1. The Tools box opening on an artifact (it starts as icons there).
    pg = b.new_page(viewport={"width": 1280, "height": 900})
    pg.goto(SITE + "/contracts", wait_until="domcontentloaded", timeout=300_000)
    check(pg.eval_on_selector("#psSite", "e => e.dataset.tools") == "closed",
          "1. an artifact starts with the Tools box as icons")
    pg.click("#psToolsToggle")
    seen = set()
    for _ in range(15):                      # ~300ms, across the .18s widening
        seen.update(pg.evaluate(CLIPPED_LABELS))
        pg.wait_for_timeout(20)
    rail = pg.eval_on_selector(".ps-tools", "e => e.getBoundingClientRect().width")
    check(rail > 150, f"1. the Tools box opened (column {rail:.0f}px)")
    check(not seen, f"1. no label visibly cut off while it opened {sorted(seen) or ''}")
    pg.close()

    for w, h in ((1280, 900), (375, 812)):
        pg = b.new_page(viewport={"width": w, "height": h})
        pg.goto(SITE, wait_until="load", timeout=300_000)

        # 3. The cards are inside the main column, and as wide as it.
        r = pg.evaluate("""() => {
            const c = document.querySelector('.ps-home-cards'), m = document.querySelector('.ps-main');
            return c && {inside: m.contains(c), w: c.getBoundingClientRect().width,
                         mw: m.getBoundingClientRect().width};
        }""")
        check(bool(r) and r["inside"] and r["w"] >= r["mw"] - 2,
              f"3. @{w}: Home's cards sit in the main column ({r and round(r['w'])} of {r and round(r['mw'])}px)")

        # 4. No horizontal page scroll.
        sw = pg.evaluate("() => document.documentElement.scrollWidth")
        check(sw <= w, f"4. @{w}: no horizontal scroll (page {sw}px)")
        pg.close()

    # 2. The story's ending, on its own page.
    for w, h in ((1280, 900), (375, 812)):
        pg = b.new_page(viewport={"width": w, "height": h})
        pg.goto(SITE + "/story", wait_until="load", timeout=300_000)
        r = pg.evaluate("""() => {
            const end = [...document.querySelectorAll('[data-beat]')].pop();
            const links = [...end.querySelectorAll('a')].map(a => new URL(a.href).pathname);
            return {label: end.getAttribute('data-screen-label'), links, sticky: !!document.querySelector('[data-x7]'),
                    sw: document.documentElement.scrollWidth};
        }""")
        want = {f"/sites/digital-services/{p}" for p in
                ("contracts", "products", "data", "master-agreements", "agencies", "vendors", "about", "questions", "get-involved")}
        check(r["label"] == "10 Where to go next" and want <= set(r["links"]) and not r["sticky"],
              f"2. @{w}: the story ends on its links ({r['label']}; missing {sorted(want - set(r['links']))})")
        check(r["sw"] <= w, f"4. @{w}: no horizontal scroll on the story ({r['sw']}px)")
        pg.close()

    b.close()

print(f"\n{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
