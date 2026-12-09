<?php

namespace Tests\Feature;

use App\Identity\AuthentikInvitations;
use App\Identity\Invitations;
use App\Identity\People;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;
use RuntimeException;
use Tests\TestCase;

/**
 * Review 2026-11-20 L26: one person per address, and a role invitation grants only while it
 * lasts. Runs on sqlite and, in CI, on Postgres 17 (self::accountsConnection()).
 */
class AccountsAddressTest extends TestCase
{
    private const ISS = 'https://accounts.test/';

    private function migrate(bool $unique = true): void
    {
        config(['database.connections.accounts' => self::accountsConnection(), 'cache.default' => 'array',
                'apis.fapi_entry' => 'http://127.0.0.1:1']);
        \Illuminate\Support\Facades\Http::fake(fn () => \Illuminate\Support\Facades\Http::response('', 500));
        DB::purge('accounts');
        $ms = ['2026_10_01_000000_create_accounts_tables.php', '2026_10_02_100000_create_role_signin.php', '2026_10_03_000000_add_trusted_role.php',
               '2026_10_08_000000_project_scoped_grants.php', '2026_10_16_000000_create_invitation.php', '2026_10_16_100000_add_invitation_authentik.php',
               '2026_10_16_200000_add_invitation_project.php', '2026_10_20_000000_pro_grant.php', '2026_11_01_000000_project_admin_role.php', '2026_11_24_000000_access_model_roles.php', '2026_11_06_000000_only_admins_sign_in_strongly.php'];
        if ($unique)
            $ms[] = '2026_11_20_000000_person_email_unique.php';
        foreach ($ms as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
    }

    private function claims(string $sub, string $email): object
    {
        return (object) ['sub' => $sub, 'email' => $email, 'email_verified' => true, 'name' => 'Sam'];
    }

    private function people(): int
    {
        return DB::connection('accounts')->table('person')->count();
    }

    public function test_the_index_holds_one_person_per_address_whatever_its_case(): void
    {
        $this->migrate();
        $db = DB::connection('accounts');
        $db->table('person')->insert(['email' => 'sam@example.org', 'display_name' => 'Sam', 'created_at' => now()]);
        // what holderOf does when a racing request inserted first: nothing, then read the holder back
        $db->table('person')->insertOrIgnore(['email' => 'sam@example.org', 'display_name' => '', 'created_at' => now()]);
        $this->assertSame(1, $this->people());
        $this->expectException(\Illuminate\Database\QueryException::class);
        $db->table('person')->insert(['email' => 'SAM@example.org', 'display_name' => 'x', 'created_at' => now()]);
    }

    public function test_two_subjects_and_a_reply_for_one_address_reach_one_person(): void
    {
        $this->migrate();
        $people = app(People::class);
        $a = $people->signIn(self::ISS, $this->claims('sub-1', 'Sam@Example.org'));
        $b = $people->signIn(self::ISS, $this->claims('sub-2', 'sam@example.org'));
        $c = $people->forReplyAddress('SAM@example.org');
        $this->assertSame([$a->id, $a->id], [$b->id, $c->id]);
        $this->assertSame(1, $this->people());
        $this->assertSame(2, DB::connection('accounts')->table('identity')->count());
    }

    public function test_an_address_two_people_already_hold_is_never_given_a_third(): void
    {
        // Possible only before the index (the migration refuses while they stand): the old code
        // inserted a third person for a new subject.
        $this->migrate(unique: false);
        $db = DB::connection('accounts');
        foreach ([1, 2] as $i)
            $db->table('person')->insert(['email' => 'dup@example.org', 'display_name' => "D$i", 'created_at' => now()]);
        $people = app(People::class);
        $this->assertNull($people->forReplyAddress('dup@example.org'));
        try {
            $people->signIn(self::ISS, $this->claims('sub-9', 'dup@example.org'));
            $this->fail('a third person was made for an address two people hold');
        } catch (RuntimeException $e) {
            $this->assertStringContainsString('more than one account', $e->getMessage());
        }
        $this->assertSame(2, $this->people());
        // ... and the migration refuses to build the index over them, naming ids, never the address
        try {
            (require base_path('database/migrations/2026_11_20_000000_person_email_unique.php'))->up();
            $this->fail('the migration built the index over duplicates');
        } catch (RuntimeException $e) {
            $this->assertStringContainsString('held by more than one person', $e->getMessage());
            $this->assertStringNotContainsString('dup@example.org', $e->getMessage());
        }
    }

    public function test_an_idp_address_another_person_holds_is_not_copied_onto_this_one(): void
    {
        $this->migrate();
        $people = app(People::class);
        $sam = $people->signIn(self::ISS, $this->claims('sub-1', 'sam@example.org'));
        $kim = $people->signIn(self::ISS, $this->claims('sub-2', 'kim@example.org'));
        // Sam's IdP account now says Kim's address: Sam signs in, keeps sam@, and Kim is untouched
        $again = $people->signIn(self::ISS, $this->claims('sub-1', 'kim@example.org'));
        $this->assertSame($sam->id, $again->id);
        $this->assertSame('sam@example.org', $again->email);
        $this->assertSame('kim@example.org', DB::connection('accounts')->table('person')->where('id', $kim->id)->value('email'));
    }

    public function test_an_expired_role_invitation_grants_nothing_at_sign_in(): void
    {
        $this->migrate();
        $db = DB::connection('accounts');
        $sent = fn (int $days) => now()->subDays($days);
        foreach (['old@example.org' => AuthentikInvitations::DAYS + 1, 'new@example.org' => AuthentikInvitations::DAYS - 1] as $email => $days)
            $db->table('invitation')->insert(['email' => $email, 'token_hash' => hash('sha256', $email), 'created_at' => $sent($days + 1),
                'sent_at' => $sent($days), 'role' => 'volunteer', 'scope' => 'project:digital-services']);
        $people = app(People::class);
        $old = $people->signIn(self::ISS, $this->claims('sub-old', 'old@example.org'));
        $new = $people->signIn(self::ISS, $this->claims('sub-new', 'new@example.org'));
        $this->assertSame([], app(Invitations::class)->applyOnSignIn($old), 'a role from an invitation past its link\'s life');
        $this->assertSame(['volunteer'], app(Invitations::class)->applyOnSignIn($new));
        $this->assertSame(0, $db->table('grants')->where('person_id', $old->id)->count());
    }
}
