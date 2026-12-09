"""A procurement method string -> its route label. ONE owner (2026-10-20).

⚠⚠ WHY. Two publishers spell the same route differently, and every table that
grouped on the raw string split one route into two rows. The Products page's
route table read "Sole Source" 119 and "SOLE SOURCE" 4, "Renewal" 121 and
"RENEWAL OF CONTRACT" 62, "Assignment" and "ASSIGNMENT", "Competitive Sealed Bid"
and "COMPETITIVE SEALED BIDDING" (audit P5, measured on prod 2026-10-20). PASSPort
(`contracts.procurement_method`) uses mixed case; Checkbook's master-agreement
list (`checkbook_masters.award_method`) uses its own upper-case vocabulary.

⚠ A route is grouped, filtered and labelled through `route()` — the table, the
pie and the drill-down alike, so a slice and the list it links to count the same
rows. `test_identity_grouping.py` fails on a new GROUP BY / aggregation over the
raw column that does not come through here.

⚠ CURATED, NEVER FUZZY. Only spellings that name the SAME route under the City's
Procurement Policy Board rules are folded together; a Checkbook route PASSPort
has no name for keeps its own label (title-cased), because merging two different
routes would be a claim about how a contract was bought. In particular the DOE
variants ("NEGOTIATED ACQUISITION AND DOE NEGOTIATED SERVICES") stay apart from
"Negotiated Acquisition": the Non-competitive flag (oce.NONCOMPETITIVE_REVIEW_METHODS)
does not count them, and a route label that did would make the table and the
flag disagree.

⚠ This is a LABEL layer. It never rewrites the stored column: the raw string is
still what the source published, and CSV exports keep it.
"""

# PASSPort's own route names: the canonical labels. A Checkbook or upper-case
# spelling that folds to one of these takes it.
_CANONICAL = (
    "Amendment", "Assignment", "Competitive Sealed Bid", "Competitive Sealed Proposal",
    "Construction Change Order", "Demonstration Project", "Design-Build", "Emergency",
    "Encumbrance Change Contract", "Government to Government", "Innovative",
    "Intergovernmental GSA", "Intergovernmental OGS", "Line Item Appropriation",
    "Micropurchase", "MWBE Non Competitive Small Purchase", "Negotiated Acquisition",
    "Negotiated Acquisition Extension", "Other", "Renewal", "Required Method",
    "Required Source", "Sole Source", "Subscription", "Task Order", "Termination",
)

# Checkbook spellings of the same route (key: folded spelling). Each line is a
# PPB equivalence, not a resemblance.
_SYNONYMS = {
    "competitive sealed bidding": "Competitive Sealed Bid",
    # PPB 3-03: competitive sealed proposals ARE the RFP method.
    "request for proposal (rfp)": "Competitive Sealed Proposal",
    "renewal of contract": "Renewal",
    "innovative procurement": "Innovative",
    # PPB 1-02 "subscriptions etc." is PASSPort's Subscription route.
    "subscription etc per ppb": "Subscription",
}

# Checkbook routes PASSPort has no name for: readable labels, kept apart.
_LABELS = {
    "rfp from a pqvl": "RFP from a pre-qualified list",
    "dept of ed listing application": "DOE listing application",
    "intergovernmental procurement": "Intergovernmental (schedule not stated)",
    "intergovernmental procurement renewal": "Intergovernmental renewal",
    "negotiated acquisition and doe negotiated services":
        "Negotiated Acquisition and DOE negotiated services",
    "neg acquisitsion extn and doe negotiated services extn":
        "Negotiated Acquisition extension and DOE negotiated services extension",
    "accelerated procurement": "Accelerated Procurement",
    "m/wbe small purchase": "M/WBE Small Purchase",
    "sm purch goods services 100k": "Small purchase (goods and services, $100K)",
    "multiple awards": "Multiple Awards",
    "buy against": "Buy Against",
    "determined by gov't mandate": "Determined by government mandate",
    "determined by legal mandate": "Determined by legal mandate",
    "boro needs/discretionary fund": "Borough needs / discretionary fund",
    "miscellaneous": "Miscellaneous",
}


def fold(method) -> str:
    """The lookup key: case and internal whitespace folded ("REQUEST FOR  PROPOSAL")."""
    return " ".join(str(method or "").split()).lower()


_BY_KEY = {fold(c): c for c in _CANONICAL}
_BY_KEY.update(_SYNONYMS)
_BY_KEY.update(_LABELS)


def route(method) -> str:
    """The route label for a stored method string; "" for a missing one.

    An unknown spelling keeps its own text (whitespace collapsed; an all-caps
    string sentence-cased so it does not shout among the labels), so a new
    publisher value appears as its own row rather than vanishing into another.
    """
    k = fold(method)
    if not k:
        return ""
    hit = _BY_KEY.get(k)
    if hit:
        return hit
    raw = " ".join(str(method).split())
    return raw[:1].upper() + raw[1:].lower() if raw.isupper() else raw


def same_route(a, b) -> bool:
    """True when two method strings (a stored value, a link's parameter) name one route."""
    return route(a) == route(b)
