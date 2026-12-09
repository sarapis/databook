"""The sign-in blueprints' security properties (deploy/authentik/blueprints).

Each was measured in deploy/authentik/dev; these keep a later edit from loosening
one silently. ⚠ In Authentik a FAILING policy SKIPS its stage and the flow goes
on, so every sign-in stage is gated by a policy that fails CLOSED, and these pin
exactly which conditions open each one.
"""
import os
import re

import yaml

BP = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))),
                  "deploy", "authentik", "blueprints")


class _Loader(yaml.SafeLoader):
    pass


# Authentik's custom tags (!KeyOf, !Find, !Env ...) become plain markers.
_Loader.add_multi_constructor("!", lambda loader, suffix, node: f"<{suffix}>")


def _entries(name):
    return yaml.load(open(os.path.join(BP, name)), Loader=_Loader)["entries"]


def _policy(name, ident):
    for e in _entries(name):
        if e["model"] == "authentik_policies_expression.expressionpolicy" and e["identifiers"]["name"] == ident:
            return e["attrs"]["expression"]
    raise AssertionError(f"no policy {ident} in {name}")


def _returns_true_only_when(expr):
    """The conditions under which the expression can return True (crude: the
    lines that lead to a `return True` or a truthy return)."""
    return [l.strip() for l in expr.splitlines() if l.strip()]


def test_the_sign_in_gate_opens_only_for_an_emailed_link_a_passkey_or_an_invitation_that_proved_the_inbox():
    # Owner, 2026-10-16: an INVITED sign-up skips the confirmation email. Exactly three
    # ways past the gate; the third is pinned clause by clause, because a looser one
    # (an invitation alone, or any address) would let an invitation verify an inbox it
    # never reached, or reach an account that already exists.
    expr = _policy("databook-enrollment.yaml", "databook-mark-email-verified")
    lines = _returns_true_only_when(expr)
    assert lines[0] == 'if request.context.get("auth_method") == "auth_webauthn_pwl":'
    assert lines[1] == "return True"
    assert lines.count("return True") == 3, "a fourth way past the sign-in gate appeared"
    restored = lines.index('if request.context.get("is_restored"):')
    assert lines[restored + 1:restored + 4] == ['user.attributes["email_verified"] = True', "user.save()", "return True"]
    invited = expr[expr.index('inv = request.context.get("invitation")'):]
    for clause in ('if inv is None or not request.context.get("invitation_in_effect") or not getattr(user, "pk", None):\n    return False',
                   'if not want or str(user.email or "").strip().lower() != want:\n    return False',
                   'if User.objects.filter(email__iexact=want).exclude(pk=user.pk).exists():\n    return False'):
        assert clause in invited, clause
    # Everything that can return True on the invited path comes after all three refusals.
    assert invited.index("return True") > invited.index(".exclude(pk=user.pk).exists()")
    assert "user.is_active = True" in invited, "the account is created inactive; the invited path must activate it"


def test_the_confirmation_email_is_skipped_only_when_the_invitation_proved_the_inbox():
    entries = _entries("databook-enrollment.yaml")
    proved = _policy("databook-enrollment.yaml", "databook-enrollment-invitation-proves-inbox")
    for clause in ('if inv is None or not request.context.get("invitation_in_effect"):',
                   'if not want or str(have).strip().lower() != want:', "return not others.exists()"):
        assert clause in proved, clause
    binding = next(e for e in entries if e["model"] == "authentik_policies.policybinding"
                   and e["identifiers"].get("target") == "<KeyOf>" and (e.get("attrs") or {}).get("negate"))
    assert binding["attrs"]["negate"] is True, "the email stage runs UNLESS the inbox is proven"
    verify = next(e for e in entries if e["model"] == "authentik_flows.flowstagebinding" and e.get("id") == "b-verify")
    assert verify["attrs"] == {"evaluate_on_plan": False, "re_evaluate_policies": True}, \
        "decided when the stage is reached: the address is unknown at planning time"
    orders = {e.get("id") or str(e["identifiers"]["order"]): e["identifiers"]["order"] for e in entries
              if e["model"] == "authentik_flows.flowstagebinding"}
    invite = next(e for e in entries if e["model"] == "authentik_stages_invitation.invitationstage")
    assert invite["attrs"] == {"continue_flow_without_invitation": True}, "an uninvited sign-up must still work"
    assert 5 in orders.values() and orders["b-verify"] == 30, "the invitation stage runs first (order 5)"


