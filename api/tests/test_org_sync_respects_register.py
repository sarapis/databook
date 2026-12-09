"""The weekly dataset-328 sync (sync_normalizer_org_core.py) defers to the register.

It writes dataset 328's org matches from the OTI crosswalk as `manual`. On
2026-10-11 it rewrote the owner's two org-names answers from their alias
("Mayor's Office of Criminal Justice") to the org's name ("Office of Criminal
Justice"): the same org, 170011021, so harmless, but it compared spellings, and
a crosswalk link to a DIFFERENT org would have overwritten a person's answer
every Sunday. `decide()` is the rule, tested without a database.
"""
import importlib
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'modules'))

syncore = importlib.import_module("sync_normalizer_org_core")

MOCJ_ALIAS = "Mayor's Office of Criminal Justice"
REGISTER = {
    "Office of Criminal Justice": "170011021",
    MOCJ_ALIAS: "170011021",
    "Mayor's Office": "170010002",
    "Office for Economic Opportunity": "170011040",
    "Dept.  for the Aging": "170010024",          # the City's two spaces, kept exactly
}
MOCJ = {"id": 170011021, "name": "Office of Criminal Justice", "match_tier": "exact/alias"}
MAYOR = {"id": 170010002, "name": "Mayor's Office", "match_tier": "exact/alias"}


def test_the_same_org_under_another_of_its_names_is_already_correct():
    # The 10-11 case: the owner's answer pointed at the alias, the crosswalk at the name.
    assert syncore.decide(MOCJ_ALIAS, MOCJ_ALIAS, MOCJ, REGISTER)[0] == "same"
    assert syncore.decide(MOCJ_ALIAS, "Office of Criminal Justice", MOCJ, REGISTER)[0] == "same"


def test_a_crosswalk_link_the_register_contradicts_is_held_never_written():
    action, core, note = syncore.decide(MOCJ_ALIAS, MOCJ_ALIAS, MAYOR, REGISTER)
    assert action == "hold" and core is None
    assert "170011021" in note and "170010002" in note and "register" in note
    # Ignoring case and spacing, as the normalizer reads a register key.
    assert syncore.decide("mayor's office of  criminal justice", None, MAYOR, REGISTER)[0] == "hold"


def test_a_register_name_matched_elsewhere_is_pointed_at_its_register_key():
    # Register and crosswalk agree; the dataset's stale match is corrected to the
    # register's own key for that name, not to some other spelling.
    assert syncore.decide(MOCJ_ALIAS, "Mayor's Office", MOCJ, REGISTER) == ("write", MOCJ_ALIAS, "")
    aging = {"id": 170010024, "name": "Department for the Aging", "match_tier": "exact/alias"}
    assert syncore.decide("Dept. for the Aging", None, aging, REGISTER) == ("write", "Dept.  for the Aging", "")


def test_a_name_the_register_does_not_know_follows_the_crosswalk_by_org():
    nyco = {"id": 170011099, "name": "NYC Opportunity", "match_tier": "exact/alias"}
    reg = dict(REGISTER, **{"NYC Opportunity": "170011099"})
    assert syncore.decide("Opportunity NYC", None, nyco, reg) == ("write", "NYC Opportunity", "")
    # Already pointing at that org (by any of its names): nothing to write.
    assert syncore.decide("Opportunity NYC", "NYC Opportunity", nyco, reg)[0] == "same"


def test_the_token_set_guard_still_holds_a_weak_rewrite():
    board = {"id": 170010301, "name": "Manhattan Community Board # 1", "match_tier": "token-set"}
    reg = dict(REGISTER, **{"Manhattan Community Board # 1": "170010301"})
    action, _, note = syncore.decide("Community Services Board", None, board, reg)
    assert action == "hold" and "token-set" in note


def test_two_register_keys_differing_only_in_case_leave_it_to_a_person():
    reg = {"Board of Elections": "1", "BOARD OF ELECTIONS": "2"}
    assert syncore.register_key("board of elections", reg) is None
    assert syncore.register_key("Board of Elections", reg) == "Board of Elections"


def test_the_job_reads_the_register_without_writing_ddl():
    # A dry run touches nothing, not even DDL (CLAUDE.md): dictionary(create=False).
    import inspect
    src = inspect.getsource(syncore.fix_oti_dataset_matches)
    assert "orgaliases.dictionary(conn, create=False)" in src
    assert "decide(" in src and "current.get(name) == want" not in src
