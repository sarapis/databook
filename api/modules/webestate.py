"""The City web estate, split into what may be published and what may not.

Source: `inventory_export.json` from the private sarapis/nyc-web-inventory repo
(a passive audit of 243 City hosts). Loaded by `load_web_estate.py`.

⚠⚠ THE SPLIT IS THE POINT. A per-host security posture is a target list: which
City hosts send no CSP, HSTS or X-Frame-Options, which publish no security.txt,
and what server software (sometimes with its version) each one discloses. Those
fields go to `web_estate_host_security` ONLY, a table the public api never reads
and the read-only MCP role is revoked from; they are served behind a password
(decided 2026-09-24). Everything else, including the accessibility checks and
the component fingerprints, is public. The Explorer strips the same fields from
its public build (nyc-web-inventory `strip_security_fields`).

Dependency-free on purpose, so tests load it by path.
"""

import html
import re
from collections import Counter

# ⚠ Keep in step with nyc-web-inventory build.py PUBLIC_DROP_APP.
SECURITY_HOST_FIELDS = ("has_csp", "has_hsts", "has_xfo", "server", "powered_by")

PUBLIC_HOST_FIELDS = (
    "host", "agency_code", "agency", "host_kind", "discovered_via", "family",
    "page_kind", "http_status", "title", "body_bytes",
    # accessibility: public by decision (2026-09-24)
    "has_a11y_link", "html_lang", "has_viewport", "has_skiplink", "h1_count", "imgs_no_alt",
)

# Set by `site_name` at load (not export fields): the reader-facing name and where it came from.
NAME_FIELDS = ("name", "name_source", "name_captured", "name_url")

PUBLIC_COMPONENT_FIELDS = ("host", "component", "component_kind", "evidence", "spdx", "detail")

# ── evidence grades ───────────────────────────────────────────────────────────
# Strongest first (nyc-web-inventory CONTINUE.md, "the ladder"). Only the first
# four are evidence that a component RUNS; the rest say a site was set up to use
# it. `link-only` is stored so it can be excluded and is never shown.
# ⚠ Keep in step with nyc-web-inventory publish_component_claim and the
# Explorer's observed.json feed, which publishes exactly PUBLISHED_EVIDENCE.
EVIDENCE_RANK = ("runtime", "header", "form-action", "tag-src",
                 "cert-cotenancy", "inline-mention", "csp-declared")
PUBLISHED_EVIDENCE = EVIDENCE_RANK[:4]
NEVER_SHOWN_EVIDENCE = ("link-only",)

# ── agency code -> wegov_orgs.id ─────────────────────────────────────────────
#
# The code is NYC's 3-digit agency number (the `aNNN-` host prefix). The same
# number is in `contracts.agency_id` as 170010NNN, and for 19 of the inventory's
# 21 codes that id is a live org whose name matches the hosts (measured
# 2026-09-24: a858-nycnotify is OTI, a836-acris is Finance, a810-dobnow is
# Buildings). ⚠ NOT civillist: its AGENCY CODE maps 858 to Records (DORIS),
# which the hosts contradict.
CODE_PREFIX = 170010000

# The two codes with no 170010NNN org, each resolved through civillist and
# confirmed by what the hosts are.
CODE_OVERRIDES = {
    "082": (170011020, "a082-mocs-dap*: Mayor's Office of Contract Services"),
    "820": (170011025, "a820-ecbticketfinder: the ECB sits in OATH"),
}

NO_CODE = "---"


def org_id_for_code(code):
    """The candidate org id for an agency code, or None. The caller must still
    confirm the id is a live org; a candidate is not a resolution."""
    code = (code or "").strip()
    if not code or code == NO_CODE or not code.isdigit():
        return None
    if code in CODE_OVERRIDES:
        return CODE_OVERRIDES[code][0]
    return CODE_PREFIX + int(code)


# ── an org's own website ──────────────────────────────────────────────────────
#
# The Digital tab leads its Web estate band with the org's OWN website, from the org
# record (wegov_orgs.url), owner 2026-11-03. Most agencies' site is a section of
# www.nyc.gov, the City's shared site, so it is never a host of its own in the
# scan. The record is old in places (measured locally 2026-11-03, 1,235 urls): 134
# name www1.nyc.gov, a retired alias of www.nyc.gov, and 34 a Facebook page, which
# is not a website.
SHARED_CITY_HOST = "www.nyc.gov"
_CITY_ALIASES = {"www1.nyc.gov", "nyc.gov", "home.nyc.gov", "www.nyc.gov"}
_NOT_A_WEBSITE = ("facebook.com", "twitter.com", "x.com", "instagram.com", "linkedin.com",
                  "youtube.com", "tiktok.com", "threads.net")