def test_the_sync_account_may_make_and_delete_invitations_and_nothing_wider():
    role = next(e for e in _entries("databook-signin.yaml") if e["model"] == "authentik_rbac.role")
    perms = role["attrs"]["permissions"]
    assert {"authentik_stages_invitation.add_invitation", "authentik_stages_invitation.view_invitation",
            "authentik_stages_invitation.delete_invitation", "authentik_flows.view_flow"} <= set(perms)
    assert not any(p.startswith("authentik_core.change_") or p.endswith("_flow") and p != "authentik_flows.view_flow"
                   or "invitationstage" in p for p in perms), perms


def test_the_passkey_flow_signs_in_only_after_a_passkey():
    assert _policy("databook-signin.yaml", "databook-signed-in-by-passkey").strip() == \
        'return request.context.get("auth_method") == "auth_webauthn_pwl"'


def test_privileged_people_are_denied_the_email_link_but_not_a_passkey():
    expr = _policy("databook-signin.yaml", "databook-is-privileged")
    assert '"auth_webauthn_pwl"' in expr and "return False" in expr
    assert 'name__in=["databook-reviewers", "databook-admins"]' in expr
    # The exemption is the passkey method and nothing broader.
    assert not re.search(r"auth_method\"\)\s*(!=|in|not in)", expr)


def test_the_identification_stage_offers_passkeys_both_ways():
    ident = next(e for e in _entries("databook-signin.yaml")
                 if e["model"] == "authentik_stages_identification.identificationstage")
    assert ident["attrs"]["webauthn_stage"] == "<KeyOf>", "no passkey autofill"
    assert ident["attrs"]["passwordless_flow"] == "<KeyOf>", \
        "no explicit passkey link (measured: autofill alone left no visible way in)"


def test_passkeys_are_discoverable_and_the_validate_stage_denies_the_unenrolled():
    by_model = {e["model"]: e for e in _entries("databook-signin.yaml")}
    setup = by_model["authentik_stages_authenticator_webauthn.authenticatorwebauthnstage"]
    assert setup["attrs"]["resident_key_requirement"] == "required"
    validate = by_model["authentik_stages_authenticator_validate.authenticatorvalidatestage"]
    assert validate["attrs"]["device_classes"] == ["webauthn"]
    assert validate["attrs"]["not_configured_action"] == "deny"


def test_no_social_source_links_accounts_by_unverified_email():
    """⚠ Measured in Authentik 2026.8.3's source code: the GitHub type takes the
    PRIMARY email without GitHub's `verified` flag, and the generic OIDC type
    (LinkedIn) ignores `email_verified`. `email_link` matching would therefore
    let an unverified address take over the account holding it. Until a source
    carries a verified-email check, none may use email-based matching."""
    for name in ("databook-signin.yaml", "databook-enrollment.yaml"):
        for e in _entries(name):
            if e["model"].startswith("authentik_sources_"):
                assert e["attrs"].get("user_matching_mode") not in ("email_link", "username_link"), \
                    f"{e['identifiers']} links by an unverified identifier"


# ── branding and the return home (databook-branding.yaml) ───────────────────

def test_sign_out_ends_the_idp_session_before_sending_the_person_home():
    """The redirect home must come AFTER the logout stage: redirecting first would
    leave the IdP session alive (measured: /sign-in then signed straight back in)."""
    entries = _entries("databook-branding.yaml")
    ids = {}
    for e in entries:
        if "id" in e:
            ids[e["id"]] = e["model"]
    src = open(os.path.join(BP, "databook-branding.yaml")).read()
    bindings = re.findall(r"stage: !KeyOf (\S+), order: (\d+)\}", src)
    models = [ids[s] for s, _ in sorted(bindings, key=lambda t: int(t[1]))]
    assert models == ["authentik_stages_user_logout.userlogoutstage",
                      "authentik_stages_redirect.redirectstage"], models
    signin = open(os.path.join(BP, "databook-signin.yaml")).read()
    assert "invalidation_flow: !Find [authentik_flows.flow, [slug, databook-sign-out]]" in signin


