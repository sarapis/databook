"""A project site at phone width, as RENDERED (owner, 2026-11-01). Each check is a defect
the source-reading tests (SiteArtifactTest, SiteAssistantTest) cannot see:

  1. No Tools column on a phone: the page takes the full width, the closed drawer is hidden.
  2. The band's Tools button opens the drawer with the tools' names; Escape closes it and
     gives focus back to the button.
  3. The chat's corner button is a round icon, and the open chat fills the screen with the
     question box at the bottom, 16px (iOS zooms below that), without taking the keyboard.
  4. A desktop keeps its Tools column and the labelled chat button.

  python3 scripts/headless/verify_site_mobile.py [--url http://127.0.0.1:8597] [--path /sites/<slug>/about] [--shots DIR]

The chat checks need the assistant on (ASK_ENABLED, ASK_PUBLIC=on). Not covered: a real
on-screen keyboard (headless Chromium has none), so the visualViewport sizing is untested here.
Exits non-zero on any failure.
"""
import os
import sys

from playwright.sync_api import sync_playwright


def arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


BASE = arg("--url", "http://127.0.0.1:8597").rstrip("/")
path = arg("--path", "/sites/digital-services/about")
SHOTS = arg("--shots", None)
tag = os.path.join(SHOTS, "after") if SHOTS else None
fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


def shot(pg, name):
    if tag:
        pg.screenshot(path=f"{tag}-{name}.png")


with sync_playwright() as p:
    b = p.chromium.launch()
    for w, h in ((375, 812), (390, 844), (430, 932)):
        ctx = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=2, is_mobile=True, has_touch=True)
        pg = ctx.new_page()
        pg.goto(BASE + path, wait_until="networkidle", timeout=180000)
        m = pg.evaluate("""() => { const m=document.querySelector('.ps-main'), t=document.querySelector('.ps-tools-inner');
          return {main: Math.round(m.getBoundingClientRect().width), left: Math.round(m.getBoundingClientRect().left),
                  drawerVis: getComputedStyle(t).visibility, docW: document.documentElement.scrollWidth}}""")
        check(m["main"] >= w - 2*24 - 2 and m["drawerVis"] == "hidden" and m["docW"] <= w, f"@{w} content full width, drawer hidden {m}")
        shot(pg, f"{w}-page")
        pg.click("#psToolsOpen"); pg.wait_for_timeout(400)
        d = pg.evaluate("""() => { const t=document.querySelector('.ps-tools-inner').getBoundingClientRect();
           return {x:t.x, w:t.width, labels:[...document.querySelectorAll('.ps-tools-link .ps-tools-label')].filter(l=>l.offsetWidth>0).length,
                   exp: document.getElementById('psToolsOpen').getAttribute('aria-expanded'), focus: document.activeElement.id}}""")
        check(d["x"] == 0 and d["labels"] >= 3 and d["exp"] == "true", f"@{w} drawer opens with names {d}")
        shot(pg, f"{w}-tools")
        pg.keyboard.press("Escape"); pg.wait_for_timeout(400)
        e = pg.evaluate("() => [getComputedStyle(document.querySelector('.ps-tools-inner')).visibility, document.activeElement.id]")
        check(e == ["hidden", "psToolsOpen"], f"@{w} Escape closes back to the button {e}")
        if pg.query_selector("#psAskLaunch"):
            lb = pg.evaluate("() => { const r=document.getElementById('psAskLaunch').getBoundingClientRect(); return [r.width, r.height, innerWidth-r.right, innerHeight-r.bottom] }")
            check(lb[0] <= 56, f"@{w} launcher is a round button {lb}")
            pg.click("#psAskLaunch"); pg.wait_for_timeout(400)
            r = pg.evaluate("""() => { const r=document.querySelector('#psAskPanel').getBoundingClientRect(), f=document.querySelector('.ps-ask-form').getBoundingClientRect();
               return {panel:[r.x,r.y,r.width,r.height], formBottom: f.bottom, focus: document.activeElement.id, fs: getComputedStyle(document.getElementById('psAskInput')).fontSize}}""")
            check(r["panel"] == [0, 0, w, h] and r["formBottom"] <= h and r["fs"] == "16px" and r["focus"] == "psAskClose", f"@{w} chat fills the screen, no keyboard on open {r}")
            shot(pg, f"{w}-chat")
        ctx.close()
    # desktop unchanged: rail column present
    pg = b.new_page(viewport={"width": 1280, "height": 900})
    pg.goto(BASE + path, wait_until="networkidle", timeout=180000)
    dk = pg.evaluate("() => [Math.round(document.querySelector('.ps-tools').getBoundingClientRect().width), getComputedStyle(document.getElementById('psToolsOpen')).display, Math.round(document.getElementById('psAskLaunch').getBoundingClientRect().width)]")
    check(dk[0] >= 40 and dk[1] == "none" and dk[2] > 100, f"@1280 desktop keeps its Tools column and the labelled chat button {dk}")
    shot(pg, "1280-page")
    b.close()
print(f"\n{len(fails)} failure(s)")
sys.exit(1 if fails else 0)
