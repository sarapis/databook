<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * One question's own page (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §3; ProjectSite::question): the page an
 * email links to. It reads the same manifest as the list, so it can show nothing the list would not;
 * signed out a task is a bare number and status (owner, 2026-11-02). The live payload is the real one
 * (tests/stubs/project-site-live.json), whose Q1 is `government-evidence`.
 */
class ProjectSiteQuestionPageTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const ISS = 'https://accounts.test/';
    private const SITE = '/sites/digital-services';
    private const API = '/project-sites/digital-services';

    /** @var resource|null */
    private $server;
    private array $files = [];
    private string $log = '';

    protected function setUp(): void
    {
        parent::setUp();
        config(['identity.enabled' => true, 'identity.issuer' => self::ISS, 'apis.fapi_entry' => 'http://127.0.0.1:1',
                'cache.default' => 'array', 'site.shell' => 'off',
                'database.connections.accounts' => self::accountsConnection()]);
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

    private function api(array $routes): void
    {
        $env = ['API_RECORDER_LOG' => $this->tmp('apirec'), 'API_RECORDER_ROUTES' => $this->tmp('apiroutes', json_encode($routes))];
        $port = $this->startStubApi($env);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
        $this->log = $env['API_RECORDER_LOG'];
    }

    private function recorded(): array
    {
        $lines = array_filter(explode("\n", (string) file_get_contents($this->log)));
        return array_map(fn ($l) => json_decode($l, true), array_values($lines));
    }

    private function as(string $name, array $grants = []): self
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => $name, 'created_at' => now()]);
        foreach ($grants as [$role, $scope])
            $db->table('grants')->insert(['person_id' => $id, 'role' => $role, 'scope' => $scope, 'granted_at' => now()]);
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-of-$name",
            'access_expires_at' => time() + 3600]]);
    }

    private function live(bool $tasks = false, array $answers = []): array
    {
        $live = json_decode(file_get_contents(base_path('tests/stubs/project-site-live.json')), true);
        if ($tasks)
            $live['manifest']['project']['tasks'] = 'on';
        return $live + ['comments' => ['questions' => $answers, 'documents' => []], 'viewer' => ['member' => false, 'manager' => false]];
    }

    private const T7 = ['number' => 7, 'ref' => 'T7', 'status' => 'in_progress', 'status_label' => 'In Progress'];

    public function test_signed_out_the_page_shows_the_question_where_it_stands_and_offers_sign_in(): void
    {
        $this->api([self::API => $this->live()]);
        $this->get(self::SITE . '/questions/1')->assertOk()
            ->assertSee('<title>Q1 · ', false)
            ->assertSeeInOrder(['&larr; Questions', 'Q1', 'Where this question stands', 'Open', 'Raised in', 'What to check',
                                'least evidence we should accept', 'Answer this question', 'Sign in</a> to answer this question'], false)
            ->assertDontSee('No answers yet')->assertDontSee('Not acted on yet')   // only the stages it reached (owner, 2026-11-16)
            ->assertSee('Sign in</a> to answer this question', false)
            ->assertSee(urlencode(self::SITE . '/questions/1'), false)
            ->assertDontSee('name="target_kind"', false);
    }

    public function test_the_page_and_the_list_say_why_the_question_is_asked(): void
    {
        // The compiler's `why` was shown only beside the question in its document: the
        // question's own page and the Questions list dropped it (found 2026-11-14 on Ops Q38).
        $this->api([self::API => $this->live()]);
        $this->get(self::SITE . '/questions/1')->assertOk()
            ->assertSeeInOrder(['Where this question stands', 'least evidence we should accept', 'Why it’s asked:',
                                'an adopter listed in a catalogue'], false);
        $this->get(self::SITE . '/questions')->assertOk()
            ->assertSeeInOrder(['least evidence we should accept', 'Why asked:', 'an adopter listed in a catalogue'], false);
    }

    public function test_the_q_form_and_a_bare_number_are_one_address(): void
    {
        $this->api([self::API => $this->live()]);
        $this->get(self::SITE . '/questions/Q3')->assertStatus(301)->assertRedirect(self::SITE . '/questions/3');
        $this->get(self::SITE . '/questions/q3')->assertStatus(301)->assertRedirect(self::SITE . '/questions/3');
    }

    public function test_a_question_the_list_would_not_show_is_a_404(): void
    {
        $live = $this->live();
        $live['manifest']['questions'][1]['hidden'] = true;     // Q2
        $this->api([self::API => $live]);
        $this->get(self::SITE . '/questions/2')->assertNotFound();
        $this->get(self::SITE . '/questions/99')->assertNotFound();
        $this->get(self::SITE . '/questions')->assertOk()->assertDontSee('id="q2"', false);
    }

    public function test_signed_in_the_answers_and_the_form_return_to_this_page(): void
    {
        $this->api([self::API => $this->live(false, ['government-evidence' => [
            ['id' => 41, 'body' => "<b>Two</b> deployments", 'credit' => 'Val Volunteer', 'date' => '2026-11-01'],
        ]])]);
        $this->as('Reader')->get(self::SITE . '/questions/1')->assertOk()
            ->assertSeeInOrder(['Answered (1)', 'Existing answers (1)', '&lt;b&gt;Two&lt;/b&gt; deployments', 'From Val Volunteer',
                                'Answer this question', 'name="target_id"', 'Refer someone to answer'], false)
            ->assertSee('name="target_id" value="government-evidence"', false)
            ->assertSee('name="return" value="' . self::SITE . '/questions/1"', false);
    }

    public function test_signed_out_its_tasks_are_numbers_and_statuses_never_links(): void
    {
        $this->api([self::API => $this->live(true), self::API . '/tasks/notices' => ['assigned' => 0, 'done' => []],
                    self::API . '/tasks/refs' => ['signed_in' => false, 'questions' => ['government-evidence' => [self::T7]], 'answers' => []]]);
        $this->get(self::SITE . '/questions/1')->assertOk()
            ->assertSeeInOrder(['Being acted on: T7', 'Tasks related to this question', 'T7', 'In Progress', 'to open each task'], false)
            ->assertDontSee(self::SITE . '/tasks/7', false);
    }

    public function test_signed_in_its_tasks_link_and_a_closed_one_reads_acted_on(): void
    {
        $done = ['number' => 5, 'ref' => 'T5', 'status' => 'done', 'status_label' => 'Done', 'title' => 'Five'];
        $this->api([self::API => $this->live(true), self::API . '/tasks/notices' => ['assigned' => 0, 'done' => []],
                    self::API . '/tasks/refs' => ['signed_in' => true, 'questions' => ['government-evidence' => [$done]], 'answers' => []]]);
        $this->as('Reader')->get(self::SITE . '/questions/1')->assertOk()
            ->assertSee('Acted on')->assertDontSee('Being acted on')
            ->assertSee(self::SITE . '/tasks/5', false)
            ->assertDontSee('to see what each task is');
    }

    public function test_on_the_list_the_number_opens_the_question_and_the_passage_is_its_section(): void
    {
        $this->api([self::API => $this->live()]);
        $this->get(self::SITE . '/questions')->assertOk()
            ->assertSee('href="' . config('app.url') . self::SITE . '/questions/1" class="ps-q-num">Q1</a>', false)
            ->assertSee(self::SITE . '/open-source-alternatives#criteria" class="ps-muted">What to check</a>', false);
    }

    // ── What answering it moves (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §3.3, §4.1–4.2, PR 2) ──

    public function test_the_page_shows_the_tasks_waiting_on_it_and_the_pages_they_change(): void
    {
        $this->api([self::API => $this->live(true), self::API . '/tasks/notices' => ['assigned' => 0, 'done' => []],
                    self::API . '/tasks/refs' => ['signed_in' => false, 'answers' => [],
                        'questions' => ['government-evidence' => [self::T7]],
                        'waiting' => ['government-evidence' => [['number' => 18, 'ref' => 'T18', 'status' => 'open', 'status_label' => 'Open']]],
                        'affects' => ['government-evidence' => [['url' => '/t/56058/overview', 'label' => 'the Titles explorer', 'done' => false],
                                                                ['url' => '/glossary#pay-class', 'label' => 'the Glossary', 'done' => true]]]]]);
        $this->get(self::SITE . '/questions/1')->assertOk()
            ->assertSeeInOrder(['Tasks related to this question', 'T18', '(Open, waiting on an answer)', 'T7', 'In Progress',
                                'Affects:', '<a href="/t/56058/overview">the Titles explorer</a>',
                                '<a href="/glossary#pay-class">the Glossary</a>', '(changed)', 'to open each task'], false)
            ->assertDontSee(self::SITE . '/tasks/18', false);
        $this->get(self::SITE . '/questions')->assertOk()
            ->assertSeeInOrder(['id="q1"', 'Waiting on its answer:', 'T18', 'Tasks from this question:', 'T7',
                                'Affects:', 'the Titles explorer', 'the Glossary'], false);
    }

    public function test_a_question_nothing_waits_on_says_nothing_about_moves(): void
    {
        $this->api([self::API => $this->live(true), self::API . '/tasks/notices' => ['assigned' => 0, 'done' => []],
                    self::API . '/tasks/refs' => ['signed_in' => false, 'questions' => [], 'answers' => []]]);
        $this->get(self::SITE . '/questions/1')->assertOk()->assertDontSee('What answering this moves')->assertDontSee('Affects:');
    }

    // ── Resolution (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §4.3, PR 3) ─────────────────────

    private function resolvedLive(array $viewer = ['member' => false, 'manager' => false]): array
    {
        $live = $this->live(true, ['government-evidence' => [
            ['id' => 41, 'body' => 'Two deployments', 'credit' => 'Val', 'date' => '2026-11-01'],
            ['id' => 42, 'body' => 'A catalogue entry', 'credit' => 'Wes', 'date' => '2026-11-02']]]);
        $live['manifest']['questions'][0]['resolved'] = '/questions/1';
        $live['manifest']['questions'][0]['resolution'] = ['text' => 'Two deployments <b>count</b> as evidence.',
            'cites' => [['kind' => 'answer', 'ref' => 41], ['kind' => 'task', 'ref' => 5]], 'resolved_at' => '2026-11-06T12:00:00+00:00'];
        $live['viewer'] = $viewer;
        return $live;
    }

    public function test_a_resolved_question_leads_with_what_was_decided_and_marks_each_answer(): void
    {
        $t5 = ['number' => 5, 'ref' => 'T5', 'status' => 'done', 'status_label' => 'Done'];
        $this->api([self::API => $this->resolvedLive(), self::API . '/tasks/notices' => ['assigned' => 0, 'done' => []],
                    self::API . '/tasks/refs' => ['signed_in' => false, 'questions' => ['government-evidence' => [$t5]], 'answers' => []]]);
        $this->get(self::SITE . '/questions/1')->assertOk()
            ->assertSeeInOrder(['Resolved: Two deployments', 'Resolved on November 6, 2026:', 'Two deployments &lt;b&gt;count&lt;/b&gt; as evidence.',
                                'It rests on', 'href="#c41">answer 41</a>', 'T5', 'You can still add to it below.', 'Existing answers (2)',
                                'Two deployments', 'Cited in the resolution', 'A catalogue entry', 'Question resolved'], false)
            ->assertDontSee('Managers: close this question')->assertDontSee('name="resolution"', false);
        $this->get(self::SITE . '/questions')->assertOk()
            ->assertSee('<strong>Resolved:</strong> Two deployments &lt;b&gt;count&lt;/b&gt; as evidence.', false);
    }

    public function test_a_manager_resolves_changes_and_reopens_and_the_api_hears_the_form(): void
    {
        $mgr = ['member' => true, 'manager' => true];
        $done = ['number' => 5, 'ref' => 'T5', 'status' => 'done', 'status_label' => 'Done', 'title' => 'Five'];
        $live = $this->live(true, ['government-evidence' => [['id' => 41, 'body' => 'Two', 'credit' => 'Val', 'date' => '2026-11-01']]]);
        $live['viewer'] = $mgr;
        $this->api([self::API => $live, self::API . '/tasks/notices' => ['assigned' => 0, 'done' => []],
                    self::API . '/tasks/refs' => ['signed_in' => true, 'questions' => ['government-evidence' => [$done]], 'answers' => []],
                    self::API . '/questions/1/resolution' => ['ok' => true, 'first' => true]]);
        $me = $this->as('Manager', [['reviewer', 'project:digital-services']]);
        $me->get(self::SITE . '/questions/1')->assertOk()
            ->assertSee('Every task from this question is closed. Is it resolved?')
            ->assertSeeInOrder(['Existing answers (1)', 'Answer this question', 'Managers: close this question', 'Only the project', 'name="resolution"', 'name="cite_answers[]" value="41"',
                                'name="cite_tasks[]" value="5"', 'T5 Five (Done)'], false)
            ->assertDontSee('Reopen this question');
        $me->post(self::SITE . '/questions/1/resolution', ['resolution' => 'Use it.', 'cite_answers' => ['41', 'x'], 'cite_tasks' => ['5']])
            ->assertRedirect(self::SITE . '/questions/1')->assertSessionHas('resolution_ok');
        $me->post(self::SITE . '/questions/1/reopen')->assertRedirect(self::SITE . '/questions/1');
        $sent = array_values(array_filter($this->recorded(), fn ($r) => $r['method'] !== 'GET'));
        $this->assertSame(['POST', self::API . '/questions/1/resolution'], [$sent[0]['method'], $sent[0]['uri']]);
        $this->assertSame(['text' => 'Use it.', 'cites' => [['kind' => 'answer', 'ref' => 41], ['kind' => 'task', 'ref' => 5]]],
                          $sent[0]['body'], 'a non-number citation is dropped before the api');
        $this->assertSame('token-of-Manager', $sent[0]['user']);
        $this->assertSame(['DELETE', self::API . '/questions/1/resolution'], [$sent[1]['method'], $sent[1]['uri']]);
    }

    public function test_a_refused_resolution_shows_the_apis_reason_and_keeps_the_text(): void
    {
        $this->api([self::API => $this->live(true), self::API . '/tasks/notices' => ['assigned' => 0, 'done' => []],
                    self::API . '/questions/1/resolution' => ['__status' => 403, '__body' => ['detail' => "only this project's managers resolve its questions"]]]);
        $this->as('Reader')->post(self::SITE . '/questions/1/resolution', ['resolution' => 'Mine'])
            ->assertRedirect(self::SITE . '/questions/1')
            ->assertSessionHas('resolution_error', "only this project's managers resolve its questions");
    }

    public function test_a_reader_hears_in_the_site_that_a_question_they_answered_is_resolved(): void
    {
        $this->api([self::API => $this->resolvedLive(), self::API . '/tasks/refs' => ['signed_in' => true, 'questions' => [], 'answers' => []],
                    self::API . '/tasks/notices' => ['assigned' => 0, 'made' => [], 'done' => [],
                        'resolved' => [['question' => 1, 'text' => 'Two <i>deployments</i> count.']]]]);
        $this->as('Reader')->get(self::SITE . '/questions/1')->assertOk()
            ->assertSee('which you answered, is resolved: Two &lt;i&gt;deployments&lt;/i&gt; count.', false);
        $calls = array_column(array_filter($this->recorded(), fn ($r) => str_contains($r['uri'], '/tasks/notices')), 'uri');
        $this->assertContains(self::API . '/tasks/notices?question=government-evidence', $calls, 'its own page marks its notice read');
    }
}