def test_the_brand_is_light_and_databook():
    brand = next(e for e in _entries("databook-branding.yaml") if e["model"] == "authentik_brands.brand")
    assert brand["attrs"]["branding_title"] == "Databook"
    assert brand["attrs"]["attributes"]["settings"]["theme"]["base"] == "light"
    logo = brand["attrs"]["branding_logo"]
    assert logo.startswith("/static/dist/custom/")
    assert os.path.exists(os.path.join(os.path.dirname(BP), "branding", os.path.basename(logo)))


def test_the_passkey_link_says_passkey_by_appending_never_hiding():
    """Authentik's fixed label is "Use a security key". CSS cannot take that text
    out of the accessibility tree, so hiding it (font-size: 0) made Chrome name
    the link "Use a security key Use a passkey" and collapsed the button
    (measured in the harness). The label is APPENDED: "... or passkey"."""
    brand = next(e for e in _entries("databook-branding.yaml") if e["model"] == "authentik_brands.brand")
    css = brand["attrs"]["branding_custom_css"]
    rules = re.findall(r'a\[data-ouia-component-id="passwordless"\]([^{]*)\{([^}]*)\}', css)
    assert rules, "the passkey wording is gone from the brand CSS"
    after = [body for sel, body in rules if "::after" in sel]
    assert after and 'content: "or passkey"' in after[0]
    # PatternFly's ::after is the absolutely placed border; left alone, the words
    # land on top of the label.
    assert "position: static" in after[0]
    for sel, body in rules:
        for hiding in ("font-size: 0", "visibility: hidden", "display: none", "color: transparent"):
            assert hiding not in body, f"{sel or 'the link'} hides the stock text ({hiding})"


def test_each_email_uses_its_own_databook_template():
    tpl_dir = os.path.join(os.path.dirname(BP), "templates")
    for name, template in (("databook-signin.yaml", "databook-sign-in.html"),
                           ("databook-enrollment.yaml", "databook-confirm-sign-up.html")):
        stage = next(e for e in _entries(name) if e["model"] == "authentik_stages_email.emailstage")
        assert stage["attrs"]["template"] == template
        src = open(os.path.join(tpl_dir, template)).read()
        # Django's {# #} comments are SINGLE-LINE: a multi-line one printed as
        # text, and its "<style>" mention swallowed the whole email (harness).
        assert not re.search(r"\{#[^}]*\n", src), f"multi-line comment in {template}"
        assert "{{ url }}" in src
        assert "powered by authentik" not in src.lower()


def test_prod_and_the_harness_mount_the_templates_and_branding():
    deploy = os.path.dirname(BP)
    prod = open(os.path.join(deploy, "..", "..", "docker-compose.yml")).read()
    dev = open(os.path.join(deploy, "dev", "docker-compose.yml")).read()
    for mount in ("templates:/templates:ro", "branding:/web/dist/custom:ro"):
        assert prod.count(mount) == 2, f"prod server+worker must both mount {mount}"
        assert dev.count(mount) == 2, f"harness server+worker must both mount {mount}"


# ── social sign-in (databook-social.yaml) ───────────────────────────────────

def _social(model):
    return [e for e in _entries("databook-social.yaml") if e["model"] == model]


def test_no_provider_ever_links_or_matches_by_email():
    sources = _social("authentik_sources_oauth.oauthsource")
    assert {s["identifiers"]["slug"] for s in sources} == {"google", "github", "linkedin"}
    for s in sources:
        assert s["attrs"]["user_matching_mode"] == "identifier", s["identifiers"]


def test_a_provider_email_is_kept_only_when_the_provider_vouched_for_it():
    maps = {e["identifiers"]["name"]: e["attrs"]["expression"]
            for e in _social("authentik_sources_oauth.oauthsourcepropertymapping")}
    # Google's v1 userinfo (what Authentik's Google source reads) says verified_email
    assert 'info.get("verified_email") is True' in maps["databook-social-google"]
    for prov in ("google", "linkedin"):
        expr = maps[f"databook-social-{prov}"]
        assert 'info.get("email_verified") is True' in expr
        assert '"email": info.get("email") if verified else ""' in expr
    gh = maps["databook-social-github"]
    # the PUBLIC email only: GitHub requires it verified; the primary fallback is not
    assert 'public = info.get("email") or ""' in gh and '"email": public' in gh
    for expr in maps.values():
        # flat keys: a nested "attributes" dict is replaced by the terms prompt
        assert '"attributes": {' not in expr and '"attributes.email_verified"' in expr


