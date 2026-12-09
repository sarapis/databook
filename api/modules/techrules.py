"""The owner's rulings on what is NOT technology, as named patterns (Group H, T3).

⚠⚠ WHY RULES, NOT ROWS. Until 2026-10-20 every boundary the owner drew was applied
one contract at a time in `api/seed/contract_enrichment_curated.csv`. The row was
fixed and its siblings were not: JP Morgan's P-card programme was excluded on
2026-09-15 while DOE's six Citibank P-card masters ($76M) stayed technology for a
month, because nobody wrote "P-card" down as a rule. Each ruling is now a pattern
that every row — existing (`apply_tech_rules.py`) and future (the classifiers'
post-classification pass) — is tested against.

A rule has three parts, and the outcome follows from which of them a row meets:

    match    what the ruling names (over title, purpose, commodity, solicitation)
    context  (optional) what must ALSO be true for the ruling to reach the row —
             e.g. classroom AV is a ruling about schools, not every projector
    unless   words that say the row may be the technology itself (software,
             platform, system...). The ruling then cannot decide the row alone.

    match (+ context), no unless  -> DECIDED: tech_relevant = false, curated, with the rule name
    match, but unless or no context -> REVIEW: written to classification_review_candidate
    review_match                    -> REVIEW (the ruling names it but cannot settle it)
    vendor_match only               -> REVIEW (low evidence: the name, not the purchase)

⚠ A RULE ONLY EVER EXCLUDES. Nothing here turns a row INTO technology: missed
technology is a different question with different evidence (the review queue).
⚠ Every rule carries its ruling's date and source and positive/negative examples;
test_tech_rules.py runs every example and fails a rule that has none, and fails a
curated exclusion that names neither a rule nor a reason.
⚠ Dependency-free on purpose (tests load it by path while `modules` is mocked).
"""
import re

KIND = "technology"

# The fields a rule reads. `vendor` is read only by `vendor_match`.
TEXT_FIELDS = ("contract_title", "contract_purpose", "expense_category",
               "commodity", "main_commodity", "solicitation_name", "industry")

# Words that say a row may BE the technology, not merely near it. Shared default
# for `unless`; a rule may widen or narrow it.
# ⚠ "licen[cs]e(?! plate)": "Parking Meters Retrofit for LICENSE Plate Recognition" is not a
# software licence.
# ⚠ "<kind> system" and "tracking" (review 2026-10-21): without them "Civil Service Exam
# Management System", "Specimen Tracking System" and "Cash management system upgrade" were
# DECIDED not technology, curated, and never re-classified; they go to a reviewer. Not a bare
# "system": the owner decided "FORENSIC GENOMICS SEQUENCING SYSTEMS, REAGENTS" (an instrument).
TECH_WORDS = (r"software|licen[cs]e(?! plate)|subscription|saas|platform|portal|web-?based|online|"
              r"\bapp\b|application|digital|cloud|database|data ?base|system integrat|"
              r"(information|management|tracking|processing|records?|case|reporting|scheduling) systems?\b|"
              r"tracking|\bLIMS\b|informatics")

