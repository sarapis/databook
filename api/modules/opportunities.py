"""Opportunities: ONE read model over the renewal queue and the upcoming technology
solicitations (owner, 2026-10-21; docs/OPPORTUNITIES-PLAN.md §4.1, §5 step 2, §6).

An ENTRY is one procurement event: a contract up for renewal, or an upcoming
technology solicitation. This module is the one owner of what an entry carries and
how the list is filtered, ranked and rated; `/oce/opportunities` (routers/
opportunities.py), its MCP tool and the public page (step 3) all read it.

WHERE EACH PART COMES FROM (never re-derived here)
- RENEWALS: the Renewal Review Queue's own rows (`/oce/digital-reform/all` →
  `expiring`), with every filter at its default — so the list counts what the queue
  counts. Its money, `amount_kind`, flags, purchase class, vendor id (vendorids) and
  renewal-pending mark (licensewindow) are the queue's.
- UPCOMING: `/oce/digital-reform/solicitations` (modules/solicitationscope owns
  "upcoming", "technology" and one row per EPIN).
- AGENCY: modules/agencyalias.identities (org id + the label its page titles itself).
- METHOD: modules/procmethod.route.
- PRODUCT LINE + PUBLISHER: the licence product through `license_family`
  (`family` = the publisher, `product_line` = the line; modules/publishers). A product
  that resolves to no row is `unknown` and says so; one that resolves only to a
  publisher with several lines is `publisher_only` (ruling 5: the line is unknown).
- OPEN-SOURCE CANDIDATES and the AI-CODING ASSESSMENT: at the entry's ASSESSMENT UNIT
  (owner ruling 5), read through modules/assessmentunit's two readers,
  `candidates_for` and `ai_coding_for`, once per distinct `oss_key` (the product
  line and publisher the entry resolved to). An entry that resolves only to a
  publisher with several lines gets neither, and says the line is unknown.
- THE LINK (an upcoming solicitation → the renewal contract it likely replaces):
  STORED in `opportunity_link` by build_opportunity_links.py, never computed per
  request (test_opportunities.py). A link is SHOWN only at or above LINK_THRESHOLD
  (measured, see below) or when a reviewer accepted it.

MONEY (CLAUDE.md money rules)
- A renewal's `value` is the queue's: committed money for an ordinary contract; for
  a master agreement it is a REGISTERED AMOUNT, labelled `registered`, and it never
  enters a committed figure or the rating's size points.
- PASSPort publishes no estimate for a solicitation (the table has no amount column,
  2026-10-21), so an upcoming entry's own value is None — never borrowed silently.
  The rating may use the committed value of the contract it is SHOWN to replace,
  labelled `linked_contract`.

THE RATING (§6.1; owner, 2026-10-21; marked Calculated): a fixed 1-10 rating, the same
  bands every day (never a percentile), so a 7 means the same thing next month.
  Opportunity strength, up to 7 points:
    open source, up to 3.5: the best candidate — reviewed strong 3.5, partial 2.1,
    adjacent 1.05 (RATING_PART_MAX × OSS_WEIGHT);
    AI coding, up to 3.5: the unit's assessment (step 5) — strong 3.5, possible 1.75, no 0
    (RATING_PART_MAX × AI_CODING_WEIGHT);
    anything still AI-suggested (not reviewed) counts 90% (AUTO_FACTOR); reviewed counts in full.
  Size, up to 3 points, from COMMITTED money only (a renewal's committed value, or the
    committed value of the contract a solicitation is SHOWN to replace): SIZE_BANDS.
    A master agreement's registered amount is not committed money: 0 size points.
  rating = round(strength + size) (half up), clamped to 1-10; an entry with NO
    opportunity (strength 0) has no rating (None: shown "—", sorted last).
  Every part, its band and why are returned in `rating_breakdown`.

Dependency-free on purpose (stdlib only), so tests load it by path.
"""
from __future__ import annotations

import datetime as _dt
import re

RULE_VERSION = "2026-10-21.3"

# ⚠ MEASURED, not chosen (build_opportunity_links.py --dry-run on prod, 2026-10-21;
# the PR's hand-check of 20): every link at or above this confidence was the contract
# the solicitation replaces; below it, precision fell (see LINK_RULES).
LINK_THRESHOLD = 0.75
# How many candidate contracts the job keeps per solicitation (the best is the one shown).
LINK_KEEP = 3

# §6.1, the owner's "sweet spot": decision 6 to 12 months away, highest rating first.
PLANNING_WINDOW_MONTHS = (6, 12)
DAYS_PER_MONTH = 30.4375

KINDS = ("renewal", "upcoming")
# `workspace`: the Workspace's Opportunities queue (plan §4.4, step 6): the planning window
# first, soonest decision first inside it, then every other entry soonest first.
# `value`: committed money first, largest first; then master agreements' REGISTERED amounts,
# largest first (owner, 2026-10-21: a registered amount is not money committed, so it never
# ranks among committed figures — before this the top two were registered amounts); then a
# solicitation, which has no published estimate.
SORTS = ("soonest", "value", "score", "workspace")
_VALUE_TIER = {"committed": 0, "registered": 1}   # None (no figure) -> 2: last
# WHEN the decision falls (owner, 2026-10-21): `ahead` = a decision date today or later
# (the public list's default); `overdue` = the decision is already due with no date ahead
# (a renewal pending, a planned solicitation whose date passed, any date in the past);
# `planning_window` = decision 6 to 12 months away (a filter now, no longer a view).
# "" = every entry, whatever its date (the api's default, so the Workspace and MCP keep theirs).
WHENS = ("ahead", "overdue", "planning_window")