def test_a_typed_address_is_pending_until_confirmed():
    src = open(os.path.join(BP, "databook-social.yaml")).read()
    prompt = next(e for e in _social("authentik_stages_prompt.prompt")
                  if e["identifiers"]["name"] == "databook-social-email")
    assert prompt["attrs"]["field_key"] == "attributes.pending_email", \
        "a typed address must never be the account email before it is confirmed"
    gate = _policy("databook-social.yaml", "databook-social-signup-gate")
    restored = gate[gate.index('if request.context.get("is_restored")'):]
    assert 'user.email = pending' in restored, "only the emailed link may promote it"
    assert 'request.context["flow_plan"].context["email"] = typed' in src


def test_the_social_sign_up_gate_opens_only_for_a_vouched_or_confirmed_email():
    gate = _policy("databook-social.yaml", "databook-social-signup-gate").strip()
    assert gate.startswith('if not request.context.get("source"):')
    assert gate.endswith('return bool(user.email) and user.attributes.get("email_verified") is True')


def test_reviewers_and_admins_cannot_use_linkedin():
    expr = _policy("databook-social.yaml", "databook-social-privileged-on-linkedin")
    assert 'source.slug != "linkedin"' in expr and \
        'name__in=["databook-admins", "databook-reviewers"]' in expr


def _strong_groups_in_the_app():
    """Every Authentik group the app puts a strong-sign-in holder in
    (app/config/identity.php: privileged_groups; only admins since the access model, #1447)."""
    cfg = open(os.path.join(BP, "..", "..", "..", "app", "config", "identity.php"), encoding="utf-8").read()
    fixed = re.search(r"'privileged_groups' => \[([^\]]*)\]", cfg).group(1)
    groups = set(re.findall(r"=> '([a-z-]+)'", fixed))
    assert "'strong_signin_group'" not in cfg, "the per-role switch's group is retired (D13)"
    return groups


def test_every_group_the_app_fills_is_one_both_deny_policies_read_and_the_sync_may_change():
    """⚠ The silent failure: the app puts a holder in a group the IdP never reads.
    The grant reads strong on /admin/access while the email link still works for
    them. So every group the app fills (admin, and the shared group any
    role an admin marks strong goes to) must be read by BOTH deny policies, and be
    a group the sync account is allowed to change (or the grant fails closed and
    nobody can ever be given that role)."""
    groups = _strong_groups_in_the_app()
    # Owner, 2026-11-06: only site admins are fixed strong. databook-reviewers is no
    # longer filled, but identity:signin-groups still EMPTIES it, so the sync must keep
    # its permission on it (checked below with the rest).
    assert groups == {"databook-admins"}, groups
    groups = groups | {"databook-reviewers"}
    for bp, ident in (("databook-signin.yaml", "databook-is-privileged"),
                      ("databook-social.yaml", "databook-social-privileged-on-linkedin")):
        read = set(re.findall(r'"(databook-[a-z-]+)"', _policy(bp, ident)))
        assert groups <= read, f"{ident} does not read {groups - read}"
    declared = {e["identifiers"]["name"]: e for e in _entries("databook-signin.yaml")
                if e["model"] == "authentik_core.group"}
    for g in groups:
        assert g in declared, f"the blueprint never creates {g}"
        perms = {p["permission"] for p in declared[g].get("permissions") or []}
        assert {"authentik_core.add_user_to_group", "authentik_core.remove_user_from_group"} <= perms, \
            f"the sync account cannot change {g}'s members"



def test_the_brand_is_the_default_and_names_its_flows():
    """Measured on prod 2026-10-01: with no flow on the brand, Authentik picked the
    first authentication flow it found, and Sign in opened the passkey-only page."""
    brand = next(e for e in _entries("databook-branding.yaml") if e["model"] == "authentik_brands.brand")
    a = brand["attrs"]
    assert a["default"] is True
    src = open(os.path.join(BP, "databook-branding.yaml")).read()
    for flow in ("default-authentication-flow", "default-invalidation-flow", "default-user-settings-flow"):
        assert f"!Find [authentik_flows.flow, [slug, {flow}]]" in src, flow



