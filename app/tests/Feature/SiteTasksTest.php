<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * A project site's Tasks pages (docs/SITE-TASKS-PLAN.md PR 2; App\Http\Controllers\SiteTasks).
 * The api (routers/site_tasks.py) holds the read rule and the write gate; these pin what the
 * app OFFERS and sends: signed out there is nothing (sign in first, no task call made), a site
 * with tasks off has no Tasks page, rail entry or Activity type, a manager gets the forms, a
 * member the comment box, and a task's text is escaped.
 */
class SiteTasksTest extends TestCase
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

    private function live(bool $tasks = true, array $viewer = ['member' => false, 'manager' => false]): array
    {
        $live = json_decode(file_get_contents(base_path('tests/stubs/project-site-live.json')), true);
        if ($tasks)
            $live['manifest']['project']['tasks'] = 'on';
        return $live + ['comments' => ['questions' => [], 'documents' => []], 'viewer' => $viewer];
    }

    private const TASK = ['number' => 7, 'ref' => 'T7', 'title' => 'Ask DCAS for <the> list', 'body' => "Line one\n<script>x</script>",
        'status' => 'in_progress', 'status_label' => 'In Progress',
        'assignee' => ['kind' => 'group', 'id' => 'eepc', 'name' => 'EEPC'],
        'source' => ['kind' => 'question', 'ref' => 'open', 'label' => 'Q4', 'href' => '/questions#q4'],
        'sources' => [['id' => 31, 'kind' => 'question', 'ref' => 'open', 'label' => 'Q4', 'href' => '/questions#q4', 'made_from' => true]],
        'questions' => ['open'], 'question' => 'open',
        'links' => [['kind' => 'pr', 'ref' => 'sarapis/databook-private#1144', 'href' => 'https://github.com/sarapis/databook-private/pull/1144']],
        'created_at' => '2026-10-30T10:00:00+00:00', 'updated_at' => '2026-10-30T11:00:00.123456+00:00', 'closed_at' => null];

    private function list(array $viewer): array
    {
        return ['tasks' => [self::TASK], 'viewer' => $viewer + ['may_comment' => $viewer['member']]];
    }

    private function one(array $viewer): array
    {
        return ['task' => self::TASK + ['updated_at_raw' => self::TASK['updated_at'], 'events' => [
                    ['id' => 1, 'at' => '2026-10-30T10:00:00+00:00', 'kind' => 'created', 'from' => null, 'to' => 'open',
                     'note' => 'from a question', 'hidden' => false, 'by' => 'Devin', 'to_label' => 'Open', 'from_label' => null],
                    ['id' => 2, 'at' => '2026-10-30T10:30:00+00:00', 'kind' => 'comment', 'from' => null, 'to' => null,
                     'note' => 'On it <b>now</b>', 'hidden' => false, 'by' => 'a Databook User', 'to_label' => null, 'from_label' => null]]],
                'viewer' => $viewer + ['may_comment' => $viewer['member']],
                'statuses' => ['idea' => 'Idea', 'open' => 'Open', 'in_progress' => 'In Progress', 'review' => 'Review',
                               'done' => 'Done', 'dropped' => 'Dropped']];
    }

    // ── who sees anything ───────────────────────────────────────────────────

    public function test_signed_out_there_are_no_tasks_and_no_task_call(): void
    {
        $this->api([self::API => $this->live()]);
        $this->get(self::SITE . '/tasks')->assertRedirect();
        $this->get(self::SITE . '/tasks/7')->assertRedirect();
        $this->assertSame([], array_filter($this->recorded(), fn ($r) => str_contains($r['uri'], '/tasks')));
        // ...and the rail offers none to a signed-out reader, even where the site has them.
        $this->get(self::SITE . '/questions')->assertOk()->assertDontSee(self::SITE . '/tasks"', false);
    }

    public function test_a_site_with_tasks_off_has_no_page_rail_entry_or_activity_type(): void
    {
        $this->api([self::API => $this->live(false)]);
        $me = $this->as('Reader');
        $me->get(self::SITE . '/tasks')->assertNotFound();
        $me->get(self::SITE . '/questions')->assertOk()->assertDontSee(self::SITE . '/tasks"', false);
        $me->get(self::SITE . '/activity')->assertOk()->assertDontSee('?type=tasks', false);
        $me->get(self::SITE . '/activity?type=tasks')->assertRedirect(self::SITE . '/activity');
    }

    public function test_a_signed_in_reader_reads_the_list_escaped_with_the_rail_entry(): void
    {
        $viewer = ['member' => false, 'manager' => false];
        $this->api([self::API => $this->live(true, $viewer), self::API . '/tasks' => $this->list($viewer)]);
        $this->as('Reader')->get(self::SITE . '/tasks')
            ->assertOk()
            ->assertSee('Ask DCAS for &lt;the&gt; list', false)
            ->assertDontSee('Ask DCAS for <the> list', false)
            ->assertSee(self::SITE . '/tasks/7', false)
            ->assertSee('In Progress')
            ->assertSee('For EEPC')
            ->assertSee(self::SITE . '/questions#q4', false)
            ->assertSee('class="ps-tools-link is-active"', false)
            ->assertDontSee('New task')                         // not a manager
            ->assertHeader('Cache-Control', 'no-store, private');
    }

    public function test_one_task_offers_the_forms_by_role_and_escapes_every_text(): void
    {
        $reader = ['member' => false, 'manager' => false];
        $this->api([self::API => $this->live(true, $reader), self::API . '/tasks/' => $this->one($reader)]);
        $this->as('Reader')->get(self::SITE . '/tasks/T7')
            ->assertOk()
            ->assertSee('&lt;script&gt;x&lt;/script&gt;', false)->assertDontSee('<script>x</script>', false)
            ->assertSee('On it &lt;b&gt;now&lt;/b&gt;', false)
            ->assertSee('https://github.com/sarapis/databook-private/pull/1144', false)
            ->assertDontSee('Change this task')->assertDontSee('Post comment')
            ->assertSee("The project's members comment on its tasks.", false);

        $member = ['member' => true, 'manager' => false];
        $this->api([self::API => $this->live(true, $member), self::API . '/tasks/' => $this->one($member)]);
        $this->as('Member', [['volunteer', 'project:digital-services']])->get(self::SITE . '/tasks/7')
            ->assertOk()->assertSee('Post comment')->assertDontSee('Change this task');

        $manager = ['member' => true, 'manager' => true];
        $this->api([self::API => $this->live(true, $manager), self::API . '/tasks/' => $this->one($manager),
                    self::API . '/tasks/assignees' => ['people' => [['id' => 3, 'name' => 'Ana']], 'groups' => [['id' => 'eepc', 'name' => 'EEPC']]]]);
        $this->as('Manager', [['reviewer', 'project:digital-services']])->get(self::SITE . '/tasks/7')
            ->assertOk()->assertSee('Change this task')->assertSee('value="group:eepc" selected', false)
            ->assertSee('name="outcome"', false)->assertSee('name="outcome_url"', false)->assertSee('verb first, at most 80 characters')
            ->assertSee('value="2026-10-30T11:00:00.123456+00:00"', false)
            ->assertSee('Hide');
    }

    public function test_a_hidden_or_missing_task_is_a_404(): void
    {
        $this->api([self::API => $this->live(), self::API . '/tasks/' => ['__status' => 404, '__body' => ['detail' => 'no task T9']]]);
        $this->as('Reader')->get(self::SITE . '/tasks/9')->assertNotFound();
        $this->as('Reader')->get(self::SITE . '/tasks/abc')->assertNotFound();
    }

    // ── what is sent ────────────────────────────────────────────────────────

    public function test_a_new_task_and_a_change_send_the_api_what_the_form_says(): void
    {
        $this->api([self::API . '/tasks' => ['task' => ['number' => 8]], self::API . '/tasks/' => ['task' => ['number' => 7]]]);
        $me = $this->as('Manager', [['reviewer', 'project:digital-services']]);
        $me->post(self::SITE . '/tasks', ['title' => 'Do it', 'source' => 'question', 'ref' => 'Q4', 'assignee' => 'group:eepc',
                                         'status' => 'open', 'links' => 'a/b#1 local_0123abcd-0000-4000-8000-0123456789ab'])
            ->assertRedirect(self::SITE . '/tasks/8');
        $me->post(self::SITE . '/tasks/7', ['base_updated_at' => 'X', 'status' => 'done', 'note' => 'merged',
                                           'outcome' => 'Title pages show the band.', 'outcome_url' => '/t/1/overview'])
            ->assertRedirect(self::SITE . '/tasks/7');
        $me->post(self::SITE . '/tasks/7/comments', ['body' => 'hello'])->assertRedirect(self::SITE . '/tasks/7#comments');
        $sent = array_values(array_filter($this->recorded(), fn ($r) => $r['method'] !== 'GET'));
        $this->assertSame(['POST', self::API . '/tasks'], [$sent[0]['method'], $sent[0]['uri']]);
        $this->assertSame(['kind' => 'question', 'ref' => 'Q4'], $sent[0]['body']['source']);
        $this->assertSame(['a/b#1', 'local_0123abcd-0000-4000-8000-0123456789ab'], $sent[0]['body']['links']);
        $this->assertSame('token-of-Manager', $sent[0]['user'], 'the api acts as the person');
        $this->assertSame(['PATCH', self::API . '/tasks/7'], [$sent[1]['method'], $sent[1]['uri']]);
        $this->assertSame(['base_updated_at' => 'X', 'status' => 'done', 'note' => 'merged',
                           'outcome' => 'Title pages show the band.', 'outcome_url' => '/t/1/overview'], $sent[1]['body'],
                          'what the people it came from will see goes with the close (sitetasks.WRITING)');
        $this->assertSame(['POST', self::API . '/tasks/7/comments'], [$sent[2]['method'], $sent[2]['uri']]);
    }

    public function test_a_refused_save_shows_the_apis_reason(): void
    {
        $this->api([self::API => $this->live(true, ['member' => true, 'manager' => true]),
                    self::API . '/tasks/assignees' => ['people' => [], 'groups' => []],
                    self::API . '/tasks' => ['__status' => 422, '__body' => ['detail' => 'no such question']]]);
        $me = $this->as('Manager', [['reviewer', 'project:digital-services']]);
        $me->post(self::SITE . '/tasks', ['title' => 'x', 'source' => 'question', 'ref' => 'Q99'])
            ->assertRedirect(self::SITE . '/tasks/new');
        $me->get(self::SITE . '/tasks/new')->assertOk()->assertSee('no such question');
    }

    public function test_activity_gains_a_tasks_type_from_the_api_for_a_signed_in_reader(): void
    {
        $this->api([self::API => $this->live(), self::API . '/tasks/activity' => ['events' => [
            ['number' => 7, 'title' => 'Ask DCAS', 'at' => '2030-01-01T00:00:00+00:00', 'what' => 'done', 'label' => 'T7 Done',
             'note' => 'They sent it', 'source' => ['label' => 'Q4']]]]]);
        $this->as('Reader')->get(self::SITE . '/activity?type=tasks')->assertOk()
            ->assertSee('T7 Done: Ask DCAS')->assertSee('They sent it')->assertSee(self::SITE . '/tasks/7', false);
    }

    public function test_notices_and_a_questions_tasks_show_to_a_signed_in_reader(): void
    {
        // PR 5: tasks assigned to them, a task Done from a question they answered, and each
        // question's tasks: all as the api's one read rule sends them, all escaped.
        $this->api([self::API => $this->live(),
                    self::API . '/tasks/refs' => ['signed_in' => true, 'answers' => [],
                                                  'questions' => ['government-evidence' => [['number' => 7, 'ref' => 'T7', 'status' => 'in_progress', 'status_label' => 'In Progress', 'title' => 'Ask']]]],
                    self::API . '/tasks/notices' => ['assigned' => 2, 'made' => [
                        ['number' => 9, 'ref' => 'T9', 'title' => 'Fringe <box>', 'status_label' => 'Open', 'reason' => 'answer',
                         'from_line' => 'Q26 (an answer)']], 'done' => [
                        ['number' => 7, 'ref' => 'T7', 'title' => 'Ask <DCAS>', 'status_label' => 'Done',
                         'note' => 'They sent <it>', 'source' => ['label' => 'Q1']]]]]);
        $this->as('Reader')->get(self::SITE . '/questions')->assertOk()
            ->assertSee('2 tasks assigned to you')
            ->assertSee(self::SITE . '/tasks?mine=1', false)
            ->assertSee('T7 is Done', false)->assertSee('Ask &lt;DCAS&gt;', false)->assertSee('They sent &lt;it&gt;', false)
            ->assertSee('(from Q1, which you answered)', false)
            ->assertSee('was made from your answer:', false)->assertSee('Fringe &lt;box&gt;', false)
            ->assertSee(self::SITE . '/tasks/9', false)
            ->assertSeeInOrder(['id="q1"', 'Tasks from this question:', self::SITE . '/tasks/7', 'In Progress'], false);
    }

    public function test_signed_out_a_task_is_its_number_and_status_never_a_link(): void
    {
        // Owner, 2026-11-02 (docs/CONTRIBUTION-LOOP-PLAN.md §3): signed out, the ONE task call is
        // the refs door, and a task shows as "T7 In Progress", unlinked; no notice, no other call.
        $live = $this->live(true);
        $live['comments']['questions'] = ['government-evidence' => [['id' => 41, 'body' => 'My answer', 'credit' => 'a Databook User',
                                                                    'date' => '2026-10-31T12:00:00+00:00']]];
        $this->api([self::API => $live, self::API . '/tasks/notices' => ['assigned' => 2, 'done' => []],
                    self::API . '/tasks/refs' => ['signed_in' => false, 'questions' => ['government-evidence' => [['number' => 7, 'ref' => 'T7', 'status' => 'in_progress', 'status_label' => 'In Progress']]],
                                                  'answers' => ['41' => [['number' => 7, 'ref' => 'T7', 'status' => 'in_progress', 'status_label' => 'In Progress']]]]]);
        $this->get(self::SITE . '/questions')->assertOk()->assertDontSee('assigned to you')
            ->assertSeeInOrder(['id="q1"', 'Tasks from this question:', 'T7', 'In Progress', 'My answer', 'Led to', 'T7', 'In Progress'], false)
            ->assertDontSee(self::SITE . '/tasks/7', false);
        $calls = array_values(array_filter($this->recorded(), fn ($r) => str_contains($r['uri'], '/tasks')));
        $this->assertSame([self::API . '/tasks/refs'], array_column($calls, 'uri'), 'signed out: the refs door only');
        $this->assertNull($calls[0]['user'] ?? null, 'and as nobody');
    }

    public function test_each_answer_says_which_tasks_it_led_to_signed_in(): void
    {
        $live = $this->live(true);
        $live['comments']['questions'] = ['government-evidence' => [
            ['id' => 41, 'body' => 'Used answer', 'credit' => 'Jo', 'date' => '2026-10-31T12:00:00+00:00'],
            ['id' => 42, 'body' => 'Other answer', 'credit' => 'Al', 'date' => '2026-10-31T13:00:00+00:00']]];
        $t5 = ['number' => 5, 'ref' => 'T5', 'status' => 'idea', 'status_label' => 'Idea', 'title' => 'A <list>'];
        $this->api([self::API => $live, self::API . '/tasks/notices' => ['assigned' => 0, 'done' => []],
                    self::API . '/tasks/refs' => ['signed_in' => true, 'questions' => ['government-evidence' => [$t5]],
                                                  'answers' => ['41' => [$t5, ['number' => 7, 'ref' => 'T7', 'status' => 'in_progress', 'status_label' => 'In Progress', 'title' => 'Seven']]]]]);
        $page = $this->as('Reader')->get(self::SITE . '/questions')->assertOk()
            ->assertSeeInOrder(['Used answer', 'Led to', self::SITE . '/tasks/5', 'Idea', self::SITE . '/tasks/7', 'In Progress',
                                'Other answer'], false)
            ->assertSee('title="A &lt;list&gt;"', false);
        $html = $page->getContent();
        $other = substr($html, strpos($html, 'Other answer'));
        $this->assertStringNotContainsString('Led to', substr($other, 0, strpos($other, 'ps-comment-form') ?: 400),
            'an answer no task links says nothing');
    }

    public function test_no_notice_or_task_line_where_tasks_are_off(): void
    {
        $this->api([self::API => $this->live(false), self::API . '/tasks/notices' => ['assigned' => 2, 'done' => []]]);
        $this->as('Reader')->get(self::SITE . '/questions')->assertOk()->assertDontSee('assigned to you')
            ->assertDontSee('Tasks from this question');
        $this->assertSame([], array_filter($this->recorded(), fn ($r) => str_contains($r['uri'], '/tasks')),
            'tasks off: no task call at all');
    }

    public function test_the_manage_site_switch_puts_on_or_off(): void
    {
        $this->api([]);
        $this->as('Manager', [['reviewer', 'project:digital-services']])
            ->post('/my/projects/digital-services/site/tasks', ['tasks' => 'on'])->assertRedirect();
        $sent = array_values(array_filter($this->recorded(), fn ($r) => $r['method'] === 'PUT'));
        $this->assertSame([self::API . '/content/tasks', ['tasks' => 'on']], [$sent[0]['uri'], $sent[0]['body']]);
    }

    // ── many sources (docs/CONTRIBUTION-LOOP-PLAN.md §2) ───────────────────────

    public function test_a_task_from_two_questions_is_under_each_of_them(): void
    {
        $this->api([self::API => $this->live(),
                    self::API . '/tasks/refs' => ['signed_in' => true, 'answers' => [],
                                                  'questions' => ['government-evidence' => [['number' => 7, 'ref' => 'T7', 'status' => 'in_progress', 'status_label' => 'In Progress']], 'support-contracts' => [['number' => 7, 'ref' => 'T7', 'status' => 'in_progress', 'status_label' => 'In Progress']]]],
                    self::API . '/tasks/notices' => ['assigned' => 0, 'done' => []]]);
        $this->as('Reader')->get(self::SITE . '/questions')->assertOk()
            ->assertSeeInOrder(['id="q1"', 'Tasks from this question:', self::SITE . '/tasks/7',
                                'id="q2"', 'Tasks from this question:', self::SITE . '/tasks/7'], false);
    }

    public function test_one_task_lists_every_source_and_a_manager_adds_and_removes_them(): void
    {
        $sources = [['id' => 31, 'kind' => 'answer', 'ref' => '12', 'label' => 'Q4 (an answer)', 'href' => '/questions#q4', 'made_from' => true],
                    ['id' => 32, 'kind' => 'answer', 'ref' => '15', 'label' => 'Q9 (an answer)', 'href' => '/questions#q9', 'made_from' => false]];
        $manager = ['member' => true, 'manager' => true];
        $one = $this->one($manager);
        $one['task']['sources'] = $sources;
        $this->api([self::API => $this->live(true, $manager), self::API . '/tasks/' => $one,
                    self::API . '/tasks/assignees' => ['people' => [], 'groups' => []]]);
        $me = $this->as('Manager', [['reviewer', 'project:digital-services']]);
        $me->get(self::SITE . '/tasks/7')->assertOk()
            ->assertSee('and 1 more')->assertSee('Where it comes from')
            ->assertSeeInOrder(['Q4 (an answer)', 'made from this', 'Q9 (an answer)', 'name="remove_source" value="32"'], false)
            ->assertDontSee('name="remove_source" value="31"', false)     // the made-from source stays
            ->assertSee('name="confirm_narrow"', false);
        $me->post(self::SITE . '/tasks/7', ['base_updated_at' => 'X', 'add_source_kind' => 'question', 'add_source_ref' => 'Q2',
                                           'confirm_narrow' => '1'])->assertRedirect(self::SITE . '/tasks/7');
        $me->post(self::SITE . '/tasks/7', ['base_updated_at' => 'X', 'remove_source' => '32'])->assertRedirect(self::SITE . '/tasks/7');
        $me->post(self::SITE . '/tasks/7', ['base_updated_at' => 'X', 'add_source_kind' => 'answer', 'add_source_ref' => ''])
            ->assertRedirect(self::SITE . '/tasks/7');
        $sent = array_values(array_filter($this->recorded(), fn ($r) => $r['method'] === 'PATCH'));
        $this->assertSame(['base_updated_at' => 'X', 'add_sources' => [['kind' => 'question', 'ref' => 'Q2']], 'confirm_narrow' => true],
                          $sent[0]['body']);
        $this->assertSame(['base_updated_at' => 'X', 'remove_sources' => [['id' => 32]]], $sent[1]['body']);
        $this->assertSame(['base_updated_at' => 'X'], $sent[2]['body'], 'an empty "which one" adds nothing');

        $reader = ['member' => false, 'manager' => false];
        $one = $this->one($reader);
        $one['task']['sources'] = $sources;
        $this->api([self::API => $this->live(true, $reader), self::API . '/tasks/' => $one]);
        $this->as('Reader')->get(self::SITE . '/tasks/7')->assertOk()
            ->assertSee('Q9 (an answer)')->assertDontSee('name="remove_source"', false);
    }

    public function test_one_task_shows_each_source_with_its_question_and_answer_above_the_history(): void
    {
        $reader = ['member' => false, 'manager' => false];
        $one = $this->one($reader);
        $one['task']['sources'] = [
            ['id' => 31, 'kind' => 'answer', 'ref' => '12', 'label' => 'Q4 (an answer)', 'href' => '/questions#q4', 'made_from' => true,
             'context' => ['question' => ['number' => 4, 'html' => '<p>Does DCAS publish <em>class</em>?</p>', 'href' => '/questions#q4'],
                           'words' => ['kind' => 'answer', 'body' => 'Yes, on the <intranet>', 'by' => 'Jo',
                                       'date' => '2026-10-31T12:00:00+00:00', 'hidden' => false]]]];
        $this->api([self::API => $this->live(true, $reader), self::API . '/tasks/' => $one]);
        $this->as('Reader')->get(self::SITE . '/tasks/7')->assertOk()
            ->assertSeeInOrder(['Where it comes from', 'Q4', 'asked:', 'Does DCAS publish <em>class</em>?',
                                'Yes, on the &lt;intranet&gt;', 'From Jo, October 31, 2026', 'History and comments'], false)
            ->assertDontSee('Yes, on the <intranet>', false)
            ->assertDontSee('Only managers see it.');
    }

    // ── Waiting on (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §4.1, PR 2) ─────────────────

    public function test_a_task_shows_the_questions_it_waits_on_apart_from_where_it_comes_from(): void
    {
        $sources = [['id' => 31, 'kind' => 'request', 'ref' => null, 'label' => 'a request', 'href' => null, 'made_from' => true, 'role' => 'from'],
                    ['id' => 33, 'kind' => 'question', 'ref' => 'government-evidence', 'label' => 'Q1', 'href' => '/questions#q1',
                     'made_from' => false, 'role' => 'waits_on', 'question' => 1]];
        $manager = ['member' => true, 'manager' => true];
        $one = $this->one($manager);
        $one['task']['sources'] = $sources;
        $one['task']['affects'] = ['url' => '/t/56058/overview', 'label' => 'the Titles explorer'];
        $one['task']['status'] = 'open';
        $live = $this->live(true, $manager);
        $live['comments'] = ['questions' => ['government-evidence' => [['id' => 41, 'body' => 'x', 'credit' => 'V', 'date' => '2026-11-01'],
                                                                     ['id' => 42, 'body' => 'y', 'credit' => 'W', 'date' => '2026-11-02']]],
                             'documents' => []];
        $this->api([self::API => $live, self::API . '/tasks/' => $one, self::API . '/tasks/assignees' => ['people' => [], 'groups' => []]]);
        $me = $this->as('Manager', [['reviewer', 'project:digital-services']]);
        $html = $me->get(self::SITE . '/tasks/7')->assertOk()
            ->assertSee('It will change <a href="/t/56058/overview">the Titles explorer</a>', false)
            ->assertSeeInOrder(['Waiting on', self::SITE . '/questions/1', 'Q1', '2 answers', 'name="remove_source" value="33"'], false)
            ->assertSee('It waits on a question (Q4)')
            ->getContent();
        // the question it waits on is not one more place it comes from
        $this->assertStringNotContainsString('and 1 more', $html);
        $me->post(self::SITE . '/tasks/7', ['base_updated_at' => 'X', 'add_source_kind' => 'waits_on', 'add_source_ref' => 'Q2'])
            ->assertRedirect(self::SITE . '/tasks/7');
        $sent = array_values(array_filter($this->recorded(), fn ($r) => $r['method'] === 'PATCH'));
        $this->assertSame(['base_updated_at' => 'X', 'add_sources' => [['kind' => 'question', 'ref' => 'Q2', 'role' => 'waits_on']]],
                          $sent[0]['body'], 'a question it waits on is a question source with the role waits_on');
    }

    public function test_a_closed_task_no_longer_says_what_it_will_change(): void
    {
        $manager = ['member' => true, 'manager' => true];
        $one = $this->one($manager);
        $one['task']['status'] = 'done';
        $one['task']['affects'] = ['url' => '/t/56058/overview', 'label' => 'the Titles explorer'];
        $this->api([self::API => $this->live(true, $manager), self::API . '/tasks/' => $one,
                    self::API . '/tasks/assignees' => ['people' => [], 'groups' => []]]);
        $this->as('Manager', [['reviewer', 'project:digital-services']])->get(self::SITE . '/tasks/7')->assertOk()
            ->assertDontSee('It will change');
    }

    public function test_a_manager_hears_in_the_site_when_a_question_their_task_waits_on_moves(): void
    {
        $this->api([self::API => $this->live(true), self::API . '/tasks/refs' => ['signed_in' => true, 'questions' => [], 'answers' => []],
                    self::API . '/tasks/notices' => ['assigned' => 0, 'made' => [], 'done' => [], 'moved' => [
                        ['number' => 18, 'ref' => 'T18', 'title' => 'Show <the> band', 'status_label' => 'Open', 'move' => 'answered', 'question' => 1],
                        ['number' => 19, 'ref' => 'T19', 'title' => 'Other', 'status_label' => 'Idea', 'move' => 'resolved', 'question' => 1]]]]);
        $this->as('Manager', [['reviewer', 'project:digital-services']])->get(self::SITE . '/questions')->assertOk()
            ->assertSeeInOrder(['Q1', 'has its first answer', self::SITE . '/tasks/18', 'T18', 'waits on it', 'Show &lt;the&gt; band',
                                'was resolved', 'T19'], false);
    }
}