RULES = [
    {
        "name": "banking_card_facility",
        "ruling": "2026-09-15",
        "source": "owner: bank card / banking boundary (contract_enrichment_curated.csv)",
        "summary": "A bank facility the City draws on (P-cards, stored-value and fuel cards, "
                   "payment accounts, banking and cash-management services) is not technology.",
        "match": (r"\bp-?cards?\b|procure?(e?)ment cards?|procuremenet cards?|purchasing cards?|"
                  r"stored[- ]value cards?|fuel cards?|commercial cards?|"
                  r"payment accounts?\b|general banking|banking services|"
                  r"treasury banking|cash management"),
        "unless": TECH_WORDS,
        "examples": {
            "decide": ["Procuremenet cards and stored value cards services",
                       "PROCURE FUEL CARD SERVICES - OGS RENEWAL #1",
                       "To provide payment accounts for rideshare services",
                       "Central Treasury Banking and Cash Management Services"],
            "review": ["P-Card reporting software licence", "Cash management system upgrade"],
            "pass": ["Procurement of Oracle licences", "Card access readers software"],
        },
    },
    {
        "name": "interpretation_transcription",
        "ruling": "2026-09-15",
        "source": "owner: interpretation services (contract_enrichment_curated.csv)",
        "summary": "Human interpretation, translation, transcription, court reporting and CART "
                   "are services delivered by people, not technology.",
        # ⚠ Not a bare "CART": "CART--RECORDS SCANNING SERVICES" is a vendor's line code.
        "match": (r"interpret(ation|ing|er)s?\b|translation services|transcription|"
                  r"court report|stenograph|\bCART services|- CART\b|communication access real|"
                  r"real[- ]time captioning|captioning services"),
        # The 2026-09-15 pass KEPT "MyCity Business Site Translation" (a web platform's
        # translation) and the Kyndryl video-relay tablets (hardware): both are `unless`.
        "unless": TECH_WORDS + r"|tablet|video relay|machine translation|website|\bsite\b|equipment",
        "examples": {
            "decide": ["Over-the-Phone Interpretation Services - Emergency Declaration",
                       "Recording, Reporting and Transcription Services.",
                       "Computerized Real Time Transcription - CART",
                       "PROCURE CART SERVICES (COMMUNICATION ACCESS REALTIME TRANS)"],
            "review": ["Tablets with Video Relay Interpretation Assignment",
                       "MyCity Business Site Translation Services"],
            "pass": ["Data warehouse upgrade", "84625R0001-CART--RECORDS SCANNING SERVICES"],
        },
    },
    {
        "name": "lab_medical_supplies",
        "ruling": "2026-09-15",
        "source": "owner: laboratory testing and medical supplies (contract_enrichment_curated.csv)",
        "summary": "Laboratory reagents, supplies and testing, genomics/diagnostic equipment and "
                   "medical supplies are not technology; a laboratory information system is.",
        "match": (r"reagents?|laborator(y|ies) (supplies|testing|tests|services)|"
                  r"\blab (supplies|tests?|testing)\b|diagnostic test|genomics (equipment|sequencing)|"
                  r"HIV testing|medical supplies|teleradiology|x-?ray interpretation|specimen"),
        "unless": TECH_WORDS + r"|information management",
        "examples": {
            "decide": ["PROCURE HIV TESTING SYS/ REAGENT RENTAL-DHMN/NYC",
                       "Forensic Genomics Equipment, Supplies, & Services- Assignment",
                       "TO PROCURE FORENSIC GENOMICS SEQUENCING SYSTEMS, REAGENTS, AND SERVICES"],
            "review": ["Laboratory testing data portal subscription", "Specimen Tracking System"],
            "pass": ["Laboratory Information Management System upgrade"],
        },
    },
    {
        "name": "classroom_av",
        "ruling": "2026-10-20",
        "source": "owner ruling, GROUP-H-CLASSIFIER-CURATION-PLAN.md §3 (borderline 1)",
        "summary": "Classroom audio-visual equipment and its installation (projectors, "
                   "interactive whiteboards and flat panels) is not technology.",
        "match": (r"audio[- ]?visual|\bA/?V\b|interactive (white ?boards?|flat panels?|displays?|panels?)|"
                  r"smart ?boards?|projectors?"),
        # The ruling is about SCHOOLS. Conference-room and auditorium AV is the same kind
        # of purchase but was not what was put to the owner, so it goes to review.
        "context": r"classroom|school|education|student|interactive (white ?boards?|flat panels?)|smart ?boards?",
        "unless": TECH_WORDS + r"|computer peripherals|computers?\b",
        "examples": {
            "decide": ["Audio Visual Products @ Department of Education",
                       "Interactive Flat Panels - Aggregate Class 1",
                       "Audio Visual Equipment and Interactive Whiteboards"],
            "review": ["Audio Visual Equipment and Computer Peripherals @ Department of Education",
                       "OCME Auditorium's Audio-Visual Equipment Upgrade"],
            "pass": ["Network switches for schools"],
        },
    },
    {
        "name": "security_installation",
        "ruling": "2026-10-20",
        "source": "owner ruling, GROUP-H-CLASSIFIER-CURATION-PLAN.md §3 (borderline 2)",
        "summary": "Installing CCTV and access control (construction job orders, IDIQ "
                   "installation) is construction, not technology; the systems themselves may be.",
        "match": r"\bCCTV\b|access control|\bLAC\b|security cameras?",
        "context": r"install|\bJOC\b|job order|construction|\bIDIQ\b",
        # Maintaining and repairing a camera system is not the construction the ruling names.
        "unless": TECH_WORDS + r"|video management|\bVMS\b|maint|repair",
        "examples": {
            "decide": ["JOC for CCTV & Layered Access Control @Various Developments",
                       "IDIQ installation of CCTV and LAC - Citywide"],
            "review": ["CCTV Service & Repair", "Whitehall CCTV Upgrade",
                       "Install, Maintain & Repair CCTV Equipment & Service"],
            "pass": ["Identity and access management licences"],
        },
    },
    {
        "name": "teacher_training_instructional_tech",
        "ruling": "2026-10-20",
        "source": "owner ruling, GROUP-H-CLASSIFIER-CURATION-PLAN.md §3 (borderline 3)",
        "summary": "Training teachers to use instructional technology is professional "
                   "development, not technology.",
        "match": r"professional development|\bPD\b|teacher training|training (for|of) (teachers|educators)",
        "context": r"instruction|technolog|\bIT\b|educator|teacher|school",
        "unless": TECH_WORDS,
        "examples": {
            "decide": ["Professional Development for Instructional Technology Services",
                       "Provide PD in IT for educators and admins grades Pre-K - 12."],
            "review": ["Online Professional Development (Atomic learning) Software"],
            "pass": ["Instructional technology devices"],
        },
    },
    {
        "name": "staffed_call_centre",
        "ruling": "2026-10-20",
        "source": "owner ruling, GROUP-H-CLASSIFIER-CURATION-PLAN.md §3 (borderline 4)",
        "summary": "A staffed call centre (311, NYC Well) is a service; the phone system "
                   "behind it is technology.",
        "match": (r"call cent(er|re)s? (services|staffing)|teleservices|contact cent(er|re)s? services|"
                  r"answering services?|NYC Well|hotline (staffing|services)|call cent(er|re) and customer"),
        "unless": TECH_WORDS + r"|solution|telephony|\bIVR\b|phone system|help ?desk|technology",
        "examples": {
            "decide": ["NYC 311 Call Center Services - Renewal #2",
                       "Opt-in Curbside Composting - Call Center and Customer Service"],
            "review": ["IT help desk call center services and shelter support serv."],
            "pass": ["One Number Call Center Solution"],
        },
    },
    {
        "name": "card_acceptance_payment_processing",
        "ruling": "2026-10-20",
        "source": "owner ruling, GROUP-H-CLASSIFIER-CURATION-PLAN.md §3 (borderline 5); "
                  "SUPERSEDES the 2026-09-15 call that kept First Data merchant processing in",
        "summary": "Card acceptance and payment processing (merchant card services, AmEx, "
                   "lockboxes, electronic value transfer) is not technology.",
        "match": (r"merchant (card|services)|card (payment )?processing|credit card (charge|processing)|"
                  r"processing fees|electronic value transfer|lockbox|card acceptance|payment processing|"
                  r"american express|\bAMEX\b|(visa|master ?card)\b.*processing"),
        "vendor_match": r"merchant serv|american express",
        "unless": TECH_WORDS + r"|gateway",
        "examples": {
            "decide": ["CardHolder Present and Not-Present Merchant Card & ECP",
                       "Real Estate Tax Lockbox Services",
                       "Visa and Master Card processing services"],
            "review": ["Online payment portal and card processing platform",
                       "Lockbox Processing System Maintenance"],
            "pass": ["Payroll system maintenance", "Merchandise display shelving"],
        },
    },
    {
        "name": "water_parking_meters",
        "ruling": "2026-10-20",
        "source": "owner ruling, GROUP-H-CLASSIFIER-CURATION-PLAN.md §3 (borderline 6)",
        "summary": "Water meters and parking meters (and their retrofits) are not technology.",
        "match": r"(water|parking|muni)[- ]?meters?|meter (retrofit|replacement)",
        "unless": TECH_WORDS + r"|meter reading (network|system)|\bAMR\b|\bAMI\b|analytics",
        "examples": {
            "decide": ["TO PROCURE ELECTRONIC WATER METERS FOR THE CITY OF NY, D.E.P.",
                       "Parking Meters Retrofit for License Plate Recognition"],
            "review": ["Water meter AMR network maintenance"],
            "pass": ["Parking violations case management system"],
        },
    },
    {
        "name": "educational_assessment_materials",
        "ruling": "2026-10-20",
        "source": "owner ruling, GROUP-H-CLASSIFIER-CURATION-PLAN.md §3 (borderline 7)",
        "summary": "Educational and assessment materials (curriculum, books, exams and their "
                   "administration and scoring) are not technology; an assessment PLATFORM may be.",
        # ⚠ Not a bare "book": Toughbooks, EliteBooks and book-detection gates are hardware.
        "match": (r"assessment materials|instructional materials|textbooks?|"
                  r"curriculum development|test development|administer and score|"
                  r"exams?\b|examinations?\b"),
        # An assessment PROGRAMME may be exams or a platform (NWEA's is computer-adaptive),
        # and the same day's family ruling keeps "HMH Periodic Assessments" a product line:
        # a reviewer decides these, the rule does not.
        "review_match": r"periodic assessments?|summative assessments?|assessment program",
        "unless": (TECH_WORDS + r"|technology|computer|reporting system|\bCAT\b|adaptive|"
                   r"\bIVR\b|cyber|\bSANS\b|\bGIAC\b|technical services|consult"),
        "examples": {
            "decide": ["Assessment Materials", "Test Development Services for Firefighter Exam",
                       "SYEP Work Readiness: Curriculum Development",
                       "057230000043_Administer and Score New York State Exams"],
            "review": ["Periodic Assessment Technology Platform", "Periodic Assessments",
                       "Provide books, software, ancillary and assessment materials.",
                       "CYBER SECURITY TRAINING SESSIONS-EXAMS (SANS)",
                       "Civil Service Exam Management System"],
            "pass": ["Student information system", "TOUGH BOOKS AND ACCESSORIES",
                     "Book Detection Systems"],
        },
    },
]