def test_external_people_who_reach_authentiks_home_land_on_my_account():
    """Every Databook person is an external user; Authentik's /if/user/ refuses
    them ("Permission denied ... only internal users"). Adding a passkey ends at
    "/", so the owner's first passkey (2026-10-02) landed on that page. The brand's
    default_application sends an external user from "/" and /if/user/ to the app's
    launch URL, /my/account. A redirect STAGE at the end of the passkey flow is
    not the fix: it leaves the flow plan in the session and sign-out then stalls
    on end-session (measured in the harness)."""
    entries = _entries("databook-signin.yaml")
    app = next(e for e in entries if e["model"] == "authentik_core.application"
               and e["identifiers"] == {"slug": "databook-web"})
    brands = [e for e in entries if e["model"] == "authentik_brands.brand"]
    assert [b["identifiers"] for b in brands] == [{"domain": "authentik-default"}]
    assert brands[0]["attrs"] == {"default_application": "<KeyOf>"}, \
        "set only default_application here; the rest of the brand is databook-branding.yaml's"
    src = open(os.path.join(BP, "databook-signin.yaml")).read()
    assert "default_application: !KeyOf app-web" in src and app.get("id") == "app-web"
    # through /sign-in, so the account page is drawn from a FRESH token (a passkey
    # just added shows); the IdP session is live, so it returns without a prompt
    assert re.search(r'meta_launch_url: !Format \["%ssign-in\?return=/my/account", !Env \[DATABOOK_WEB_HOME, "https://databook\.nyc/"\]\]', src)
    # the brand must exist first: databook-branding.yaml is meta-applied before it
    metas = [e["attrs"]["identifiers"]["path"] for e in entries
             if e["model"] == "authentik_blueprints.metaapplyblueprint"]
    assert "custom/databook-branding.yaml" in metas
    assert entries.index(app) < entries.index(brands[0])
    # and no STATIC redirect stage, which strands its flow's plan (a flow-mode one
    # hands the plan to the next flow, which is what the no-account path does)
    assert not [e for e in entries if e["model"] == "authentik_stages_redirect.redirectstage"
                and e["attrs"].get("mode") != "flow"]



def _bindings(src, target):
    """[(order, stage id)] for one flow, in order."""
    return sorted((int(o), st) for st, o in re.findall(
        r"\{target: !KeyOf " + re.escape(target) + r", stage: !KeyOf (\S+), order: (\d+)\}", src))


def test_an_address_with_no_account_gets_the_same_page_and_a_sign_up_email():
    """Owner decision 2026-10-02: the sign-in page never says whether an address
    has an account. An unknown address arrived as an UNSAVED user, the privileged
    policy queried its groups and the email stage could not save a token: the page
    said "Something went wrong". Now it is handed to a RECOVERY-designated flow
    running the SAME email stage, where Authentik shows the identical page and the
    stage itself sends nothing (authentik/stages/email/stage.py, send_email).
    Since 2026-10-30 (owner) the policy on that one binding sends a create-account
    email instead (test_the_no_account_email_policy_always_passes_and_is_limited)."""
    entries = _entries("databook-signin.yaml")
    src = open(os.path.join(BP, "databook-signin.yaml")).read()
    ids = {e["id"]: e for e in entries if "id" in e}
    flow = _bindings(src, "flow")
    order = {st: o for o, st in flow}
    # identification, then the privileged denial, then the hand-off, then the link
    assert order["s-ident"] < order["s-deny"] < order["s-no-account"] < order["s-link"], flow
    hand_off = ids["s-no-account"]["attrs"]
    assert hand_off["mode"] == "flow" and hand_off["keep_context"] is True
    target = ids["flow-no-account"]["attrs"]
    assert target["designation"] == "recovery", "only a RECOVERY flow's email stage pretends to send"
    assert target["title"] == ids["flow"]["attrs"]["title"], "the page must read the same"
    assert _bindings(src, "flow-no-account") == [(10, "s-link")], "the SAME email stage, nothing else"
    # ...gated by the create-account policy alone, decided as the stage is reached
    check = ids["b-check-email"]
    assert check["attrs"] == {"evaluate_on_plan": False, "re_evaluate_policies": True}
    assert re.findall(r"target: !KeyOf b-check-email, policy: !KeyOf (\S+),", src) == ["p-invite-unknown"]
    # the hand-off runs only for an unsaved user, and never for a passkey sign-in
    assert "not user.pk" in _policy("databook-signin.yaml", "databook-address-has-no-account")
    assert re.search(r"target: !KeyOf b-no-account, policy: !KeyOf p-no-account", src)
    # the link stage needs BOTH not-a-passkey AND has-an-account (default mode is ANY)
    link = next(e for e in entries if e.get("id") == "b-link")
    assert link["attrs"]["policy_engine_mode"] == "all"
    assert re.search(r"target: !KeyOf b-link, policy: !KeyOf p-has-account", src)
    assert "user.pk" in _policy("databook-signin.yaml", "databook-address-has-an-account")


