<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * People finding: who might answer a project site's questions, in the Workspace for
 * ADMINS ONLY (owner, 2026-10-20; PeopleFindingAdmin). The api checks the person's
 * admin grant again and holds the rules (api/tests/test_people_finding.py); these pin
 * the app's gate, the no-store headers, what the app forwards, and that the page offers
 * "Mark invited" only for an approved candidate.
 */
class PeopleFindingAdminTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const ISS = 'https://accounts.test/';
    private const URL = '/admin/people-finding/civil-service-reform';

    /** @var resource|null */
    private $server;
    private array $files = [];
    private string $log = '';

    protected function setUp(): void
    {
        parent::setUp();
        config([
            'identity.enabled' => true,
            'identity.issuer' => self::ISS,
            'database.connections.accounts' => self::accountsConnection(),
        ]);
        DB::purge('accounts');
        Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_10_01_000000_create_accounts_tables.php', '--force' => true]);
        Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_10_20_000000_pro_grant.php', '--force' => true]);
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

    private function tmp(string $prefix, ?string $content = null): string
    {
        $f = tempnam(sys_get_temp_dir(), $prefix);
        if ($content !== null)
            file_put_contents($f, $content);
        return $this->files[] = $f;
    }

    private function api(array $routes = []): void
    {
        $env = ['API_RECORDER_LOG' => $this->tmp('apirec')];
        if ($routes)
            $env['API_RECORDER_ROUTES'] = $this->tmp('apiroutes', json_encode($routes));
        $port = $this->startStubApi($env);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
        $this->log = $env['API_RECORDER_LOG'];
    }

    private function recorded(): array
    {
        $lines = array_filter(explode("\n", (string) file_get_contents($this->log)));
        return array_values(array_filter(array_map(fn ($l) => json_decode($l, true), array_values($lines)),
            fn ($c) => str_starts_with($c['uri'], '/restricted/people-finding')));
    }

    private function as(string $name, array $roles): self
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => $name, 'created_at' => now()]);
        foreach ($roles as $r)
            $db->table('grants')->insert(['person_id' => $id, 'role' => $r, 'granted_at' => now()]
                + ($r === 'pro' ? ['expires_at' => now()->addYear(), 'source' => 'complimentary'] : []));   // prod's grants_pro_term
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-of-$name",
            'access_expires_at' => time() + 3600]]);
    }

    private const LIST = ['/restricted/people-finding/civil-service-reform' => [
        'project' => 'civil-service-reform',
        'addressees' => ['researchers' => 'Researchers', 'labor-advocates' => 'Labor and advocates'],
        'statuses' => ['candidate', 'approved', 'invited', 'joined', 'declined', 'not-a-fit'],
        'kinds' => ['organization', 'person'],
        'transitions' => ['candidate' => ['approved', 'not-a-fit'], 'approved' => ['invited', 'candidate', 'not-a-fit'],
            'invited' => ['joined', 'declined'], 'joined' => [], 'declined' => ['candidate'], 'not-a-fit' => ['candidate']],
        'counts' => ['researchers' => ['candidate' => 1, 'approved' => 1]],
        'candidates' => [
            ['id' => 7, 'addressee' => 'researchers', 'kind' => 'organization', 'name' => 'Independent Budget Office',
             'role' => 'Report author', 'source_url' => 'https://www.ibo.nyc.gov/report.pdf', 'questions' => 'Q3',
             'contact' => 'press@ibo.nyc.gov', 'status' => 'approved', 'approved_by' => 'person:1',
             'approved_at' => '2026-10-20 12:00:00+00', 'history' => [
                ['from' => null, 'to' => 'candidate', 'by' => 'person:1', 'note' => '', 'at' => '2026-10-20'],
                ['from' => 'candidate', 'to' => 'approved', 'by' => 'person:1', 'note' => '', 'at' => '2026-10-20']]],
            ['id' => 8, 'addressee' => 'researchers', 'kind' => 'organization', 'name' => 'Office of the Comptroller',
             'role' => 'Audit author', 'source_url' => 'https://comptroller.nyc.gov/audit', 'questions' => 'Q5',
             'contact' => '', 'status' => 'candidate', 'approved_by' => null, 'approved_at' => null, 'history' => []],
        ]]];

    public function test_signed_out_is_sent_to_sign_in_and_no_one_but_an_admin_gets_in(): void
    {
        $this->api(self::LIST);
        $this->get(self::URL)->assertRedirect(route('identity.signin', ['return' => self::URL]));
        foreach (['volunteer', 'reviewer', 'trusted', 'pro'] as $r) {
            $this->as("P$r", [$r])->get(self::URL)->assertForbidden();
            $this->as("Q$r", [$r])->post(self::URL, ['name' => 'x'])->assertForbidden();
            $this->as("R$r", [$r])->post(self::URL . '/7/status', ['to' => 'invited'])->assertForbidden();
        }
        $this->assertSame([], $this->recorded(), 'a refused visitor costs the restricted api nothing');
    }

    public function test_an_admin_reads_the_list_never_cached_and_invite_is_offered_only_after_approval(): void
    {
        $this->api(self::LIST);
        $page = $this->as('Ada', ['admin'])->get(self::URL)->assertOk()
            ->assertHeader('Cache-Control', 'no-store, private')->assertHeader('X-Robots-Tag', 'noindex, nofollow');
        $page->assertSee('People finding')->assertSee('Restricted. Do not share this page.')
            ->assertSee('Independent Budget Office')->assertSee('href="https://www.ibo.nyc.gov/report.pdf"', false)
            ->assertSee('Office of the Comptroller');
        $html = $page->getContent();
        $row8 = substr($html, strpos($html, 'Office of the Comptroller'));
        $row8 = substr($row8, 0, strpos($row8, '</tr>'));
        $this->assertStringContainsString('value="approved"', $row8);
        $this->assertStringNotContainsString('value="invited"', $row8, 'an unapproved candidate is never offered an invite');
        $row7 = substr($html, strpos($html, 'Independent Budget Office'));
        $row7 = substr($row7, 0, strpos($row7, '</tr>'));
        $this->assertStringContainsString('value="invited"', $row7);
        $this->assertSame(['token-of-Ada'], array_column($this->recorded(), 'user'), 'the api sees the admin, not just the app');
    }

    public function test_the_forms_forward_to_the_api_as_the_admin(): void
    {
        $this->api(['/restricted/people-finding/' => ['id' => 9, 'status' => 'candidate']]);
        $this->as('Ada', ['admin'])->post(self::URL, ['addressee' => 'researchers', 'kind' => 'organization',
            'name' => 'IBO', 'source_url' => 'https://www.ibo.nyc.gov/r.pdf', 'contact' => ''])
            ->assertRedirect(route('admin.people-finding', ['project' => 'civil-service-reform']));
        $this->as('Bo', ['admin'])->post(self::URL . '/7/status', ['to' => 'invited', 'note' => 'emailed by Devin'])
            ->assertRedirect();
        $calls = $this->recorded();
        $this->assertSame(['POST', 'POST'], array_column($calls, 'method'));
        $this->assertSame('/restricted/people-finding/civil-service-reform', $calls[0]['uri']);
        $this->assertSame('IBO', $calls[0]['body']['name']);
        $this->assertSame('/restricted/people-finding/civil-service-reform/7/status', $calls[1]['uri']);
        $this->assertSame(['to' => 'invited', 'note' => 'emailed by Devin'], $calls[1]['body']);
        $this->assertSame(['token-of-Ada', 'token-of-Bo'], array_column($calls, 'user'));
    }

    public function test_a_refusal_is_shown_and_the_form_kept(): void
    {
        $this->api(['/restricted/people-finding/' => ['__status' => 422,
            '__body' => ['code' => 'refused', 'detail' => 'no social media, LinkedIn or people-search sites']]]);
        $this->as('Ada', ['admin'])->post(self::URL, ['addressee' => 'researchers', 'kind' => 'person',
            'name' => 'Someone', 'source_url' => 'https://x.org', 'contact' => 'https://linkedin.com/in/x'])
            ->assertRedirect()->assertSessionHas('pf_error', 'Not recorded: no social media, LinkedIn or people-search sites')
            ->assertSessionHasInput('name', 'Someone');
    }

    public function test_identity_off_is_refused_before_the_api(): void
    {
        $this->api(self::LIST);
        config(['identity.enabled' => false]);
        $this->get(self::URL)->assertForbidden();      // workspace:admin fails closed
        $this->assertSame([], $this->recorded());
    }
}
