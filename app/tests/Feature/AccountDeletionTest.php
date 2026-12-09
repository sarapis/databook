<?php

namespace Tests\Feature;

use App\Http\Middleware\VerifyCsrfToken;
use App\Identity\AccountDeletion;
use App\Identity\People;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * Delete your account (owner, 2026-12-04; App\Identity\AccountDeletion, POST /my/account/delete).
 * The api is a stub that records what the app sent (its half is api/tests/test_account_delete.py).
 * Pins: the card says what goes and what stays; DELETE typed or nothing happens; refused while
 * viewing as someone and for the last site admin; the api is asked first and a failure there
 * changes nothing here; then every grant ends, the accounts database's own rows go, the person row
 * stays disabled and scrubbed (credited "a former contributor"), the session ends and the person
 * is sent to Authentik's delete flow. Another person is untouched.
 */
class AccountDeletionTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const ISS = 'https://accounts.test/';
    private $server;
    private array $files = [];
    private string $log = '';

    protected function setUp(): void
    {
        parent::setUp();
        config([
            'identity.enabled' => true,
            'identity.issuer' => self::ISS,
            'cache.default' => 'array',
            'database.connections.accounts' => self::accountsConnection(),
            'apis.fapi_entry' => 'http://127.0.0.1:1',
            'services.resend.key' => '',
        ]);
        DB::purge('accounts');
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_02_000000_add_vendor_review_role.php', '2026_10_02_100000_create_role_signin.php',
                  '2026_10_03_000000_add_trusted_role.php', '2026_10_07_000000_create_volunteer_application.php', '2026_10_08_000000_project_scoped_grants.php',
                  '2026_10_16_000000_create_invitation.php', '2026_10_16_100000_add_invitation_authentik.php', '2026_10_16_200000_add_invitation_project.php',
                  '2026_10_20_000000_pro_grant.php', '2026_11_01_000000_project_admin_role.php', '2026_11_02_000000_email_subscription.php',
                  '2026_11_06_000000_only_admins_sign_in_strongly.php', '2026_11_09_000000_create_person_place_and_volunteer_interest.php',
                  '2026_11_13_000000_create_view_as_log.php', '2026_11_20_000000_person_email_unique.php', '2026_11_24_000000_access_model_roles.php',
                  '2026_12_02_000000_create_person_work.php', '2026_12_02_100000_create_person_about.php', '2026_12_02_200000_create_person_work_situation.php',
                  '2026_12_02_300000_create_person_record.php', '2026_12_03_000000_create_person_places.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
        Cache::flush();
    }

    protected function tearDown(): void
    {
        if ($this->server) {
            proc_terminate($this->server);
            proc_close($this->server);
        }
        foreach ($this->files as $f)
            if (file_exists($f))
                unlink($f);
        parent::tearDown();
    }

    private function api(array $routes, int $status = 200): void
    {
        $this->log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $r = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode($routes ?: (object) []));
        $port = $this->startStubApi(['API_RECORDER_LOG' => $this->log, 'API_RECORDER_ROUTES' => $r, 'API_RECORDER_STATUS' => (string) $status]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private function calls(): array
    {
        if ($this->log === '' || !file_exists($this->log))
            return [];
        return array_map(fn ($l) => json_decode($l, true), array_values(array_filter(explode("\n", (string) file_get_contents($this->log)))));
    }

    private function forgetCalls(): array
    {
        return array_values(array_filter($this->calls(), fn ($c) => $c['uri'] === '/my-account/forget'));
    }

    /** A person with their own rows in every accounts table this deletes from. */
    private function person(string $name, array $roles = []): int
    {
        $db = DB::connection('accounts');
        $email = strtolower($name) . '@example.org';
        $id = $db->table('person')->insertGetId(['email' => $email, 'display_name' => "$name Person", 'created_at' => now(),
            'public_attribution' => false, 'affiliation' => 'DCAS']);
        $db->table('identity')->insert(['person_id' => $id, 'issuer' => self::ISS, 'subject' => "sub-$name",
            'email' => $email, 'email_verified_at' => now(), 'linked_at' => now(), 'last_seen_at' => now()]);
        foreach ($roles as $r) {
            [$role, $scope] = array_pad(explode('@', $r, 2), 2, null);
            $db->table('grants')->insert(['person_id' => $id, 'role' => $role, 'scope' => $scope, 'granted_at' => now()]);
        }
        $db->table('email_subscription')->insert(['list' => 'databook', 'email' => $email, 'person_id' => $id, 'source' => 'footer',
            'created_at' => now(), 'subscribed_at' => now()]);
        $db->table('invitation')->insert(['email' => $email, 'token_hash' => hash('sha256', "invite-$name"), 'created_at' => now()]);
        $db->table('person_about')->insert(['person_id' => $id, 'topics' => '["budget"]', 'updated_at' => now()]);
        $db->table('person_work')->insert(['person_id' => $id, 'title_code' => '13632', 'org_id' => 170010069, 'updated_at' => now()]);
        return $id;
    }

    private function as(int $id): self
    {
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-$id", 'access_expires_at' => time() + 3600]]);
    }

    private function deleteAs(int $id, string $confirm = 'DELETE')
    {
        return $this->withoutMiddleware(VerifyCsrfToken::class)->as($id)->post('/my/account/delete', ['confirm' => $confirm]);
    }

    private function counts(int $id): array
    {
        $db = DB::connection('accounts');
        $email = $db->table('person')->where('id', $id)->value('email');
        return [
            'identity' => $db->table('identity')->where('person_id', $id)->count(),
            'live grants' => People::live($db->table('grants')->where('person_id', $id))->count(),
            'subscriptions' => $db->table('email_subscription')->where('person_id', $id)->count(),
            'invitations' => $db->table('invitation')->where('email', $email)->count(),
            'about' => $db->table('person_about')->where('person_id', $id)->count(),
            'work' => $db->table('person_work')->where('person_id', $id)->count(),
        ];
    }

    private const ALL_THERE = ['identity' => 1, 'live grants' => 1, 'subscriptions' => 1, 'invitations' => 1, 'about' => 1, 'work' => 1];

    public function test_the_card_says_what_goes_and_what_stays_and_asks_for_delete(): void
    {
        $this->api([]);
        $id = $this->person('Val', ['volunteer']);
        $this->as($id)->get('/my/account')->assertOk()
            ->assertSee('id="delete-account"', false)
            ->assertSee('Delete your account')
            ->assertSee('credited to &ldquo;a former contributor&rdquo;', false)
            ->assertSee('This cannot be undone.')
            ->assertSee('name="confirm"', false)
            ->assertSee('pattern="DELETE"', false)
            ->assertSee('>Delete my account<', false);
    }

    public function test_anything_but_delete_typed_changes_nothing(): void
    {
        $this->api(['/my-account/forget' => ['ok' => true, 'deleted' => []]]);
        $id = $this->person('Val', ['volunteer']);
        foreach (['', 'delete', 'yes'] as $typed)
            $this->deleteAs($id, $typed)->assertRedirect(route('identity.account') . '#delete-account')
                ->assertSessionHas('account_error', 'To delete your account, type DELETE in the box, in capitals.');
        $this->assertSame([], $this->forgetCalls());
        $this->assertSame(self::ALL_THERE, $this->counts($id));
    }

    public function test_deleting_ends_grants_removes_the_private_and_keeps_a_scrubbed_disabled_row(): void
    {
        $this->api(['/my-account/forget' => ['ok' => true, 'deleted' => ['annotations' => ['deleted' => 2]]]]);
        $val = $this->person('Val', ['volunteer']);
        $other = $this->person('Ola', ['admin']);

        $this->deleteAs($val)->assertRedirect('https://accounts.test/if/flow/databook-account-delete/');

        // The api was asked once, as Val (her token: the api deletes the token's person, no one else).
        $calls = $this->forgetCalls();
        $this->assertCount(1, $calls);
        $this->assertSame(['POST', "token-$val"], [$calls[0]['method'], $calls[0]['user']]);

        $this->assertSame(['identity' => 0, 'live grants' => 0, 'subscriptions' => 0, 'invitations' => 0, 'about' => 0, 'work' => 0],
            $this->counts($val));
        $db = DB::connection('accounts');
        $g = $db->table('grants')->where('person_id', $val)->first();
        $this->assertNotNull($g->revoked_at, 'the grant row stays, ended (the audit)');
        $this->assertStringContainsString("revoked by person:$val", $g->note);
        $row = $db->table('person')->where('id', $val)->first();
        $this->assertSame([AccountDeletion::CREDIT, "deleted-$val@deleted.invalid", true, null],
            [$row->display_name, $row->email, (bool) $row->public_attribution, $row->affiliation]);
        $this->assertNotNull($row->disabled_at);
        $this->assertSame('a former contributor', AccountDeletion::CREDIT);

        // Ola is untouched.
        $this->assertSame(self::ALL_THERE, $this->counts($other));
        $this->assertSame('Ola Person', $db->table('person')->where('id', $other)->value('display_name'));

        // Signed out here: the next page is a signed-out one.
        $this->get('/my/account')->assertRedirect();
        $this->assertNull(session('identity'));
    }

    public function test_signing_in_again_makes_a_new_empty_person_never_the_deleted_one(): void
    {
        $this->api(['/my-account/forget' => ['ok' => true, 'deleted' => []]]);
        $val = $this->person('Val', ['volunteer']);
        $this->deleteAs($val)->assertRedirect();
        $again = app(People::class)->signIn(self::ISS, (object) ['sub' => 'sub-Val', 'email' => 'val@example.org',
                                                                 'email_verified' => true, 'name' => 'Val Person']);
        $this->assertNotSame($val, (int) $again->id);
        $this->assertSame([], app(People::class)->grants((int) $again->id));
    }

    public function test_an_api_failure_changes_nothing_here_and_says_so(): void
    {
        $this->api([], 503);
        $id = $this->person('Val', ['volunteer']);
        $this->deleteAs($id)->assertRedirect(route('identity.account'))
            ->assertSessionHas('account_error', 'Your account could not be deleted just now. Nothing more was removed; please try again in a few minutes.');
        $this->assertCount(1, $this->forgetCalls());
        $this->assertSame(self::ALL_THERE, $this->counts($id));
        $this->assertNull(DB::connection('accounts')->table('person')->where('id', $id)->value('disabled_at'));
    }

    public function test_the_last_site_admin_is_refused_before_anything_is_deleted(): void
    {
        $this->api(['/my-account/forget' => ['ok' => true, 'deleted' => []]]);
        $ada = $this->person('Ada', ['admin']);
        $this->as($ada)->get('/my/account')->assertOk()
            ->assertSee("You are Databook's only site admin. Make someone else an admin before you delete your account.")
            ->assertDontSee('>Delete my account<', false);
        $this->deleteAs($ada)->assertRedirect(route('identity.account'))
            ->assertSessionHas('account_error', "You are Databook's only site admin. Make someone else an admin before you delete your account.");
        $this->assertSame([], $this->forgetCalls(), 'the api is never asked');
        $this->assertSame(self::ALL_THERE, $this->counts($ada));
    }

    public function test_an_admin_who_is_not_the_last_may_delete(): void
    {
        $this->api(['/my-account/forget' => ['ok' => true, 'deleted' => []]]);
        $ada = $this->person('Ada', ['admin']);
        $bea = $this->person('Bea', ['admin']);
        $this->deleteAs($ada)->assertRedirect('https://accounts.test/if/flow/databook-account-delete/');
        $this->assertSame(0, $this->counts($ada)['live grants']);
        $this->assertSame(1, $this->counts($bea)['live grants'], 'Bea is now the one admin');
    }

    public function test_viewing_as_someone_is_refused_and_touches_no_one(): void
    {
        $this->api(['/my-account/forget' => ['ok' => true, 'deleted' => []]]);
        $ada = $this->person('Ada', ['admin']);
        $bea = $this->person('Bea', ['admin']);
        $nora = $this->person('Nora', ['volunteer']);
        $log = DB::connection('accounts')->table('view_as_log')->insertGetId(['admin_person_id' => $ada, 'target_person_id' => $nora,
            'started_at' => now()]);
        $this->withoutMiddleware(VerifyCsrfToken::class)->withSession(['identity' => ['person_id' => $ada, 'access_token' => "token-$ada",
            'access_expires_at' => time() + 3600, 'view_as' => ['person_id' => $nora, 'log_id' => $log, 'by' => ['id' => $ada, 'name' => 'Ada'],
            'expires_at' => time() + 3600]]])->post('/my/account/delete', ['confirm' => 'DELETE'])->assertForbidden();
        $this->assertSame([], $this->forgetCalls());
        $this->assertSame(self::ALL_THERE, $this->counts($nora));
        $this->assertSame(self::ALL_THERE, $this->counts($ada));
        // ...and the rule itself, behind the request gate.
        $this->assertSame('An account is deleted only by its own person: stop viewing as someone first.',
            app(AccountDeletion::class)->refusal(['id' => $nora, 'viewing_as' => true]));
    }

    public function test_signed_out_is_sent_to_sign_in(): void
    {
        $this->withoutMiddleware(VerifyCsrfToken::class)->post('/my/account/delete', ['confirm' => 'DELETE'])
            ->assertRedirect(route('identity.signin', ['return' => '/my/account']));
    }
}