_URL = re.compile(r"^(?:https?://)?([^/?#\s]+)([^\s]*)$", re.I)


def org_website(url):
    """{url, host, shared} for an org record's url, or None when it is empty, not a
    URL, or a social-media page. www1.nyc.gov / nyc.gov become www.nyc.gov; `shared`
    says the site is a section of www.nyc.gov, the City's shared site."""
    m = _URL.match((url or "").strip())
    if not m:
        return None
    host = m.group(1).lower().rstrip(".")
    if ":" in host or "." not in host or not re.match(r"^[a-z0-9.-]+$", host):
        return None
    if any(host == d or host.endswith("." + d) for d in _NOT_A_WEBSITE):
        return None
    if host in _CITY_ALIASES:
        host = SHARED_CITY_HOST
    path = m.group(2) or "/"
    if not path.startswith("/"):
        path = "/" + path
    return {"url": f"https://{host}{path}", "host": host, "shared": host == SHARED_CITY_HOST}


_TRAILING_ACRONYM = re.compile(r"\s*\([^)]*\)?\s*$")


def clean_agency_name(name):
    """`Police Department (NYPD)` -> `Police Department`. Also drops an
    UNTERMINATED parenthesis: the export cuts names at 44 characters, so
    `Staten Island Borough President's Office (SI` occurs."""
    return _TRAILING_ACRONYM.sub("", (name or "").strip()).strip()


def name_is_truncated(name):
    """The export cuts agency names at 44 characters; such a name may only be
    matched as a PREFIX of an org name, never exactly."""
    return len((name or "").strip()) >= 44


# ── a site's NAME (the "Site" column, the host page's subtitle) ──────────────
#
# The scan's `title` is whatever <title> the scanner received. For a host that
# refused it, that is the refusal: on the 2026-11-01 scan "IIS Windows Server" 14,
# "Access Denied" 6 (Akamai), "403 - Forbidden: Access is denied." 5 (IIS),
# "Attention Required! | Cloudflare" 4. The index showed them as names (owner,
# 2026-11-04). ⚠ `title_kind` is the ONE owner of "this text is not a site's name";
# the scanner records name signals and does not judge them (nyc-web-inventory
# names.py). `site_name` is the one owner of the fallback chain.

_NAME_SEPARATORS = re.compile(r"\s+(?:\||-|–|—|::|>|/|·)\s+")
_NAME_SEPARATORS_KEEP = re.compile(r"(\s+(?:\||-|–|—|::|>|/|·)\s+)")
_BLOCK = re.compile(
    r"access denied|forbidden|attention required|just a moment|captcha|security checkpoint|"
    r"radware|request rejected|unauthori[sz]ed|are you a robot|cloudflare|ddos protection|"
    r"bot (?:detection|verification)|web application firewall", re.I)
_ERROR = re.compile(
    r"^\s*(?:http )?(?:error )?[1-5]\d\d\b|\berror\b|not found|service (?:temporarily )?unavailable|"
    r"maintenance|bad gateway|gateway time-?out|failed to start|server error|page cannot be (?:found|displayed)",
    re.I)
_DEFAULT_SERVER = re.compile(
    r"^iis\s*\d*$|iis windows server|internet information services|microsoft azure app service|"
    r"welcome to nginx|apache2? .*default page|^it works!?$|test page for|^arcgis$|^power bi$|"
    r"^index of /|^apache tomcat", re.I)
# A page that says it is a redirect is a stub, whatever else its title says
# ("ACCESS HRA HomePage Redirect", "Email confirmation - Redirection Page").
_REDIRECT_STUB = re.compile(r"\bredirect(?:ing|ion)?(?: page)?\W*$", re.I)
_GENERIC = {
    "home", "home page", "homepage", "main", "main page", "welcome", "login", "log in", "logon",
    "sign in", "signin", "sign on", "ok", "loading", "please wait", "index", "index page",
    "default", "untitled", "document", "page", "portal", "redirect", "redirecting",
    "redirection page", "homepage redirect", "new tab", "sign in to your account",
}


def _norm(s):
    return re.sub(r"[^a-z0-9 ]+", "", (s or "").lower().replace("&", " and ")).strip()


