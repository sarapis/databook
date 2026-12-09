"""The questions worth asking about one Renewal Review contract
(docs/RENEWAL-REVIEW-RESEARCH-PLAN.md §4.1, PR 1).

Deterministic and free: each flag the queue computes (routers/oce.py, the review
flags) maps to a question, filled from the row the queue served, plus the questions
every contract gets. AI-suggested questions (PR 2) are a separate, cached layer.

A question carries:
- `id`: stable within the contract (the flag key, or `every-…`), so evidence saved
  against it (PR 2) still points at it when the facts change;
- `group`: value · renewal · alternatives, the page's three headings;
- `text`: the question;
- `why`: the fact that raised it, in the queue's own words (the flag's reason), so
  the reader sees the evidence before the question;
- `source`: `flag` or `every`;
- `prompt`: what "Research this" puts in Ask Databook: the question, prefixed with
  the contract's id and title so the model looks up the right contract.

⚠ Money follows the house rules: a master agreement's figure is an REGISTERED AMOUNT
(never "ceiling"), and nothing here adds a limit to committed money.
"""
from __future__ import annotations

GROUPS = ("value", "renewal", "alternatives")
GROUP_LABELS = {"value": "Value for money", "renewal": "Renewal", "alternatives": "Alternatives"}

# Every flag key the queue can raise. test_review_questions.py re-reads them from
# routers/oce.py, so a new flag without a question fails the build.
FLAG_KEYS = ("build_your_own", "class_lever", "non_competitive", "scope_growth",
             "high_value_near_term", "vendor_lock_in", "underused", "renewal_chain")


def _money(x) -> str:
    try:
        return f"${float(x):,.0f}"
    except (TypeError, ValueError):
        return "an unrecorded amount"


def _is_limit(row: dict) -> bool:
    return (row.get("amount_kind") or "") == "ceiling"


def _subject(row: dict) -> str:
    """What the contract buys, in a few words: the licensed product if there is one."""
    product = (row.get("license_product") or "").strip()
    return product or "this"


def _flag_questions(row: dict, flag: dict) -> dict | None:
    key = flag.get("key")
    reason = (flag.get("reason") or "").strip()
    vendor = (row.get("vendor_name") or "this vendor").strip()
    method = (row.get("procurement_method") or "this method").strip()
    award = row.get("award_amount")
    current = row.get("current_amount") if row.get("current_amount") is not None else row.get("value")
    subject = _subject(row)

    if key == "scope_growth":
        noun = "registered amount" if _is_limit(row) else "value"
        try:
            delta = _money(float(current) - float(award))
            text = (f"The {noun} grew from {_money(award)} to {_money(current)}. "
                    f"What did the extra {delta} buy: more of the same, or a higher price?")
        except (TypeError, ValueError):
            text = f"The {noun} grew well past the original award. What did the increase buy?"
        return {"group": "value", "text": text}
    if key == "class_lever":
        if subject != "this":
            text = (f"What do other City agencies pay for {subject}, and how does that compare "
                    f"with the vendor's published prices?")
        else:
            text = "How does this price compare with what other agencies pay for the same service?"
        return {"group": "value", "text": text}
    if key == "underused":
        return {"group": "value",
                "text": "Little of the award has been spent. Is it still needed at this size?"}
    if key == "non_competitive":
        return {"group": "renewal",
                "text": f"This was awarded by {method}, without competition. Why, and is there "
                        f"a competitive option now?"}
    if key == "renewal_chain":
        return {"group": "renewal",
                "text": f"Has this work with {vendor} ever been competitively rebid?"}
    if key == "high_value_near_term":
        return {"group": "renewal",
                "text": "It ends soon. Is a renewal, rebid or replacement already in motion?"}
    if key == "vendor_lock_in":
        return {"group": "alternatives",
                "text": f"How much else does the City buy from {vendor}, and what would it take "
                        f"to switch?"}
    if key == "build_your_own":
        return {"group": "alternatives",
                "text": "What would it take for the City to build or adopt an open-source "
                        "replacement?"}
    return None


def _every_questions(row: dict) -> list[dict]:
    out = []
    succ = row.get("successor") or None
    if succ and succ.get("contract_id"):
        out.append({"id": "every-successor", "group": "renewal", "source": "every",
                    "text": (f"A follow-on contract with the same vendor is already registered "
                             f"({succ['contract_id']}). Was anything else considered?"),
                    "why": "The queue found a successor with the same vendor and agency."})
    else:
        out.append({"id": "every-successor", "group": "renewal", "source": "every",
                    "text": "No successor is on record. Is the agency planning to renew, replace or stop?",
                    "why": "The queue found no follow-on contract with this vendor and agency."})
    subject = _subject(row)
    if subject != "this":
        text = f"Is there an open-source alternative to {subject}, and which governments use it?"
    else:
        category = (row.get("function_category") or "").strip()
        text = ("Is there an open-source or shared-service alternative for this "
                + (f"{category} " if category else "") + "work?")
    out.append({"id": "every-alternative", "group": "alternatives", "source": "every",
                "text": text, "why": "Asked of every contract in the queue."})
    return out


def research_prompt(row: dict, text: str) -> str:
    """What Ask Databook receives: the contract named first, so the model looks up
    this contract and not one with a similar title."""
    cid = (row.get("contract_id") or "").strip()
    title = (row.get("contract_title") or "").strip()
    head = f"About contract {cid}" + (f" ({title})" if title else "")
    return f"{head}: {text}"


def questions_for(row: dict) -> list[dict]:
    """The contract's questions, grouped value -> renewal -> alternatives, flag
    questions before the every-contract ones within a group."""
    out = []
    for flag in row.get("flags") or []:
        q = _flag_questions(row, flag)
        if q is None:
            continue
        out.append({"id": flag.get("key"), "source": "flag", "label": flag.get("label") or "",
                    "why": (flag.get("reason") or "").strip(), **q})
    out += _every_questions(row)
    order = {g: i for i, g in enumerate(GROUPS)}
    out.sort(key=lambda q: (order[q["group"]], q["source"] != "flag"))
    for q in out:
        q["prompt"] = research_prompt(row, q["text"])
    return out


def find_row(rows, contract_id: str) -> dict | None:
    want = (contract_id or "").strip().upper()
    for r in rows or []:
        if (r.get("contract_id") or "").strip().upper() == want:
            return r
    return None