# Open-source strength per candidate confidence (a reviewed candidate's weight).
OSS_WEIGHT = {"strong": 1.0, "partial": 0.6, "adjacent": 0.3}
# An AI-suggested (unreviewed, tier 'auto') candidate counts this fraction of it.
# ⚠ 0.9, not 0.5 (owner, 2026-10-21: "spread it a bit more so our current high is an 8").
# Measured on prod's 1,278 entries: 0.5 tops out at 6, 0.85 at 7 (7.475 points), 0.9 at 8
# (7.65); moving points from strength to size (3/3/4) at 0.75 still tops out at 7 (7.25),
# because today's best entries are small contracts. Must stay < 1: reviewed counts more.
AUTO_FACTOR = 0.9
# AI-coding strength per verdict (a reviewed assessment's weight; the classifier's counts
# AUTO_FACTOR of it). docs/OPPORTUNITIES-PLAN.md ruling 2, step 5.
AI_CODING_WEIGHT = {"strong": 1.0, "possible": 0.5, "no": 0.0}
# The candidate tiers the list shows: reviewed ('curated') and the automatic catalogue
# match ('auto', marked AI). A person's 'suggested' row is NEVER read (moderation).
CANDIDATE_TIERS = ("curated", "auto")

# ── the 1-10 rating (owner, 2026-10-21): FIXED bands, never a percentile ──────
# Each strength part's maximum (a reviewed strong candidate / a reviewed strong verdict);
# the two together are the 7 strength points.
RATING_PART_MAX = 3.5
# Size points from COMMITTED money: (lower bound in dollars, points, the band's words),
# highest first; under the last bound is 0 points. ⚠ test_opportunities.py pins each edge.
SIZE_BANDS = ((10_000_000, 3, "$10M or more"), (1_000_000, 2, "$1M to $10M"),
              (100_000, 1, "$100K to $1M"))
SIZE_MAX = 3
RATING_MIN, RATING_MAX = 1, 10
# The value bases that are committed money (a solicitation's is the linked contract's).
COMMITTED_BASES = ("committed", "linked_contract")

LINK_DDL = """
CREATE TABLE IF NOT EXISTS opportunity_link (
    epin          text NOT NULL,           -- the upcoming solicitation
    contract_id   text NOT NULL DEFAULT '', -- the renewal contract it likely replaces ('' = a reviewed "new purchase")
    rank          integer NOT NULL,         -- 1 = the best candidate for this solicitation
    confidence    numeric NOT NULL,         -- 0..1 (LINK_RULES); 1 for a reviewed link
    matched_on    jsonb NOT NULL,           -- the evidence: agency, product line / publisher, title words, vendor
    reviewed      boolean NOT NULL DEFAULT false,  -- a reviewer accepted it (annotation_overlay current_contract)
    rule_version  text NOT NULL,
    computed_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (epin, contract_id)
)
"""
LINK_INDEX_DDL = "CREATE INDEX IF NOT EXISTS idx_opportunity_link_contract ON opportunity_link (contract_id)"

LINK_COLUMNS = ("epin", "contract_id", "rank", "confidence", "matched_on", "reviewed", "rule_version")

# The evidence a link can rest on, and what each is worth alone. Combined as a
# noisy-or (1 - Π(1 - p)): two independent kinds of evidence beat either one.
#
# Measured on prod 2026-10-21 (46 solicitations, 1,229 renewals; the PR's hand-check):
#   product line (+ any words)   5 of 5 right  -> 0.90-0.96
#   three or more title words    3 of 3 right  -> 0.75 (the threshold)
#   two title words              1 of 3 right  -> 0.55
#   one title word               2 of 13 right -> 0.35
#   a word of the vendor's NAME  0 of 5 right ("technology", "security", "video"): REMOVED.
LINK_RULES = {
    "product_line": 0.9,     # the same licence product line (license_family.product_line)
    "publisher": 0.7,        # the same publisher, the line differs or is unknown
    "title_words_1": 0.35,   # one distinctive word of the solicitation's name in the contract title
    "title_words_2": 0.55,
    "title_words_3": 0.75,   # three or more: the same title, near enough
}
# ⚠ Agency is a REQUIREMENT, not evidence: a solicitation replaces a contract at its
# own agency (the brief's rule, modules/solicitationbriefs). Same organisation =
# the same agencyalias identity group, so two spellings of one agency still match.


# ── dates ─────────────────────────────────────────────────────────────────────

def _iso_from_mdy(v):
    """MM/DD/YYYY (the contracts' text dates) -> ISO, or None."""
    m = re.match(r"^\s*(\d{1,2})/(\d{1,2})/(\d{4})", str(v or ""))
    return f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}" if m else None


def months_until(iso, today: _dt.date):
    """Months from `today` to an ISO date (negative when past); None when unknown."""
    if not iso:
        return None
    try:
        d = _dt.date.fromisoformat(str(iso)[:10])
    except ValueError:
        return None
    return round((d - today).days / DAYS_PER_MONTH, 1)


# ── product line and publisher ─────────────────────────────────────────────────

