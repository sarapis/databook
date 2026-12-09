"""Applying to volunteer (owner, 2026-10-07): first and last name, why, and the
contributor release, read by an admin on /admin/people; and the contract review page
inviting a signed-in non-volunteer to apply instead of sending them to research they
cannot do."""
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", ".."))
APP = os.path.join(ROOT, "app")


def _read(*parts):
    with open(os.path.join(APP, *parts), encoding="utf-8") as fh:
        return fh.read()


MIGRATION = _read("database", "migrations", "2026_10_07_000000_create_volunteer_application.php")
CONTROLLER = _read("app", "Http", "Controllers", "VolunteerApply.php")
RELEASE = _read("app", "Identity", "VolunteerRelease.php")
FORM = _read("resources", "views", "my", "volunteer.blade.php")


def test_the_application_lives_beside_the_person_and_goes_with_them():
    assert "protected $connection = 'accounts';" in MIGRATION
    assert "->foreignId('person_id')->unique()->constrained('person')->cascadeOnDelete()" in MIGRATION
    for col in ("first_name", "last_name", "reason", "release_version", "release_accepted_at"):
        assert f"'{col}'" in MIGRATION, col


def test_it_is_never_stored_in_the_sign_up_answers_the_identity_provider_overwrites():
    assert "motivation" not in CONTROLLER
    assert "->table('volunteer_application')" in CONTROLLER


def test_first_name_last_name_reason_and_the_release_are_all_required():
    store = CONTROLLER[CONTROLLER.index("public function store"):]
    for field in ("first_name", "last_name", "reason", "release"):
        assert f"$errors['{field}']" in store, field
    # the version shown is the version recorded; an old form cannot accept a newer text
    assert "$request->input('release_version') !== VolunteerRelease::VERSION" in store
    assert "'release_version' => VolunteerRelease::VERSION" in store
    for name in ('name="first_name"', 'name="last_name"', 'name="reason"', 'name="release" value="accept"',
                 'name="release_version"'):
        assert name in FORM, name


def test_the_release_has_one_owner_and_matches_the_user_terms_licence():
    assert re.search(r"public const VERSION = '\d{4}-\d{2}-\d{2}';", RELEASE)
    assert "@foreach ($release as $para)" in FORM and "{!!" not in FORM
    terms = _read("resources", "legal", "user-terms.md")
    assert "Creative Commons Attribution 4.0" in terms
    assert "Creative Commons Attribution 4.0 International licence (CC BY 4.0)" in RELEASE
    assert '"Databook Users"' in RELEASE and "not employment" in RELEASE


def test_the_return_address_is_only_a_review_page_on_this_site():
    # A renewal's Opportunities dossier (step 6), or an old review page (it 301s there).
    patterns = [p.strip("#") for p in re.findall(r"preg_match\('(#[^']+#)'", CONTROLLER[CONTROLLER.index("function returnTo"):])]
    assert len(patterns) == 2 and all(p.startswith("^/review/") and p.endswith("$") for p in patterns), patterns
    for bad in ("https://evil.example/x", "//evil.example", "/review/renewals/../../admin",
                "/review/opportunities/renewal/../../admin", "/review/opportunities/other/CT1-1-2"):
        assert not any(re.match(p, bad) for p in patterns), bad
    assert re.match(patterns[0], "/review/opportunities/renewal/CT1-858-20231234567")


def test_the_form_is_for_signed_in_people_only_and_absent_without_identity():
    show = CONTROLLER[CONTROLLER.index("public function show"):CONTROLLER.index("public function store")]
    store = CONTROLLER[CONTROLLER.index("public function store"):]
    for fn in (show, store):
        assert fn.index("abort_unless(config('identity.enabled'), 404);") < fn.index("$me = ")
    assert "redirect()->route('identity.signin'" in show
    assert "abort_unless($me, 401);" in store
    assert "@csrf" in FORM


def test_flashed_errors_and_input_are_plain_arrays_for_the_json_session():
    store = CONTROLLER[CONTROLLER.index("public function store"):]
    assert "->withErrors(" not in store and "->withInput(" not in store
    assert "->with('volunteer_errors', $errors)" in store
    assert "@error" not in FORM and "old(" not in FORM


def test_an_admin_sees_the_application_and_granting_volunteer_approves_it():
    admin = _read("app", "Http", "Controllers", "PeopleAdmin.php")
    assert "$p->application = VolunteerApply::forPerson((int) $p->id);" in admin
    grant = admin[admin.index("public function grant"):admin.index("public function revoke")]
    assert "$role === 'member'" in grant and "'status' => 'approved'" in grant
    view = _read("resources", "views", "admin", "people.blade.php")
    assert "{{ $va->first_name }} {{ $va->last_name }}" in view and "{{ $va->reason }}" in view


def test_the_contract_page_invites_non_volunteers_and_sends_only_volunteers_to_research():
    # A renewal's dossier is the Workspace's Opportunities task since step 6.
    fn = _read("app", "Http", "Controllers", "OpportunitiesWorkspace.php")
    assert "config('ask.enabled') && VolunteerApply::isVolunteer($me)" in fn
    assert "'volunteerState' => OpportunityDossier::volunteerState($me)" in fn
    page = _read("resources", "views", "review", "opportunity.blade.php")
    assert "@if ($volunteerState === 'invite')" in page and "route('my.project', ['project' => \\App\\Custom\\WorkspaceNav::DS_PROJECT])" in page, "the invitation leads to Digital Services' join card (ACCESS-MODEL-PLAN D7)"


def test_the_privacy_note_says_what_is_collected_and_that_it_is_deleted_with_the_account():
    privacy = _read("resources", "legal", "privacy.md")
    assert "apply to volunteer" in privacy and "first and last name" in privacy
    assert "sign-up answers and volunteer application" in privacy