def test_the_no_account_email_policy_always_passes_and_is_limited():
    """Owner, 2026-10-30: an address with no account gets a "create your Databook
    account" email whose link carries an invitation for exactly that address
    (databook-enrollment.yaml's p-invited skips the confirmation). ⚠ The policy sits
    on the binding of the stage that DRAWS the page: a failing policy SKIPS its stage,
    so it must pass on every path, and send only for an unsaved user whose address no
    account holds, within the limits."""
    src = open(os.path.join(BP, "databook-signin.yaml")).read()
    expr = _policy("databook-signin.yaml", "databook-invite-unknown-address")
    returns = re.findall(r"\breturn\b[^\n]*", expr)
    assert returns and set(returns) == {"return True"}, returns
    lines = expr.rstrip().splitlines()
    assert lines[0] == "try:" and lines[-1] == "return True", "everything inside try, then pass"
    assert re.search(r"^except Exception", expr, re.M)
    # bound only in the no-account flow, nowhere else
    assert src.count("policy: !KeyOf p-invite-unknown") == 1
    # it re-checks for itself: no passkey, unsaved user, a valid address no account holds
    for need in ('"auth_webauthn_pwl"', "user.pk", "validate_email(addr)",
                 "User.objects.filter(email__iexact=addr).exists()"):
        assert need in expr, need
    assert expr.index("User.objects.filter(email__iexact=addr)") < expr.index("Invitation.objects.create")
    # limits: 10 minutes and 3 a day per address, 30 an hour site-wide, before any send
    assert 'cache.set(key + "/recent", 1, 600)' in expr
    assert 'cache.incr(key + "/day") > 3' in expr and 'cache.add(key + "/day", 0, 86400)' in expr
    assert "cache.incr(hour) > 30" in expr and "cache.add(hour, 0, 3600)" in expr
    assert expr.index("cache.incr(hour) > 30") < expr.index("Invitation.objects.create") < expr.index("send_mails(")
    # the same kind of invitation /admin/people/invite makes: the sign-up flow, the
    # address fixed, NOT single-use (a scanner opening the link would spend one), 24 h
    for need in ('Flow.objects.get(slug="databook-enrollment")', 'fixed_data={"email": addr}',
                 "single_use=False", "timedelta(hours=24)", "?itoken="):
        assert need in expr, need
    # one open invitation per address, and only our own are ever deleted
    assert 'Invitation.objects.filter(name__startswith="databook-signin-", fixed_data__email=addr).delete()' in expr
    # its own template, which exists and links the invitation
    assert 'template_name="databook-create-account.html"' in expr
    tpl = open(os.path.join(os.path.dirname(BP), "templates", "databook-create-account.html")).read()
    assert "{{ url }}" in tpl and "24 hours" in tpl and "user." not in tpl

def test_the_privileged_checks_never_query_an_unsaved_user():
    for bp, name in (("databook-signin.yaml", "databook-is-privileged"),
                     ("databook-social.yaml", "databook-social-privileged-on-linkedin")):
        expr = _policy(bp, name)
        assert "not user or not user.pk" in expr, name
        guard = expr.index("not user or not user.pk")
        assert expr.index("ak_is_group_member") > guard, f"{name}: guard before the group query"
    for bp in ("databook-signin.yaml", "databook-social.yaml", "databook-enrollment.yaml"):
        assert "ak_groups" not in open(os.path.join(BP, bp)).read(), \
            f"{bp}: ak_groups is deprecated in Authentik (logged on every sign-in)"