def norm(s):
    """licenseclass.norm / build_license_families.norm, byte for byte (product_norm keys on it)."""
    return re.sub(r"\s+", " ", re.sub(r"[^A-Za-z0-9]+", " ", s or "")).strip().upper()


def family_index(rows) -> dict:
    """license_family rows -> the lookups `resolve_product` needs."""
    by_raw, by_norm, by_line, lines_of = {}, {}, {}, {}
    for r in rows or []:
        if r.get("is_generic"):
            continue
        rec = {"publisher": r.get("family") or "", "product_line": r.get("product_line") or "",
               "slug": r.get("slug") or ""}
        if not rec["publisher"]:
            continue
        by_raw.setdefault(r.get("product_raw") or "", rec)
        by_norm.setdefault(r.get("product_norm") or norm(r.get("product_raw")), rec)
        if rec["product_line"]:
            by_line.setdefault(norm(rec["product_line"]), rec)
        lines_of.setdefault(norm(rec["publisher"]), {"rec": rec, "lines": set()})["lines"].add(rec["product_line"])
    return {"raw": by_raw, "norm": by_norm, "line": by_line, "publisher": lines_of}


def resolve_product(product, idx: dict) -> dict:
    """A licence product name -> {product_line, publisher, slug, status, basis}.

    status: `line` (the line is known), `publisher_only` (only the publisher: ruling 5,
    the line is unknown and the entry says so), `unknown` (named a product no family
    row knows), `none` (no licence product at all)."""
    p = (product or "").strip()
    if not p:
        return {"product": "", "product_line": None, "publisher": None, "slug": None,
                "status": "none", "basis": None}
    for basis, hit in (("product", idx["raw"].get(p)), ("product_norm", idx["norm"].get(norm(p))),
                       ("line_name", idx["line"].get(norm(p)))):
        if hit:
            return {"product": p, "product_line": hit["product_line"] or None, "publisher": hit["publisher"],
                    "slug": hit["slug"] or None, "status": "line" if hit["product_line"] else "publisher_only",
                    "basis": basis}
    pub = idx["publisher"].get(norm(p))
    if pub:
        lines = [x for x in pub["lines"] if x]
        one = lines[0] if len(lines) == 1 else None      # a publisher with one line: the line IS known
        return {"product": p, "product_line": one, "publisher": pub["rec"]["publisher"],
                "slug": pub["rec"]["slug"] or None, "status": "line" if one else "publisher_only",
                "basis": "publisher_name"}
    return {"product": p, "product_line": None, "publisher": None, "slug": None,
            "status": "unknown", "basis": None}


# ── open-source candidates and the AI-coding assessment (at their unit) ──────

def oss_key(product_line, publisher):
    """The key an entry's assessments are read under: (product line, publisher), the
    arguments of assessmentunit.candidates_for / ai_coding_for (owner ruling 5: the line
    when the publisher has several, else the publisher; that module decides which).
    None when the entry names no publisher and no line."""
    if not (product_line or publisher):
        return None
    return (product_line or "", publisher or "")


def shape_candidates(rows) -> list:
    """candidates_for's rows -> the entry's candidates: open-source kinds only, one per
    project, reviewed first, strongest first."""
    v = []
    for r in rows or []:
        if not str(r.get("candidate_kind") or "").startswith("oss-") or r.get("confidence") == "none" \
                or not r.get("candidate"):
            continue
        v.append({
            "candidate": r.get("candidate") or "", "kind": r.get("candidate_kind") or "",
            "confidence": r.get("confidence") or "", "licence": r.get("licence") or "",
            "url": r.get("url") or "", "why": r.get("why") or "",
            # Reviewed = a person decided it; AI = the automatic catalogue match proposed it.
            "provenance": "reviewed" if r.get("tier") == "curated" else "ai"})
    v.sort(key=lambda c: (c["provenance"] != "reviewed", -OSS_WEIGHT.get(c["confidence"], 0), c["candidate"]))
    # One candidate once: the reviewed row stands for an AI row of the same project
    # (Figma: Penpot was both, 2026-10-21).
    seen, keep = set(), []
    for c in v:
        if c["candidate"].lower() not in seen:
            seen.add(c["candidate"].lower())
            keep.append(c)
    return keep


def candidate_index(rows) -> dict:
    """Rows keyed by `family` -> {family: shaped candidates} (tests and fixtures)."""
    by = {}
    for r in rows or []:
        by.setdefault(r.get("family") or "", []).append(r)
    return {k: shape_candidates(v) for k, v in by.items()}


def shape_ai_coding(found: dict):
    """ai_coding_for's result -> the entry's AI-coding assessment (None when the unit has
    none). `provenance` is DATA from the row's tier: 'curated' -> reviewed, else ai."""
    a = (found or {}).get("assessment")
    if not a:
        return None
    return {"verdict": a.get("verdict") or "no", "kind": a.get("kind") or "",
            "oss_base": a.get("oss_base") or "", "scope_notes": a.get("scope_notes") or "",
            "evidence": a.get("evidence") or "", "tier": a.get("tier") or "ai",
            "model": a.get("model") or "", "assessed_at": str(a.get("assessed_at") or "")[:10],
            "product_line": found.get("product_line") or "", "unit": found.get("unit"),
            "provenance": "reviewed" if a.get("tier") == "curated" else "ai"}


def ai_coding_strength(ac):
    if not ac:
        return None
    w = AI_CODING_WEIGHT.get(ac.get("verdict"), 0.0)
    return round(w * (1.0 if ac.get("provenance") == "reviewed" else AUTO_FACTOR), 3)


