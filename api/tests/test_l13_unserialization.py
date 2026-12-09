"""Laravel 13's unserialization hardening is ON, and stays safe to leave on.

Opted into 2026-09-25 (it had been null, i.e. off, since the Laravel 13 upgrade
because our config files predate the keys):
  cache.serializable_classes = false   no object is revived from the cache
  session.serialization      = 'json'  the session payload is never PHP-serialized

Each is only safe while the app caches and flashes nothing but arrays and
scalars. Caching an object would come back as __PHP_Incomplete_Class; flashing a
ViewErrorBag would not survive JSON. So the preconditions are pinned too.
"""

import os
import re

APP = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..', 'app'))


def _read(rel):
    return open(os.path.join(APP, rel), encoding='utf-8').read()


def _php_sources():
    for root, _, files in os.walk(os.path.join(APP, 'app')):
        for f in files:
            if f.endswith('.php'):
                p = os.path.join(root, f)
                yield os.path.relpath(p, APP), open(p, encoding='utf-8').read()


def test_both_hardening_switches_are_on():
    assert re.search(r"'serializable_classes'\s*=>\s*false\s*,", _read('config/cache.php'))
    assert re.search(r"'serialization'\s*=>\s*'json'\s*,", _read('config/session.php'))


def test_every_json_decode_in_the_app_returns_arrays_not_objects():
    srcs = list(_php_sources())
    assert len(srcs) > 50, f'non-vacuity: only {len(srcs)} PHP files scanned'
    calls, bad = 0, []
    for rel, src in srcs:
        for m in re.finditer(r'json_decode\((.*)', src):
            calls += 1
            if not re.search(r',\s*true\s*\)', m.group(1)):
                bad.append(f'{rel}: json_decode({m.group(1)[:60]}')
    assert calls >= 5, f'non-vacuity: only {calls} json_decode calls found'
    assert bad == [], f'a json_decode without assoc=true yields stdClass, which the cache can no longer revive: {bad}'


