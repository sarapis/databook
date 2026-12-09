"""Review 2026-11-20 M9: a map panel never states a fact about a place when the read failed or has not arrived.

The public-safety panel printed "NYPD's file has no complaint in this precinct this year" whenever its figures were
null (before they arrived, after a 503, on an "Open in Maps" arrival); the City Council panel printed "Member not
listed" and dash tiles the same way, also when the api named the part in `incomplete`.

These tests RUN each page's inline script in node, with the map, the DOM and fetch stubbed, and read the panel text.
"""
import json
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
VIEWS = os.path.join(ROOT, "app", "resources", "views", "maps")

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")

# A stub world: anything not modelled is a "universal" proxy (any property, call or `new` gives it back), so the
# map's drawing calls run and do nothing. Elements keep their text, so the panel can be read back.
HARNESS = r"""
const SCRIPT = %(script)s, FETCH = %(fetch)s, STEPS = %(steps)s;
function U() { const f = function () {}; return new Proxy(f, {
  get(t, k) { if (k === Symbol.toPrimitive) return () => ''; if (k === 'then') return undefined; return U(); },
  apply() { return U(); }, construct() { return U(); } }); }
class El { constructor(tag) { this.tag = tag; this.kids = []; this._t = ''; this.style = {}; this.dataset = {}; this.checked = false; }
  set textContent(v) { this._t = String(v); this.kids = []; } get textContent() { return this._t + this.kids.map(k => typeof k === 'string' ? k : k.textContent).join(' '); }
  setAttribute() {} addEventListener() {} appendChild(c) { this.kids.push(c); return c; }
  replaceChildren(...c) { this._t = ''; this.kids = c; } closest() { return { hidden: false }; } }
const els = {};
global.document = { documentElement: {}, createElement: t => new El(t), querySelectorAll: () => [], querySelector: () => null,
  getElementById: id => (els[id] = els[id] || new El('div')) };
global.getComputedStyle = () => ({ getPropertyValue: () => '#123456' });
let panel = null, search = null, onLoad = null;
const ui = { stats: rows => { const e = new El('div'); rows.forEach(r => { e.appendChild(String(r[0])); e.appendChild(String(r[1])); }); return e; },
  h: t => { const e = new El('h3'); e.textContent = t; return e; }, list: () => new El('ul') };
global.window = global;
require(%(dbdate)s);                                                   // DBDate, as every page's head loads it
window.maplibregl = { Map: function () { const m = U(); return new Proxy({}, { get(t, k) {
  if (k === 'on') return (ev, a, b) => { if (ev === 'load') onLoad = a; }; return m[k]; } }); }, NavigationControl: function () {} };
window.DBBasemap = U(); window.DBMapTheme = U(); window.DBChart = { money: v => '$' + v };
window.DBMapShell = { mount: () => ({ attach() {}, onClose() {}, close() { panel = null; }, open(n) { panel = n.map(x => typeof x === 'string' ? x : x.textContent).join(' | '); } }), ui };
window.DBMapSearch = { attach: o => { search = o; } };
window.DB_OVERLAYS = {}; window.DB_BOUNDARIES = {};
global.Event = function () {};
const pending = [];
global.fetch = url => { const r = FETCH[url];
  if (r === undefined) return new Promise(() => {});                      // never answers: "not arrived yet"
  if (r === null) return Promise.reject(new Error('503'));
  if (r === 'later') return new Promise(res => pending.push(() => res({ ok: true, json: () => Promise.resolve(FETCH.later) })));
  return Promise.resolve({ ok: true, json: () => Promise.resolve(r) }); };
const tick = () => new Promise(r => setTimeout(r, 0));
(async () => {
  eval(SCRIPT);
  onLoad();
  const out = [];
  for (const s of STEPS) {
    if (s[0] === 'district') search.onDistrict(s[1], s[2], 'x', [0, 0, 1, 1]);
    if (s[0] === 'release') pending.splice(0).forEach(f => f());
    await tick(); await tick(); await tick();
    out.push(panel);
  }
  console.log(JSON.stringify(out));
})();
"""


def _script(view: str, urls: dict) -> str:
    src = open(os.path.join(VIEWS, view), encoding="utf-8").read()
    body = src[src.rindex("<script>") + len("<script>"):src.rindex("</script>")]

    def sub(m):
        name = m.group(1)
        return json.dumps(urls[name]) if name in urls else "{}"
    return re.sub(r"@json\(\$(\w+)\)", sub, body)


def _run(view, urls, fetch, steps):
    js = HARNESS % {"script": json.dumps(_script(view, urls)), "fetch": json.dumps(fetch), "steps": json.dumps(steps),
                    "dbdate": json.dumps(os.path.join(ROOT, "app", "public", "js", "db-date.js"))}
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


SAF = {"precinctsUrl": "/p", "namesUrl": "/n", "boundaryPages": []}


def test_a_precinct_opened_when_the_figures_failed_says_they_could_not_be_loaded():
    # "Open in Maps" from a precinct page: the panel waits for the figures, and they fail.
    [panel] = _run("public-safety.blade.php", SAF, {"/p": None}, [["district", "pp", "14"]])
    assert "could not be loaded" in panel
    assert "no complaint" not in panel


def test_a_precinct_missing_from_loaded_figures_still_reads_no_complaint():
    # The positive control: the figures arrived and this precinct is not in them.
    data = {"available": True, "precincts": {"1": {"n": 5}}, "period": {"from": "2026-01-01", "to": "2026-09-30"},
            "totals": {"n": 5, "fel": 1, "mis": 2, "vio": 2, "hate": 0}}
    [panel] = _run("public-safety.blade.php", SAF, {"/p": data}, [["district", "pp", "14"]])
    assert "no complaint in this precinct" in panel
    assert "could not be loaded" not in panel


CC = {"councilUrl": "/c", "overlapsUrl": "/o", "requestsUrl": "/r", "requests311Url": "/q", "capitalUrl": "/k",
      "namesUrl": "/n", "boundaryPages": []}


def test_a_district_opened_before_the_figures_arrive_says_loading_then_names_what_is_missing():
    later = {"available": True, "incomplete": ["members", "discretionary"],
             "districts": [{"id": "7", "capital": {"projects": 3, "planned_usd": 5}}]}
    before, after = _run("city-council.blade.php", CC, {"/c": "later", "later": later},
                         [["district", "cc", "7"], ["release"]])
    assert "loading" in before and "Member not listed" not in before
    assert "Council member could not be loaded" in after and "Member not listed" not in after
    assert after.count("could not be loaded") == 2, after   # the member and the discretionary tile, not capital
    assert "3" in after


def test_a_district_when_the_figures_failed_says_so():
    [panel] = _run("city-council.blade.php", CC, {"/c": None}, [["district", "cc", "7"]])
    assert "Member not listed" not in panel and "could not be loaded" in panel


def test_a_complete_answer_with_no_member_still_reads_member_not_listed():
    data = {"available": True, "incomplete": None, "districts": [{"id": "7"}]}
    [panel] = _run("city-council.blade.php", CC, {"/c": data}, [["district", "cc", "7"]])
    assert "Member not listed" in panel and "could not be loaded" not in panel