def oss_strength(cands) -> float:
    best = 0.0
    for c in cands or []:
        w = OSS_WEIGHT.get(c.get("confidence"), 0.0) * (1.0 if c.get("provenance") == "reviewed" else AUTO_FACTOR)
        best = max(best, w)
    return round(best, 3)


# ── the rating ────────────────────────────────────────────────────────────────

def is_ai_coding_opportunity(ac) -> bool:
    """The filter "AI-coding opportunity": a strong or possible verdict (AI or Reviewed)."""
    return bool(ac) and ac.get("verdict") in ("strong", "possible")


def customise_case(ac, cands):
    """The "customise an open-source alternative with AI coding" case (ruling 2), when the
    assessment says so: the base it names, else the unit's best REVIEWED candidate.
    None when it does not apply."""
    if not is_ai_coding_opportunity(ac) or ac.get("kind") != "customise-open-source":
        return None
    base = ac.get("oss_base") or next((c["candidate"] for c in cands or [] if c["provenance"] == "reviewed"), "")
    return {"base": base, "provenance": ac.get("provenance"),
            "base_source": "assessment" if ac.get("oss_base") else ("reviewed candidate" if base else None)}


def best_candidate(cands):
    """The candidate the open-source points are taken from (the highest weight), or None."""
    best, top = None, 0.0
    for c in cands or []:
        w = OSS_WEIGHT.get(c.get("confidence"), 0.0) * (1.0 if c.get("provenance") == "reviewed" else AUTO_FACTOR)
        if w > top:
            best, top = c, w
    return best


def size_points(value, value_basis) -> dict:
    """{points, band, why}: the size part, from committed money only (SIZE_BANDS)."""
    if value_basis == "registered":
        return {"points": 0, "band": None,
                "why": "a master agreement's registered amount is not committed money: no size points"}
    if value is None or value_basis not in COMMITTED_BASES:
        return {"points": 0, "band": None, "why": "no committed value on record: no size points"}
    whose = "the committed value of the contract it likely replaces" if value_basis == "linked_contract" \
        else "committed value"
    for lo, pts, band in SIZE_BANDS:
        if value >= lo:
            return {"points": pts, "band": band, "why": f"{whose}, {band}"}
    return {"points": 0, "band": "under $100K", "why": f"{whose}, under $100K"}


def _auto_words() -> str:
    return f"counts {round(AUTO_FACTOR * 100)}%"


def _round_half_up(x: float) -> int:
    return int(x + 0.5)    # never Python's round() (to even): 6.5 rates 7, not 6


def rating(cands, ac, value, value_basis) -> dict:
    """{rating, rating_breakdown, provenance}: the fixed 1-10 rating (module docstring).
    No opportunity (strength 0) -> rating None, never a 1 dressed as a measurement."""
    best = best_candidate(cands)
    oss_pts = round(RATING_PART_MAX * oss_strength(cands), 3)
    if best is None:
        oss_why = "no open-source candidate on record"
    else:
        oss_why = f"{best.get('candidate')}: {best.get('confidence')}, " + (
            "reviewed" if best.get("provenance") == "reviewed" else f"AI-suggested, not reviewed ({_auto_words()})")
    acs = ai_coding_strength(ac)
    ai_pts = round(RATING_PART_MAX * (acs or 0.0), 3)
    if not ac:
        ai_why = "not yet assessed"
    else:
        ai_why = f"{ac.get('verdict')}, " + ("reviewed" if ac.get("provenance") == "reviewed"
                                             else f"AI, not reviewed ({_auto_words()})")
    size = size_points(value, value_basis)
    strength = round(oss_pts + ai_pts, 3)
    total = round(strength + size["points"], 3)
    r = None if strength <= 0 else max(RATING_MIN, min(RATING_MAX, _round_half_up(total)))
    return {"rating": r, "provenance": "calculated",
            "rating_breakdown": {
                # `provenance` of the value a part rests on (DATA: the page marks it AI or
                # Reviewed from here); None when the part rests on nothing.
                "open_source": {"points": oss_pts, "max": RATING_PART_MAX, "why": oss_why,
                                "provenance": best.get("provenance") if best else None},
                "ai_coding": {"points": ai_pts, "max": RATING_PART_MAX, "why": ai_why,
                              "provenance": ac.get("provenance") if ac else None},
                "size": {**size, "max": SIZE_MAX, "value": value, "value_basis": value_basis},
                "strength_points": strength, "total_points": total,
                "why_none": None if r is not None else
                "no open-source candidate or AI-coding opportunity is on record for this product"}}


def committed_value(e) -> float:
    """The committed money a rating's size part reads (0 when none): a tie-break."""
    sz = (e.get("rating_breakdown") or {}).get("size") or {}
    return float(sz.get("value") or 0) if sz.get("value_basis") in COMMITTED_BASES else 0.0


# ── the link (the JOB's rule; build_opportunity_links.py) ─────────────────────

_FILLER = re.compile(r"^(?:fy\d{2,4}|\d+|[a-z]{1,2}\d+)$")


def link_tokens(name: str, name_tokens) -> list:
    """The solicitation's distinctive words (solicitationbriefs.name_tokens), minus
    fiscal-year and number tokens ("fy27"), which every renewal title shares."""
    return [t for t in name_tokens(name or "") if not _FILLER.match(t)]


