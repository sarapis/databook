"""The grounding check keeps backed figures, drops invented ones, and leaves prose alone."""
import importlib.util
import os
import sys

import pytest

_spec = importlib.util.spec_from_file_location(
    "grounding", os.path.join(os.path.dirname(__file__), "..", "grounding.py"))
g = importlib.util.module_from_spec(_spec)
sys.modules["grounding"] = g     # dataclasses resolve their module through sys.modules
_spec.loader.exec_module(g)

TOOLS = [
    "- Technology contracts: 4,374 (658 not known to have ended, 3,716 ended)\n"
    "- Committed value, all time: $7,180.8M ($3,464.3M still running, $3,716.6M ended)\n"
    "- CT1-866-20258802521: DUN & BRADSTREET SUBSCRIPTION | ends 06/14/2027 | $108,969 committed\n"
    "- Concentration of licence value: top family 10.8%, top 10 48.7%",
    '{"entries": 3139, "adopters": 19}',
]


def test_a_backed_answer_passes_unchanged_in_substance():
    a = ("NYC has 4,374 technology contracts with $7.18 billion committed. "
         "The Dun & Bradstreet subscription (CT1-866-20258802521) ends 06/14/2027 at $108,969. "
         "The top 10 families hold 48.7% of licence value.")
    r = g.ground(a, TOOLS)
    assert not r.removed, r.removed
    assert r.checked == 3


def test_an_invented_figure_removes_its_sentence_and_says_so():
    a = "There are 4,374 technology contracts. The City overpaid by $52.3M last year."
    r = g.ground(a, TOOLS)
    assert [s for s, _ in r.removed] == ["The City overpaid by $52.3M last year."]
    assert "4,374" in r.answer and "52.3" not in r.answer.split("[")[0]
    assert "1 statement(s) removed" in r.answer


def test_a_derived_percentage_is_unbacked():
    """A share the model computed itself is not something a tool returned."""
    r = g.ground("Running contracts are 48.2% of committed value.", TOOLS)
    assert r.removed


def test_rounding_is_allowed_but_not_drift():
    assert not g.ground("About $7.2B is committed.", TOOLS).removed
    assert g.ground("About $7.5B is committed.", TOOLS).removed


def test_dates_and_ids_must_match_exactly():
    assert g.ground("It ends 06/15/2027.", TOOLS).removed
    assert g.ground("See CT1-866-20258802599.", TOOLS).removed


def test_prose_and_refusals_pass_untouched():
    a = "Databook cannot calculate a price per seat: contracts record only totals."
    r = g.ground(a, TOOLS)
    assert r.answer == a and r.checked == 0


def test_years_and_small_numbers_are_not_claims():
    r = g.ground("In 2027 three of them end, across 3 agencies.", TOOLS)
    assert not r.removed and r.checked == 0


def test_a_count_from_json_evidence_backs_a_formatted_count():
    assert not g.ground("The catalogue has 3,139 entries and LimeSurvey has 19 adopters.", TOOLS).removed


def test_a_rounded_percentage_is_backed_but_a_neighbour_is_not():
    assert not g.ground("The top 10 hold about 49% of licence value.", TOOLS).removed
    assert g.ground("The top 10 hold 48.2% of licence value.", TOOLS).removed


def test_an_ordered_list_marker_is_not_a_count():
    """Phase 0 (X01): "15." "17." "18." split off as their own 'sentences' and were
    removed as unbacked counts, garbling a list of government catalogues."""
    answer = ("They come from 20 catalogues:\n1. Developers Italia (Italy)\n15. Offentligkod (Sweden)\n"
              "17. DIGG (Sweden)\n**18.** Code.gov (USA)\n")
    r = g.ground(answer, ["3,158 active entries from 20 source catalogues"])
    assert r.removed == []
    for line in ("15. Offentligkod (Sweden)", "17. DIGG (Sweden)", "**18.** Code.gov (USA)"):
        assert line in r.answer


def test_a_list_item_still_has_its_figures_checked():
    r = g.ground("1. Developers Italia\n15. Offentligkod has 999 entries.", ["20 source catalogues"])
    assert [s for s, _ in r.removed] == ["15. Offentligkod has 999 entries."]
    assert g.figures("15. Offentligkod has 42 entries").counts == [("42", 42.0)]


def test_a_number_ending_a_sentence_mid_line_is_still_a_count():
    assert g.figures("The queue grew by 15.\nNext").counts == [("15", 15.0)]