RULE_NAMES = [r["name"] for r in RULES]
_KEYS = ("match", "review_match", "context", "unless", "vendor_match")
_C = {r["name"]: {k: re.compile(r[k], re.I) for k in _KEYS if r.get(k)} for r in RULES}


def text_of(row: dict) -> str:
    """The evidence a rule reads: every descriptive field, never the vendor or agency."""
    return " | ".join(str(row.get(f) or "") for f in TEXT_FIELDS if row.get(f))


def evaluate(row: dict) -> dict:
    """One row -> {'outcome': 'decided'|'review'|None, 'rule': name, 'reason': str}.

    The first rule that DECIDES wins; otherwise the first that sends the row to
    review; otherwise nothing. `row` carries the TEXT_FIELDS plus `vendor_name` and
    `agency` (agency is read only as context, e.g. a school)."""
    text = text_of(row)
    ctx_text = text + " | " + str(row.get("agency") or "")
    vendor = str(row.get("vendor_name") or row.get("vendor") or "")
    review = None
    for r in RULES:
        c = _C[r["name"]]
        m = c["match"].search(text)
        rm = c["review_match"].search(text) if not m and "review_match" in c else None
        if rm:
            if review is None:
                review = {"outcome": "review", "rule": r["name"],
                          "reason": f"{r['name']}: '{rm.group(0)}' is for a reviewer, not the rule"}
            continue
        if not m:
            if review is None and "vendor_match" in c and c["vendor_match"].search(vendor):
                review = {"outcome": "review", "rule": r["name"],
                          "reason": f"{r['name']}: only the vendor name matches ({vendor[:40]})"}
            continue
        u = c["unless"].search(text) if "unless" in c else None
        if u:
            if review is None:
                review = {"outcome": "review", "rule": r["name"],
                          "reason": f"{r['name']}: '{m.group(0)}' but also '{u.group(0)}'"}
            continue
        if "context" in c and not c["context"].search(ctx_text):
            if review is None:
                review = {"outcome": "review", "rule": r["name"],
                          "reason": f"{r['name']}: '{m.group(0)}' outside the ruling's context"}
            continue
        return {"outcome": "decided", "rule": r["name"], "reason": f"{r['name']}: '{m.group(0)}'"}
    return review or {"outcome": None, "rule": None, "reason": ""}