def _has_word(word: str, text: str) -> bool:
    return bool(re.search(rf"\b{re.escape(word)}\b", (text or "").lower()))


def link_confidence(evidence: dict) -> float:
    ps = []
    if evidence.get("product_line"):
        ps.append(LINK_RULES["product_line"])
    elif evidence.get("publisher"):
        ps.append(LINK_RULES["publisher"])
    n = len(evidence.get("title_words") or [])
    if n:
        ps.append(LINK_RULES["title_words_" + str(min(n, 3))])
    miss = 1.0
    for p in ps:
        miss *= (1.0 - p)
    return round(1.0 - miss, 3)


def link_candidates(sol: dict, renewals, tokens) -> list:
    """The renewal contracts one solicitation may replace, best first, each with its
    evidence. `sol` and every renewal carry `agency_group`, `product_line`,
    `publisher`; renewals also `contract_id`, `contract_title`."""
    out = []
    for r in renewals:
        if not sol.get("agency_group") or r.get("agency_group") != sol["agency_group"]:
            continue
        ev = {"agency": sol.get("agency_label")}
        if sol.get("product_line") and r.get("product_line") and sol["product_line"] == r["product_line"]:
            ev["product_line"] = sol["product_line"]
        elif sol.get("publisher") and r.get("publisher") and sol["publisher"] == r["publisher"]:
            ev["publisher"] = sol["publisher"]
        words = [t for t in tokens if _has_word(t, r.get("contract_title"))]
        if words:
            ev["title_words"] = words
        if len(ev) == 1:
            continue                                    # the agency alone is no evidence
        out.append({"contract_id": r["contract_id"], "confidence": link_confidence(ev), "matched_on": ev})
    out.sort(key=lambda c: (-c["confidence"], c["contract_id"]))
    return out[:LINK_KEEP]


def shown_link(link: dict) -> bool:
    """A stored link is SHOWN when a reviewer accepted it or it meets the threshold."""
    return bool(link) and bool(link.get("contract_id")) and (
        bool(link.get("reviewed")) or float(link.get("confidence") or 0) >= LINK_THRESHOLD)


# ── entries ──────────────────────────────────────────────────────────────────

def _agency(idents, name):
    i = (idents or {}).get((name or "").strip()) or {}
    return {"name": i.get("label") or (name or ""), "org_id": i.get("org_id"),
            "published_as": name or "", "group": i.get("group") or ("name:" + (name or ""))}


def _assessments(ctx, key):
    """(candidates, oss strength, oss block, ai_coding) for one entry's unit."""
    cands = ctx["candidates"].get(key, []) if key else []
    ac = ctx.get("ai_coding", {}).get(key) if key else None
    unit = ctx.get("units", {}).get(key) or {}
    block = {"candidates": cands, "has_candidate": bool(cands),
             "has_reviewed": any(c["provenance"] == "reviewed" for c in cands), "key": list(key) if key else None,
             # The unit the assessments were read at (ruling 5): 'line' | 'publisher' | None
             # (a publisher with several lines and no line known: the page says so).
             "unit": unit.get("unit"), "line_known": bool(unit.get("line_known"))}
    return cands, oss_strength(cands), block, ac


def renewal_entry(r: dict, ctx: dict, today: _dt.date) -> dict:
    prod = resolve_product(r.get("license_product"), ctx["families"]) if r.get("license_product") else \
        resolve_product("", ctx["families"])
    key = oss_key(prod["product_line"], prod["publisher"])
    cands, oss, oss_block, ac = _assessments(ctx, key)
    is_master = r.get("amount_kind") == "ceiling"
    value = r.get("value") if r.get("value_recorded", True) else None
    # A master's figure is a REGISTERED AMOUNT (CLAUDE.md): labelled so, never committed.
    basis = None if value is None else ("registered" if is_master else "committed")
    pending = bool(r.get("renewal_pending"))
    end_iso = _iso_from_mdy(r.get("end_date"))
    decision = None if pending else end_iso
    months = 0.0 if pending else months_until(decision, today)
    sc = rating(cands, ac, value, basis)
    return {
        "kind": "renewal", "id": r["contract_id"],
        "title": r.get("contract_title") or "",
        "agency": _agency(ctx["idents"], r.get("agency")),
        "vendor": {"name": r.get("vendor_name") or "", "id": r.get("vendor_id")},
        "value": {"amount": value, "kind": basis, "recorded": value is not None},
        "decision": {"date": decision, "months_away": months,
                     "basis": "renewal pending: in approval now" if pending else "contract end date",
                     "renewal_pending": pending, "pending_end_date": r.get("pending_end_date") if pending else None,
                     "end_date": end_iso},
        "method": procmethod_route(ctx, r.get("procurement_method")),
        "purchase_kind": r.get("purchase_class") or "",
        "function_category": r.get("function_category") or "",
        "is_license": bool(r.get("is_license")),
        "product": prod,
        "oss": oss_block,
        "ai_coding": ac,
        "customise": customise_case(ac, cands),
        "flags": r.get("flag_keys") or [],
        **sc,
    }