def test_the_answers_layout_survives_the_check():
    """The owner's first chat (2026-10-06): nested contract fields came out as
    top-level bullets and a heading ran into the line above it, because kept
    sentences were re-joined one per line. Layout is the model's; only sentences
    are judged."""
    answer = ("Sanitation has three contracts:\n\n"
              "* **CT1-827-20228806197**: Microsoft Premier Service Subscription\n"
              "    * **Vendor:** PORTLAND WILLIAMS LLC\n"
              "    * **Awarded amount:** $193,356\n"
              "    * **Share:** 41% of the total. It is the largest.\n"
              "\n### Citywide context\n"
              "Much of the licensing runs through master agreements.")
    r = g.ground(answer, ["CT1-827-20228806197 | PORTLAND WILLIAMS LLC | awarded $193,356"])
    assert r.answer.split("\n[")[0].rstrip() == (
        "Sanitation has three contracts:\n\n"
        "* **CT1-827-20228806197**: Microsoft Premier Service Subscription\n"
        "    * **Vendor:** PORTLAND WILLIAMS LLC\n"
        "    * **Awarded amount:** $193,356\n"
        "    * It is the largest.\n"
        "\n### Citywide context\n"
        "Much of the licensing runs through master agreements.")
    assert r.removed == [("* **Share:** 41% of the total.", ["41%"])]


def test_a_line_whose_every_sentence_goes_is_dropped_whole():
    r = g.ground("Intro.\n- It costs $9.9M.\n- Plain line.", [""])
    assert r.answer.startswith("Intro.\n- Plain line.") and len(r.removed) == 1


# The two correct sentences DeepSeek's answers lost on 2026-10-11 (B06, B23).
CONTRACT = ["- Paid to date (Checkbook): $1,079.0M in 433 payments, 2010-01-13 to 2026-09-10.",
            "Contract Statistics: Department of Sanitation, contracts starting in FY2026\n"
            "Committed: $321,075,474.30 across 131 registered contracts"]


def test_a_date_reformatted_from_the_tool_is_the_same_date():
    s = "**Paid to date (Checkbook):** $1,079.0M, in 433 payments from 01/13/2010 to 09/10/2026."
    assert not g.ground(s, CONTRACT).removed, "B06: 2010-01-13 and 01/13/2010 are one date"
    assert not g.ground("Payments began January 13, 2010.", CONTRACT).removed, "spelled out, too"


def test_a_reformatted_date_that_differs_is_still_removed():
    assert g.ground("Payments began 01/14/2010.", CONTRACT).removed
    assert g.ground("Payments began January 14, 2010.", CONTRACT).removed, "a spelled-out date is now checked"


def test_the_fiscal_year_definition_the_rules_require_is_not_a_claim():
    s = ("The Department of Sanitation committed **$321,075,474.30** across 131 registered contracts "
         "that started in fiscal year 2026 (July 1, 2025 to June 30, 2026).")
    assert not g.ground(s, CONTRACT).removed, "B23"
    assert not g.ground("FY2026 runs 07/01/2025 to 06/30/2026: $321,075,474.30 committed.", CONTRACT).removed


def test_a_june_30_end_date_outside_the_fy_definition_is_still_checked():
    assert g.ground("The contract ends June 30, 2026.", CONTRACT).removed
    assert g.ground("It ran July 1, 2025 to June 30, 2027.", CONTRACT).removed, "not one fiscal year"


def test_a_timestamps_date_backs_the_same_date_written_out():
    """X04 (2026-10-12): govoss printed generated_at 2026-10-12T12:20:28Z; the answer's
    "as of 10/12/2026" was flagged, and the sentence with LibreOffice's 159 adopters went."""
    ev = ['{"generated_at": "2026-10-12T12:20:28Z", "adopters": 159}']
    assert not g.ground("LibreOffice has 159 named adopters (catalogue data, as of 10/12/2026).", ev).removed
    assert g.ground("LibreOffice has 159 named adopters (as of 10/13/2026).", ev).removed, "another day is not backed"


def test_a_decimal_without_a_dollar_sign_is_checked():
    """Review 2026-11-10 L11: _COUNT never reads a decimal, so a figure written without
    "$" ("7.2 billion", "1,234.5") passed unchecked."""
    assert g.ground("Committed value is 7.18 billion all time.", TOOLS).removed == []      # $7,180.8M
    assert g.ground("Committed value is 7.2 billion all time.", TOOLS).removed == []       # rounds
    bad = g.ground("Committed value is 9.4 billion all time.", TOOLS).removed
    assert bad and bad[0][1] == ["9.4 billion"]
    assert g.ground("Running value is 3,464.3 million.", TOOLS).removed == []
    assert g.ground("Running value is 3,999.9 million.", TOOLS).removed
    assert g.ground("The top family holds 10.8 of every hundred dollars.", TOOLS).removed == []
    assert g.ground("The top family holds 61.3 of every hundred dollars.", TOOLS).removed


def test_versions_ids_and_small_decimals_are_not_read_as_decimal_figures():
    for s in ("The chat runs on gemini-3.8-flash.", "Version v1.2 is current.",
              "It took 2.5 tries.", "Dated 10.12.2026 in the notice."):
        assert g.figures(s).decimals == [], s


# ── review 2026-11-20 M13: the reviewer's probes, verbatim ──
PROBE = ["$7,180.8M across 1,158 contracts, 06/14/2023, vendor id 30"]