def title_kind(text):
    """None when `text` can stand as a site's name, else why not: 'block' (a bot
    block or challenge page), 'error' (an HTTP error or maintenance page),
    'default-server' (a server's or platform's default page), 'generic' (Home,
    Sign in, Redirecting...), or 'empty'."""
    t = (text or "").strip()
    if not t or not _norm(t):
        return "empty"
    if _BLOCK.search(t):
        return "block"
    if _DEFAULT_SERVER.search(t):
        return "default-server"
    if _ERROR.search(t):
        return "error"
    if _REDIRECT_STUB.search(t):
        return "generic"
    if all(not x or x in _GENERIC for x in (_norm(x) for x in _NAME_SEPARATORS.split(t))):
        return "generic"
    return None


def clean_name(text):
    """A page title as a site name: entities decoded, whitespace collapsed, and the
    generic segments of a separated title dropped ("Home - Centre 360" -> "Centre
    360", "Sign In | EC3" -> "EC3"), a repeated segment kept once. None when nothing
    usable is left. Never invents words: every word returned is in the title."""
    t = re.sub(r"\s+", " ", html.unescape(html.unescape(text or ""))).strip(" |-–—:>")
    if not t:
        return None
    parts = _NAME_SEPARATORS_KEEP.split(t)
    out, seen, sep = [], set(), ""
    for i, seg in enumerate(parts):
        if i % 2:                      # a separator: keep the one before the next kept segment
            sep = sep or seg
            continue
        seg = seg.strip(" |-–—:>")
        n = _norm(seg)
        if not n or n in _GENERIC or n in seen or n.startswith("powered by "):
            continue
        seen.add(n)
        out.append((sep if out else "") + seg)
        sep = ""
    name = "".join(out)
    return name or None


# Order within a source: what the page calls itself, then what it says its site is.
_SIGNAL_ORDER = ("title", "og_site_name", "application_name", "h1")
# An archived name older than this is not offered as the site's name today.
ARCHIVE_MAX_YEARS = 5
NAME_SOURCES = ("curated", "page", "browser", "archive")
# The provenance mark a name carries (x-db.provenance-mark tier). A name from the
# site's own page or a real browser's visit to it is the site's own: no mark.
NAME_SOURCE_TIER = {"curated": "reviewed", "archive": "derived"}


def _first_usable(sig, order=_SIGNAL_ORDER):
    for k in order:
        n = clean_name(sig.get(k))
        if n and title_kind(n) is None and title_kind(sig.get(k)) is None and len(n) <= 120:
            return n, k
    return None, None


def site_name(host, curated=None, scanned=None):
    """{name, source, field, captured, url} for one export app row, or a dict with
    name None (render the host name). The chain, first hit wins:

        curated   api/seed/web_estate_site_names.csv, a reviewed list for the hosts
                  whose own pages never name them usably (provenance: Reviewed)
        page      the scan's own capture, 2xx only: <title>, og:site_name,
                  application-name, the first <h1>
        browser   the <title> a real browser got when the scanner was refused
        archive   the Internet Archive's latest capture, at most ARCHIVE_MAX_YEARS
                  before the scan (provenance: marked, with the capture date)

    `scanned` is the scan's date (YYYY-MM-DD...), for the archive's age limit."""
    hostname = host.get("host")
    if curated and curated.get(hostname):
        return {"name": curated[hostname], "source": "curated", "field": None,
                "captured": None, "url": None}
    sig = dict((host.get("name_signals") or {}).get("scan") or {})
    if str(host.get("http_status") or "").startswith("2"):
        sig["title"] = host.get("title")
    name, field = _first_usable(sig)
    if name:
        return {"name": name, "source": "page", "field": field, "captured": None, "url": None}
    br = (host.get("name_signals") or {}).get("browser") or {}
    name, field = _first_usable({"title": br.get("title")})
    if name:
        return {"name": name, "source": "browser", "field": field,
                "captured": br.get("captured"), "url": None}
    ar = (host.get("name_signals") or {}).get("archive") or {}
    cap = ar.get("captured") or ""
    floor = None
    if scanned and re.match(r"^\d{4}", str(scanned)):
        y = int(str(scanned)[:4]) - ARCHIVE_MAX_YEARS
        floor = f"{y}{str(scanned)[4:10]}"
    if ar.get("found") and cap and (floor is None or cap >= floor):
        name, field = _first_usable(ar)
        if name:
            url = ar.get("replay") or ""
            return {"name": name, "source": "archive", "field": field, "captured": cap,
                    "url": url if url.startswith("https://web.archive.org/web/") else None}
    return {"name": None, "source": None, "field": None, "captured": None, "url": None}


