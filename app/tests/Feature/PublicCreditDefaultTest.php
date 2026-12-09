<?php

namespace Tests\Feature;

use App\Identity\People;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * Public credit on by default (owner, 2026-11-16; migration 2026_11_16_000000): a person made from
 * now on is credited by name; everyone made before keeps their setting (anonymous unless they
 * turned it on), so no one is named on work they published believing it anonymous.
 */
class PublicCreditDefaultTest extends TestCase
{
    protected function setUp(): void
    {
        parent::setUp();
        config(['identity.enabled' => true, 'identity.issuer' => 'https://accounts.test/', 'cache.default' => 'array',
                'database.connections.accounts' => self::accountsConnection()]);
        DB::purge('accounts');
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_20_000000_pro_grant.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
    }

    public function test_people_made_after_the_change_are_named_and_earlier_ones_keep_their_choice(): void
    {
        $db = DB::connection('accounts');
        $before = $db->table('person')->insertGetId(['email' => 'early@example.org', 'display_name' => 'Early Bird', 'created_at' => now()]);
        $chose = $db->table('person')->insertGetId(['email' => 'named@example.org', 'display_name' => 'Named', 'created_at' => now(),
                                                   'public_attribution' => true]);
        Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_11_16_000000_public_credit_on_by_default.php',
                                  '--force' => true]);
        $this->assertFalse((bool) $db->table('person')->where('id', $before)->value('public_attribution'), 'an earlier person stays anonymous');
        $this->assertTrue((bool) $db->table('person')->where('id', $chose)->value('public_attribution'), 'and one who chose a name keeps it');
        $new = app(People::class)->signIn('https://accounts.test/', (object) ['sub' => 'u-9', 'email' => 'new@example.org',
                                                                            'email_verified' => true, 'name' => 'New Person']);
        $this->assertTrue((bool) $db->table('person')->where('id', $new->id)->value('public_attribution'), 'a new person is named');
        // and they can still turn it off
        $this->assertSame(1, $db->table('person')->where('id', $new->id)->update(['public_attribution' => false]));
    }
}