@pytest.mark.parametrize("sentence", [
    "That is 14% of the total.",           # backed by the 14 of the date
    "The City spent 5 billion dollars.",   # a whole number with a scale was not checked at all
    "There are 1,165 contracts.",          # 1% tolerance applied to a count
    "There are 7,181 vendors.",            # a count backed by the money figure
    "The City committed $7.25 billion.",   # within 1% but not a rounding of $7,180.8M
    "The City committed $9.9 billion.",    # removed before too
    "There are 2,400 contracts.",          # removed before too
    "There are 30 contracts.",             # backed by the vendor id
])
def test_the_reviewers_unbacked_probes_are_removed(sentence):
    assert g.ground(sentence, PROBE).removed, sentence


@pytest.mark.parametrize("sentence", [
    "The City committed $7,180.8M across 1,158 contracts.",
    "The City committed $7.18 billion.",
    "About $7.2B is committed.",
    "The last one is dated 06/14/2023.",
    "It went to vendor id 30.",
])
def test_the_backed_readings_of_the_probe_still_pass(sentence):
    assert not g.ground(sentence, PROBE).removed, sentence


def test_an_argument_quoted_back_by_a_tool_is_not_evidence():
    """Review 2026-11-20 M13: the chat put every tool reply, errors included, into the
    evidence, so a figure the model searched for backed itself."""
    a = "It committed $4.7 billion, 37% of the total."
    reply = "No vendors found matching '$4.7 billion 37%'"
    assert g.evidence_text(reply, {"name": "$4.7 billion 37%"}) == ""
    assert g.ground(a, [g.evidence_text(reply, {"name": "$4.7 billion 37%"})]).removed
    quoted = "Vendors matching '4.7 billion': ACME LLC, $12.0M committed"
    ev = g.evidence_text(quoted, {"name": "4.7 billion"})
    assert "4.7" not in ev and "$12.0M" in ev, "the data row stays, the echo goes"
    assert g.evidence_text("tool error: TimeoutError: 4,374", {}) == ""
    assert g.evidence_text("- 4,374 contracts", {}, ok=False) == ""
    assert g.evidence_text("- 4,374 contracts", {"limit": 5}) == "- 4,374 contracts"


def test_a_rounded_count_is_backed_but_a_near_miss_is_not():
    ev = ["- Technology contracts: 4,374"]
    assert not g.ground("About 4,400 technology contracts.", ev).removed, "rounded to the hundred"
    assert not g.ground("About 4,370 technology contracts.", ev).removed, "rounded to the ten"
    assert g.ground("About 4,380 technology contracts.", ev).removed, "4,374 rounds to 4,370"
    assert g.ground("About 4,000 technology contracts.", ev).removed, "a rounding, but past 1%"


def test_a_share_printed_as_a_json_number_backs_a_percentage_but_another_number_does_not():
    assert not g.ground("The top 10 hold 48.7% of value.", ['{"top10_share": 48.7}']).removed
    assert g.ground("The top 10 hold 48.7% of value.", ['{"top10_count": 48.7}']).removed


B13_P02_EVIDENCE = ["Contract Statistics: Department of Sanitation, FY2023 to FY2027\n"
                    "Committed: $321,075,474.30 across 131 registered contracts"]


@pytest.mark.parametrize("sentence", [
    # The two sentences the PR #1379 eval lost (2026-11-20), verbatim.
    "The contracts span FY2023 to FY2027 (New York City's fiscal years run July 1 to June 30; "
    "FY2025 began July 1, 2024).",
    "New York City's fiscal year runs July 1 to June 30, so FY2026 (July 1, 2025 – June 30, 2026) "
    "hasn't yet begun to be complete.",
    "The year closes on 30 June, as every year does.",
    "FY2026 ends June 30, 2026.",
])
def test_a_written_day_of_a_month_is_not_a_figure(sentence):
    r = g.ground(sentence, B13_P02_EVIDENCE)
    assert not r.removed and r.answer == sentence, r.removed


@pytest.mark.parametrize("sentence", [
    "There are 30 contracts.",                      # a bare count is still checked
    "June 30 contracts were registered.",           # a noun after the day: a count
    "FY2025 began July 1, 2025.",                   # not the true boundary
    "Payments began on 14 January 2010.",           # a day-first date is checked as a date
    "Total across all four years: 1,152 contracts.",  # a sum the model did itself
    "The remaining 77% is still running.",          # a share the model computed
])
def test_a_count_or_a_date_beside_the_fiscal_year_rule_is_still_checked(sentence):
    assert g.ground(sentence, B13_P02_EVIDENCE + CONTRACT[:1]).removed, sentence
    assert g.ground("There are 1,165 contracts.", PROBE).removed
    assert g.ground("The City committed $7.25 billion.", PROBE).removed


def test_a_time_of_day_is_not_a_figure_on_either_side():
    ev = ['{"generated_at": "2026-10-12T12:20:28Z", "adopters": 159}']
    assert not g.ground("Refreshed at 12:20 on 10/12/2026, 159 adopters.", ev).removed
    assert g.ground("There are 20 adopters.", ev).removed, "the time's minutes back no count"
