<?php

namespace Tests\Feature;

use Firebase\JWT\JWT;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;
use Tests\TestCase;

/**
 * Sign-in through the IdP (app/Identity, docs/VOLUNTEER-ANNOTATION-PLAN.md §4.1),
 * against a FAKE IdP: a real RSA key signs real tokens, and Http::fake serves the
 * discovery document, the key set and the token endpoint. So every check below
 * runs the production verification code, and CI needs no external service.
 *
 * Each rejection test is the reintroduced absence of one check in OidcClient or
 * People: remove the check and exactly that test fails.
 */
class IdentityTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const ISS = 'https://accounts.test/';
    private const CLIENT = 'databook-web';

    private string $privatePem;
    private string $otherPrivatePem;
    private array $jwks;
    /** Claims the fake token endpoint puts in the next ID token. */
    private array $nextClaims = [];
    private string $nextKey = '';
    private string $nextKid = 'k1';
    private string $nextAccess = 'access-token-for-the-api';
    private int $nextExpiresIn = 3600;
    /** The refresh token the fake IdP issues at sign-in (null = none, as before offline_access). */
    private ?string $nextRefresh = 'refresh-0';
    /** Refresh grants the fake IdP has answered, and whether it refuses them. */
    private int $refreshes = 0;
    private bool $refuseRefresh = false;
    /** @var resource|null */
    private $server;
    private string $log = '';

    protected function tearDown(): void
    {
        if ($this->server) {
            proc_terminate($this->server);
            proc_close($this->server);
        }
        if ($this->log && file_exists($this->log))
            unlink($this->log);
        parent::tearDown();
    }

    /** The recording stub API (tests/stubs/api-recorder.php), as WorkspaceTest uses it. */
    private function recordingApi(): void
    {
        $this->log = tempnam(sys_get_temp_dir(), 'apirec');
        $port = $this->startStubApi(['API_RECORDER_LOG' => $this->log]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private function recorded(): array
    {
        $lines = array_filter(explode("\n", (string) file_get_contents($this->log)));
        return array_map(fn ($l) => json_decode($l, true), array_values($lines));
    }

    protected function setUp(): void
    {
        parent::setUp();

        config([
            'identity.enabled' => true,
            'identity.issuer' => self::ISS,
            'identity.internal_base' => null,
            'identity.client_id' => self::CLIENT,
            'identity.client_secret' => 's3cret',
            'identity.redirect_uri' => 'http://localhost/auth/callback',
            'cache.default' => 'array',
            'database.connections.accounts' => self::accountsConnection(),
        ]);
        DB::purge('accounts');
        Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_10_01_000000_create_accounts_tables.php', '--force' => true]);
        Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_10_20_000000_pro_grant.php', '--force' => true]);

        [$this->privatePem, $public] = $this->keypair();
        [$this->otherPrivatePem] = $this->keypair();
        $this->nextKey = $this->privatePem;
        $this->jwks = ['keys' => [$public + ['kid' => 'k1', 'use' => 'sig', 'alg' => 'RS256']]];

        Http::fake(function ($request) {
            $url = $request->url();
            if (str_contains($url, '.well-known/openid-configuration'))
                return Http::response([
                    'issuer' => self::ISS,
                    'authorization_endpoint' => 'https://accounts.test/application/o/authorize/',
                    'token_endpoint' => 'https://accounts.test/application/o/token/',
                    'jwks_uri' => 'https://accounts.test/application/o/databook-web/jwks/',
                    'end_session_endpoint' => 'https://accounts.test/application/o/databook-web/end-session/',
                ]);
            if (str_contains($url, '/jwks/'))
                return Http::response($this->jwks);
            if (str_contains($url, '/token/') && ($request->data()['grant_type'] ?? '') === 'refresh_token') {
                // Authentik spends a refresh token on first use and issues a new one.
                if ($this->refuseRefresh || ($request->data()['refresh_token'] ?? '') !== 'refresh-' . $this->refreshes)
                    return Http::response(['error' => 'invalid_grant'], 400);
                $this->refreshes++;
                return Http::response(['access_token' => 'renewed-access-' . $this->refreshes,
                    'refresh_token' => 'refresh-' . $this->refreshes, 'expires_in' => 3600, 'token_type' => 'Bearer']);
            }
            if (str_contains($url, '/token/'))
                return Http::response(array_filter([
                    'id_token' => JWT::encode($this->nextClaims, $this->nextKey, 'RS256', $this->nextKid),
                    'access_token' => $this->nextAccess,
                    'expires_in' => $this->nextExpiresIn,
                    'token_type' => 'Bearer',
                    'refresh_token' => $this->nextRefresh,
                ]));
            return Http::response('not faked', 500);
        });
    }

    // ── helpers ────────────────────────────────────────────────────────────

    private function keypair(): array
    {
        $key = openssl_pkey_new(['private_key_bits' => 2048, 'private_key_type' => OPENSSL_KEYTYPE_RSA]);
        openssl_pkey_export($key, $pem);
        $d = openssl_pkey_get_details($key)['rsa'];
        $b64 = fn ($bin) => rtrim(strtr(base64_encode($bin), '+/', '-_'), '=');
        return [$pem, ['kty' => 'RSA', 'n' => $b64($d['n']), 'e' => $b64($d['e'])]];
    }

    private function claims(array $over = []): array
    {
        return array_merge([
            'iss' => self::ISS,
            'aud' => self::CLIENT,
            'sub' => 'subject-1',
            'sid' => 'idp-session-1',
            'email' => 'Vol@Example.org',
            'email_verified' => true,
            'name' => 'Val Volunteer',
            'iat' => time(),
            'exp' => time() + 300,
        ], $over);
    }

    /** Run /sign-in, then the callback with the state and nonce it issued. */
    private function signIn(array $claimOverrides = [], ?string $return = '/my/account', ?callable $tamper = null)
    {
        $start = $this->get('/sign-in' . ($return !== null ? '?return=' . urlencode($return) : ''));
        $start->assertRedirect();
        $flow = session('oidc_flow');
        // ⚠ array_merge, not `+`: with `+` the LEFT side wins, so an override of
        // the nonce would silently never apply (it did, and the nonce test passed
        // for the wrong reason until this was fixed).
        $this->nextClaims = $this->claims(array_merge(['nonce' => $flow['nonce']], $claimOverrides));
        $query = ['code' => 'the-code', 'state' => $flow['state']];
        if ($tamper)
            $query = $tamper($query, $flow);
        return $this->get('/auth/callback?' . http_build_query($query));
    }

    private function personCount(): int
    {
        return DB::connection('accounts')->table('person')->count();
    }

    // ── off by default ─────────────────────────────────────────────────────

    public function test_every_identity_route_404s_while_identity_is_off(): void
    {
        config(['identity.enabled' => false]);
        $this->get('/sign-in')->assertNotFound();
        $this->get('/auth/callback?code=x&state=y')->assertNotFound();
        $this->get('/my/account')->assertNotFound();
        $this->get('/signed-out')->assertNotFound();
        $this->withoutMiddleware(\App\Http\Middleware\VerifyCsrfToken::class)->post('/sign-out')->assertNotFound();
        $this->post('/auth/backchannel-logout', ['logout_token' => 'x'])->assertNotFound();
    }

    public function test_the_header_shows_no_sign_in_while_identity_is_off(): void
    {
        config(['identity.enabled' => false]);
        $html = view('sub.menubar', ['active' => 'about'])->render();
        $this->assertStringNotContainsString('db-usermenu', $html);
        config(['identity.enabled' => true]);
        $html = view('sub.menubar', ['active' => 'about'])->render();
        $this->assertStringContainsString('db-usermenu-signin', $html);
    }

    // ── the happy path ─────────────────────────────────────────────────────

    public function test_sign_up_opens_the_sign_up_flow_and_comes_back_signed_in(): void
    {
        $location = $this->get('/sign-up?return=' . urlencode('/my/welcome'))->assertRedirect()->headers->get('Location');
        $this->assertStringStartsWith((string) config('identity.signup_url') . '?', $location);
        parse_str((string) parse_url($location, PHP_URL_QUERY), $q);
        $flow = session('oidc_flow');
        $this->assertSame([$flow['state'], 'S256', '/my/welcome'], [$q['state'], $q['code_challenge_method'], $flow['return']]);
        // The flow's `next` is the authorization request itself, relative, so Authentik ends the sign-up by signing in.
        $this->assertStringStartsWith('/', $q['next']);
        parse_str((string) parse_url($q['next'], PHP_URL_QUERY), $n);
        $this->assertSame([$flow['state'], $flow['nonce'], self::CLIENT], [$n['state'], $n['nonce'], $n['client_id']]);
        // ...and its callback is the ordinary one: the person lands signed in.
        $this->nextClaims = $this->claims(['nonce' => $flow['nonce']]);
        $this->get('/auth/callback?' . http_build_query(['code' => 'the-code', 'state' => $flow['state']]))->assertRedirect('/my/welcome');
        config(['identity.enabled' => false]);
        $this->get('/sign-up')->assertNotFound();
    }

    public function test_my_feed_signed_out_offers_the_sign_up_not_the_sign_in(): void
    {
        $html = $this->get('/news/my-feed')->assertOk()->getContent();
        $this->assertStringContainsString(e(route('identity.signup', ['return' => '/my/welcome'])), $html);
        $this->assertStringNotContainsString(e(route('identity.signin', ['return' => '/my/welcome'])), $html);
    }

    public function test_sign_in_sends_the_browser_to_the_idp_with_pkce_state_and_nonce(): void
    {
        $resp = $this->get('/sign-in');
        $location = $resp->headers->get('Location');
        $this->assertStringStartsWith('https://accounts.test/application/o/authorize/?', $location);
        parse_str(parse_url($location, PHP_URL_QUERY), $q);
        $this->assertSame('code', $q['response_type']);
        $this->assertSame('S256', $q['code_challenge_method']);
        $flow = session('oidc_flow');
        $this->assertSame($flow['state'], $q['state']);
        $this->assertSame($flow['nonce'], $q['nonce']);
        $expected = rtrim(strtr(base64_encode(hash('sha256', $flow['verifier'], true)), '+/', '-_'), '=');
        $this->assertSame($expected, $q['code_challenge']);
    }

    public function test_a_first_sign_in_creates_a_person_with_no_grant_and_returns_them(): void
    {
        $this->signIn([], '/research/digital-reform')->assertRedirect('/research/digital-reform');

        $person = DB::connection('accounts')->table('person')->first();
        $this->assertSame('vol@example.org', $person->email);
        $this->assertSame('Val Volunteer', $person->display_name);
        $this->assertSame(0, DB::connection('accounts')->table('grants')->count(), 'sign-up must grant nothing');
        $this->assertSame($person->id, session('identity.person_id'));

        // The code was exchanged with the verifier this sign-in created, over
        // client authentication.
        Http::assertSent(fn ($r) => str_contains($r->url(), '/token/')
            && $r['grant_type'] === 'authorization_code' && !empty($r['code_verifier'])
            && $r->hasHeader('Authorization'));

        $this->get('/my/account')->assertOk()->assertSee('An admin will approve your account', false);
    }

    public function test_my_account_shows_how_the_person_can_sign_in(): void
    {
        // Authentik's view at sign-in (databook_profile.sign_in): connected
        // providers and a passkey count. Junk is dropped, never rendered.
        $this->signIn(['databook_profile' => ['affiliation' => '', 'interests' => '', 'why' => '',
            'sign_in' => ['providers' => ['Google', '<script>x</script>', 7], 'passkeys' => 1]]]);
        $page = $this->get('/my/account')->assertOk();
        $page->assertSee('Connected: Google.', false)->assertSee('You have 1 passkey on this account.', false)
            ->assertDontSee('<script>x</script>', false)->assertDontSee('>Connect Google<', false)
            ->assertSee('>Connect GitHub<', false)->assertSee('>Connect LinkedIn<', false)
            ->assertSee('refresh</a>', false);
    }

    public function test_without_the_claim_my_account_offers_to_connect(): void
    {
        $this->signIn();
        $page = $this->get('/my/account')->assertOk()->assertDontSee('Connected:', false)->assertDontSee('refresh</a>', false);
        foreach (['google' => 'Google', 'github' => 'GitHub', 'linkedin' => 'LinkedIn'] as $slug => $name)
            $page->assertSee('href="' . rtrim(self::ISS, '/') . "/source/oauth/login/$slug/\">Connect $name<", false);
    }

    public function test_connecting_never_goes_through_authentiks_settings_page(): void
    {
        // Databook people are Authentik EXTERNAL users: /if/user/ refuses them and
        // sends them back to /my/account, so a link there does nothing (the
        // "Connect another or manage" button, 2026-10-04).
        $this->signIn(['databook_profile' => ['sign_in' => ['providers' => ['Google'], 'passkeys' => 0]]]);
        $page = $this->get('/my/account')->assertOk()->assertDontSee('/if/user/', false);
        // Coming back from a connect lands here with Authentik's "#/settings"
        // fragment; the page then re-reads the sign-in methods.
        $page->assertSee("location.hash.indexOf('#/settings') === 0", false)
            ->assertSee('sign-in?return=%2Fmy%2Faccount");', false);
    }

    public function test_an_admin_is_not_offered_linkedin(): void
    {
        // LinkedIn can never sign an admin in (only site admins need strong sign-in,
        // owner 2026-11-06), so connecting it is no use.
        $this->signIn();
        DB::connection('accounts')->table('grants')->insert(['person_id' => session('identity.person_id'),
            'role' => 'admin', 'granted_at' => now()]);
        $this->get('/my/account')->assertOk()->assertSee('>Connect Google<', false)
            ->assertSee('>Connect GitHub<', false)->assertDontSee('>Connect LinkedIn<', false);
    }

    public function test_the_account_pages_load_no_google_analytics(): void
    {
        // The privacy note promises GA stays off /my, /review and /admin. The
        // positive half (a public page still loads it) is in LegalPagesTest.
        $this->signIn();
        $this->get('/my/account')->assertOk()->assertDontSee('googletagmanager.com', false);
    }

    public function test_a_follow_link_page_loads_no_google_analytics_and_sends_no_referer(): void
    {
        // Every GET under /follow/ is a follower's bearer link (confirm, stop, stop-all, manage,
        // postings): GA would record the address and the Referer would hand it to the next host.
        config(['apis.fapi_entry' => 'http://127.0.0.1:1', 'apis.fapi_admin_entry' => 'http://127.0.0.1:1', 'cache.default' => 'array']);
        foreach (['/follow/confirm/tok123', '/follow/stop-all/h123/sig123', '/follow/manage/h123/sig123',
                  '/follow/stop/7/sig123', '/follow/off/7/sig123'] as $path) {
            $html = $this->get($path)->getContent();
            $this->assertStringContainsString('<meta name="referrer" content="no-referrer">', $html, $path);
            $this->assertStringNotContainsString('googletagmanager.com', $html, $path);
        }
    }

    // ── GA sign_up: one per account made (App\Custom\AccountEvent) ─────────

    private const SIGN_UP = "gtag('event', 'sign_up', {method: ";

    /** A public page's HTML (GA loads there; /my never). */
    private function publicPage(): string
    {
        config(['apis.fapi_entry' => 'http://127.0.0.1:1']);
        return $this->get('/glossary')->assertOk()->getContent();
    }

    public function test_the_sign_in_that_makes_an_account_sends_sign_up_once_on_the_next_public_page(): void
    {
        // A new account with nowhere particular to go gets the optional welcome step (WORKSPACE-PLAN §7).
        $this->signIn()->assertRedirect(route('my.welcome'));
        $this->assertSame(1, $this->personCount());
        $this->get('/my/account')->assertOk()->assertDontSee('sign_up', false);   // GA never loads on /my, and keeps it
        $this->assertStringContainsString(self::SIGN_UP . '"account"});', $this->publicPage());
        $this->assertStringNotContainsString('sign_up', $this->publicPage(), 'a reload sends nothing more');
        $this->assertStringNotContainsString('Vol@Example.org', $this->get('/glossary')->getContent(), 'no address in an event');
        // Signing in again finds the person: no second sign_up.
        $this->post('/sign-out');
        $this->signIn();
        $this->assertSame(1, $this->personCount());
        $this->assertStringNotContainsString('sign_up', $this->publicPage());
    }

    public function test_a_follower_or_reply_account_signing_in_first_time_sends_no_second_sign_up(): void
    {
        // That account was made (and counted) when they confirmed their follow.
        Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_11_25_000000_person_made_by.php', '--force' => true]);
        DB::connection('accounts')->table('person')->insert(['email' => 'vol@example.org', 'display_name' => '', 'created_at' => now(), 'made_by' => 'follow']);
        $this->signIn();
        $this->assertSame(1, $this->personCount());
        $this->assertStringNotContainsString('sign_up', $this->publicPage());
    }

    public function test_an_invited_person_s_new_account_is_sign_up_by_invitation(): void
    {
        foreach (['2026_10_16_000000_create_invitation.php', '2026_10_16_200000_add_invitation_project.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
        DB::connection('accounts')->table('invitation')->insert(['email' => 'vol@example.org', 'token_hash' => str_repeat('a', 64),
            'created_at' => now(), 'project' => 'undata', 'project_context' => '{"project":"undata"}']);
        $this->signIn([], '/my/account');
        $this->assertStringContainsString(self::SIGN_UP . '"invitation"});', $this->publicPage());
    }

    public function test_a_person_invited_to_answer_lands_on_the_questions_waiting_once(): void
    {
        // Decision 46: Authentik ends the sign-up on /my/account, which sends the new person
        // through /sign-in?return=/my/account; their first sign-in goes to the questions instead.
        foreach (['2026_10_16_000000_create_invitation.php', '2026_10_16_200000_add_invitation_project.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
        DB::connection('accounts')->table('invitation')->insert(['email' => 'vol@example.org', 'token_hash' => str_repeat('a', 64),
            'created_at' => now(), 'project' => 'undata', 'project_context' => '{"project":"undata"}']);
        $this->signIn([], '/my/account')->assertRedirect('/sites/undata/questions?waiting=1');
        $this->post('/sign-out');
        $this->signIn([], '/my/account')->assertRedirect('/my/account');
    }

    public function test_an_invited_person_on_their_way_somewhere_keeps_going_there(): void
    {
        foreach (['2026_10_16_000000_create_invitation.php', '2026_10_16_200000_add_invitation_project.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
        DB::connection('accounts')->table('invitation')->insert(['email' => 'vol@example.org', 'token_hash' => str_repeat('b', 64),
            'created_at' => now(), 'project' => 'undata', 'project_context' => '{"project":"undata"}']);
        $this->signIn([], '/research/digital-reform')->assertRedirect('/research/digital-reform');
    }

    public function test_signing_in_again_reaches_the_same_person(): void
    {
        $this->signIn();
        $this->post('/sign-out');
        $this->signIn(['name' => 'Renamed']);
        $this->assertSame(1, $this->personCount());
    }

    public function test_a_new_subject_with_the_same_verified_email_is_the_same_person(): void
    {
        $this->signIn();
        $this->signIn(['sub' => 'subject-2', 'email' => 'vol@example.org']);
        $this->assertSame(1, $this->personCount());
        $this->assertSame(2, DB::connection('accounts')->table('identity')->count());
    }

    // ── each check in OidcClient / People, reintroduced as its absence ─────

    public function test_a_callback_with_the_wrong_state_is_refused(): void
    {
        $this->signIn([], '/my/account', fn ($q) => ['state' => 'forged'] + $q)->assertStatus(400);
        $this->assertSame(0, $this->personCount());
    }

    public function test_a_callback_cannot_be_replayed(): void
    {
        // The SAME callback URL twice in the same session: the second must find
        // no flow. (Signing out in between would clear it regardless, which is
        // why an earlier version of this test proved nothing.)
        $captured = null;
        $this->signIn([], '/my/account', function ($q) use (&$captured) { return $captured = $q; })
            ->assertRedirect(route('my.welcome'));          // a new account: the welcome step
        $this->get('/auth/callback?' . http_build_query($captured))->assertStatus(400);
    }

    public function test_a_token_with_another_sign_ins_nonce_is_refused(): void
    {
        $this->signIn(['nonce' => 'someone-elses'])->assertStatus(400);
        $this->assertSame(0, $this->personCount());
    }

    /** Review 2026-11-14 L1: with no access token the api would get the machine key alone. */
    public function test_a_sign_in_with_no_access_token_is_refused(): void
    {
        $this->nextAccess = '';
        $this->signIn()->assertStatus(400);
        $this->assertSame(0, $this->personCount());
        $this->assertNull(session('identity'));
    }

    public function test_a_token_from_another_issuer_is_refused(): void
    {
        $this->signIn(['iss' => 'https://evil.test/'])->assertStatus(400);
        $this->assertSame(0, $this->personCount());
    }

    public function test_a_token_for_another_client_is_refused(): void
    {
        $this->signIn(['aud' => 'some-other-app'])->assertStatus(400);
        $this->assertSame(0, $this->personCount());
    }

    public function test_a_token_with_several_audiences_needs_us_as_the_authorised_party(): void
    {
        $this->signIn(['aud' => [self::CLIENT, 'other'], 'azp' => 'other'])->assertStatus(400);
        $this->assertSame(0, $this->personCount());
    }

    public function test_an_expired_token_is_refused(): void
    {
        $this->signIn(['iat' => time() - 3600, 'exp' => time() - 600])->assertStatus(400);
        $this->assertSame(0, $this->personCount());
    }

    public function test_a_token_signed_by_a_key_the_idp_does_not_publish_is_refused(): void
    {
        $this->nextKey = $this->otherPrivatePem;
        $this->signIn()->assertStatus(400);
        $this->assertSame(0, $this->personCount());
    }

    public function test_an_unverified_email_reaches_no_person(): void
    {
        $this->signIn(['email_verified' => false])->assertStatus(400);
        $this->assertSame(0, $this->personCount());
    }

    public function test_the_return_path_cannot_leave_the_site(): void
    {
        // The first sign-in makes the account (it lands on the welcome step); the refusals are on later ones.
        $this->signIn([], '//evil.test/x')->assertRedirect(route('my.welcome'));
        foreach (['//evil.test/x', 'https://evil.test', '/\\evil.test', "/x\r\nLocation: https://evil.test"] as $bad) {
            $this->post('/sign-out');
            // Refused, so it lands where a sign-in with no return lands: the dashboard.
            $this->signIn([], $bad)->assertRedirect('/my');
        }
    }

    // ── sessions ───────────────────────────────────────────────────────────

    public function test_a_disabled_account_is_signed_out_on_its_next_request(): void
    {
        $this->signIn();
        DB::connection('accounts')->table('person')->update(['disabled_at' => now()]);
        $this->get('/my/account')->assertRedirect();
        $this->assertNull(session('identity'));
    }

    public function test_a_revoked_grant_takes_effect_on_the_next_page(): void
    {
        $this->signIn();
        $id = DB::connection('accounts')->table('person')->value('id');
        DB::connection('accounts')->table('grants')->insert(['person_id' => $id, 'role' => 'volunteer', 'granted_at' => now()]);
        $this->get('/my/account')->assertSee('Volunteer');
        DB::connection('accounts')->table('grants')->update(['revoked_at' => now()]);
        $this->get('/my/account')->assertSee('An admin will approve your account', false);
    }

    public function test_sign_out_ends_the_session_and_goes_to_the_idp(): void
    {
        $this->signIn();
        $this->post('/sign-out')->assertRedirect()
            ->assertHeader('Location', 'https://accounts.test/application/o/databook-web/end-session/?id_token_hint='
                . urlencode(JWT::encode($this->nextClaims, $this->privatePem, 'RS256', 'k1')));
        $this->assertNull(session('identity'));
    }

    private function logoutToken(array $over = [], array $headers = ['typ' => 'logout+jwt']): string
    {
        $claims = array_merge([
            'iss' => self::ISS, 'aud' => self::CLIENT, 'iat' => time(), 'exp' => time() + 120,
            'jti' => bin2hex(random_bytes(8)), 'sid' => 'idp-session-1',
            'events' => ['http://schemas.openid.net/event/backchannel-logout' => new \stdClass()],
        ], $over);
        return JWT::encode($claims, $this->privatePem, 'RS256', 'k1', $headers);
    }

    public function test_signing_out_ends_on_a_page_that_says_so(): void
    {
        // Authentik's sign-out flow redirects here (databook-branding.yaml); it
        // used to be the home page, with no sign it had worked.
        $this->get('/signed-out')->assertOk()
            ->assertSee("You're signed out", false)->assertSee('Sign in again', false);
    }

    public function test_a_page_needing_a_role_explains_itself_instead_of_a_bare_403(): void
    {
        // A new sign-up has no grant, so the review Workspace is a 403: it was
        // Laravel's bare "403 | Forbidden" with no header and no way on.
        $this->signIn();
        $page = $this->get('/review')->assertForbidden();
        $page->assertSee("This page needs a role your account doesn't have", false)
            ->assertSee('Your account', false)->assertSee('Go home', false);
    }

    public function test_a_back_channel_logout_ends_the_session_it_names(): void
    {
        $this->signIn();
        $sessionId = session()->getId();
        $handler = app('session')->driver()->getHandler();
        $this->assertNotSame('', (string) $handler->read($sessionId));

        $this->post('/auth/backchannel-logout', ['logout_token' => $this->logoutToken()])
            ->assertOk()->assertHeader('Cache-Control', 'no-store, private');
        $this->assertSame('', (string) $handler->read($sessionId));
    }

    public function test_an_id_token_cannot_be_replayed_as_a_logout_token(): void
    {
        $this->signIn();
        $idToken = session('identity.id_token');
        $this->post('/auth/backchannel-logout', ['logout_token' => $idToken])->assertStatus(400);
    }

    public function test_a_logout_token_must_carry_the_logout_typ(): void
    {
        // Every claim right, only the header's typ wrong: isolates that one check.
        $this->post('/auth/backchannel-logout', ['logout_token' => $this->logoutToken([], ['typ' => 'JWT'])])
            ->assertStatus(400);
    }

    public function test_a_logout_token_without_the_event_or_with_a_nonce_is_refused(): void
    {
        $this->post('/auth/backchannel-logout', ['logout_token' => $this->logoutToken(['events' => new \stdClass()])])->assertStatus(400);
        $this->post('/auth/backchannel-logout', ['logout_token' => $this->logoutToken(['nonce' => 'n'])])->assertStatus(400);
        $this->post('/auth/backchannel-logout', ['logout_token' => $this->logoutToken(['aud' => 'other'])])->assertStatus(400);
    }

    // ── passkeys (decision 17) ─────────────────────────────────────────────

    public function test_the_account_page_offers_a_passkey_and_tells_privileged_people_why(): void
    {
        $this->signIn();
        $this->get('/my/account')->assertOk()
            ->assertSee('https://accounts.test/if/flow/databook-passkey-setup/', false)
            ->assertDontSee('before you sign out');
        DB::connection('accounts')->table('grants')->insert([
            'person_id' => session('identity.person_id'), 'role' => 'admin', 'granted_at' => now()]);
        $this->get('/my/account')->assertSee('before you sign out');
    }

    // ── the sign-up answers (decision 16) ──────────────────────────────────

    private function answers(): array
    {
        return (array) DB::connection('accounts')->table('person')
            ->first(['affiliation', 'interests', 'motivation']);
    }

    public function test_sign_in_asks_for_the_sign_up_answers(): void
    {
        parse_str(parse_url($this->get('/sign-in')->headers->get('Location'), PHP_URL_QUERY), $q);
        $this->assertContains('databook_profile', explode(' ', $q['scope']));
    }

    public function test_the_sign_up_answers_are_copied_at_sign_in(): void
    {
        $this->signIn(['databook_profile' => ['affiliation' => ' BetaNYC ', 'interests' => 'procurement', 'why' => 'to help']]);
        $this->assertSame(['affiliation' => 'BetaNYC', 'interests' => 'procurement', 'motivation' => 'to help'], $this->answers());
    }

    public function test_a_token_without_the_claim_leaves_the_answers_alone(): void
    {
        $this->signIn(['databook_profile' => ['affiliation' => 'BetaNYC', 'interests' => '', 'why' => '']]);
        $this->post('/sign-out');
        $this->signIn();                                   // no databook_profile claim
        $this->assertSame('BetaNYC', $this->answers()['affiliation']);
    }

    public function test_a_blank_answer_clears_it(): void
    {
        $this->signIn(['databook_profile' => ['affiliation' => 'BetaNYC', 'interests' => 'x', 'why' => 'y']]);
        $this->post('/sign-out');
        $this->signIn(['databook_profile' => ['affiliation' => '', 'interests' => 'x', 'why' => 'y']]);
        $this->assertNull($this->answers()['affiliation']);
    }

    public function test_answers_are_cleaned_and_bounded(): void
    {
        $this->signIn(['databook_profile' => ['affiliation' => "Beta\x07NYC" . str_repeat('a', 400), 'interests' => ['not', 'a', 'string'], 'why' => 'ok']]);
        $a = $this->answers();
        $this->assertStringStartsWith('BetaNYC', $a['affiliation']);
        $this->assertSame(300, mb_strlen($a['affiliation']));
        $this->assertNull($a['interests']);
    }

    // ── the api sees the person, not a forwarded name ──────────────────────

    public function test_the_access_token_is_kept_server_side_at_sign_in(): void
    {
        $this->signIn();
        $this->assertSame('access-token-for-the-api', session('identity.access_token'));
        $this->assertEqualsWithDelta(time() + 3600, session('identity.access_expires_at'), 5);
    }

    public function test_workspace_calls_forward_the_signed_in_persons_token(): void
    {
        $this->recordingApi();
        $this->signIn();
        // /review needs the reviewer role (RequireWorkspaceRole).
        DB::connection('accounts')->table('grants')->insert([
            'person_id' => session('identity.person_id'), 'role' => 'reviewer', 'granted_at' => now()]);
        $this->get('/review');
        $calls = $this->recorded();
        $this->assertNotEmpty($calls, 'the review page made no api call');
        foreach ($calls as $c)
            $this->assertSame('access-token-for-the-api', $c['user'], $c['uri']);
    }

    public function test_no_token_is_forwarded_when_identity_is_off(): void
    {
        // Signed in, then identity switched off: the workspace refuses outright, even
        // with a Basic credential (review 2026-11-14 L30), so the stored token cannot
        // ride along because nothing reaches the api at all.
        $this->recordingApi();
        $this->signIn();
        config(['identity.enabled' => false]);
        $this->withServerVariables(['PHP_AUTH_USER' => 'basic-auth-reviewer'])->get('/review')->assertForbidden();
        $this->assertSame([], $this->recorded());
    }

    public function test_signed_out_the_review_pages_send_you_to_sign_in_and_call_nothing(): void
    {
        $this->recordingApi();
        $this->get('/review')->assertRedirect('/sign-in?return=%2Freview');
        $this->assertSame([], $this->recorded());
    }

    public function test_an_expired_access_token_signs_the_person_out_and_forwards_nothing(): void
    {
        $this->recordingApi();
        $this->nextExpiresIn = 1;
        $this->nextRefresh = null;   // nothing to renew with
        $this->signIn();
        // The middleware reads time(), which Laravel's travel() does not move, so
        // age the stored expiry directly.
        session(['identity.access_expires_at' => time() - 1]);
        // Signed out by the expiry, so /review sends them to sign in and calls nothing.
        $this->get('/review')->assertRedirect('/sign-in?return=%2Freview');
        $this->assertNull(session('identity'));
        $this->assertSame([], $this->recorded());
    }

    // ── staying signed in (owner, 2026-11-09: a sign-in lasts 30 days, not an hour) ──

    public function test_sign_in_asks_for_a_refresh_token_and_keeps_it_server_side(): void
    {
        parse_str(parse_url($this->get('/sign-in')->headers->get('Location'), PHP_URL_QUERY), $q);
        $this->assertContains('offline_access', explode(' ', $q['scope']));
        $this->signIn();
        $this->assertSame('refresh-0', session('identity.refresh_token'));
        $this->assertStringContainsString("env('SESSION_LIFETIME', 43200)", file_get_contents(config_path('session.php')));
    }

    public function test_an_expired_access_token_is_renewed_and_the_person_stays_signed_in(): void
    {
        $this->recordingApi();
        $this->signIn();
        DB::connection('accounts')->table('grants')->insert([
            'person_id' => session('identity.person_id'), 'role' => 'reviewer', 'granted_at' => now()]);
        session(['identity.access_expires_at' => time() - 1]);
        $this->get('/review')->assertOk();
        $this->assertSame(1, $this->refreshes);
        $this->assertSame('renewed-access-1', session('identity.access_token'));
        $this->assertSame('refresh-1', session('identity.refresh_token'));
        $this->assertEqualsWithDelta(time() + 3600, session('identity.access_expires_at'), 5);
        $calls = $this->recorded();
        $this->assertNotEmpty($calls, 'the review page made no api call');
        foreach ($calls as $c)
            $this->assertSame('renewed-access-1', $c['user'], $c['uri']);
    }

    public function test_a_token_about_to_expire_is_renewed_before_it_lapses(): void
    {
        $this->signIn();
        session(['identity.access_expires_at' => time() + 30]);
        $this->get('/my/account')->assertOk();
        $this->assertSame(1, $this->refreshes);
        $this->assertSame('renewed-access-1', session('identity.access_token'));
    }

    public function test_a_second_request_with_the_spent_refresh_token_takes_the_first_ones_answer(): void
    {
        // Two tabs, one stale session copy: the IdP has spent refresh-0, so asking again
        // would be refused and sign the person out. The first answer is reused instead.
        $this->signIn();
        session(['identity.access_expires_at' => time() - 1]);
        $this->get('/my/account')->assertOk();
        session(['identity.refresh_token' => 'refresh-0', 'identity.access_expires_at' => time() - 1]);
        $this->get('/my/account')->assertOk();
        $this->assertSame(1, $this->refreshes);
        $this->assertSame('renewed-access-1', session('identity.access_token'));
        $this->assertNotNull(session('identity.person_id'));
    }

    public function test_a_refused_renewal_signs_the_person_out_and_forwards_nothing(): void
    {
        // Signed out at accounts.databook.nyc, or 30 days passed: the IdP refuses.
        $this->recordingApi();
        $this->signIn();
        $this->refuseRefresh = true;
        session(['identity.access_expires_at' => time() - 1]);
        $this->get('/review')->assertRedirect('/sign-in?return=%2Freview');
        $this->assertNull(session('identity'));
        $this->assertSame([], $this->recorded());
    }

    public function test_a_refused_early_renewal_keeps_the_still_valid_token(): void
    {
        $this->signIn();
        $this->refuseRefresh = true;
        session(['identity.access_expires_at' => time() + 30]);
        $this->get('/my/account')->assertOk();
        $this->assertSame('access-token-for-the-api', session('identity.access_token'));
        $this->assertNotNull(session('identity.person_id'));
    }

    // ── the invariant ──────────────────────────────────────────────────────

    public function test_no_self_service_path_produces_a_grant(): void
    {
        $this->signIn();
        $this->signIn(['sub' => 'subject-2', 'email' => 'other@example.org']);
        $this->get('/my/account');
        $this->post('/sign-out');
        $this->assertSame(2, $this->personCount());
        $this->assertSame(0, DB::connection('accounts')->table('grants')->count());
    }
}
