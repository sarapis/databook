<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;
use Tests\TestCase;

/**
 * A project's Members page (App\Http\Controllers\ProjectMembers; owner, 2026-10-30). The
 * properties: only that project's Project admin (or a Databook admin) reaches it; it gives
 * and takes away exactly Member and Manager grants of THAT project, never trust, a Project
 * admin, another project's grant or a site-wide one; and a Manager's group is set first
 * (App\Identity\Grants). Authentik's API is faked.
 */
class ProjectMembersTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null the stub api, while a test runs one */
    private $server;
    private const ISS = 'https://accounts.test/';
    private const UUID = '0b5c4b1e-6a53-4c63-9d2f-7c0d1f0a9e11';
    private const DS = 'digital-services';
    private const CSR = 'civil-service-reform';

    private array $calls = [];
    private int $subjects = 0;

    protected function setUp(): void
    {
        parent::setUp();
        config([
            'identity.enabled' => true,
            'identity.issuer' => self::ISS,
            'identity.internal_base' => null,
            'identity.authentik_api_token' => 'sync-token',
            'cache.default' => 'array',
            'mail.default' => 'array',
            'database.connections.accounts' => self::accountsConnection(),
            'apis.fapi_entry' => 'http://127.0.0.1:1',
        ]);
        DB::purge('accounts');
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_02_100000_create_role_signin.php',
                  '2026_10_03_000000_add_trusted_role.php', '2026_10_20_000000_pro_grant.php',
                  '2026_11_01_000000_project_admin_role.php', '2026_11_24_000000_access_model_roles.php', '2026_11_06_000000_only_admins_sign_in_strongly.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
        $this->migrateInvitations();
        Http::fake(function ($request) {
            $url = $request->url();
            $this->calls[] = $request->method() . ' ' . preg_replace('#^https://accounts\.test/api/v3#', '', $url);
            if (str_contains($url, '/core/users/?'))
                return Http::response(['results' => str_contains($url, self::UUID) ? [['pk' => 42]] : []]);
            if (preg_match('#/core/groups/\?name=([a-z-]+)#', $url, $m))
                return Http::response(['results' => [['pk' => 'pk-' . $m[1]]]]);
            if (str_contains($url, '/add_user/') || str_contains($url, '/remove_user/'))
                return Http::response('', 204);
            return Http::response('not faked', 500);
        });
    }

    /** The invitation table's migrations, whatever they are named. */
    private function migrateInvitations(): void
    {
        foreach (glob(database_path('migrations/*invitation*.php')) as $path)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/' . basename($path), '--force' => true]);
    }

    // ── helpers ────────────────────────────────────────────────────────────

    /** A person; `$subject` UUID is the one the faked Authentik knows (a Manager needs it). */
    private function person(string $email, ?string $subject = null): int
    {
        $subject ??= sprintf('00000000-0000-4000-8000-%012d', ++$this->subjects);
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => $email, 'display_name' => ucfirst(strtok($email, '@')), 'created_at' => now()]);
        $db->table('identity')->insert(['person_id' => $id, 'issuer' => self::ISS, 'subject' => $subject,
            'email' => $email, 'email_verified_at' => now(), 'linked_at' => now(), 'last_seen_at' => now()]);
        return $id;
    }

    private function grant(int $person, string $role, ?string $scope): int
    {
        return DB::connection('accounts')->table('grants')->insertGetId(
            ['person_id' => $person, 'role' => $role, 'scope' => $scope, 'granted_at' => now()]);
    }

    private function asPerson(int $id): self
    {
        return $this->withSession(['identity' => ['person_id' => $id, 'access_expires_at' => time() + 3600]]);
    }

    private function projectAdmin(string $project = self::DS): int
    {
        $id = $this->person("pa-$project@example.org");
        $this->grant($id, 'project-admin', "project:$project");
        return $id;
    }

    /** Live grants as "role@scope". */
    private function live(int $id): array
    {
        return DB::connection('accounts')->table('grants')->where('person_id', $id)->whereNull('revoked_at')
            ->orderBy('id')->get()->map(fn ($g) => $g->role . '@' . ($g->scope ?? ''))->all();
    }

    // ── who may reach it ───────────────────────────────────────────────────

    public function test_signed_out_goes_to_sign_in_and_identity_off_reaches_nobody(): void
    {
        $this->get('/my/projects/' . self::DS . '/members')->assertRedirect();
        config(['identity.enabled' => false]);
        $this->get('/my/projects/' . self::DS . '/members')->assertForbidden();
    }

    public function test_a_refusal_names_the_project_and_who_decides_never_the_retired_roles(): void
    {
        // Design review 2026-12-03, M21: the 403 under /my/projects/{project}/ says whose page it
        // is, in the access model's words, and leads to the project, where a person can ask to join.
        $url = '/my/projects/' . self::DS . '/members';
        $stranger = $this->person('stranger@example.org');
        $this->asPerson($stranger)->get($url)->assertForbidden()
            ->assertSee('is for its Managers')->assertSee('Open the project to ask to join it')
            ->assertSee('href="' . route('my.project', ['project' => self::DS]) . '"', false)
            ->assertSee('Your feed')->assertDontSee('Volunteer, reviewer and admin');
        $member = $this->person('member@example.org');
        $this->grant($member, 'member', 'project:' . self::DS);
        $this->asPerson($member)->get($url)->assertForbidden()->assertSee('You are a Member of');
    }

    public function test_only_this_projects_admin_or_a_databook_admin_changes_it(): void
    {
        $url = '/my/projects/' . self::DS . '/members';
        $target = $this->person('val@example.org');
        foreach ([['reviewer', 'project:' . self::DS], ['volunteer', 'project:' . self::DS], ['trusted', 'project:' . self::DS],
                  ['reviewer', null], ['project-admin', 'project:' . self::CSR], ['pro', null]] as [$role, $scope]) {
            $who = $this->person("$role-" . md5((string) $scope) . '@example.org');
            if ($role === 'pro')
                DB::connection('accounts')->table('grants')->insert(['person_id' => $who, 'role' => 'pro', 'granted_at' => now(),
                    'expires_at' => now()->addYear(), 'source' => 'complimentary']);
            else
                $this->grant($who, $role, $scope);
            // A Manager of THIS project (legacy reviewer@ / trusted@ read as one) reads the page and
            // decides join requests (D7); only its Project admins change who is in it.
            $manager = in_array($role, ['reviewer', 'trusted'], true) && $scope === 'project:' . self::DS;
            $manager ? $this->asPerson($who)->get($url)->assertOk()->assertDontSee('Add people')
                     : $this->asPerson($who)->get($url)->assertForbidden();
            $this->asPerson($who)->post($url, ['emails' => 'val@example.org', 'level' => 'member'])->assertForbidden();
            $this->assertSame([], $this->live($target), "$role@$scope added nobody");
        }
        $this->asPerson($this->projectAdmin())->get($url)->assertOk()->assertSee('Add people');
        $admin = $this->person('ada@example.org');
        $this->grant($admin, 'admin', null);
        $this->asPerson($admin)->get($url)->assertOk();
    }

    public function test_a_project_that_does_not_exist_is_404(): void
    {
        $admin = $this->person('ada@example.org');
        $this->grant($admin, 'admin', null);
        $this->asPerson($admin)->get('/my/projects/no-such-project/members')->assertNotFound();
    }

    public function test_the_manage_site_tab_is_offered_to_a_project_admin_only(): void
    {
        $this->asPerson($this->projectAdmin())->get('/my/projects/' . self::DS . '/members')
            ->assertSee('/my/projects/' . self::DS . '/members', false);
    }

    public function test_the_head_offers_the_updates_tab_where_the_site_posts_them(): void
    {
        // Members has no site content of its own ($c), so the shared head reads the live site:
        // without it, Members was the one Manage site page whose tabs left out Updates.
        $files = [];
        $serve = function (array $updates) use (&$files) {
            $live = json_decode(file_get_contents(base_path('tests/stubs/project-site-live.json')), true);
            $live['manifest']['project']['updates'] = $updates;
            $r = $files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
            file_put_contents($r, json_encode(['/project-sites/' . self::DS => $live]));
            $log = $files[] = tempnam(sys_get_temp_dir(), 'apirec');
            config(['apis.fapi_entry' => 'http://127.0.0.1:' . $this->startStubApi(['API_RECORDER_LOG' => $log, 'API_RECORDER_ROUTES' => $r])]);
        };
        $admin = $this->projectAdmin();
        $tab = '/my/projects/' . self::DS . '/site/updates"';
        try {
            $serve(['posts' => 'on']);
            $this->asPerson($admin)->get('/my/projects/' . self::DS . '/members')->assertOk()->assertSee($tab, false);
            self::stopStubApi($this->server);
            \Illuminate\Support\Facades\Cache::flush();     // SiteArtifact::live keeps the public view 60s
            $serve([]);
            $this->asPerson($admin)->get('/my/projects/' . self::DS . '/members')->assertOk()->assertDontSee($tab, false);
        } finally {
            if ($this->server)
                self::stopStubApi($this->server);
            foreach ($files as $f)
                @unlink($f);
        }
    }

    // ── adding ─────────────────────────────────────────────────────────────

    public function test_a_project_admin_adds_a_member_and_a_manager_of_their_project(): void
    {
        $pa = $this->projectAdmin();
        $val = $this->person('val@example.org');
        $max = $this->person('max@example.org', self::UUID);
        $url = '/my/projects/' . self::DS . '/members';
        $this->asPerson($pa)->post($url, ['emails' => 'VAL@example.org', 'level' => 'member'])
            ->assertSessionHas('siteNotice', fn ($m) => str_contains($m, 'Added as Member'));
        $this->assertSame(['member@project:' . self::DS], $this->live($val));
        $this->asPerson($pa)->post($url, ['emails' => 'max@example.org', 'level' => 'manager'])
            ->assertSessionHas('siteNotice');
        $this->assertSame(['manager@project:' . self::DS], $this->live($max));
        $this->assertSame([], array_values(array_filter($this->calls, fn ($c) => str_contains($c, '/add_user/'))),
            'a Manager signs in by email link like anyone else (owner, 2026-11-06): no strong group');
        // The same again is "already there", not a second grant.
        $this->asPerson($pa)->post($url, ['emails' => 'val@example.org', 'level' => 'member'])
            ->assertSessionHas('siteNotice', fn ($m) => str_contains($m, 'Already there'));
        $this->assertCount(1, $this->live($val));
        $this->asPerson($pa)->get($url)->assertSee('Val')->assertSee('Max')->assertSee('Manager');
    }

    public function test_no_other_level_can_be_given(): void
    {
        $pa = $this->projectAdmin();
        $val = $this->person('val@example.org');
        foreach (['trusted', 'admin', 'moderator', 'ai', 'reviewer', 'volunteer', ''] as $level)
            $this->asPerson($pa)->post('/my/projects/' . self::DS . '/members', ['emails' => 'val@example.org', 'level' => $level]);
        $this->assertSame([], $this->live($val));
    }

    public function test_a_project_admin_makes_another_project_admin_of_their_project_only(): void
    {
        // D9: a site admin names the first Project admin; Project admins add more, in their project.
        $pa = $this->projectAdmin();
        $val = $this->person('val@example.org');
        $this->asPerson($pa)->post('/my/projects/' . self::DS . '/members', ['emails' => 'val@example.org', 'level' => 'project-admin'])
            ->assertSessionHas('siteNotice', fn ($m) => str_contains($m, 'Added as Project admin'));
        $this->assertSame(['project-admin@project:' . self::DS], $this->live($val));
        $this->asPerson($pa)->post('/my/projects/' . self::CSR . '/members', ['emails' => 'val@example.org', 'level' => 'member'])
            ->assertForbidden();
    }

    public function test_someone_without_an_account_is_invited_at_that_level(): void
    {
        $pa = $this->projectAdmin();
        $this->asPerson($pa)->post('/my/projects/' . self::DS . '/members', ['emails' => 'new@example.org', 'level' => 'member']);
        $inv = DB::connection('accounts')->table('invitation')->where('email', 'new@example.org')->first();
        $this->assertNotNull($inv);
        $this->assertSame(['member', 'project:' . self::DS], [$inv->role, $inv->scope]);
    }

    // ── removing ───────────────────────────────────────────────────────────

    public function test_a_project_admin_removes_only_grants_of_their_project_and_never_the_last_project_admin(): void
    {
        $pa = $this->projectAdmin();
        $val = $this->person('val@example.org');
        $member = $this->grant($val, 'member', 'project:' . self::DS);
        $legacy = $this->grant($val, 'trusted', 'project:' . self::DS);       // a legacy row of this project
        $keep = [
            $this->grant($val, 'member', 'project:' . self::CSR),
            $this->grant($val, 'moderator', null),
        ];
        $base = '/my/projects/' . self::DS . '/members/grants/';
        foreach ($keep as $id)
            $this->asPerson($pa)->post($base . $id . '/remove')->assertSessionHas('siteError');
        $this->asPerson($pa)->post($base . $member . '/remove')->assertSessionHas('siteNotice');
        $this->asPerson($pa)->post($base . $legacy . '/remove')->assertSessionHas('siteNotice');
        $this->assertSame(['member@project:' . self::CSR, 'moderator@'], $this->live($val));
        $live = DB::connection('accounts')->table('grants')->whereIn('id', $keep)->whereNull('revoked_at')->count();
        $this->assertSame(count($keep), $live, 'nothing outside this project was revoked');
        // The project's only Project admin cannot remove themself (a site admin can).
        $own = DB::connection('accounts')->table('grants')->where('person_id', $pa)->where('role', 'project-admin')->value('id');
        $this->asPerson($pa)->post($base . $own . '/remove')->assertSessionHas('siteError', fn ($m) => str_contains($m, 'last Project admin'));
    }

    public function test_another_projects_admin_cannot_remove_through_their_own_page(): void
    {
        $pa = $this->projectAdmin(self::CSR);
        $val = $this->person('val@example.org');
        $member = $this->grant($val, 'member', 'project:' . self::DS);
        // Their own project's address, another project's grant: refused by scope.
        $this->asPerson($pa)->post('/my/projects/' . self::CSR . '/members/grants/' . $member . '/remove')
            ->assertSessionHas('siteError');
        $this->asPerson($pa)->post('/my/projects/' . self::DS . '/members/grants/' . $member . '/remove')
            ->assertForbidden();
        $this->assertSame(['member@project:' . self::DS], $this->live($val));
    }

    // ── becoming a Member, and AI requests (docs/ACCESS-MODEL-PLAN.md D7, D18, D19) ──

    private function joinAs(int $id, string $project = self::DS, array $form = ['release' => '1'])
    {
        return $this->asPerson($id)->post("/my/projects/$project/join", $form);
    }

    public function test_joining_follows_the_projects_policy(): void
    {
        $db = DB::connection('accounts');
        $ann = $this->person('ann@example.org');
        // the default is `request`: a request, never a grant by itself
        $this->joinAs($ann, self::DS, ['release' => '1', 'note' => 'I know procurement'])
            ->assertSessionHas('siteNotice', fn ($m) => str_contains($m, 'will look at your request'));
        $this->assertSame([], $this->live($ann));
        $this->joinAs($ann)->assertSessionHas('siteNotice', fn ($m) => str_contains($m, 'waiting'));
        $this->assertSame(1, $db->table('project_join_request')->where('person_id', $ann)->count());
        // without the release: nothing
        $bo = $this->person('bo@example.org');
        $this->joinAs($bo, self::DS, [])->assertSessionHas('siteError', fn ($m) => str_contains($m, 'contributor release'));
        $this->assertSame(0, $db->table('project_join_request')->where('person_id', $bo)->count());
        // `open`: a Member at once, the one self-service grant, always `member` of that project
        \App\Identity\ProjectMembership::setPolicy(self::DS, 'open', $this->projectAdmin());
        $this->joinAs($bo)->assertSessionHas('siteNotice', fn ($m) => str_contains($m, 'Member of this project'));
        $this->assertSame(['member@project:' . self::DS], $this->live($bo));
        // `invite`: refused
        \App\Identity\ProjectMembership::setPolicy(self::CSR, 'invite', $this->projectAdmin(self::CSR));
        $cy = $this->person('cy@example.org');
        $this->joinAs($cy, self::CSR)->assertSessionHas('siteError', fn ($m) => str_contains($m, 'invitation only'));
        $this->assertSame([], $this->live($cy));
    }

    public function test_managers_decide_requests_and_only_project_admins_set_the_policy(): void
    {
        $man = $this->person('man@example.org');
        $this->grant($man, 'manager', 'project:' . self::DS);
        $ann = $this->person('ann@example.org');
        $this->joinAs($ann);
        $rid = DB::connection('accounts')->table('project_join_request')->value('id');
        $url = '/my/projects/' . self::DS . '/members';
        $this->asPerson($man)->get($url)->assertOk()->assertSee('Asking to join')->assertSee('Ann')
            ->assertDontSee('How people join')->assertDontSee('Add people');
        $this->asPerson($man)->post("$url/policy", ['policy' => 'open'])->assertForbidden();
        $this->asPerson($man)->post($url, ['emails' => 'x@example.org', 'level' => 'member'])->assertForbidden();
        $this->asPerson($man)->post("$url/requests/$rid/approve")->assertSessionHas('siteNotice');
        $this->assertSame(['member@project:' . self::DS], $this->live($ann));
        $this->assertSame('approved', DB::connection('accounts')->table('project_join_request')->where('id', $rid)->value('outcome'));
        // a member of the project, or a Manager of another, decides nothing here
        $other = $this->person('oth@example.org');
        $this->grant($other, 'manager', 'project:' . self::CSR);
        $this->asPerson($other)->get($url)->assertForbidden();
        $this->asPerson($ann)->get($url)->assertForbidden();
        // a Project admin sets the policy
        $pa = $this->projectAdmin();
        $this->asPerson($pa)->post("$url/policy", ['policy' => 'invite'])->assertSessionHas('siteNotice');
        $this->assertSame('invite', \App\Identity\ProjectMembership::policy(self::DS));
        $this->asPerson($pa)->post("$url/policy", ['policy' => 'everyone'])->assertSessionHas('siteError');
    }

    public function test_an_ai_request_is_never_a_grant_until_an_admin_decides(): void
    {
        $pat = $this->person('pat@example.org');
        $this->asPerson($pat)->post('/my/ai-request', ['reason' => ''])->assertSessionHas('askError');
        $this->asPerson($pat)->post('/my/ai-request', ['reason' => 'Budget questions for my board'])
            ->assertRedirect(route('ask'))->assertSessionHas('askNotice');
        $this->asPerson($pat)->post('/my/ai-request', ['reason' => 'again'])->assertSessionHas('askNotice', fn ($m) => str_contains($m, 'waiting'));
        $this->assertSame([], $this->live($pat));
        $rid = DB::connection('accounts')->table('ai_request')->value('id');
        $this->asPerson($pat)->post("/admin/ai-requests/$rid/grant")->assertForbidden();
        $admin = $this->person('ada@example.org');
        $this->grant($admin, 'admin', null);
        $this->asPerson($admin)->post("/admin/ai-requests/$rid/grant")->assertSessionHas('people_ok');
        $this->assertSame(['ai@'], $this->live($pat));
        $this->assertSame('granted', DB::connection('accounts')->table('ai_request')->where('id', $rid)->value('outcome'));
    }
}