def upcoming_entry(s: dict, ctx: dict, today: _dt.date) -> dict:
    prod = resolve_product(s.get("license_product") if s.get("is_license") or s.get("license_product") else "",
                           ctx["families"])
    key = oss_key(prod["product_line"], prod["publisher"])
    cands, oss, oss_block, ac = _assessments(ctx, key)
    # Released: responses are due on the due date. Planned: PASSPort's planned due date
    # when it states one, else the planned release.
    if s.get("due_date"):
        decision, basis = s["due_date"], ("responses due" if s.get("status") == "Released" else "planned due date")
    else:
        decision, basis = s.get("release_date"), "planned release"
    months = months_until(decision, today)
    planned_date = None
    if s.get("status") != "Released" and months is not None and months < 0:
        # ⚠ A Planned solicitation whose planned dates have passed is still upcoming
        # (solicitationscope: released in the last 90 days); its date is only PASSPort's
        # stale plan, so it is NOT a decision date. Like a renewal pending, the decision
        # is now: months 0, no date, and the basis says why.
        planned_date, decision, months = decision, None, 0.0
        basis = "planned: PASSPort's planned date has passed, release pending"
    pclass = ctx.get("classify")(prod) if ctx.get("classify") else ""
    return {
        "kind": "upcoming", "id": s["epin"],
        "title": s.get("name") or "",
        "agency": _agency(ctx["idents"], s.get("agency")),
        "vendor": None,                    # not awarded: the current vendor is the linked contract's
        # ⚠ PASSPort publishes no estimate for a solicitation: unknown, never borrowed here.
        "value": {"amount": None, "kind": None, "recorded": False},
        "decision": {"date": decision, "months_away": months, "basis": basis,
                     "status": s.get("status"), "release_date": s.get("release_date"),
                     "due_date": s.get("due_date"), "passed_planned_date": planned_date},
        "method": procmethod_route(ctx, s.get("method")),
        "purchase_kind": pclass or "",
        "function_category": s.get("function_category") or "",
        "is_license": bool(s.get("is_license")),
        "product": prod,
        "oss": oss_block,
        "ai_coding": ac,
        "customise": customise_case(ac, cands),
        "flags": [],
        "_cands": cands,
    }


def procmethod_route(ctx, method):
    route = ctx.get("route")
    return route(method) if route else (method or "")


def build(renewals, solicitations, links, ctx: dict, today: _dt.date) -> list:
    """Every entry, with the stored links joined both ways. `links`: opportunity_link rows."""
    ren = [renewal_entry(r, ctx, today) for r in renewals or []]
    by_cid = {e["id"]: e for e in ren}
    up = [upcoming_entry(s, ctx, today) for s in solicitations or []]
    best = {}
    for l in sorted(links or [], key=lambda x: (x.get("rank") or 99)):
        if l.get("epin") not in best:
            best[l["epin"]] = l
    for e in up:
        l = best.get(e["id"])
        e["link"] = None
        e["link_reviewed_none"] = bool(l and l.get("reviewed") and not l.get("contract_id"))
        if l and shown_link(l):
            r = by_cid.get(l["contract_id"])
            base = {"contract_id": l["contract_id"], "confidence": float(l["confidence"]),
                    "matched_on": l.get("matched_on") or {}, "reviewed": bool(l.get("reviewed")),
                    # A reviewer may name a contract that is no longer in the renewal queue.
                    "in_renewal_queue": r is not None}
            if r is None:
                e["link"] = {**base, "title": None, "vendor": None, "value": None, "end_date": None}
            else:
                e["link"] = {**base, "title": r["title"], "vendor": r["vendor"], "value": r["value"],
                             "end_date": r["decision"]["end_date"]}
                r.setdefault("replaced_by", []).append(
                    {"epin": e["id"], "title": e["title"], "decision_date": e["decision"]["date"],
                     "confidence": float(l["confidence"]), "reviewed": bool(l.get("reviewed"))})
        lv = e["link"]["value"] if e["link"] else None
        if lv and lv.get("kind") == "committed":
            e.update(rating(e.pop("_cands"), e["ai_coding"], lv["amount"], "linked_contract"))
        else:
            e.update(rating(e.pop("_cands"), e["ai_coding"], None, None))
    for r in ren:
        r.setdefault("replaced_by", [])
    return ren + up


# ── filters and sorts ─────────────────────────────────────────────────────────

def _decision_year(e):
    """The year a renewal's contract ends (its end date even while a renewal is pending),
    or the year an upcoming solicitation's decision falls; None when unknown."""
    d = e["decision"].get("end_date") or e["decision"].get("date")
    try:
        return int(str(d)[:4]) if d else None
    except ValueError:
        return None


def in_planning_window(e) -> bool:
    """Decision 6 to 12 months away (§6.1): the one test the preset, the counts and the
    Workspace's order share."""
    m = e["decision"]["months_away"]
    lo, hi = PLANNING_WINDOW_MONTHS
    return m is not None and lo <= m <= hi


def is_overdue(e) -> bool:
    """The decision is already due and no date lies ahead: a renewal pending (in approval
    now), a planned solicitation whose planned date has passed (both "decision now, 0
    months, no date"), or any decision date in the past. Never in the public default."""
    d = e["decision"]
    m = d.get("months_away")
    if d.get("date"):
        return m is not None and m < 0
    return bool(d.get("renewal_pending") or d.get("passed_planned_date")) or (m is not None and m < 0)


def has_decision_ahead(e) -> bool:
    """A decision DATE today or later: the public list's default (owner, 2026-10-21)."""
    d = e["decision"]
    return bool(d.get("date")) and d.get("months_away") is not None and d["months_away"] >= 0


