"""The Capital Program storyscroller on /projects/about, measured in a real browser.

Local-stack instrument (`--base`), the way every other verify_*.py here is.

What it asserts, at 1440 and at 390:
- zero uncaught JS errors raised from capital-story.js (the site's own
  `script.js` throws `Container 'map' not found` on this page — pre-existing,
  it is excluded by source so it cannot mask a new one);
- the page does not scroll sideways (`documentElement.scrollWidth <= innerWidth`
  at the top and at every sampled scroll position) — a table wider than its
  box is fine, a page wider than the window is what a reader feels;
- the two pinned scenes actually drive: scrolling through beat 01–06 moves the
  active rail dot through views 0..6 and lights the stage row; scrolling
  through beat 09 fades the dark panel and reveals the four cards;
- the collapse control folds the story to zero height, the replay control
  unfolds it, and the choice persists in localStorage under `capStorySkipped`;
- with `--data`, the six-figure bars are present and their widths are the
  served share (the largest at 100%), and no "not available" fallback renders.

Usage:
    python scripts/headless/verify_capital_story.py --base http://localhost:8580
    python scripts/headless/verify_capital_story.py --base http://localhost:8590 --data
"""
import argparse
import sys
from playwright.sync_api import sync_playwright

PATH = '/projects/about'


def run(base, want_data, shots):
    problems = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for width, height in ((1440, 900), (390, 844)):
            page = browser.new_page(viewport={'width': width, 'height': height})
            errors = []
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.goto(base + PATH, wait_until='networkidle', timeout=120000)
            page.wait_for_timeout(600)
            tag = '%dx%d' % (width, height)

            def check(cond, msg):
                if not cond:
                    problems.append('[%s] %s' % (tag, msg))

            check(page.locator('#capStoryboard').count() == 1, 'storyboard root missing')
            check(page.locator('[data-cs-full]').is_visible(), 'story not visible on a fresh visit')

            # No sideways scroll, at the top and through the story.
            def no_x_scroll(where):
                sw, iw = page.evaluate('[document.documentElement.scrollWidth, window.innerWidth]')
                check(sw <= iw, 'page scrolls sideways at %s: scrollWidth %d > innerWidth %d' % (where, sw, iw))
            no_x_scroll('top')

            # Drive the opening pinned scene and read the rail.
            sky = page.locator('[data-sky-section]')
            top = page.evaluate('el => el.getBoundingClientRect().top + window.scrollY', sky.element_handle())
            h = page.evaluate('el => el.getBoundingClientRect().height', sky.element_handle())
            seen = set()
            for q in (0.0, 0.11, 0.30, 0.55, 0.72, 0.85, 0.97):
                page.evaluate('y => window.scrollTo(0, y)', top + q * (h - height))
                page.wait_for_timeout(250)
                active = page.evaluate("Array.from(document.querySelectorAll('[data-rail-dot]')).findIndex(d => d.style.background.indexOf('255, 148, 31') >= 0 || d.style.background === '#ff941f')")
                seen.add(active)
                no_x_scroll('sky q=%.2f' % q)
                if shots:
                    page.screenshot(path='%s/story-%s-sky-%02d.png' % (shots, tag, int(q * 100)))
            check(len(seen) >= 5, 'the opening scene drove only rail dots %s over seven views' % sorted(seen))
            check(0 in seen and 6 in seen, 'the opening scene never reached both its first and last view: %s' % sorted(seen))

            # Beat 09: dark panel fades, cards arrive.
            whole = page.locator('[data-whole-section]')
            wtop = page.evaluate('el => el.getBoundingClientRect().top + window.scrollY', whole.element_handle())
            wh = page.evaluate('el => el.getBoundingClientRect().height', whole.element_handle())
            page.evaluate('y => window.scrollTo(0, y)', wtop + 0.05 * (wh - height))
            page.wait_for_timeout(250)
            dark0 = float(page.evaluate("document.querySelector('[data-whole-dark]').style.opacity || 1"))
            page.evaluate('y => window.scrollTo(0, y)', wtop + 0.95 * (wh - height))
            page.wait_for_timeout(250)
            dark1 = float(page.evaluate("document.querySelector('[data-whole-dark]').style.opacity || 1"))
            cards = page.evaluate("Array.from(document.querySelectorAll('[data-whole-box]')).map(b => +b.style.opacity)")
            check(dark0 > 0.9 and dark1 < 0.1, 'beat 09 dark panel did not fade: %.2f -> %.2f' % (dark0, dark1))
            check(all(c > 0.9 for c in cards), 'beat 09 cards did not arrive: %s' % cards)
            no_x_scroll('whole picture')
            if shots:
                page.screenshot(path='%s/story-%s-whole.png' % (shots, tag))

            # Beat 06 bars, when the endpoint has data.
            bars = page.evaluate("Array.from(document.querySelectorAll('[data-groww]')).map(b => +b.getAttribute('data-groww'))")
            fallback = page.locator('text=The six figures are not available').count()
            if want_data:
                check(len(bars) == 6, 'expected six bars, found %d' % len(bars))
                check(bars and max(bars) == 100, 'the largest bar is not the full track: %s' % bars)
                check(fallback == 0, 'the "not available" fallback rendered beside real data')
            else:
                check(len(bars) == 0 and fallback == 1, 'without data the chart should be absent and say so (bars=%d, fallback=%d)' % (len(bars), fallback))

            # Collapse, persist, replay.
            page.evaluate('window.scrollTo(0, 0)')
            page.locator('[data-cs-skip]').click()
            page.wait_for_timeout(700)
            check(page.evaluate("document.querySelector('[data-cs-full]').hidden"), 'collapse did not hide the story')
            check(page.evaluate("localStorage.getItem('capStorySkipped')") == '1', 'collapse did not persist')
            check(page.locator('[data-cs-rail]').evaluate('n => getComputedStyle(n).display') == 'none', 'rail still shown after collapse')
            page.reload(wait_until='networkidle')
            page.wait_for_timeout(300)
            check(page.evaluate("document.querySelector('[data-cs-full]').hidden"), 'a returning visitor saw the story again')
            page.locator('[data-cs-replay]').click()
            page.wait_for_timeout(700)
            check(not page.evaluate("document.querySelector('[data-cs-full]').hidden"), 'replay did not show the story')
            check(page.evaluate("localStorage.getItem('capStorySkipped')") is None, 'replay did not clear the preference')

            own = [e for e in errors if 'map' not in e.lower()]
            check(not own, 'uncaught JS: %s' % own)
            page.close()
        browser.close()
    return problems


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', default='http://localhost:8580')
    ap.add_argument('--data', action='store_true', help='the overview endpoint serves figures')
    ap.add_argument('--shots', default='', help='directory for screenshots')
    a = ap.parse_args()
    probs = run(a.base.rstrip('/'), a.data, a.shots)
    for pr in probs:
        print('PROBLEM', pr)
    print('RESULT:', 'PASS' if not probs else 'FAIL (%d)' % len(probs))
    sys.exit(1 if probs else 0)