# Files CHECKED to put only JSON-safe values in the session, each with what it puts.
# A file is listed only after reading every put in it; a new put in a listed file
# is caught by the per-file count below, so the check cannot go stale silently.
_CHECKED_SESSION_PUTS = {
    # oidc_flow (signIn and signUp alike): {state, nonce, verifier: str; return: str|null}.
    # identity: {person_id: int, sid: str|null, id_token: str,
    #            access_token: str|null, access_expires_at: int|null}. No objects.
    # identity.sign_in (disconnect, 2026-10-05): {providers: [str], passkeys: int},
    #            from SigninMethods::summary. No objects.
    'app/Http/Controllers/Identity.php': 4,
    # ga_sign_up (App\Custom\AccountEvent, 2026-12-01): one of METHODS, a string, checked on
    # put and on pull. No objects.
    'app/Custom/AccountEvent.php': 1,
    # withInput() on a refused display name (About Me, design review 2026-12-03 M14): the About Me form's own
    # fields, {display_name, public, topics: [str], languages: [str], refer_consent, about_present, _token}: strings. No objects.
    'app/Http/Controllers/MyAbout.php': 1,
    # withInput() on a refused brief contribution (PR 3b): the posted form's own fields,
    # {field, current_contract, category, body, source_url, _token}: strings. No objects.
    'app/Http/Controllers/SolicitationBriefs.php': 2,
    # withInput() on a refused answer or comment (project sites, phase 2):
    # $request->only('body'), {body: str}. And on a refused resolution (QUESTIONS-ANSWER-FLOW-PLAN
    # §4.3): the form's own fields, {resolution: str, cite_answers: [str], cite_tasks: [str], _token}. No objects.
    # And on a refused suggestion (QUESTIONS-ANSWER-FLOW-PLAN §2 J3): $request->only(['email', 'name', 'note']):
    # strings, the reader's own. No objects.
    # And a manager's "View as" (D1): site_view_as.<project> = 'member' | 'public', a string. No objects.
    # And "Make a copy to edit" (review 2026-11-22 U10): site_copies.<project>.<slug> = the copy's
    # artifact id, a string checked against AskArtifacts::ID. No objects.
    'app/Http/Controllers/ProjectSite.php': 5,
    # withInput() on a rating that could not be sent (docs/ASK-FEEDBACK-PLAN.md F2): the form's own
    # fields, {version, rating, reasons: [str], comment, _token}: strings. No objects.
    'app/Http/Controllers/AskFeedback.php': 1,
    # withInput() on a report that could not be sent (review 2026-11-22 S11): the report form's own
    # fields, {category, message, _token}: strings. No objects.
    'app/Http/Controllers/SharedArtifacts.php': 1,
    # withInput() on a refused "pass it on" from a suggestion email (E6): $request->only(['email',
    # 'name', 'note']): strings, in the sender's own session. No objects.
    'app/Http/Controllers/RecommendLink.php': 1,
    # The one-click sign-in link (QUESTIONS-ANSWER-FLOW-PLAN §8.1): answer_link_return, a site path
    # (a string, checked to start /sites/ when read back); answer_link, {token, email, question}:
    # three strings, for "Not you?" (§10.4); after_sign_out, a URL string (checked to be /r/ when
    # read back by Identity::signedOut). No objects.
    'app/Http/Controllers/AnswerLink.php': 3,
    # withInput() on a refused candidate (people finding, 2026-10-20): $request->only of the
    # form's own fields, {addressee, kind, name, role, source_url, questions, contact, note}: strings.
    'app/Http/Controllers/PeopleFindingAdmin.php': 1,
    # withInput() on a refused "Share more information" message (contract pages, 2026-10-21):
    # $request->only(['message', 'email']): the sender's own two strings, in their own session.
    'app/Http/Controllers/ContractShare.php': 2,
    # withInput() on a refused follow (2026-10-27; Follow.php since 11-09): $request->only(['email', 'list_no']): the
    # reader's own address, a string, in their own session.
    'app/Http/Controllers/Follow.php': 1,
    # withInput() on refused context for a listed contract (review priority, 2026-10-19): the
    # posted form's own fields, {role, body, source_url, _token}: strings. No objects.
    'app/Http/Controllers/ReviewPriorityController.php': 1,
    # withInput() on a refused invitation (/admin/people, 2026-10-16): $request->only('emails',
    # 'message'), {emails: str, message: str}. No objects.
    'app/Http/Controllers/PeopleAdmin.php': 1,
    # withInput() on a refused judge check or test-question proposal (evals phases 2-3): the
    # posted form, {decision, reason, qid, is_new, f: {column: str}, _token}: strings. No objects.
    'app/Http/Controllers/EvalRuns.php': 2,
    # withInput() on a refused site-management save (project sites, step 3): the posted
    # form, {title, status, body_md, reason, slug, kind, why_md, audience, group, asked,
    # see, doc_slug, section, ...}: strings. No objects.
    # and on a post's "Send me a test" (docs/PROJECT-UPDATES-PLAN.md), the same editor form kept
    # so the unsaved text comes back: strings. No objects.
    'app/Http/Controllers/ProjectSiteAdmin.php': 2,
    # withInput() on a refused "Keep me updated" (docs/PROJECT-UPDATES-PLAN.md): $request->only(['email']):
    # the reader's own address, a string, in their own session.
    'app/Http/Controllers/ProjectUpdates.php': 4,
    # withInput() on a refused "Add to this entry" (Opportunities step 4): the posted form's
    # own fields, {action, body, source_url, field, value, role, candidate, url, confidence,
    # licence, why, assessment, note, _token}: strings. No objects.
    'app/Http/Controllers/OpportunitiesController.php': 1,
    # withInput() on a refused task save, change or comment (site tasks, docs/SITE-TASKS-PLAN.md):
    # the posted form's own fields, {title, body, status, assignee, source, ref, links, note,
    # add_links, base_updated_at, _token}: strings. No objects.
    'app/Http/Controllers/SiteTasks.php': 3,
    # withInput() on a refused add on a project's Members page (owner, 2026-10-30): the posted
    # form, {level, emails, message, _token}: strings. No objects.
    'app/Http/Controllers/ProjectMembers.php': 2,
    # The renewed tokens (owner, 2026-11-09: a sign-in lasts 30 days): access token and
    # refresh token are strings from the IdP's JSON, the expiry an int or null. No objects.
    'app/Http/Middleware/LoadIdentity.php': 3,
    # View as (owner, 2026-11-13): identity.view_as = {person_id: int, log_id: int,
    # by: {id: int, name: string}, expires_at: int}. No objects.
    'app/Identity/ViewAs.php': 1,
}


def test_nothing_flashes_an_object_into_the_json_session():
    pat = r'->withErrors\(|->withInput\(|session\(\)->put\(|Session::put\('
    hits, drifted = [], []
    for rel, src in _php_sources():
        n = len(re.findall(pat, src))
        if not n:
            continue
        if rel not in _CHECKED_SESSION_PUTS:
            hits.append(rel)
        elif n != _CHECKED_SESSION_PUTS[rel]:
            drifted.append(f'{rel}: {n} puts, {_CHECKED_SESSION_PUTS[rel]} checked')
    assert hits == [], f'these put a value in the session that JSON may not round-trip; check it first: {hits}'
    assert drifted == [], f'a checked file gained or lost a session put; re-check it: {drifted}'
