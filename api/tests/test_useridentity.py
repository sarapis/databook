"""The API's side of sign-in (modules/useridentity.py, routers/org_admin.gate).

docs/VOLUNTEER-ANNOTATION-PLAN.md §4.1: the API trusts tokens, not forwarded
names. These run the REAL verification against real RS256 tokens signed by a key
generated here; only the key fetch and the accounts lookup are stubbed. Each
rejection test is the absence of one check, reintroduced.

⚠ conftest.py replaces the `modules` package with a MagicMock, so the module is
loaded by path.
"""
import asyncio
import importlib.util
import json
import os
import sys
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException

_API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
ISS = "https://accounts.test/"
AUD = "databook-web"


def _load():
    spec = importlib.util.spec_from_file_location(
        "useridentity_under_test", os.path.join(_API, "modules", "useridentity.py"))
    mod = importlib.util.module_from_spec(spec)
    # @dataclass resolves its module through sys.modules, so register it first.
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _keypair(kid):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    jwk.update({"kid": kid, "use": "sig", "alg": "RS256"})
    return key, jwk


KEY, JWK = _keypair("k1")
OTHER, _ = _keypair("k2")


@pytest.fixture
def uid(monkeypatch):
    monkeypatch.setenv("OIDC_ISSUER", ISS)
    monkeypatch.setenv("OIDC_AUDIENCE", AUD)
    mod = _load()
    fetches = []

    async def fetch():
        fetches.append(1)
        return {"keys": [JWK]}
    monkeypatch.setattr(mod, "_fetch_keys", fetch)
    mod._fetches = fetches
    return mod


def _token(key=KEY, kid="k1", alg="RS256", **over):
    now = int(time.time())
    claims = {"iss": ISS, "aud": AUD, "sub": "subject-1", "iat": now, "exp": now + 300}
    claims.update(over)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm=alg, headers={"kid": kid})


def run(coro):
    return asyncio.run(coro)


class Req:
    def __init__(self, token=None):
        self.headers = {"X-Databook-User": token} if token else {}


# ── verify ──────────────────────────────────────────────────────────────────

def test_a_good_token_verifies(uid):
    assert run(uid.verify(_token()))["sub"] == "subject-1"


def test_the_issuer_check_tolerates_a_trailing_slash_either_way(uid):
    assert run(uid.verify(_token(iss=ISS.rstrip("/"))))["sub"] == "subject-1"


def test_another_issuer_is_refused(uid):
    with pytest.raises(ValueError):
        run(uid.verify(_token(iss="https://evil.test/")))


def test_another_audience_is_refused(uid):
    with pytest.raises(ValueError):
        run(uid.verify(_token(aud="some-other-app")))


def test_an_expired_token_is_refused(uid):
    with pytest.raises(ValueError):
        run(uid.verify(_token(iat=int(time.time()) - 7200, exp=int(time.time()) - 3600)))


def test_a_token_without_an_expiry_is_refused(uid):
    with pytest.raises(ValueError):
        run(uid.verify(_token(exp=None)))


def test_a_token_signed_by_an_unpublished_key_is_refused_after_one_refetch(uid):
    with pytest.raises(ValueError):
        run(uid.verify(_token(key=OTHER, kid="k2")))
    assert len(uid._fetches) == 2, "an unknown key id must force exactly one refetch"


def test_a_published_kid_with_the_wrong_key_is_refused(uid):
    with pytest.raises(ValueError):
        run(uid.verify(_token(key=OTHER, kid="k1")))


def test_a_symmetric_token_is_refused(uid):
    # The classic confusion: HS256 "signed" with the public key's bytes.
    with pytest.raises(ValueError):
        run(uid.verify(jwt.encode({"iss": ISS, "aud": AUD, "sub": "x", "iat": 1,
                                   "exp": int(time.time()) + 60}, "secret", algorithm="HS256",
                                  headers={"kid": "k1"})))


def test_garbage_is_refused(uid):
    with pytest.raises(ValueError):
        run(uid.verify("not-a-jwt"))


# ── grants ──────────────────────────────────────────────────────────────────

def _person(uid, *grants):
    return uid.Person(id=7, email="p@example.org", name="P",
                      grants=[{"role": r, "scope": s} for r, s in grants])


def test_admin_covers_every_role(uid):
    p = _person(uid, ("admin", None))
    assert p.may("reviewer", "contracts") and p.may("volunteer")


def test_a_manager_decides_only_their_projects_queues(uid):
    """D11 (docs/ACCESS-MODEL-PLAN.md): the owning project's Managers decide every queue it
    owns (program-names is Ops'; license-replacements is Digital Services')."""
    p = _person(uid, ("manager", "project:ops"))
    assert p.may("reviewer", "program-names")
    assert not p.may("reviewer", "license-replacements")
    assert not p.may("admin") and not p.may("moderator", project="digital-services")


def test_a_volunteer_is_not_a_reviewer(uid):
    assert not _person(uid, ("volunteer", None)).may("reviewer", "contracts")