def _when_ok(e, when) -> bool:
    if when == "ahead":
        return has_decision_ahead(e)
    if when == "overdue":
        return is_overdue(e)
    if when == "planning_window":
        return in_planning_window(e)
    return True


def _months_key(e):
    d = e["decision"]
    m = d["months_away"]
    # The date breaks a tie inside one rounded tenth of a month (today before tomorrow);
    # an overdue entry orders by the date that passed, the longest overdue first.
    day = d.get("date") or d.get("passed_planned_date") or d.get("end_date") or ""
    return (m is None, m if m is not None else 0, str(day), e["kind"], e["id"])


def select(entries, kind="", agency="", org_id=0, purchase_kind="", has_oss=False, ai_coding=False,
           months_min=None, months_max=None, value_min=0.0, value_max=0.0,
           sort="soonest", preset="", flag="", year=0, product="", license_only=False, when="") -> tuple:
    """(rows, applied): the filtered, sorted entries. `when` (WHENS) filters on when the
    decision falls. `preset=planning_window` (the old first view, kept for links and the
    MCP tool) sets the decision window to PLANNING_WINDOW_MONTHS and sorts by rating (§6.1;
    the sort keeps its name `score` so shared links keep working).

    `flag`, `year`, `product` and `license_only` are the old Renewal Review Queue's filters
    (its `expiring_*` links are shared in email and printed on public pages), so a link to
    the old queue lands on the same contracts in the Workspace's Opportunities task (plan
    step 6): a review flag key, the year the contract ends, a product line or publisher,
    software licences only."""
    if preset == "planning_window":
        months_min, months_max = PLANNING_WINDOW_MONTHS
        sort = "score"
    sort = sort if sort in SORTS else "soonest"
    when = when if when in WHENS else ""
    ag = (agency or "").strip().upper()

    def keep(e):
        if kind in KINDS and e["kind"] != kind:
            return False
        if when and not _when_ok(e, when):
            return False
        if org_id and e["agency"]["org_id"] != org_id:
            return False
        if ag and ag not in (e["agency"]["name"].upper(), e["agency"]["published_as"].upper()):
            return False
        if purchase_kind and e["purchase_kind"] != purchase_kind:
            return False
        if has_oss and not e["oss"]["has_candidate"]:
            return False
        if ai_coding and not is_ai_coding_opportunity(e.get("ai_coding")):
            return False
        m = e["decision"]["months_away"]
        if months_min is not None and (m is None or m < months_min):
            return False
        if months_max is not None and (m is None or m > months_max):
            return False
        if flag and flag not in (e.get("flags") or []):
            return False
        if year and _decision_year(e) != year:
            return False
        if product and product not in ((e.get("product") or {}).get("product_line"),
                                       (e.get("product") or {}).get("publisher")):
            return False
        if license_only and not e.get("is_license"):
            return False
        v = e["value"]["amount"]
        if value_min and (v is None or v < value_min):
            return False
        if value_max and (v is None or v > value_max):
            return False
        return True

    rows = [e for e in entries if keep(e)]
    if sort == "workspace":
        rows.sort(key=lambda e: (not in_planning_window(e),) + _months_key(e))
    elif sort == "score":
        # The 1-10 rating, highest first; no rating last. Ties: the soonest decision, then
        # the larger committed value (owner, 2026-10-21).
        def by_rating(e):
            mk = _months_key(e)
            return (e["rating"] is None, -(e["rating"] or 0)) + mk[:3] + (-committed_value(e),) + mk[3:]
        rows.sort(key=by_rating)
    elif sort == "value":
        rows.sort(key=lambda e: (_VALUE_TIER.get(e["value"].get("kind"), 2), -(e["value"]["amount"] or 0),)
                  + _months_key(e))
    else:
        rows.sort(key=_months_key)
    return rows, {"kind": kind if kind in KINDS else "", "agency": agency, "org": org_id,
                  "purchase_kind": purchase_kind, "has_oss": bool(has_oss),
                  "ai_coding": bool(ai_coding), "months_min": months_min,
                  "months_max": months_max, "value_min": value_min, "value_max": value_max,
                  "sort": sort, "preset": preset if preset == "planning_window" else "",
                  "flag": flag, "year": year, "product": product, "license_only": bool(license_only),
                  "when": when}


# The filters a reader can take off one at a time, and the value each takes when it is off.
RELAXABLE = {"kind": "", "when": "", "agency": "", "org_id": 0, "purchase_kind": "", "has_oss": False,
             "ai_coding": False, "months_min": None, "months_max": None, "value_min": 0.0,
             "value_max": 0.0, "flag": "", "year": 0, "product": "", "license_only": False}


def relaxed(entries, params: dict) -> dict:
    """When a filter combination matches nothing: for each filter that is ON, how many
    entries match with that ONE filter taken off ({param: count}). The page says which
    filter excludes what ("no solicitation's decision falls in 6 to 12 months") from
    these counts, and links the combination without it. `preset` is folded into its
    window first, so the window is what a reader takes off."""
    p = dict(params)
    if p.pop("preset", "") == "planning_window":
        p["months_min"], p["months_max"] = PLANNING_WINDOW_MONTHS
    p.pop("sort", None)
    out = {}
    for k, off in RELAXABLE.items():
        if k in p and p[k] not in (off, None, "", 0, False):
            out[k] = len(select(entries, **{**p, k: off})[0])
    return out


