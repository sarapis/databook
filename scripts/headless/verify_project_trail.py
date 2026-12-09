"""The way back to a project site (js/db-project-trail.js), measured in a real browser.

What it asserts (one tab, as a reader moves):
- a project site's page records the trail; a data page opened from its menu WITHOUT ?from=
  leads its crumbs with the project and shows "Back to <project>" to the exact page left;
- one click further (a title page, the explorer's links carry no ?from=) the crumbs are
  still led by the project: the page sits under Titles, which the menu opens;
- a page the project does not hold (an agency's page) keeps its own crumbs and shows only
  the way back;
- the link's × forgets the trail for the tab; a fresh tab has none;
- with ?from= (the server already led the crumbs) the project is not added twice;
- a planted trail is refused: another origin's page, a path outside /sites/<slug>, a
  `javascript:` page, a slug or name carrying markup. Nothing is shown and no element is
  created from it. Remove a check in read() and the matching case here fails.
Zero uncaught JS errors on every page.

Usage (the project's live site must list "Use the data" pages; Civil Service Reform does):
    python scripts/headless/verify_project_trail.py --base http://localhost:8580
    python scripts/headless/verify_project_trail.py --base https://databook.nyc --shots DIR
"""
import argparse
import json
import sys
from playwright.sync_api import sync_playwright

KEY = 'db-project-trail'
SITE = 'civil-service-reform'
NAME = 'Civil Service Reform'


def crumbs(page):
    return page.evaluate("""(() => { const n = document.querySelector('nav[data-page-crumbs]');
        if (!n || n.hidden) return null;
        return [...n.querySelectorAll('a, span.is-current')].filter(a => !a.closest('.db-project-back-end'))
            .map(a => a.innerText.trim()); })()""")


def back(page):
    """[text, href] of the strip's "← <page>" link, or null."""
    return page.evaluate("""(() => { const a = document.querySelector('.db-project-back-link');
        return a && a.offsetParent ? [a.innerText.trim(), a.getAttribute('href')] : null; })()""")