def by_name(name: str) -> dict:
    for r in RULES:
        if r["name"] == name:
            return r
    raise KeyError(name)


# ── referrals: a row the owner sends to a reviewer by hand ────────────────────
# Not a rule: no pattern decides it. `api/seed/tech_review_referrals.csv` names the
# contract and why; every run of apply_tech_rules re-queues it (the run replaces all
# technology candidates, so a hand-inserted row would vanish). It leaves the queue by
# itself once a reviewer decides it: a decided row is curated, and curated rows are
# never referred again.
REFERRAL_RULE = "owner_referral"


def load_referrals(path: str) -> dict:
    """{contract_id: reason} from the referrals seed; '#' lines are comments."""
    import csv
    import os
    if not os.path.exists(path):
        return {}
    with open(path, newline="", encoding="utf-8") as fh:
        lines = [l for l in fh if l.strip() and not l.lstrip().startswith("#")]
    return {r["contract_id"].strip(): (r.get("reason") or "").strip()
            for r in csv.DictReader(lines) if (r.get("contract_id") or "").strip()}


def referral_candidates(rows, referrals: dict, taken_ids) -> list:
    """Review candidates for referred rows still in the technology scope, not curated,
    and not already a flip or a candidate this run. Pure: no database."""
    out = []
    for r in rows:
        cid = r.get("contract_id")
        if cid in referrals and cid not in taken_ids and not r.get("curated"):
            out.append(dict(r, rule=REFERRAL_RULE,
                            reason=f"referred to a reviewer by the owner: {referrals[cid]}"[:1000]))
    return out