def counts(entries) -> dict:
    out = {"total": len(entries)}
    for k in KINDS:
        out[k] = sum(1 for e in entries if e["kind"] == k)
    out["linked"] = sum(1 for e in entries if e["kind"] == "upcoming" and e.get("link"))
    out["with_product_line"] = sum(1 for e in entries if e["product"]["status"] == "line")
    out["publisher_only"] = sum(1 for e in entries if e["product"]["status"] == "publisher_only")
    out["with_oss_candidate"] = sum(1 for e in entries if e["oss"]["has_candidate"])
    out["with_ai_coding"] = sum(1 for e in entries if is_ai_coding_opportunity(e.get("ai_coding")))
    out["planning_window"] = sum(1 for e in entries if in_planning_window(e))
    # The owner's split (2026-10-21): a decision ahead (the public default) and overdue.
    # `undated` is neither (no decision date and nothing due), so the three add to the total.
    out["decision_ahead"] = sum(1 for e in entries if has_decision_ahead(e))
    out["overdue"] = sum(1 for e in entries if is_overdue(e))
    out["undated"] = out["total"] - out["decision_ahead"] - out["overdue"]
    return out


# ── one entry's contributions (the public page; modules/annotate stores them) ──

# Context on an entry is shown labelled by the ROLE its author wrote as, never by name
# (owner §6.3, the Procurement Integrity pattern #881). No agency takes part officially
# (owner), so the agency role reads "agency staff (unofficial)" and the page never
# presents context as an agency's position.
ROLE_LABELS = {"vendor": "vendor", "agency": "agency staff (unofficial)",
               "researcher": "researcher", "other": "someone else"}

CORRECTION_LABELS = {"current_contract": "The contract this solicitation replaces",
                     "successor": "The contract that replaced this one",
                     "category": "What this buys"}


def target_id(kind: str, eid: str) -> str:
    """annotation target id of an entry (target_kind 'opportunity')."""
    return f"{kind}:{eid}"


def credited(item: dict) -> dict:
    """The public fields of an accepted contribution: credit (per the person's
    public-credit setting, resolved by annotate.credits), dates, source. A trusted
    contributor's unchecked one is `published`, never `reviewed`."""
    return {"credit": item.get("credit") or "a Databook User", "provenance": "volunteer",
            "trusted": bool(item.get("trusted")), "published_at": item.get("published_at"),
            "reviewed_at": item.get("reviewed_at"), "source_url": item.get("source_url") or ""}


def evidence_items(own: dict) -> list:
    """Accepted sourced notes on the contract or solicitation: the evidence people saved."""
    return [{**credited(n), "body": n.get("body") or ""} for n in (own or {}).get("notes") or []]


def correction_text(field: str, value) -> str:
    v = value or {}
    if field in ("current_contract", "successor"):
        if v.get("new_purchase"):
            return "None: a new purchase"
        return v.get("contract_id") or ""
    if field == "category":
        if v.get("tech_relevant") is False:
            return "Not a technology purchase"
        return v.get("function_category") or ""
    return ""


def correction_items(own: dict) -> list:
    out = []
    for field, label in CORRECTION_LABELS.items():
        item = (own or {}).get(field)
        if item:
            out.append({**credited(item), "field": field, "label": label,
                        "value": correction_text(field, item.get("value")),
                        "contract_id": (item.get("value") or {}).get("contract_id")})
    return out


def context_item(note: dict) -> dict:
    """Accepted context: its role label, words, source and dates. NO name, no credit."""
    role = ((note.get("value") or {}).get("role") or "other")
    return {"role": role, "role_label": ROLE_LABELS.get(role, ROLE_LABELS["other"]),
            "body": note.get("body") or "", "source_url": note.get("source_url") or "",
            "published_at": note.get("published_at"), "reviewed_at": note.get("reviewed_at")}


# ── a reviewer's accepted "current contract" (step 4): into the stored link at once ──

async def store_reviewed_link(conn, epin: str, contract_id) -> bool:
    """A reviewer ACCEPTED (or a trusted contributor published) the contract an upcoming
    solicitation replaces (annotate.decide, field current_contract): it replaces the
    automatic candidates for that solicitation in `opportunity_link` NOW, as the daily
    job (build_opportunity_links.reviewed_links) would on its next run: rank 1,
    confidence 1, reviewed. `contract_id` None = "a new purchase" (stored as '').
    Returns False when the table does not exist yet (the job creates it)."""
    if not await conn.fetchval("SELECT to_regclass('public.opportunity_link') IS NOT NULL"):
        return False
    import json as _json
    await conn.execute("DELETE FROM opportunity_link WHERE epin = $1", epin)
    await conn.execute(
        "INSERT INTO opportunity_link (epin, contract_id, rank, confidence, matched_on, reviewed, rule_version) "
        "VALUES ($1, $2, 1, 1, $3::jsonb, true, $4)",
        epin, contract_id or "",
        _json.dumps({"reviewed": "accepted correction" if contract_id else "a new purchase"}), RULE_VERSION)
    return True


async def drop_reviewed_link(conn, epin: str) -> bool:
    """A reviewed link was overturned: remove it; the daily job restores the automatic
    candidates (which are never shown below the threshold meanwhile)."""
    if not await conn.fetchval("SELECT to_regclass('public.opportunity_link') IS NOT NULL"):
        return False
    await conn.execute("DELETE FROM opportunity_link WHERE epin = $1 AND reviewed", epin)
    return True
