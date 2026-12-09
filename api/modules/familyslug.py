"""Where an old product-family URL went (2026-10-05).

A family's slug comes from its name (build_license_families.slugify). When a
curated rule folds one spelling into another family, the folded spelling's own
slug stops resolving: /sites/digital-services/products/keefe-group-commissary-software
was live for about a month, then 404'd once "Keefe Group Commissary Software" merged
into "Keefe Commissary Software". The spelling still sits on its rows, so the old
slug can be followed to the family that now holds it.
"""
from __future__ import annotations

import re


def slugify(name: str) -> str:
    """Same rule as build_license_families.slugify — test_family_slug.py pins it."""
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return s or "unnamed"


def moved_to(rows, slug: str) -> str | None:
    """The current slug of the ONE family whose rows carry a spelling that slugifies
    to `slug`, or None. Ambiguous (two families) or unknown resolves to None, so a
    guess never redirects a link to the wrong product. A generic spelling
    ("Administrative Software") is not a product, so it never redirects either:
    landing on the "(unidentified)" bucket would read as an answer."""
    targets = {r.get("slug") for r in rows
               if r.get("slug") and r.get("slug") != slug and not r.get("is_generic")
               and slugify(r.get("product") or "") == slug}
    return targets.pop() if len(targets) == 1 else None


# ── one family per key, and a retired slug always resolves (Group H, P-a) ──────

def fold_key(name: str) -> str:
    """The family IDENTITY key: case, punctuation AND spaces folded.

    `Elastic Search` / `Elasticsearch`, `Q-Matic` / `Qmatic`, `OpenText LiquidOffice` /
    `OpenText Liquid Office` were 14 pairs of separate families on 2026-10-20, because
    the builder's norm() keeps spaces. norm() still keys product_norm (the product-class
    overrides are keyed on it); this key decides which spellings are ONE family.
    """
    return re.sub(r"[^A-Z0-9]", "", (name or "").upper())


def canonical_names(families: dict) -> dict:
    """{family name: canonical name} so no two family names share a fold_key.

    `families` maps a name to (curated: bool, contracts: int). The surviving name is
    the curated one, else the one with the most contracts, then alphabetical, so a
    rebuild always picks the same survivor."""
    groups: dict = {}
    for name, (cur, n) in families.items():
        groups.setdefault(fold_key(name), []).append((not cur, -int(n or 0), name))
    out = {}
    for members in groups.values():
        keep = sorted(members)[0][2]
        for *_, name in members:
            out[name] = keep
    return out


def compute_aliases(prev, new, existing=None, generic_slugs=frozenset()):
    """{old_slug: new_slug} for every slug that was live and is not any more.

    prev: iterable of (product_raw, slug, contracts) from the table BEFORE the rebuild.
    new: {product_raw: slug} after it. existing: {old_slug: new_slug} already recorded.

    A retired slug points at the live family now holding the most of its old products
    (by contract count, then slug, so it is deterministic). A slug whose products all
    vanished gets no new alias. Existing aliases are kept, re-pointed when their target
    retired in this rebuild (no chains), and dropped when their old slug is live again
    or their target cannot be followed. A generic bucket is never a target: landing on
    "(unidentified)" would read as an answer (same rule as moved_to)."""
    live = set(new.values())
    weight: dict = {}
    for raw, slug, n in prev:
        if not slug or slug in live:
            continue
        to = new.get(raw)
        if to and to not in generic_slugs:
            w = weight.setdefault(slug, {})
            w[to] = w.get(to, 0) + max(int(n or 0), 1)
    fresh = {old: sorted(w.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
             for old, w in weight.items()}
    out = {}
    for old, to in (existing or {}).items():
        if old in live:
            continue
        if to not in live:
            to = fresh.get(to)
        if to and to in live:
            out[old] = to
    out.update(fresh)
    return out