def test_no_grant_means_nothing_beyond_contributing(uid):
    """D10: contributing is open to everyone signed in; nothing else is."""
    nobody = _person(uid)
    assert nobody.may("volunteer")
    for verb in ("reviewer", "trusted", "access", "moderator", "ai", "pro", "admin", "vendor-review"):
        assert not nobody.may(verb, "program-names"), verb


def test_any_signed_in_person_may_open_what_is_for_everyone(uid):
    """`person` (owner, 2026-10-02: Resources are for all signed-in users) is
    open to a person with no grant at all, and it implies nothing more."""
    nobody = _person(uid)
    assert nobody.may("person")
    assert not nobody.may("reviewer", "contracts") and not nobody.may("ai")


def test_the_actor_is_a_stable_id_not_a_name(uid):
    assert _person(uid).actor == "person:7"


# ── the request-facing API ──────────────────────────────────────────────────

def test_no_header_is_the_legacy_path(uid):
    assert run(uid.acting_person(Req())) is None


def test_a_bad_token_is_401_never_a_fallback(uid):
    with pytest.raises(HTTPException) as e:
        run(uid.acting_person(Req(_token(aud="other"))))
    assert e.value.status_code == 401


def test_a_valid_token_for_no_active_person_is_403(uid, monkeypatch):
    async def none(issuer, subject):
        return None
    monkeypatch.setattr(uid, "_load", none)
    with pytest.raises(HTTPException) as e:
        run(uid.acting_person(Req(_token())))
    assert e.value.status_code == 403


def test_a_valid_token_resolves_by_issuer_and_subject(uid, monkeypatch):
    seen = {}

    async def load(issuer, subject):
        seen.update(issuer=issuer, subject=subject)
        return _person(uid, ("reviewer", None))
    monkeypatch.setattr(uid, "_load", load)
    person = run(uid.acting_person(Req(_token(iss=ISS.rstrip("/")))))
    assert person.id == 7
    # Normalised to the stored form (the app stores the issuer WITH its slash).
    assert seen == {"issuer": ISS, "subject": "subject-1"}


def test_require_refuses_a_missing_role_and_passes_the_legacy_path(uid):
    with pytest.raises(HTTPException) as e:
        uid.require(_person(uid, ("volunteer", None)), "reviewer", "contracts")
    assert e.value.status_code == 403
    uid.require(None, "admin")          # legacy path: not gated here


# ── the gate in org_admin, which every workspace route goes through ─────────

def _org_admin():
    spec = importlib.util.spec_from_file_location(
        "org_admin_under_test", os.path.join(_API, "routers", "org_admin.py"))
    mod = importlib.util.module_from_spec(spec)
    # @dataclass resolves its module through sys.modules, so register it first.
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_the_header_names_agree(uid):
    assert _org_admin().USER_TOKEN_HEADER == uid.HEADER


def _gate_with(uid, monkeypatch, person):
    oa = _org_admin()

    async def editor(request):
        return {"email": "service-token"}

    async def acting(request):
        return person
    monkeypatch.setattr(oa, "require_editor", editor)
    monkeypatch.setattr(uid, "acting_person", acting)
    monkeypatch.setattr(oa, "_useridentity", lambda: uid)
    return oa


def test_the_gate_refuses_a_person_without_the_role(uid, monkeypatch):
    oa = _gate_with(uid, monkeypatch, _person(uid, ("volunteer", None)))
    with pytest.raises(HTTPException) as e:
        run(oa.gate(Req(_token()), "reviewer", "contracts"))
    assert e.value.status_code == 403


def test_the_gate_admits_a_person_with_the_role(uid, monkeypatch):
    oa = _gate_with(uid, monkeypatch, _person(uid, ("reviewer", "contracts")))
    user, person = run(oa.gate(Req(_token()), "reviewer", "contracts"))
    assert person.id == 7


def test_a_verified_person_always_wins_over_a_forwarded_name(uid, monkeypatch):
    oa = _gate_with(uid, monkeypatch, _person(uid, ("admin", None)))
    user, person = run(oa.gate(Req(_token()), "admin"))
    assert oa.actor_of(user, person, {"actor": "someone-else"}) == "person:7"


def test_without_a_user_token_the_gate_is_the_legacy_path(uid, monkeypatch):
    oa = _gate_with(uid, monkeypatch, _person(uid))
    user, person = run(oa.gate(Req(), "admin"))
    assert person is None
    assert oa.actor_of(user, person, {"actor": "basic-auth-user"}) == "basic-auth-user"


# ── the accounts database, as the api's role actually sees it ───────────────

def test_an_unreachable_accounts_database_is_503_not_a_crash(uid, monkeypatch):
    async def boom(issuer, subject):
        raise RuntimeError("permission denied for table identity")
    monkeypatch.setattr(uid, "_load", boom)
    with pytest.raises(HTTPException) as e:
        run(uid.acting_person(Req(_token())))
    assert e.value.status_code == 503