def chip(page):
    """The project's name as the strip shows it (orange), or null."""
    return page.evaluate("""(() => { const a = document.querySelector('.is-project-trail .db-crumb-project');
        return a && a.offsetParent ? a.innerText.trim() : null; })()""")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', required=True)
    ap.add_argument('--shots', help='write screenshots of each step here')
    a = ap.parse_args()
    B = a.base.rstrip('/')
    fails, errors = [], []

    def check(ok, what):
        print(('  ok   ' if ok else '  FAIL ') + what)
        if not ok:
            fails.append(what)

    with sync_playwright() as p:
        br = p.chromium.launch()
        ctx = br.new_context(viewport={'width': 1400, 'height': 900})
        pg = ctx.new_page()
        pg.on('pageerror', lambda e: errors.append(f'{pg.url}: {e}'))

        def go(path, shot=None):
            pg.goto(B + path, wait_until='domcontentloaded', timeout=90000)
            pg.wait_for_load_state('load')
            pg.wait_for_timeout(300)
            if a.shots and shot:
                pg.screenshot(path=f'{a.shots}/{shot}.png', clip={'x': 0, 'y': 0, 'width': 1400, 'height': 420})

        print('A reader on the project site, then out to its data pages')
        go(f'/sites/{SITE}/time-to-hire')
        t = pg.evaluate(f"JSON.parse(sessionStorage.getItem('{KEY}') || 'null')")
        check(bool(t) and t['slug'] == SITE and t['page'] == f'/sites/{SITE}/time-to-hire' and '/titles' in t['data'],
              f'the site page records the trail: {t}')
        go('/titles', 'after-1-titles')
        check(crumbs(pg) == [NAME, 'Titles'], f'/titles, no ?from=: crumbs {crumbs(pg)}')
        check(back(pg) == ['Time to hire', f'/sites/{SITE}/time-to-hire'], f'/titles: back {back(pg)}')
        pg.wait_for_function("[...document.querySelectorAll('a[href]')].some(a => a.getAttribute('href').includes('/t/'))", timeout=60000)
        href = pg.evaluate("[...document.querySelectorAll('a[href]')].map(a => a.getAttribute('href')).find(h => h.includes('/t/'))")
        go('/t/' + href.split('/t/', 1)[1], 'after-2-title')
        c = crumbs(pg)
        check(bool(c) and c[0] == NAME and c[1] == 'Titles' and len(c) >= 3, f'a title page, one click on: crumbs {c}')
        check(back(pg) is not None, 'a title page: the way back')
        go('/o/170010846-department-of-parks-and-recreation/jobs', 'after-3-agency')
        c = crumbs(pg) or []
        check(NAME not in c, f'an agency page keeps its own crumbs: {c}')
        check(back(pg) == ['Time to hire', f'/sites/{SITE}/time-to-hire'], f'an agency page: back {back(pg)}')
        go(f'/titles?from={SITE}')
        check((crumbs(pg) or []).count(NAME) == 1, f'with ?from=, led once: {crumbs(pg)}')
        check(chip(pg) == NAME, f'the strip shows the project in its orange: {chip(pg)}')
        pg.click('.db-project-back-forget')
        check(back(pg) is None and pg.evaluate(f"sessionStorage.getItem('{KEY}')") is None, 'the × forgets the trail')
        go('/titles')
        check(crumbs(pg) is None and back(pg) is None, 'after ×: nothing')
        go(f'/sites/{SITE}')
        go('/titles')
        check(chip(pg) == NAME and back(pg) is None, 'left from Home: the project leads, no second way back')

        print('A fresh tab has no trail')
        pg2 = ctx.new_page()
        pg2.goto(B + '/titles', wait_until='load')
        check(back(pg2) is None, 'fresh tab: no way back')
        pg2.close()

        print('A planted trail is refused')
        good = {'slug': SITE, 'name': NAME, 'page': f'/sites/{SITE}', 'data': ['/titles']}
        planted = {
            'another origin': {'page': '//evil.example/sites/' + SITE},
            'a path outside the site': {'page': '/sites/other-project/x'},
            'a prefix of another slug': {'page': f'/sites/{SITE}-evil'},
            'javascript:': {'page': 'javascript:alert(1)'},
            'a backslash path': {'page': f'/sites/{SITE}/..\\\\evil.example'},
            'markup in the slug': {'slug': '<img src=x onerror=alert(1)>', 'page': '/sites/x'},
            'an empty name': {'name': '  '},
            'not JSON': None,
        }
        for what, change in planted.items():
            go('/organizations')
            val = 'not json{' if change is None else json.dumps({**good, **change})
            pg.evaluate("([k, v]) => sessionStorage.setItem(k, v)", [KEY, val])
            go('/titles')
            check(back(pg) is None and crumbs(pg) is None and chip(pg) is None, f'refused: {what}')
        go('/organizations')
        pg.evaluate("([k, v]) => sessionStorage.setItem(k, v)",
                    [KEY, json.dumps({**good, 'name': '<b id="planted">x</b>'})])
        go('/titles')
        check(pg.evaluate("!document.getElementById('planted')") and chip(pg) == '<b id="planted">x</b>',
              'a name carrying markup is shown as text, never parsed')
        go('/organizations')
        pg.evaluate("([k, v]) => sessionStorage.setItem(k, v)",
                    [KEY, json.dumps({**good, 'page': f'/sites/{SITE}/x', 'here': '<i id="planted2">y</i>'})])
        go('/titles')
        check(pg.evaluate("!document.getElementById('planted2')") and back(pg) == ['<i id="planted2">y</i>', f'/sites/{SITE}/x'],
              "a page name carrying markup is shown as text, never parsed")
        br.close()

    print('uncaught JS errors:', errors or 'none')
    if errors:
        fails.append('JS errors')
    print('FAILED: ' + '; '.join(fails) if fails else 'all passed')
    sys.exit(1 if fails else 0)


if __name__ == '__main__':
    main()