def test_every_sign_in_lasts_thirty_days():
    """Owner, 2026-11-09: people signed in again every day. Authentik's default
    session_duration (seconds=0) ended the IdP session when the browser closed. Every
    user-login stage a Databook person can reach sets 30 days; the default-source-*
    stages are reached by no source (prod, 2026-11-09: google, github and linkedin all
    use databook-social-authentication / -enrollment)."""
    stages = {}
    for name in sorted(os.listdir(BP)):
        if name.endswith(".yaml"):
            for e in _entries(name):
                if e.get("model") == "authentik_stages_user_login.userloginstage":
                    stages[e["identifiers"]["name"]] = (e.get("attrs") or {}).get("session_duration")
    assert {"default-authentication-login", "databook-social-login", "databook-social-auth-login",
            "databook-enrollment-login"} <= set(stages), stages
    assert all(v == "days=30" for v in stages.values()), stages


def test_the_app_gets_a_refresh_token_so_an_hour_old_token_does_not_sign_anyone_out():
    """The access token lasts an hour; the app renews it with a refresh token
    (LoadIdentity), which Authentik issues only for the offline_access scope."""
    prov = next(e for e in _entries("databook-signin.yaml")
                if e.get("model") == "authentik_providers_oauth2.oauth2provider")
    assert "refresh_token" in prov["attrs"]["grant_types"]
    raw = open(os.path.join(BP, "databook-signin.yaml")).read()
    block = raw[raw.index("identifiers: {name: databook-web}"):raw.index("model: authentik_core.application")]
    assert "OpenID 'offline_access'\"]]" in block, "the provider must map the offline_access scope"
    cfg = open(os.path.join(os.path.dirname(os.path.dirname(BP)), "..", "app", "config", "identity.php")).read()
    scopes = re.search(r"'scopes' => '([^']+)'", cfg).group(1).split()
    assert "offline_access" in scopes, scopes


# ── the one-click sign-in link in a suggestion to answer (QUESTIONS-ANSWER-FLOW-PLAN §8.1) ──
# Measured in the harness 2026-11-15 (deploy/authentik/dev/checks/answer_link.py): the link signs
# in its own user only, once; an expired one, one without a token and a privileged account's sign
# in nobody. These keep an edit from loosening that.

def test_the_answer_link_flow_signs_in_only_a_non_privileged_saved_user_and_hands_back():
    entries = _entries("databook-answer-link.yaml")
    assert entries[0]["model"] == "authentik_blueprints.metaapplyblueprint"
    assert entries[0]["attrs"]["identifiers"]["path"] == "custom/databook-signin.yaml", "the brand is made first"
    flow = next(e for e in entries if e["model"] == "authentik_flows.flow")
    assert flow["identifiers"]["slug"] == "databook-answer-link"
    assert flow["attrs"]["designation"] == "recovery"
    bindings = [e for e in entries if e["model"] == "authentik_flows.flowstagebinding"]
    assert [b["identifiers"]["order"] for b in bindings] == [10, 20], "login, then back to databook.nyc: nothing else"
    login = bindings[0]
    assert login["attrs"] == {"evaluate_on_plan": False, "re_evaluate_policies": True}
    gates = [e for e in entries if e["model"] == "authentik_policies.policybinding"]
    assert len(gates) == 1 and gates[0]["identifiers"]["target"] == "<KeyOf>"
    expr = _policy("databook-answer-link.yaml", "databook-answer-link-not-privileged")
    assert 'if not user or not user.pk or not user.is_active:\n    return False' in expr
    assert 'return not ak_is_group_member(user, name__in=["databook-reviewers", "databook-admins"])' in expr
    back = next(e for e in entries if e["model"] == "authentik_stages_redirect.redirectstage")
    assert back["attrs"]["mode"] == "static" and back["attrs"]["keep_context"] is False
    brand = next(e for e in entries if e["model"] == "authentik_brands.brand")
    assert set(brand["attrs"]) == {"flow_recovery"}, "it sets the brand's recovery flow and nothing else"


def test_no_sign_in_page_links_to_the_answer_link_flow():
    for name in os.listdir(BP):
        if name.endswith(".yaml") and name != "databook-answer-link.yaml":
            for e in _entries(name):
                assert "recovery_flow" not in (e.get("attrs") or {}), f"{name}: a page names a recovery flow"