def load_curated_names(path):
    """{host: name} from the reviewed seed. Every row needs a host, a name and a
    `why`; a row whose name the classifier rejects is an error, not a skip."""
    import csv
    out = {}
    with open(path, newline="") as f:
        for i, r in enumerate(csv.DictReader(f), start=2):
            host, name, why = (r.get("host") or "").strip().lower(), (r.get("name") or "").strip(), (r.get("why") or "").strip()
            if not host or not name or not why:
                raise ValueError(f"{path}:{i}: host, name and why are all required")
            if title_kind(name) is not None:
                raise ValueError(f"{path}:{i}: {name!r} is not a usable name ({title_kind(name)})")
            if host in out:
                raise ValueError(f"{path}:{i}: {host} appears twice")
            out[host] = name
    return out


def split(export, security_txt=None):
    """(hosts, components, security) from an inventory export.

    `security_txt` is nyc-web-inventory's evidence/security_txt.json, optional.
    Public rows carry no security field; every security field lands in
    `security`, one row per host.
    """
    sectxt = {}
    if security_txt:
        sectxt = {r["host"]: bool(r.get("has_security_txt")) for r in security_txt.get("rows", [])}

    hosts, security = [], {}
    for a in export.get("apps", []):
        hosts.append({k: a.get(k) for k in PUBLIC_HOST_FIELDS})
        security[a["host"]] = {
            "host": a["host"],
            **{k: a.get(k) for k in SECURITY_HOST_FIELDS},
            "has_security_txt": sectxt.get(a["host"]),
            "header_details": [],
            "versions": [],
        }

    components = []
    for c in export.get("components", []):
        row = {k: c.get(k) for k in PUBLIC_COMPONENT_FIELDS}
        sec = security.get(c.get("host"))
        if c.get("evidence") == "header":
            # the raw Server / X-Powered-By value, e.g. `Microsoft-IIS/10.0`
            if sec is not None and c.get("detail"):
                sec["header_details"].append(f"{c.get('component')}: {c['detail']}")
            row["detail"] = None
        if c.get("version") and sec is not None:
            sec["versions"].append(f"{c.get('component')} {c['version']}")
        components.append(row)

    return hosts, components, list(security.values())


def assert_public(hosts, components):
    """Raise if a security field would reach a public table."""
    bad = sorted({k for h in hosts for k in h if k in SECURITY_HOST_FIELDS})
    bad += ["component.version"] if any("version" in c for c in components) else []
    bad += ["header detail"] if any(c.get("evidence") == "header" and c.get("detail")
                                    for c in components) else []
    if bad:
        raise ValueError(f"security fields in a public web-estate table: {bad}")


def attribute(hosts, orgs, alias=None):
    """Set org_id / org_via on each host. `orgs` is {id: (name, display, alternate)}
    for LIVE orgs only. Returns a Counter of how each host was attributed."""
    by_name = {}
    for oid, names in orgs.items():
        for n in names:
            if n:
                by_name.setdefault(n.strip().lower(), set()).add(oid)
    how = Counter()
    for h in hosts:
        oid, via = None, None
        cand = org_id_for_code(h.get("agency_code"))
        if cand is not None:
            if cand in orgs:
                oid, via = cand, "code"
            else:
                via = f"code {h.get('agency_code')} -> {cand} is not a live org"
        if oid is None:
            name = clean_agency_name(h.get("agency"))
            if not name:
                via = via or "no agency name"
            else:
                exact = by_name.get(name.lower(), set())
                if len(exact) == 1:
                    oid, via = next(iter(exact)), "name"
                elif name_is_truncated(h.get("agency")) or len(name) >= 40:
                    pre = {i for n, ids in by_name.items() if n.startswith(name.lower()) for i in ids}
                    if len(pre) == 1:
                        oid, via = next(iter(pre)), "prefix"
                if oid is None and alias is not None:
                    a = alias(name)
                    if a in orgs:
                        oid, via = a, "alias"
                if oid is None:
                    via = f"name unresolved: {name}"
        h["org_id"], h["org_via"] = oid, via
        if oid:
            how[f"by {via}"] += 1
        elif not clean_agency_name(h.get("agency")):
            how["unresolved: no name"] += 1
        else:
            how["unresolved: name"] += 1
    return how
