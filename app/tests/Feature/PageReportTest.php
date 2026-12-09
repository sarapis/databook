<?php

namespace Tests\Feature;

use App\Http\Controllers\PageReport;
use App\Mail\ReportFixedMail;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Mail;
use Tests\TestCase;

/**
 * "Report a problem with this page" (owner, 2026-10-30; docs/REPORT-A-PROBLEM-PLAN.md): the
 * control on a public page, signed out and signed in, what the app forwards to the api, the
 * reporter's list (a section of /my/contributions; /my/reports 301s there), and the email when a reviewer marks one Fixed. The api holds the
 * rules, the limits, the project and the table (api/tests/test_page_reports.py, which also
 * pins that every public page reaches the control); these pin the app's half.
 */
class PageReportTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const ISS = 'https://accounts.test/';
    private const PAGE = '/glossary';

    /** @var resource|null */
    private $server;
    private array $files = [];
    private string $log = '';

    protected function setUp(): void
    {
        parent::setUp();
        config([
            'cache.default' => 'array',
            'identity.enabled' => true,
            'identity.issuer' => self::ISS,
            'database.connections.accounts' => self::accountsConnection(),
        ]);
        DB::purge('accounts');
        Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_10_01_000000_create_accounts_tables.php', '--force' => true]);
        Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_10_20_000000_pro_grant.php', '--force' => true]);
        Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_11_01_000000_project_admin_role.php', '--force' => true]);
        Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_11_24_000000_access_model_roles.php', '--force' => true]);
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
        $env = ['API_RECORDER_LOG' => $this->tmp('apirec'),
                'API_RECORDER_ROUTES' => $this->tmp('apiroutes', json_encode($routes + ['/review/queues' => ['queues' => []]]))];
        $port = $this->startStubApi($env);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
        $this->log = $env['API_RECORDER_LOG'];
    }

    private function recorded(string $prefix): array
    {
        $lines = array_filter(explode("\n", (string) file_get_contents($this->log)));
        return array_values(array_filter(array_map(fn ($l) => json_decode($l, true), array_values($lines)),
            fn ($c) => str_starts_with($c['uri'], $prefix)));
    }

    private function person(string $name, array $roles = []): int
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => $name, 'created_at' => now()]);
        foreach ($roles as $r)
            $db->table('grants')->insert(['person_id' => $id, 'role' => $r, 'granted_at' => now()]);
        return $id;
    }

    private function as(string $name, array $roles = []): self
    {
        $id = $this->person($name, $roles);
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-of-$name",
            'access_expires_at' => time() + 3600]]);
    }

    public function test_a_signed_out_reader_sees_the_control_and_is_offered_sign_in_back_to_the_page(): void
    {
        $this->api();
        $page = $this->get(self::PAGE)->assertOk();
        $page->assertSee('How can we improve this page?')
            ->assertSee('href="' . e(route('identity.signin', ['return' => self::PAGE . '#report'])) . '"', false)
            ->assertSee('data-signed-in="0"', false)
            ->assertDontSee('data-db-report-form', false)
            ->assertSee('js/db-report.js', false);
    }

    public function test_a_signed_in_reader_gets_the_form_with_every_kind_of_problem(): void
    {
        $this->api();
        $page = $this->as('Pat')->get(self::PAGE)->assertOk();
        $page->assertSee('data-signed-in="1"', false)->assertSee('data-db-report-form', false)
            ->assertSee('name="_token"', false)->assertSee('Point to it')->assertSee('Send privately')
            ->assertSee('data-post="' . route('page-report.store') . '"', false);
        foreach (['Wrong figure', 'Wrong name or link', 'Something is missing', 'Broken or confusing', 'Other'] as $c)
            $page->assertSee($c);
    }

    public function test_the_workspace_does_not_carry_the_control(): void
    {
        $this->api(['/page-reports/mine' => ['reports' => []]]);
        $this->as('Pat')->get('/my/contributions')->assertOk()->assertSee('Four ways to contribute')
            ->assertDontSee('data-db-report-open', false)->assertDontSee('js/db-report.js', false);
    }

    public function test_a_report_is_forwarded_as_the_person_and_answers_with_where_it_went(): void
    {
        $this->api(['/page-reports' => ['ok' => true, 'id' => 9, 'project' => 'civil-service-reform',
                                        'project_label' => 'Civil Service Reform']]);
        $payload = ['category' => 'missing', 'message' => '12704 is missing from the series.',
                    'page_path' => '/t/12702', 'target_kind' => 'title', 'target_id' => '12702',
                    'target_text' => 'Title 12702 · Civil Engineer', 'target_locator' => 'h1', 'project' => 'ops'];
        $this->as('Pat')->postJson('/report-a-problem', $payload)
            ->assertOk()->assertExactJson(['ok' => true, 'project_label' => 'Civil Service Reform'])
            ->assertHeader('Cache-Control', 'no-store, private');
        $calls = array_values(array_filter($this->recorded('/page-reports'), fn ($c) => $c['method'] === 'POST'));
        $this->assertCount(1, $calls);
        $this->assertSame('token-of-Pat', $calls[0]['user'], 'the api sees the person, not just the app');
        unset($payload['project']);
        $this->assertSame($payload, $calls[0]['body'], 'the fields the api reads, and never a project of the request');
    }

    public function test_the_apis_explained_refusal_is_shown_and_a_failure_is_not(): void
    {
        $this->api(['/page-reports' => ['__status' => 429, '__body' => ['code' => 'rate_limited',
                                        'detail' => 'You have sent several reports recently.']]]);
        $this->as('Pat')->postJson('/report-a-problem', ['message' => 'x'])
            ->assertStatus(429)->assertJson(['ok' => false, 'detail' => 'You have sent several reports recently.']);
        $this->api(['/page-reports' => ['__status' => 500, '__body' => ['detail' => 'Traceback: asyncpg exploded']]]);
        $this->as('Quinn')->postJson('/report-a-problem', ['message' => 'x'])
            ->assertStatus(503)->assertJson(['ok' => false, 'detail' => 'It was not sent. Please try again in a moment.'])
            ->assertDontSee('asyncpg');
    }

    public function test_with_identity_off_my_contributions_is_refused_like_my_projects(): void
    {
        $this->api();
        config(['identity.enabled' => false]);
        $this->get('/my/contributions')->assertStatus(403);
        $this->get('/my/tasks')->assertStatus(403);
        $this->get('/my/reports')->assertStatus(301)->assertRedirect(route('my.contributions') . '#reports');
        $this->get(self::PAGE)->assertOk()->assertDontSee('data-db-report-open', false);
    }

    public function test_signed_out_cannot_post(): void
    {
        $this->api();
        $this->postJson('/report-a-problem', ['message' => 'something is wrong here'])->assertStatus(401);
        $this->assertSame([], $this->recorded('/page-reports'));
    }

    public function test_the_old_page_moves_to_the_section_of_my_contributions(): void
    {
        $this->api();
        $this->as('Pat')->get('/my/reports')->assertStatus(301)->assertRedirect(route('my.contributions') . '#reports');
    }

    private const ONE_REPORT = [
        'id' => 9, 'page_path' => '/t/12702', 'project' => 'civil-service-reform', 'category' => 'missing',
        'target_kind' => 'title', 'target_id' => '12702', 'target_text' => 'Title 12702', 'message' => 'missing',
        'submitted_at' => '2026-10-30T14:05:00+00:00', 'status' => 'pending', 'decided_at' => null,
        'decision_note' => null, 'about' => 'Title 12702', 'category_label' => 'Something is missing',
        'status_label' => 'Waiting', 'project_label' => 'Civil Service Reform'];

    public function test_someone_who_has_sent_nothing_gets_one_message_and_the_four_ways_to_contribute(): void
    {
        // The ContributionsEmpty board (design review 2026-12-03, M12): never four "None yet" boxes.
        $this->api(['/page-reports/mine' => ['reports' => []], '/project-sites/comments/mine' => ['comments' => []],
                    '/annotate/mine' => ['contributions' => []], '/review/answers/mine' => ['answers' => []]]);
        $this->as('Pat')->get('/my/contributions')->assertOk()
            ->assertSee('id="reports"', false)->assertSee('You haven&rsquo;t sent anything yet', false)
            ->assertSeeInOrder(['Tell us how to improve a page', 'Answer a question on a project site',
                                'Add to a contract entry', 'Answer in a project'])
            ->assertDontSee('None yet')->assertDontSee('Renewal Review Queue');
    }

    public function test_a_person_with_no_grant_sees_their_reports_and_their_contribution_lists(): void
    {
        // D10: contributing is open to everyone signed in, so everyone's own lists are read.
        $this->api(['/page-reports/mine' => ['reports' => [self::ONE_REPORT]], '/project-sites/comments/mine' => ['comments' => []]]);
        $this->as('Pat')->get('/my/contributions')->assertOk()
            ->assertSee('id="reports"', false)->assertSee('Your answers and comments on projects')
            ->assertSee('Your notes and corrections on contracts');
        $this->assertNotSame([], $this->recorded('/annotate/mine'));
    }

    public function test_a_volunteer_sees_their_reports_and_their_volunteer_lists(): void
    {
        $this->api(['/page-reports/mine' => ['reports' => [self::ONE_REPORT]], '/project-sites/comments/mine' => ['comments' => []],
                    '/annotate/mine' => ['contributions' => []], '/review/answers/mine' => ['answers' => []]]);
        $this->as('Val', ['volunteer'])->get('/my/contributions')->assertOk()
            ->assertSeeInOrder(['Your suggestions and reports', 'Your answers and comments on projects',
                                'Your notes and corrections on contracts', 'Your answers in work queues']);
    }

    public function test_your_reports_lists_each_with_its_status_and_note_escaped(): void
    {
        $this->api(['/page-reports/mine' => ['reports' => [[
            'id' => 9, 'page_path' => '/t/12702', 'project' => 'civil-service-reform', 'category' => 'missing',
            'target_kind' => 'title', 'target_id' => '12702', 'target_text' => 'Title 12702', 'message' => '<b>12704</b> is missing',
            'submitted_at' => '2026-10-30T14:05:00+00:00', 'status' => 'fixed', 'decided_at' => '2026-10-30T15:00:00+00:00',
            'decision_note' => 'Added 12704 to the series.', 'about' => 'Title 12702', 'category_label' => 'Something is missing',
            'status_label' => 'Fixed', 'project_label' => 'Civil Service Reform']]]]);
        $this->as('Pat')->get('/my/contributions')->assertOk()
            ->assertSee('Fixed')->assertSee('Added 12704 to the series.')->assertSee('Civil Service Reform')
            ->assertSee('href="/t/12702"', false)->assertSee('&lt;b&gt;12704&lt;/b&gt;', false)
            ->assertHeader('Cache-Control', 'no-store, private');
    }

    public function test_a_fixed_report_emails_the_reporter_at_their_own_address_and_nothing_else_does(): void
    {
        Mail::fake();
        $id = $this->person('Pat');
        PageReport::notifyFixed(['notify' => true, 'report_id' => 9, 'person_id' => $id, 'page_path' => '/t/12702',
                                 'about' => 'Title 12702', 'note' => 'Added 12704.']);
        Mail::assertSent(ReportFixedMail::class, fn ($m) => $m->hasTo('pat@example.org')
            && $m->pageUrl === url('/t/12702') && $m->note === 'Added 12704.'
            && $m->mineUrl === route('my.contributions') . '#reports');
        Mail::fake();
        PageReport::notifyFixed(['notify' => false, 'person_id' => $id]);
        PageReport::notifyFixed(['notify' => true, 'person_id' => null]);
        PageReport::notifyFixed(null);
        Mail::assertNothingSent();
    }
}