def test_the_service_account_may_mint_a_recovery_link_and_nothing_wider_than_it_had():
    role = next(e for e in _entries("databook-signin.yaml") if e["model"] == "authentik_rbac.role")
    perms = role["attrs"]["permissions"]
    assert "authentik_core.reset_user_password" in perms and "authentik_core.add_user" in perms
    assert "authentik_core.change_user" not in perms and "authentik_core.delete_user" not in perms


# ── the sign-up for someone suggested to answer a question (R1) ───────────────

def test_the_answer_sign_up_needs_an_invitation_and_reuses_the_volunteer_sign_ups_gate():
    """databook-answer-enrollment.yaml (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §9 R1): titled "Answer a
    question on Databook", only the name, email and terms. ⚠ It must NOT be a second copy of the
    sign-up's security: its stages are the volunteer sign-up's own, found by name, so the inbox
    proof and the sign-in gate pinned above are the ones it runs. And it never runs without an
    invitation (databook.nyc makes those for it only for a suggestion to answer)."""
    name = "databook-answer-enrollment.yaml"
    src = open(os.path.join(BP, name)).read()
    entries = _entries(name)
    flow = next(e for e in entries if e["model"] == "authentik_flows.flow")
    assert flow["attrs"]["title"] == "Answer a question on Databook"
    assert flow["attrs"]["designation"] == "enrollment" and flow["attrs"]["authentication"] == "require_unauthenticated"
    assert "path: custom/databook-enrollment.yaml" in src, "the volunteer sign-up is applied first"
    invite = next(e for e in entries if e["model"] == "authentik_stages_invitation.invitationstage")
    assert invite["attrs"] == {"continue_flow_without_invitation": False}, "reachable only with an invitation"
    # It defines no policy, prompt, write, email or login stage of its own: all found by name.
    own = {e["model"] for e in entries}
    for model in ("authentik_policies_expression.expressionpolicy", "authentik_stages_prompt.prompt",
                  "authentik_stages_user_write.userwritestage", "authentik_stages_email.emailstage",
                  "authentik_stages_user_login.userloginstage"):
        assert model not in own, f"{model} must be the volunteer sign-up's, not a copy"
    for clause in ("[authentik_stages_user_login.userloginstage, [name, databook-enrollment-login]]",
                   "[authentik_policies_expression.expressionpolicy, [name, databook-mark-email-verified]]",
                   "[authentik_policies_expression.expressionpolicy, [name, databook-enrollment-invitation-proves-inbox]]",
                   "[authentik_policies_expression.expressionpolicy, [name, databook-enrollment-terms-accepted]]"):
        assert clause in src, clause
    for prompt in ("affiliation", "interests", "why"):
        assert f"databook-enrollment-{prompt}]" not in src, f"the volunteer's optional {prompt} question is not asked"
    login = next(e for e in entries if e.get("id") == "b-login")
    verify = next(e for e in entries if e.get("id") == "b-verify")
    for b in (login, verify):
        assert b["attrs"] == {"evaluate_on_plan": False, "re_evaluate_policies": True}
    gates = [e for e in entries if e["model"] == "authentik_policies.policybinding"]
    assert len(gates) == 2
    assert [(g.get("attrs") or {}).get("negate", False) for g in gates] == [True, False], \
        "the email runs UNLESS the inbox is proven; the sign-in stage runs ONLY through the gate"


def test_everyone_signs_up_on_the_short_form():
    """Owner, 2026-11-15: "the short signup form should be the default form". The default sign-up
    asks the name, the email and the terms, titled "Join Databook" (not "as a volunteer"); the
    optional affiliation, interests and why prompts stay DEFINED (the databook_profile claim reads
    the answers people already gave) but no prompt stage asks them."""
    entries = _entries("databook-enrollment.yaml")
    flow = next(e for e in entries if e["model"] == "authentik_flows.flow")
    assert flow["attrs"]["title"] == "Join Databook"
    stage = next(e for e in entries if e["model"] == "authentik_stages_prompt.promptstage")
    src = open(os.path.join(BP, "databook-enrollment.yaml")).read()
    fields = re.search(r"^      fields: \[(.*)\]$", src, re.M).group(1)
    assert fields == "!KeyOf f-name, !KeyOf f-email, !KeyOf f-terms-text, !KeyOf f-terms", fields
    assert len(stage["attrs"]["fields"]) == 4