def test_the_migration_grants_the_api_every_column_it_reads_and_no_more():
    """⚠ Found end to end, invisible to every mocked test: the migration granted
    SELECT on person and grants only, and _load also reads `identity`, so every
    signed-in call failed "permission denied for table identity". This pins the
    grant to the columns _load actually selects from identity."""
    import re
    mig = open(os.path.join(_API, "..", "app", "database", "migrations",
                            "2026_10_01_000000_create_accounts_tables.php")).read()
    src = open(os.path.join(_API, "modules", "useridentity.py")).read()
    load = src[src.index("async def _load"):src.index("# ── the request-facing API")]
    used = set(re.findall(r"\bi\.(\w+)", load))
    assert used, "non-vacuity: _load reads no identity column?"
    m = re.search(r"GRANT SELECT \(([^)]*)\) ON identity TO databook_api", mig)
    assert m, "the migration grants the api nothing on identity"
    granted = {c.strip() for c in m.group(1).split(",")}
    assert used <= granted, f"_load reads identity columns the api may not: {sorted(used - granted)}"
    assert "email" not in granted, "the identity email must stay unreadable to the api"
    assert "GRANT SELECT ON person, grants TO databook_api" in mig


def test_a_legacy_trusted_grant_reads_as_its_projects_manager(uid):
    """D8: trusted is dropped; until the migration a trusted@project row reads as Manager of
    that project (what the migration writes), and nowhere else."""
    p = _person(uid, ("trusted", "project:ops"))
    assert p.may("trusted", "program-names") and p.may("reviewer", "program-names")
    assert not p.may("reviewer", "license-replacements")
    assert not p.may("moderator", project="digital-services")


# ── an IdP that cannot be reached (review 2026-11-14 L7) ────────────────────
# An IdP key-fetch failure was an uncaught 500 with an 8 s stall on EVERY signed-in request,
# and no keys already held were used. Now: the last good keys keep verifying for a bounded
# time, a failed fetch is not retried for _KEYS_RETRY seconds, and with no usable keys at
# all the request is a clean 503.

class _Clock:
    """The module's own clock only (tokens keep the real one, so they stay unexpired)."""
    def __init__(self, monkeypatch, uid):
        import types
        self.t = time.time()
        monkeypatch.setattr(uid, "time", types.SimpleNamespace(time=lambda: self.t))


def _failing(uid, monkeypatch):
    calls = []

    async def fetch():
        calls.append(1)
        raise OSError("connect timeout to the IdP")
    monkeypatch.setattr(uid, "_fetch_keys", fetch)
    return calls


def test_a_failed_refetch_keeps_verifying_with_the_last_good_keys(uid, monkeypatch):
    clock = _Clock(monkeypatch, uid)
    assert run(uid.verify(_token()))["sub"] == "subject-1"          # keys fetched and held
    calls = _failing(uid, monkeypatch)
    clock.t += uid._KEYS_TTL + 60                                   # the TTL is past: a refetch is due
    assert run(uid.verify(_token()))["sub"] == "subject-1", "the held keys stand while the IdP is down"
    assert len(calls) == 1


def test_after_a_failure_nobody_refetches_until_the_backoff_passes(uid, monkeypatch):
    clock = _Clock(monkeypatch, uid)
    run(uid.verify(_token()))
    calls = _failing(uid, monkeypatch)
    clock.t += uid._KEYS_TTL + 60
    for _ in range(20):                                             # twenty signed-in requests
        run(uid.verify(_token()))
    assert len(calls) == 1, "one fetch per retry window, never one per request"
    clock.t += uid._KEYS_RETRY
    run(uid.verify(_token()))
    assert len(calls) == 2


def test_held_keys_expire_after_the_bounded_staleness_then_503(uid, monkeypatch):
    clock = _Clock(monkeypatch, uid)
    run(uid.verify(_token()))
    _failing(uid, monkeypatch)
    clock.t += uid._KEYS_TTL + uid._KEYS_MAX_STALE + 1
    with pytest.raises(uid.KeysUnavailable):
        run(uid.verify(_token()))
    with pytest.raises(HTTPException) as e:
        run(uid.acting_person(Req(_token())))
    assert e.value.status_code == 503


def test_no_keys_at_all_is_a_503_never_a_500(uid, monkeypatch):
    _Clock(monkeypatch, uid)
    calls = _failing(uid, monkeypatch)
    with pytest.raises(HTTPException) as e:
        run(uid.acting_person(Req(_token())))
    assert e.value.status_code == 503
    with pytest.raises(HTTPException):
        run(uid.acting_person(Req(_token())))
    assert len(calls) == 1, "the second request inside the backoff does not wait on the IdP again"


def test_a_good_fetch_after_a_failure_is_used_at_once(uid, monkeypatch):
    clock = _Clock(monkeypatch, uid)
    _failing(uid, monkeypatch)
    with pytest.raises(uid.KeysUnavailable):
        run(uid.verify(_token()))

    async def fetch():
        return {"keys": [JWK]}
    monkeypatch.setattr(uid, "_fetch_keys", fetch)
    clock.t += uid._KEYS_RETRY
    assert run(uid.verify(_token()))["sub"] == "subject-1"
