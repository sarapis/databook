## What changes

## Before / after (measured)
<!-- Real numbers from prod data, rendered or served. The owner reviews deltas, not diffs. -->

## Figures this touches
<!-- Fill in when this PR changes a figure's SOURCE, MEASURE (committed / paid / registered), SCOPE, or how it is
     ranked, grouped or labelled. Delete the section otherwise. Audit 2026-10-20: every defect was a figure that
     changed in one place and not in the others. -->
- [ ] Every surface that shows this figure, found by grepping the payload key AND the words on the page
      (Home bands, strips, tables, Story, agency tabs, family/master pages, MCP tools, the agent guide, typed notes):
- [ ] Each one updated, or listed here with why it is left
- [ ] Ranked/shared through its one owner (e.g. `App\Custom\FamilyRank`), grouped by identity (agencyalias, vendor ids)
- [ ] Committed money carries no registered amount; a count beside money comes from the same set
- [ ] `api/site_consistency.py` has a check comparing the places that repeat it

## Judgement calls

## Checks
<!-- api pytest, PHP tests, blade-lint: counts. Each new guard mutation-checked. -->

## Deploy
