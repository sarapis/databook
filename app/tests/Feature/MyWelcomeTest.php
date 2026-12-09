<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * /my/welcome, the optional step after sign-up (docs/WORKSPACE-PLAN.md §7; MyWelcome): work first, the
 * address optional, Skip. The answers are the Work tab's situation and Where I live, nothing new. The
 * landing itself (a new account, nowhere particular to go) is IdentityTest's.
 */
class MyWelcomeTest extends TestCase
{
    protected function setUp(): void
    {
        parent::setUp();
        config([
            'identity.enabled' => true,
            'identity.issuer' => 'https://accounts.test/',
            'cache.default' => 'array',
            'database.connections.accounts' => self::accountsConnection(),
            'apis.fapi_entry' => 'http://127.0.0.1:1',
        ]);
        DB::purge('accounts');
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_02_000000_add_vendor_review_role.php', '2026_10_02_100000_create_role_signin.php', '2026_10_03_000000_add_trusted_role.php',
                  '2026_10_08_000000_project_scoped_grants.php', '2026_10_20_000000_pro_grant.php', '2026_11_06_000000_only_admins_sign_in_strongly.php',
                  '2026_10_07_000000_create_volunteer_application.php', '2026_11_09_000000_create_person_place_and_volunteer_interest.php', '2026_12_03_000000_create_person_places.php',
                  '2026_12_02_000000_create_person_work.php', '2026_12_02_200000_create_person_work_situation.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
        Cache::flush();
    }

    private function person(string $name): int
    {
        return DB::connection('accounts')->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => "$name Person", 'created_at' => now()]);
    }

    private function as(int $id): self
    {
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-$id", 'access_expires_at' => time() + 3600]]);
    }

    public function test_signed_out_it_asks_you_to_sign_in_and_with_identity_off_it_is_closed(): void
    {
        $this->get('/my/welcome')->assertRedirect(route('identity.signin', ['return' => '/my/welcome']));
        config(['identity.enabled' => false]);
        $this->get('/my/welcome')->assertForbidden();
    }

    public function test_it_asks_about_work_first_the_address_is_optional_and_it_can_be_skipped(): void
    {
        $pat = $this->person('Pat');
        $page = $this->as($pat)->get('/my/welcome')->assertOk()->assertHeader('Cache-Control', 'no-store, private')
            ->assertSee('Your account is ready')->assertSee('1. You and the City')
            ->assertSee('Do you work at, want to work at, or do business with the City?')
            ->assertSee('2. Where you live')->assertSee('(optional)')
            ->assertSee('Save and see suggestions')->assertSee('Skip takes you to your Feed.')
            ->assertSee('name="job_title"', false)->assertSee('name="job_org"', false)
            ->assertSee('href="' . route('my.dashboard') . '">Skip</a>', false)->getContent();
        $this->assertLessThan(strpos($page, '2. Where you live'), strpos($page, 'I work for the City'), 'work is asked first');
        $this->assertStringNotContainsString('id="placeAddress" type="text" class="db-input w-100" placeholder="Start typing your address" maxlength="200" autocomplete="off" required', $page,
            'the address is never required');
    }

    public function test_nothing_answered_keeps_nothing_and_lands_on_the_feed(): void
    {
        $pat = $this->person('Pat');
        $this->as($pat)->post('/my/welcome', [])->assertRedirect(route('my.dashboard'));
        $this->assertSame(0, DB::connection('accounts')->table('person_work_situation')->count());
        $this->assertSame(0, DB::connection('accounts')->table('person_places')->count());
    }

    public function test_a_work_answer_fills_the_work_tab_and_lands_there(): void
    {
        $pat = $this->person('Pat');
        $this->as($pat)->post('/my/welcome', ['prospective' => '1', 'vendor' => '1'])->assertRedirect(route('my.work'));
        $sit = \App\Identity\YourWork::situationOf($pat);
        $this->assertSame([false, true, true], [$sit['staff'], $sit['prospective'], $sit['vendor']]);
        // Asked again later, the page shows the answers ticked.
        $this->as($pat)->get('/my/welcome')->assertOk()->assertSee('id="welcome-vendor" checked', false);
    }

    public function test_the_job_fields_save_a_title_code_and_never_guess_a_name(): void
    {
        // SignupWelcome board (design review 2026-12-03, m17): "I work for the City" opens Your title and Your agency.
        $pat = $this->person('Pat');
        $this->as($pat)->post('/my/welcome', ['staff' => '1', 'job_title' => '31626', 'job_org' => '170010069'])->assertRedirect(route('my.work'));
        $job = \App\Identity\YourWork::of($pat);
        $this->assertSame(['31626', 170010069], [$job['title_code'], (int) $job['org_id']]);
        // A name the search cannot match to exactly one title (here: the search is down) lands on Work's job form, saying why.
        $sam = $this->person('Sam');
        $this->as($sam)->post('/my/welcome', ['staff' => '1', 'job_title' => 'Inspector', 'job_org' => '170010069'])
            ->assertRedirect(route('my.work', ['change' => 1]))->assertSessionHas('work_error', fn ($m) => str_contains($m, '"Inspector"'));
        $this->assertNull(\App\Identity\YourWork::of($sam), 'no job is guessed');
        $this->assertTrue(\App\Identity\YourWork::situationOf($sam)['staff'], 'the tick is still kept');
        // A title without an agency asks for the agency.
        $this->as($sam)->post('/my/welcome', ['staff' => '1', 'job_title' => '31626'])->assertSessionHas('work_error', 'Choose your agency below to see your job.');
    }

    public function test_an_address_alone_is_saved_and_lands_on_where_i_live(): void
    {
        $pat = $this->person('Pat');
        $this->as($pat)->post('/my/welcome', ['label' => '1 Centre Street, Manhattan', 'bin' => '1001394', 'bbl' => '1001210001'])
            ->assertRedirect(route('my.places'));
        $this->assertSame('1 Centre Street, Manhattan', \App\Identity\YourPlace::of($pat)['label']);
        $this->assertSame(0, DB::connection('accounts')->table('person_work_situation')->count(), 'no work answer, nothing kept');
        // An address that is not a picked one is refused, and nothing else is lost.
        $sam = $this->person('Sam');
        $this->as($sam)->post('/my/welcome', ['staff' => '1', 'label' => 'somewhere'])->assertRedirect(route('my.work'))
            ->assertSessionHas('work_error');
        $this->assertNull(\App\Identity\YourPlace::of($sam));
        $this->assertTrue(\App\Identity\YourWork::situationOf($sam)['staff']);
    }
}
