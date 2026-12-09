<?php

namespace Tests\Feature;

use Illuminate\Http\Request;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * Ask Databook (docs/ASK-DATABOOK-PLAN.md, PR 3): the page, the one-time ticket,
 * publishing, and where the launcher appears. The api is a stub that records
 * each call (tests/stubs/api-recorder.php).
 */
class AskTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const ISS = 'https://accounts.test/';

    /** @var resource|null */
    private $server;
    private array $files = [];
    private string $log = '';

    protected function setUp(): void
    {
        parent::setUp();
        config([
            'identity.enabled' => true,
            'ask.enabled' => true,
            'identity.issuer' => self::ISS,
            'cache.default' => 'array',
            'database.connections.accounts' => self::accountsConnection(),
            'apis.fapi_entry' => 'http://127.0.0.1:1',
        ]);
        DB::purge('accounts');
        // The access model's roles (moderator, ai, member, manager) need the 11-01 and 11-24 grants
        // migrations: Postgres enforces grants_role_check, sqlite does not (#1636 CI).
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_02_000000_add_vendor_review_role.php', '2026_10_02_100000_create_role_signin.php',
                  '2026_10_03_000000_add_trusted_role.php', '2026_10_20_000000_pro_grant.php', '2026_11_01_000000_project_admin_role.php', '2026_11_24_000000_access_model_roles.php', '2026_11_06_000000_only_admins_sign_in_strongly.php'] as $m)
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
        file_put_contents($r, json_encode($routes));
        $env = ['API_RECORDER_LOG' => $this->log, 'API_RECORDER_ROUTES' => $r, 'API_RECORDER_STATUS' => (string) $status];
        $port = $this->startStubApi($env);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private function calls(): array
    {
        if ($this->log === '' || !file_exists($this->log))
            return [];
        return array_map(fn ($l) => json_decode($l, true),
            array_values(array_filter(explode("\n", (string) file_get_contents($this->log)))));
    }

    private function as(string $name, array $roles = ['admin']): self
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => "$name Person", 'created_at' => now()]);
        foreach ($roles as $r)
            $db->table('grants')->insert(['person_id' => $id, 'role' => $r, 'granted_at' => now()]);
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-of-$name",
            'access_expires_at' => time() + 3600]]);
    }

    private const OPEN = ['allowed' => true, 'questions_left' => 7, 'daily_questions' => 20, 'ceiling_reached' => false];

    public function test_the_page_and_ticket_404_unless_identity_and_the_chat_are_on(): void
    {
        // CI runs without identity: scripts/frontend-smoke-baseline.tsv records 404 for /ask.
        foreach ([['identity.enabled' => false], ['identity.enabled' => true, 'ask.enabled' => false]] as $off) {
            config($off);
            $this->get('/chat')->assertNotFound();
            $this->post('/chat/ticket')->assertNotFound();
        }
    }

    public function test_signed_out_readers_are_asked_to_sign_in_and_come_back(): void
    {
        $this->get('/chat?agency=Police%20Department')->assertOk()
            ->assertSee('Sign in to ask')
            ->assertSee('200 questions a day')                // the volunteer tier (owner, 2026-10-11)
            ->assertSee('DeepSeek V4 Flash, reached through OpenRouter')
            ->assertSee('/sign-in?return=%2Fchat%3Fagency%3DPolice%2520Department', false)
            ->assertDontSee('js/ask.js', false);
        $this->postJson('/chat/ticket')->assertStatus(401)->assertJson(['code' => 'signin']);
    }

    public function test_an_artifact_travels_as_a_json_data_block_never_as_markup(): void
    {
        // Design study 2026-11-21, A2: <x-db.artifact> hands js/db-artifact.js the table's DATA; a
        // hostile title cannot close the block or become markup, and the script is included once.
        $t = ['kind' => 'table', 'title' => 'Paid </script><img src=x onerror=alert(1)>', 'columns' => [], 'rows' => []];
        $html = \Illuminate\Support\Facades\Blade::render('<x-db.artifact :table="$t" /><x-db.artifact :table="$t" />', ['t' => $t]);
        $this->assertSame(2, substr_count($html, 'data-db-artifact'));
        $this->assertSame(1, substr_count($html, 'js/db-artifact.js'), 'the script once per page');
        $this->assertStringNotContainsString('</script><img', $html);
        $this->assertStringNotContainsString('<img src=x', $html);
        $this->assertStringContainsString('\u003C\/script\u003E', $html);
    }

    public function test_an_open_account_gets_the_chat_with_its_quota_uncached(): void
    {
        $this->api(['/ask/quota' => self::OPEN]);
        $r = $this->as('Dev')->get('/chat')->assertOk()
            ->assertSee('7 questions left today')
            ->assertSee('data-run-url="' . url('/chat/run') . '"', false)
            ->assertSeeInOrder(['js/db-artifact.js', 'js/ask.js'], false)   // the drawing loads first (A2)
            ->assertSee('Which technology contract in the Renewal Review Queue expires soonest?');
        $this->assertStringContainsString('no-store', $r->headers->get('Cache-Control'));
        // /ask/view: Basic or Advanced (docs/ONE-CHAT-PLAN.md S0); the stub's {} reads as Advanced, the list.
        $this->assertSame([['GET', '/ask/quota', 'token-of-Dev'], ['GET', '/ask/view', 'token-of-Dev'],
                           ['GET', '/ask/conversations', 'token-of-Dev'], ['GET', '/ask/artifacts', 'token-of-Dev']],
                          $this->askCalls());
    }

    /** The calls to the api's /ask endpoints (the shell's menu counts make others). */
    private function askCalls(): array
    {
        return array_values(array_map(fn ($c) => [$c['method'], $c['uri'], $c['user']],
            array_filter($this->calls(), fn ($c) => str_starts_with($c['uri'], '/ask'))));
    }

    private const CID = 'Kq3xVb9_Zr2-Lm8wPq1sTa';

    private function conversations(): array
    {
        $now = new \DateTimeImmutable('now', new \DateTimeZone('UTC'));
        return ['conversations' => [
            ['id' => self::CID, 'title' => "Sanitation's Microsoft spending", 'turns' => 2,
             'created_at' => $now->format('c'), 'updated_at' => $now->format('c')],
            ['id' => 'Older_conversation_id_1', 'title' => 'OTI contracts <b>expiring</b>', 'turns' => 1,
             'created_at' => '2026-08-01T12:00:00+00:00', 'updated_at' => '2026-08-01T12:00:00+00:00'],
        ]];
    }

    public function test_the_chat_is_a_page_of_the_workspace_with_the_persons_conversations(): void
    {
        $this->api(['/ask/quota' => self::OPEN, '/ask/conversations' => $this->conversations()]);
        $html = $this->as('Dev')->get('/chat')->assertOk()->getContent();
        // in the shell, with Chat the current app-bar tool (owner, 2026-11-04); no public header
        $this->assertStringContainsString('<header class="db-appbar db-site-appbar is-topnav">', $html);
        $this->assertMatchesRegularExpression('#<a href="' . preg_quote(route('ask'), '#') . '" class="db-appbar-tool is-active"\s+aria-label="Chat" title="Chat" aria-current="page">#', $html);
        $this->assertStringNotContainsString('db-header-inner', $html);
        // no Workspace row on the chat (owner, 2026-11-21): the app bar's Chat icon is its only way in
        $this->assertStringNotContainsString('db-wsrow', $html, 'the chat has no Workspace row');
        $this->assertStringNotContainsString('googletagmanager', $html, 'a private page: no analytics');
        // the list, by day, beside the chat AND in the phone drawer; titles escaped
        $this->assertSame(2, substr_count($html, 'data-conv-list'));
        $this->assertSame(2, substr_count($html, 'href="' . route('ask.conversation', ['conversation' => self::CID]) . '"'));
        $this->assertMatchesRegularExpression('/data-group="Today".*Sanitation&#039;s Microsoft spending.*data-group="Older".*OTI contracts &lt;b&gt;expiring/s', $html);
        $this->assertStringNotContainsString('<b>expiring</b>', $html);
        $this->assertStringContainsString('<div class="db-ws-drawer-only db-ws-group db-ws-drawer-page">', $html);
        // a new chat: no conversation id, the examples, no transcript
        $this->assertStringContainsString('data-conversation-id=""', $html);
        $this->assertStringNotContainsString('id="askTranscript"', $html);
        $this->assertStringContainsString('data-conversation-url="' . url('/chat/c/__ID__') . '"', $html);
    }

    public function test_a_saved_conversation_opens_with_its_turns_as_json_for_the_escaping_renderer(): void
    {
        $turns = [['turn' => 1, 'question' => 'How much is Sanitation spending on Microsoft?',
                   'answer' => '**$1.8M** <script>alert(1)</script>', 'removed' => [], 'out_of_scope' => false,
                   'tools' => ['get_product_family'], 'record_id' => 31],
                  ['turn' => 2, 'question' => 'And in FY2026?', 'answer' => '$299,132.', 'removed' => [],
                   'out_of_scope' => false, 'tools' => [], 'record_id' => 32]];
        $this->api(['/ask/quota' => self::OPEN, '/ask/conversations' => $this->conversations(),
                    '/ask/conversations/' . self::CID => ['id' => self::CID, 'title' => "Sanitation's Microsoft spending",
                        'turns' => 2, 'transcript' => $turns, 'created_at' => 'x', 'updated_at' => 'x']]);
        $r = $this->as('Dev')->get('/chat/c/' . self::CID)->assertOk();
        $html = $r->getContent();
        $this->assertStringContainsString('no-store', $r->headers->get('Cache-Control'));
        $this->assertStringContainsString('data-conversation-id="' . self::CID . '"', $html);
        $this->assertStringContainsString('<h1 class="db-chat-title" id="askTitle" title="Sanitation&#039;s Microsoft spending">Sanitation&#039;s Microsoft spending</h1>', $html);
        // the model's text never reaches the page as markup: JSON with <, > escaped
        $this->assertStringNotContainsString('<script>alert(1)</script>', $html);
        preg_match('#<script type="application/json" id="askTranscript">(.*?)</script>#s', $html, $m);
        $this->assertSame($turns, json_decode($m[1], true));
        $this->assertStringContainsString('class="db-chat-item is-active"', $html);
        $this->assertStringContainsString('action="' . route('ask.conversation.delete', ['conversation' => self::CID]) . '"', $html);
        $this->assertSame([['GET', '/ask/quota', 'token-of-Dev'], ['GET', '/ask/conversations', 'token-of-Dev'],
                           ['GET', '/ask/artifacts', 'token-of-Dev'], ['GET', '/ask/feedback/mine', 'token-of-Dev'],
                           ['GET', '/ask/conversations/' . self::CID, 'token-of-Dev']], $this->askCalls());
    }

    // ── the chat list (docs/SITE-SHELL-AND-CHAT-PLAN.md §6 D, owner 2026-10-21) ──

    public function test_chat_folds_the_menu_and_lists_chats_with_search_a_menu_each_and_the_archive(): void
    {
        $this->api(['/ask/quota' => self::OPEN, '/ask/conversations' => $this->conversations()]);
        $html = $this->as('Dev')->get('/chat')->assertOk()->getContent();
        // the Workspace menu folds to its icons on this page only (nothing is remembered)
        $this->assertStringContainsString('<script data-rail="icons">', $html);
        // ...and only this page: another Workspace page opens as the person left the menu
        $this->assertStringNotContainsString('data-rail="icons"', $this->as('Dev')->get('/chat/archived')->getContent());
        $this->assertStringContainsString('<h2>Chats</h2>', $html);
        $this->assertStringContainsString('id="askListSearch"', $html);
        $this->assertStringContainsString('href="' . route('ask.archived') . '"', $html);
        $this->assertStringContainsString('js/ask-list.js', $html);
        // a menu per chat beside the list (rename, archive, delete), none in the phone drawer
        foreach (['rename', 'archive', 'delete'] as $a)
            foreach ([self::CID, 'Older_conversation_id_1'] as $id)
                $this->assertSame(1, substr_count($html, 'action="' . route('ask.conversation.' . $a, ['conversation' => $id]) . '"'), "$a $id");
        $this->assertSame(2, substr_count($html, 'class="db-chat-menu db-chat-menu--list"'));
        // titles reach the rename field escaped, like the list
        $this->assertStringContainsString('value="OTI contracts &lt;b&gt;expiring&lt;/b&gt;"', $html);
        $this->assertStringNotContainsString('<b>expiring</b>', $html);
    }

    public function test_a_new_chat_opens_on_a_greeting_with_no_heading_or_intro(): void
    {
        $this->api(['/ask/quota' => self::OPEN, '/ask/conversations' => $this->conversations()]);
        $html = $this->as('Dev')->get('/chat')->assertOk()->getContent();
        $this->assertMatchesRegularExpression('#<h1 class="db-chat-greeting" id="askGreeting" >Good (morning|afternoon|evening), Dev</h1>#', $html);
        $this->assertStringContainsString('<section class="db-chat-main is-new">', $html);
        $this->assertMatchesRegularExpression('#<header class="db-chat-head" id="askHead"\s+hidden\s*>#', $html);
        // what it answers is said once, small, under the box (scope-aware), not as a heading
        $this->assertSame(1, substr_count($html, e(\App\Http\Controllers\Ask::lede())));
        $this->assertStringNotContainsString('class="db-ask-lede"', $html);
        $this->assertStringNotContainsString('db-chat-menu--head', $html, 'a new chat has no menu yet');
        $this->assertStringContainsString('Which technology contract in the Renewal Review Queue expires soonest?', $html);
    }

    public function test_an_open_chat_has_its_menu_in_the_header_and_says_when_it_is_archived(): void
    {
        $open = ['id' => self::CID, 'title' => "Sanitation's Microsoft spending", 'turns' => 1, 'transcript' => [],
                 'created_at' => 'x', 'updated_at' => 'x', 'archived' => true];
        $this->api(['/ask/quota' => self::OPEN, '/ask/conversations' => $this->conversations(),
                    '/ask/conversations/' . self::CID => $open]);
        $html = $this->as('Dev')->get('/chat/c/' . self::CID)->assertOk()->getContent();
        $this->assertStringContainsString('class="db-chat-menu db-chat-menu--head"', $html);
        $this->assertStringNotContainsString('class="db-chat-delete"', $html, 'the old Delete button is the menu now');
        $this->assertStringContainsString('This chat is archived', $html);
        $this->assertStringContainsString('action="' . route('ask.conversation.unarchive', ['conversation' => self::CID]) . '"', $html);
        $this->assertStringNotContainsString('id="askGreeting" >', $html);
    }

    public function test_rename_archive_and_unarchive_go_to_the_api_as_the_person(): void
    {
        $this->api(['/ask/conversations/' . self::CID . '/rename' => ['id' => self::CID, 'title' => 'New'],
                    '/ask/conversations/' . self::CID . '/archive' => ['id' => self::CID, 'archived' => true],
                    '/ask/conversations/' . self::CID . '/unarchive' => ['id' => self::CID, 'archived' => false]]);
        $this->as('Dev')->from('/chat')->post('/chat/c/' . self::CID . '/rename', ['title' => "  A  new\n name "])
            ->assertRedirect('/chat')->assertSessionHas('askStatus', 'Conversation renamed.');
        // archiving the chat you are in returns to a new chat: it has left the list
        $this->as('Dev')->from(route('ask.conversation', ['conversation' => self::CID]))
            ->post('/chat/c/' . self::CID . '/archive')->assertRedirect(route('ask'));
        $this->as('Dev')->from(route('ask.archived'))->post('/chat/c/' . self::CID . '/unarchive')
            ->assertRedirect(route('ask.archived'));
        $calls = array_values(array_filter($this->calls(), fn ($c) => str_starts_with($c['uri'], '/ask')));
        $this->assertSame([['POST', '/ask/conversations/' . self::CID . '/rename', 'token-of-Dev', ['title' => 'A new name']],
                           ['POST', '/ask/conversations/' . self::CID . '/archive', 'token-of-Dev', null],
                           ['POST', '/ask/conversations/' . self::CID . '/unarchive', 'token-of-Dev', null]],
            array_map(fn ($c) => [$c['method'], $c['uri'], $c['user'], $c['body']], $calls));
        // an off-site referrer never becomes the way back
        $this->as('Dev')->from('https://elsewhere.example/')->post('/chat/c/' . self::CID . '/archive')->assertRedirect(route('ask'));
    }

    public function test_someone_elses_chat_is_a_404_a_blank_name_is_refused_and_signed_out_is_401(): void
    {
        $this->api(['/ask/conversations/' => ['__status' => 404, '__body' => []]]);
        $this->as('Dev')->post('/chat/c/' . self::CID . '/archive')->assertNotFound();
        $this->as('Dev')->post('/chat/c/' . self::CID . '/rename', ['title' => '   '])->assertStatus(422);
        $this->flushSession();
        $this->post('/chat/c/' . self::CID . '/rename', ['title' => 'x'])->assertStatus(401);
        $this->post('/chat/c/' . self::CID . '/unarchive')->assertStatus(401);
    }

    public function test_the_archived_page_lists_only_archived_chats_each_with_unarchive(): void
    {
        $this->api(['/ask/conversations' => ['conversations' => [
            ['id' => self::CID, 'title' => 'An <i>archived</i> chat', 'turns' => 1, 'created_at' => 'x',
             'updated_at' => 'x', 'archived' => true]]]]);
        $r = $this->as('Dev')->get('/chat/archived')->assertOk();
        $html = $r->getContent();
        $this->assertStringContainsString('no-store', $r->headers->get('Cache-Control'));
        $this->assertStringContainsString('An &lt;i&gt;archived&lt;/i&gt; chat', $html);
        $this->assertStringContainsString('action="' . route('ask.conversation.unarchive', ['conversation' => self::CID]) . '"', $html);
        $this->assertSame([['GET', '/ask/conversations?archived=1', 'token-of-Dev'], ['GET', '/ask/artifacts', 'token-of-Dev']],
            $this->askCalls());
        $this->flushSession();
        $this->get('/chat/archived')->assertRedirect();
    }

    public function test_the_archived_page_and_the_menus_404_unless_identity_and_the_chat_are_on(): void
    {
        foreach ([['identity.enabled' => false, 'ask.enabled' => true], ['identity.enabled' => true, 'ask.enabled' => false]] as $off) {
            config($off);
            $this->get('/chat/archived')->assertNotFound();
            foreach (['rename', 'archive', 'unarchive'] as $a)
                $this->post('/chat/c/' . self::CID . '/' . $a, ['title' => 'x'])->assertNotFound();
        }
    }

    // ── project chats (docs/SITE-SHELL-AND-CHAT-PLAN.md §8 F) ──

    private const PROJECTS = [['slug' => 'digital-services', 'name' => 'Digital Services'],
                              ['slug' => 'civil-service-reform', 'name' => 'Civil Service Reform']];

    private function projectConversations(): array
    {
        $now = (new \DateTimeImmutable('now', new \DateTimeZone('UTC')))->format('c');
        return ['conversations' => [
            ['id' => self::CID, 'title' => 'A plain chat', 'turns' => 1, 'created_at' => $now, 'updated_at' => $now, 'project' => null],
            ['id' => 'Project_chat_id_1', 'title' => 'Renewal queue this quarter', 'turns' => 1, 'created_at' => $now,
             'updated_at' => $now, 'project' => 'digital-services'],
        ]];
    }

    public function test_a_new_chat_offers_no_project_first_then_the_persons_projects(): void
    {
        $this->api(['/ask/quota' => self::OPEN + ['projects' => self::PROJECTS], '/ask/conversations' => $this->projectConversations()]);
        $html = $this->as('Dev')->get('/chat')->assertOk()->getContent();
        $this->assertMatchesRegularExpression('#<select id="askProject"[^>]*>\s*<option value="">No project</option>\s*<option value="digital-services" >Digital Services</option>#', $html);
        // "+ New chat in this project" opens a new chat with the project chosen
        $html = $this->as('Dev')->get('/chat?project=civil-service-reform')->assertOk()->getContent();
        $this->assertStringContainsString('<option value="civil-service-reform" selected>Civil Service Reform</option>', $html);
        $html = $this->as('Dev')->get('/chat?project=not-mine')->assertOk()->getContent();
        $this->assertStringNotContainsString(' selected>', substr($html, strpos($html, 'id="askProject"'), 600));
    }

    public function test_without_projects_there_is_no_picker_and_no_projects_section(): void
    {
        $this->api(['/ask/quota' => self::OPEN, '/ask/conversations' => $this->conversations()]);
        $html = $this->as('Dev')->get('/chat')->assertOk()->getContent();
        $this->assertStringNotContainsString('id="askProject"', $html);
        $this->assertStringNotContainsString('db-chat-projects', $html);
        $this->assertStringNotContainsString('Move to project', $html);
    }

    public function test_the_list_files_a_project_chat_under_its_project_only(): void
    {
        $this->api(['/ask/quota' => self::OPEN + ['projects' => self::PROJECTS], '/ask/conversations' => $this->projectConversations()]);
        $html = $this->as('Dev')->get('/chat')->assertOk()->getContent();
        $aside = substr($html, strpos($html, '<aside class="db-chat-list"'));
        $aside = substr($aside, 0, strpos($aside, '</aside>'));
        $days = substr($aside, 0, strpos($aside, 'db-chat-projects'));
        $this->assertStringContainsString('A plain chat', $days);
        $this->assertStringNotContainsString('Renewal queue this quarter', $days, 'a chat is in one place');
        $this->assertMatchesRegularExpression('#db-chat-proj-name">Digital Services</span><span class="db-chat-proj-n">1</span>.*Renewal queue this quarter#s', $aside);
        $this->assertStringContainsString('href="' . route('ask', ['project' => 'digital-services']) . '"', $aside);
        // each chat's Move lists No project and the projects; its own project is checked
        $this->assertSame(2, substr_count($aside, 'Move to project'));
        $this->assertMatchesRegularExpression('#name="project" value="digital-services">\s*<button type="submit" class="db-chat-menu-item is-on" role="menuitemradio" aria-checked="true" disabled#', $aside);
    }

    public function test_an_open_project_chat_shows_its_project_and_marks_it_in_the_menu(): void
    {
        $open = ['id' => 'Project_chat_id_1', 'title' => 'Renewal queue this quarter', 'turns' => 1, 'transcript' => [],
                 'created_at' => 'x', 'updated_at' => 'x', 'project' => 'digital-services', 'project_name' => 'Digital Services'];
        $this->api(['/ask/quota' => self::OPEN + ['projects' => self::PROJECTS], '/ask/conversations' => $this->projectConversations(),
                    '/ask/conversations/Project_chat_id_1' => $open]);
        $html = $this->as('Dev')->get('/chat/c/Project_chat_id_1')->assertOk()->getContent();
        $this->assertStringContainsString('<span class="db-chat-project-tag"><i class="bi bi-kanban" aria-hidden="true"></i> Digital Services</span>', $html);
        $this->assertStringNotContainsString('id="askProject"', $html, 'the project is fixed once the chat exists');
        $this->assertStringContainsString('class="db-chat-menu db-chat-menu--head"', $html);
    }

    public function test_the_ticket_names_a_project_only_when_asked_and_only_a_plain_slug(): void
    {
        $this->api(['/ask/ticket' => ['ticket' => str_repeat('t', 43), 'expires_in' => 120]]);
        $this->as('Dev')->postJson('/chat/ticket', ['project' => 'digital-services'])->assertOk();
        $this->as('Dev')->postJson('/chat/ticket', [])->assertOk();
        $this->as('Dev')->postJson('/chat/ticket', ['project' => '../admin'])->assertOk();
        $bodies = array_map(fn ($c) => $c['body'], array_values(array_filter($this->calls(), fn ($c) => $c['uri'] === '/ask/ticket')));
        $this->assertSame([['project' => 'digital-services'], null, null], $bodies);
    }

    public function test_an_artifact_ticket_names_only_the_artifact_and_passes_its_refusal_through(): void
    {
        $this->api(['/ask/ticket' => ['ticket' => str_repeat('t', 43), 'expires_in' => 120]]);
        $this->as('Dev')->postJson('/chat/ticket', ['artifact' => self::AID, 'project' => 'digital-services'])->assertOk();
        $this->as('Dev')->postJson('/chat/ticket', ['artifact' => 'not-an-id'])->assertOk();
        $bodies = array_map(fn ($c) => $c['body'], array_values(array_filter($this->calls(), fn ($c) => $c['uri'] === '/ask/ticket')));
        $this->assertSame([['artifact' => self::AID], null], $bodies, 'an artifact ticket names no project; a bad id is dropped');
        $this->api(['/ask/ticket' => ['__status' => 404, '__body' => ['code' => 'artifact_not_allowed', 'detail' => "That artifact can't be changed here."]]]);
        $this->as('Dev')->postJson('/chat/ticket', ['artifact' => self::AID])->assertStatus(404)
            ->assertJson(['code' => 'artifact_not_allowed', 'detail' => "That artifact can't be changed here."]);
    }

    public function test_a_move_goes_to_the_api_as_the_person(): void
    {
        $this->api(['/ask/conversations/' . self::CID . '/move' => ['id' => self::CID, 'project' => 'digital-services', 'moved' => true]]);
        $this->as('Dev')->from(route('ask.conversation', ['conversation' => self::CID]))
            ->post('/chat/c/' . self::CID . '/move', ['project' => 'digital-services'])
            ->assertRedirect(route('ask.conversation', ['conversation' => self::CID]))->assertSessionHas('askStatus', 'Conversation moved.');
        $this->as('Dev')->from('/chat')->post('/chat/c/' . self::CID . '/move', ['project' => ''])->assertRedirect('/chat');
        $this->as('Dev')->post('/chat/c/' . self::CID . '/move', ['project' => 'Not A Slug'])->assertStatus(422);
        $calls = array_values(array_filter($this->calls(), fn ($c) => str_ends_with($c['uri'], '/move')));
        $this->assertSame([['token-of-Dev', ['project' => 'digital-services']], ['token-of-Dev', ['project' => null]]],
            array_map(fn ($c) => [$c['user'], $c['body']], $calls));
        $this->flushSession();
        $this->post('/chat/c/' . self::CID . '/move', ['project' => ''])->assertStatus(401);
    }

    public function test_the_greeting_follows_new_york_time_and_the_first_name(): void
    {
        $at = fn ($h) => new \DateTimeImmutable("2026-10-21 $h:00", new \DateTimeZone('America/New_York'));
        $me = ['name' => 'Pat Example'];
        $this->assertSame('Good morning, Pat', \App\Http\Controllers\Ask::greeting($me, $at('09')));
        $this->assertSame('Good afternoon, Pat', \App\Http\Controllers\Ask::greeting($me, $at('13')));
        $this->assertSame('Good evening, Pat', \App\Http\Controllers\Ask::greeting($me, $at('21')));
        $this->assertSame('Good evening', \App\Http\Controllers\Ask::greeting(['name' => ''], $at('02')));
    }

    public function test_a_saved_turns_data_tables_reach_the_page_as_escaped_json_beside_an_empty_panel(): void
    {
        $table = ['kind' => 'table', 'tool' => 'get_product_family', 'id' => 'product_family_microsoft',
                  'title' => 'Microsoft: paid by agency <img src=x onerror=alert(1)>',
                  'columns' => [['key' => 'agency', 'label' => 'Agency', 'format' => 'link', 'href_key' => 'tab_url']],
                  'rows' => [['agency' => 'Department of Sanitation', 'agency__text' => 'Department of Sanitation',
                              'tab_url' => 'https://databook.nyc/o/2-dsny/digital', '_highlight' => true]],
                  'tiles' => [], 'total_rows' => 39, 'source_url' => '', 'note' => ''];
        $turns = [['turn' => 1, 'question' => 'q', 'answer' => 'a', 'removed' => [], 'out_of_scope' => false,
                   'tools' => ['get_product_family'], 'record_id' => 31, 'artifacts' => [$table]]];
        $this->api(['/ask/quota' => self::OPEN, '/ask/conversations' => $this->conversations(),
                    '/ask/conversations/' . self::CID => ['id' => self::CID, 'title' => 't', 'turns' => 1,
                        'transcript' => $turns, 'created_at' => 'x', 'updated_at' => 'x']]);
        $html = $this->as('Dev')->get('/chat/c/' . self::CID)->assertOk()->getContent();
        $this->assertStringContainsString('<aside class="db-chat-panel" id="askPanel" aria-labelledby="askPanelTitle" hidden></aside>', $html);
        $this->assertStringContainsString('id="askPanelBackdrop"', $html);
        $this->assertStringNotContainsString('<img src=x', $html, 'a table title never reaches the page as markup');
        preg_match('#<script type="application/json" id="askTranscript">(.*?)</script>#s', $html, $m);
        $this->assertSame([$table], json_decode($m[1], true)[0]['artifacts']);
    }

    public function test_someone_elses_or_a_deleted_conversation_is_a_404_and_a_bad_id_never_reaches_the_api(): void
    {
        $this->api(['/ask/quota' => self::OPEN, '/ask/conversations' => $this->conversations(),
                    '/ask/conversations/' . self::CID => ['__status' => 404, '__body' => ['detail' => 'no such conversation']]]);
        $this->as('Dev')->get('/chat/c/' . self::CID)->assertNotFound();
        foreach (['short', str_repeat('a', 65), 'has.dot.in.it', '..%2F..%2Fadmin'] as $bad)
            $this->as('Dev')->get('/chat/c/' . $bad)->assertNotFound();
        $this->assertSame(1, count(array_filter($this->askCalls(), fn ($c) => str_starts_with($c[1], '/ask/conversations/'))));
    }

    public function test_a_long_conversation_is_never_closed(): void
    {
        // Owner, 2026-10-06: no cap on questions per conversation (it was 6).
        $this->api(['/ask/quota' => self::OPEN, '/ask/conversations' => $this->conversations(),
                    '/ask/conversations/' . self::CID => ['id' => self::CID, 'title' => 't', 'turns' => 60,
                        'transcript' => [], 'created_at' => 'x', 'updated_at' => 'x']]);
        $this->as('Dev')->get('/chat/c/' . self::CID)->assertOk()
            ->assertDontSee('data-turns-left', false)->assertSee('id="askInput"', false)
            ->assertSee('js/ask.js', false);
        $this->assertNull(config('ask.max_turns'));
    }

    public function test_a_person_deletes_a_conversation_as_themselves(): void
    {
        $this->api(['/ask/conversations/' . self::CID . '/delete' => ['deleted' => true, 'answers_deleted' => 2]]);
        $this->as('Dev')->post('/chat/c/' . self::CID . '/delete')
            ->assertRedirect(route('ask'))->assertSessionHas('askStatus', 'Conversation deleted.');
        $this->assertSame([['POST', '/ask/conversations/' . self::CID . '/delete', 'token-of-Dev']], $this->askCalls());
    }

    public function test_deleting_someone_elses_conversation_is_a_404_and_signed_out_is_refused(): void
    {
        $this->api(['/ask/conversations/' => ['__status' => 404, '__body' => []]]);
        $this->as('Dev')->post('/chat/c/' . self::CID . '/delete')->assertNotFound();
        $this->flushSession();
        $this->post('/chat/c/' . self::CID . '/delete')->assertStatus(401);
    }

    public function test_conversations_group_by_new_york_day(): void
    {
        $now = new \DateTimeImmutable('2026-10-06T03:30:00+00:00');        // 23:30 on the 5th in New York
        $at = fn ($s) => ['id' => $s, 'title' => $s, 'updated_at' => $s];
        $g = \App\Http\Controllers\Ask::groupByDay([$at('2026-10-06T02:00:00+00:00'), $at('2026-10-05T03:00:00+00:00'),
            $at('2026-09-30T12:00:00+00:00'), $at('2026-09-01T12:00:00+00:00')], $now);
        $this->assertSame(['Today', 'Yesterday', 'Previous 7 days', 'Older'], array_column($g, 'label'));
        $this->assertSame('2026-10-06T02:00:00+00:00', $g[0]['items'][0]['id'], '22:00 on the 5th in New York is today there');
    }

    public function test_an_account_the_rollout_has_not_reached_is_told_so(): void
    {
        $this->api(['/ask/quota' => ['allowed' => false, 'questions_left' => 0, 'daily_questions' => 20, 'ceiling_reached' => false]]);
        $this->as('Pat', ['volunteer'])->get('/chat')->assertOk()
            ->assertSee('Not open to your account yet')->assertDontSee('js/ask.js', false);
    }

    public function test_a_failing_api_says_so_and_never_shows_the_chat(): void
    {
        $this->api([], 500);
        $this->as('Dev')->get('/chat')->assertOk()
            ->assertSee("can't be reached right now", false)->assertDontSee('js/ask.js', false);
    }

    public function test_the_ceiling_closes_the_chat_for_the_day(): void
    {
        $this->api(['/ask/quota' => ['ceiling_reached' => true] + self::OPEN]);
        $this->as('Dev')->get('/chat')->assertOk()
            ->assertSee("reached today's limit", false)->assertDontSee('js/ask.js', false);
    }

    public function test_an_agency_names_the_examples_and_anything_else_is_ignored(): void
    {
        $this->api(['/ask/quota' => self::OPEN]);
        $this->as('Dev')->get('/chat?agency=Department%20of%20Consumer%20and%20Worker%20Protection')->assertOk()
            ->assertSee('Which Department of Consumer and Worker Protection technology contracts expire before 2030?');
        foreach (['<script>alert(1)</script>', str_repeat('A', 121), 'x"onmouseover="y'] as $bad)
            $this->assertNull(\App\Http\Controllers\Ask::agency($bad), $bad);
        $this->get('/chat?agency=' . urlencode('<script>alert(1)</script>'))->assertOk()
            ->assertDontSee('<script>alert(1)</script>', false)
            ->assertSee('Which technology contract in the Renewal Review Queue expires soonest?');
    }

    public function test_a_ticket_is_asked_for_as_the_person_and_passed_back_uncached(): void
    {
        $this->api(['/ask/ticket' => ['ticket' => str_repeat('t', 43), 'expires_in' => 120, 'questions_left' => 7]]);
        $r = $this->as('Dev')->postJson('/chat/ticket')->assertOk()->assertJson(['ticket' => str_repeat('t', 43)]);
        $this->assertStringContainsString('no-store', $r->headers->get('Cache-Control'));
        $this->assertSame([['POST', '/ask/ticket', 'token-of-Dev']],
            array_map(fn ($c) => [$c['method'], $c['uri'], $c['user']], $this->calls()));
    }

    public function test_the_apis_refusal_passes_through_with_its_reason(): void
    {
        $this->api(['/ask/ticket' => ['code' => 'quota_exhausted', 'detail' => 'You have asked 20 questions today.']], 429);
        $this->as('Dev')->postJson('/chat/ticket')->assertStatus(429)
            ->assertJson(['code' => 'quota_exhausted', 'detail' => 'You have asked 20 questions today.']);
    }

    public function test_an_unreachable_api_is_unavailable_never_a_ticket(): void
    {
        $this->as('Dev')->postJson('/chat/ticket')->assertStatus(503)->assertJson(['code' => 'unavailable']);
    }

    public function test_publishing_goes_as_the_person_and_someone_elses_answer_is_a_404(): void
    {
        $this->api([]);
        $this->as('Dev')->post('/answers/31/publish')->assertRedirect('/answers/31');
        $this->assertSame([['POST', '/ask/answers/31/publish', 'token-of-Dev']],
            array_map(fn ($c) => [$c['method'], $c['uri'], $c['user']], $this->calls()));
    }

    public function test_publishing_someone_elses_answer_is_a_404(): void
    {
        $this->api([], 404);
        $this->as('Dev')->post('/answers/31/publish')->assertNotFound();
    }

    public function test_publishing_signed_out_is_refused(): void
    {
        $this->post('/answers/31/publish')->assertStatus(401);
    }

    public function test_a_person_deletes_their_own_history_as_themselves(): void
    {
        $this->api(['/ask/forget' => ['deleted' => 3, 'unlinked' => 1, 'tickets' => 2, 'usage_days' => 0]]);
        $this->as('Dev', ['volunteer'])->post('/my/account/ask/forget')
            ->assertRedirect('/my/account')
            ->assertSessionHas('account_ok', 'Deleted 3 private Ask Databook answers. 1 published answer stays published, no longer linked to you.');
        $this->assertSame([['POST', '/ask/forget', 'token-of-Dev']],
            array_map(fn ($c) => [$c['method'], $c['uri'], $c['user']], $this->calls()));
    }

    public function test_deleting_the_history_counts_the_conversations_too(): void
    {
        $this->api(['/ask/forget' => ['deleted' => 3, 'unlinked' => 0, 'conversations' => 2]]);
        $this->as('Dev', ['volunteer'])->post('/my/account/ask/forget')
            ->assertSessionHas('account_ok', 'Deleted 2 conversations and 3 private Ask Databook answers.');
    }

    public function test_a_failed_deletion_says_so(): void
    {
        $this->api([], 500);
        $this->as('Dev')->post('/my/account/ask/forget')->assertRedirect('/my/account')->assertSessionHas('account_error');
    }

    public function test_only_an_admin_deletes_someone_elses_ask_records(): void
    {
        $this->api(['/ask/people/' => ['deleted' => 2, 'unlinked' => 0, 'tickets' => 0, 'usage_days' => 1]]);
        $this->as('Vol', ['volunteer'])->post('/admin/people/42/ask/forget')->assertForbidden();
        $this->assertSame([], $this->calls());
        $this->as('Boss', ['admin'])->post('/admin/people/42/ask/forget')->assertRedirect('/admin/people')
            ->assertSessionHas('people_ok', 'Ask Databook: 2 private answers deleted, 0 published unlinked.');
        $this->assertSame([['POST', '/ask/people/42/forget', 'token-of-Boss']],
            array_map(fn ($c) => [$c['method'], $c['uri'], $c['user']], $this->calls()));
    }

    // ── the model, chosen per conversation (owner, 2026-10-11) ─────────────

    private const DEEPSEEK = ['key' => 'default', 'label' => 'DeepSeek V4 Flash', 'default' => true];
    private const GEMINI = ['key' => 'gemini', 'label' => 'Gemini 3.8 Flash', 'default' => false];

    public function test_a_person_granted_gemini_picks_the_model_when_starting_a_conversation(): void
    {
        $this->api(['/ask/quota' => ['models' => [self::DEEPSEEK, self::GEMINI]] + self::OPEN]);
        $html = $this->as('Dev', ['volunteer'])->get('/chat')->assertOk()->getContent();
        $this->assertStringContainsString('<select id="askModel"', $html);
        $this->assertMatchesRegularExpression('#<option value="default"\s+selected\s*>DeepSeek V4 Flash \(default\)</option>#', $html);
        $this->assertMatchesRegularExpression('#<option value="gemini"\s*>Gemini 3.8 Flash</option>#', $html);
        $this->assertStringContainsString('or Gemini 3.8 Flash from Google if you choose it', $html);
    }

    public function test_without_a_grant_there_is_no_picker_and_the_default_is_named(): void
    {
        foreach ([self::OPEN, ['models' => [self::DEEPSEEK]] + self::OPEN] as $quota) {
            $this->api(['/ask/quota' => $quota]);
            $html = $this->as('Dev' . count($quota), ['volunteer'])->get('/chat')->assertOk()->getContent();
            $this->assertStringNotContainsString('id="askModel"', $html);
            $this->assertStringContainsString('DeepSeek V4 Flash, reached through OpenRouter.', $html);
            $this->assertStringNotContainsString('Gemini', $html);
            proc_terminate($this->server);          // the next quota needs a fresh stub
            proc_close($this->server);
            $this->server = null;
        }
    }

    public function test_a_saved_conversation_keeps_its_model_and_offers_no_picker(): void
    {
        $this->api(['/ask/quota' => ['models' => [self::DEEPSEEK, self::GEMINI]] + self::OPEN,
                    '/ask/conversations' => $this->conversations(),
                    '/ask/conversations/' . self::CID => ['id' => self::CID, 'title' => 't', 'turns' => 1,
                        'model' => 'gemini', 'model_label' => 'Gemini 3.8 Flash',
                        'transcript' => [], 'created_at' => 'x', 'updated_at' => 'x']]);
        $html = $this->as('Dev')->get('/chat/c/' . self::CID)->assertOk()->getContent();
        $this->assertStringNotContainsString('id="askModel"', $html);
        $this->assertStringContainsString('<p class="db-ask-quota db-ask-model">Gemini 3.8 Flash</p>', $html);
    }

    public function test_an_admins_quota_reads_unlimited(): void
    {
        // An unlimited person sees no count at all (design review, owner 2026-10-26).
        $this->api(['/ask/quota' => ['allowed' => true, 'questions_left' => null, 'daily_questions' => null,
                                     'unlimited' => true, 'ceiling_reached' => false]]);
        $this->as('Boss')->get('/chat')->assertOk()->assertDontSee('questions left today')
            ->assertDontSee('No daily question limit')->assertSee('js/ask.js', false);
    }

    public function test_the_days_limit_shows_only_when_it_is_close(): void
    {
        // 200 a day is not news; 20 or fewer is (the view's $showLeft, js/ask.js QUOTA_SHOWN_AT).
        $this->api(['/ask/quota' => ['allowed' => true, 'questions_left' => 180, 'daily_questions' => 200,
                                     'unlimited' => false, 'ceiling_reached' => false]]);
        $this->as('Boss')->get('/chat')->assertOk()->assertDontSee('180 questions left today');
        $this->api(['/ask/quota' => ['allowed' => true, 'questions_left' => 20, 'daily_questions' => 200,
                                     'unlimited' => false, 'ceiling_reached' => false]]);
        $this->as('Boss')->get('/chat')->assertOk()->assertSee('20 questions left today');
    }

    public function test_only_an_admin_grants_gemini_and_only_gemini(): void
    {
        $this->api(['/ask/people/' => ['person_id' => 42, 'model' => 'gemini', 'granted' => true]]);
        $this->as('Vol', ['volunteer'])->post('/admin/people/42/ask/model', ['model' => 'gemini', 'action' => 'grant'])
            ->assertForbidden();
        $this->assertSame([], $this->calls());
        $this->as('Boss', ['admin'])->post('/admin/people/42/ask/model', ['model' => 'gemini', 'action' => 'grant'])
            ->assertRedirect('/admin/people')->assertSessionHas('people_ok', 'Gemini 3.8 Flash allowed in Ask Databook.');
        $this->as('Boss2', ['admin'])->post('/admin/people/42/ask/model', ['model' => 'gemini', 'action' => 'revoke'])
            ->assertRedirect('/admin/people');
        foreach ([['model' => 'default', 'action' => 'grant'], ['model' => 'gemini', 'action' => 'delete']] as $bad)
            $this->as('Boss3', ['admin'])->post('/admin/people/42/ask/model', $bad)->assertStatus(422);
        $this->assertSame([['POST', '/ask/people/42/models/gemini/grant', 'token-of-Boss'],
                           ['POST', '/ask/people/42/models/gemini/revoke', 'token-of-Boss2']],
            array_map(fn ($c) => [$c['method'], $c['uri'], $c['user']], $this->calls()));
    }

    public function test_the_people_page_shows_who_may_choose_gemini(): void
    {
        $db = DB::connection('accounts');
        $granted = $db->table('person')->insertGetId(['email' => 'g@example.org', 'display_name' => 'Granted', 'created_at' => now()]);
        $plain = $db->table('person')->insertGetId(['email' => 'p@example.org', 'display_name' => 'Plain', 'created_at' => now()]);
        foreach ([$granted, $plain] as $id)
            $db->table('grants')->insert(['person_id' => $id, 'role' => 'volunteer', 'granted_at' => now()]);
        $this->api(['/review/track-record' => ['people' => []],
                    '/ask/model-grants' => ['grants' => [(string) $granted => [['model' => 'gemini', 'label' => 'Gemini 3.8 Flash']]],
                                            'models' => [self::GEMINI]]]);
        $html = $this->as('Boss')->get('/admin/people')->assertOk()->getContent();
        $this->assertSame(1, substr_count($html, 'Take away Gemini'));
        $this->assertSame(1, substr_count($html, 'Allow Gemini 3.8 Flash in chat'));
        $this->assertStringContainsString('may choose Gemini 3.8 Flash (admin)', $html);
        $this->assertStringContainsString('action="' . route('admin.people.askModel', ['id' => $granted]) . '"', $html);
    }

    private function menubarAt(string $path, array $data = []): string
    {
        // The menubar reads the path through the Request facade (Request::is), which
        // caches the instance it resolved: swap both, or every render sees '/'.
        $request = Request::create($path);
        $this->app->instance('request', $request);
        \Illuminate\Support\Facades\Request::swap($request);
        return view('sub.menubar', $data)->render();
    }

    private function menubarOnRoute(string $path, array $data = []): string
    {
        // A real route match, so routeIs() and route('section') answer as on the site.
        $request = Request::create($path);
        $route = app('router')->getRoutes()->match($request);
        $request->setRouteResolver(fn () => $route);
        $this->app->instance('request', $request);
        \Illuminate\Support\Facades\Request::swap($request);
        return view('sub.menubar', $data)->render();
    }

    public function test_the_launcher_shows_on_an_agencys_digital_tab_and_names_the_agency(): void
    {
        // The menubar's nav loop reuses `$section`: the first build read it and the tab
        // showed no launcher on prod (2026-10-06). The route's own parameter decides.
        $org = ['name' => 'DEPT. OF CONSUMER & WORKER PROTECTION', 'display_name' => 'Department of Consumer and Worker Protection'];
        $tab = $this->menubarOnRoute('/o/170010866-department-of-consumer-and-worker-protection/digital',
            ['section' => 'digital', 'org' => $org, 'id' => 170010866]);
        $this->assertStringContainsString('db-ask-launcher', $tab);
        $this->assertStringContainsString('chat?agency=Department%20of%20Consumer%20and%20Worker%20Protection', $tab);
        foreach (['/o/170010866-department-of-consumer-and-worker-protection/procurement',
                  '/o/170010866-department-of-consumer-and-worker-protection/digital/estate/a866-dcwpbp.nyc.gov',
                  '/o/170010866-department-of-consumer-and-worker-protection/digital/security'] as $path)
            $this->assertStringNotContainsString('db-ask-launcher',
                $this->menubarOnRoute($path, ['section' => 'digital', 'org' => $org]), $path);
    }

    public function test_the_launcher_shows_on_the_section_and_an_agencys_digital_tab_only(): void
    {
        $this->assertStringContainsString('db-ask-launcher', $this->menubarOnRoute('/sites/digital-services/contracts'));
        // Inside its project site's frame (the section's own bar steps aside), still there.
        $this->assertStringContainsString('db-ask-launcher', $this->menubarOnRoute('/sites/digital-services/contracts',
            ['siteFrame' => ['slug' => 'digital-services']]));
        $this->assertStringNotContainsString('db-ask-launcher', $this->menubarAt('/procurement/contracts'));
        $this->assertStringNotContainsString('db-ask-launcher', $this->menubarAt('/'));
        config(['ask.enabled' => false]);
        $this->assertStringNotContainsString('db-ask-launcher', $this->menubarOnRoute('/sites/digital-services/contracts'));
        config(['ask.enabled' => true, 'identity.enabled' => false]);
        $this->assertStringNotContainsString('db-ask-launcher', $this->menubarOnRoute('/sites/digital-services/contracts'));
    }

    // ── saved artifacts (design study 2026-11-21, A4) ──────────────────────
    private const AID = 'Ab3dEf6hIj9kLm2n';

    private function artifactRow(array $over = []): array
    {
        return array_merge(['id' => self::AID, 'kind' => 'table', 'title' => 'Sample: paid <b>by</b> vendor', 'head_version' => 1,
            'share' => 'private', 'restricted' => false, 'restricted_to' => null, 'origin_conversation' => self::CID,
            'origin_turn' => 1, 'origin_item' => 'sp1', 'chat_exists' => true,
            'created_at' => '2026-11-20T12:00:00+00:00', 'updated_at' => '2026-11-20T12:00:00+00:00'], $over);
    }

    private function artifactRead(array $content, array $over = []): array
    {
        return ['artifact' => $this->artifactRow($over), 'chat_title' => "Sanitation's vendors",
            'version' => ['n' => 1, 'content' => $content, 'made_by' => 'save', 'note' => null, 'created_at' => '2026-11-20T12:00:00+00:00'],
            'versions' => [['n' => 1, 'made_by' => 'save', 'note' => null, 'created_at' => '2026-11-20T12:00:00+00:00']]];
    }

    private const TABLE = ['kind' => 'table', 'tool' => 'get_spending', 'id' => 'sp1', 'title' => 'Sample: paid by vendor',
        'columns' => [['key' => 'vendor', 'label' => 'Vendor', 'format' => 'text']], 'rows' => [['vendor' => 'Sample Carting']]];

    public function test_the_artifact_pages_404_unless_identity_and_the_chat_are_on(): void
    {
        foreach ([['identity.enabled' => false], ['identity.enabled' => true, 'ask.enabled' => false]] as $off) {
            config($off);
            $this->get('/chat/artifacts')->assertNotFound();
            $this->get('/chat/artifacts/' . self::AID)->assertNotFound();
            $this->postJson('/chat/artifacts')->assertNotFound();
        }
    }

    public function test_the_artifacts_list_is_the_persons_own_newest_first_and_never_stored(): void
    {
        $this->api(['/ask/artifacts' => ['artifacts' => [
            $this->artifactRow(),
            $this->artifactRow(['id' => 'Zz3dEf6hIj9kLm2n', 'kind' => 'doc', 'title' => 'Why exams take long', 'head_version' => 2,
                                'origin_conversation' => null, 'origin_turn' => null, 'origin_item' => 'answer', 'chat_exists' => false,
                                'restricted' => true]),
        ], 'limit' => 500]]);
        $r = $this->as('Dev')->get('/chat/artifacts')->assertOk();
        $html = $r->getContent();
        $this->assertStringContainsString('no-store', $r->headers->get('Cache-Control'));
        $this->assertStringContainsString('Sample: paid &lt;b&gt;by&lt;/b&gt; vendor', $html, 'a title is text');
        $this->assertStringContainsString('href="' . route('ask.artifact', ['artifact' => self::AID]) . '"', $html);
        $this->assertStringContainsString('its chat was deleted', $html);
        $this->assertStringContainsString('Project material', $html);
        $this->assertStringContainsString('All 2', $html);
        $this->assertSame([['GET', '/ask/artifacts', 'token-of-Dev']], $this->askCalls());
        $docs = $this->as('Dev')->get('/chat/artifacts?kind=doc')->assertOk()->getContent();
        $this->assertStringContainsString('Why exams take long', $docs);
        $this->assertStringNotContainsString('paid &lt;b&gt;by', $docs);
        $this->flushSession();
        $this->get('/chat/artifacts')->assertRedirect();
    }

    public function test_the_list_says_what_is_shared_and_what_was_taken_down(): void
    {
        // Review 2026-11-22 U2: every artifact was badged "Private" under "Only you see them".
        // C4: a taken-down one opened as "no such artifact" and could never be deleted.
        $this->api(['/ask/artifacts' => ['artifacts' => [
            $this->artifactRow(['share' => 'public', 'share_latest' => true, 'embed_origins' => ['https://example.org', 'https://news.example.com']]),
            $this->artifactRow(['id' => 'Yy3dEf6hIj9kLm2n', 'title' => 'Removed sample', 'taken_down' => true, 'taken_down_reason' => 'Sample reason']),
            $this->artifactRow(['id' => 'Xx3dEf6hIj9kLm2n', 'title' => 'Stopped sample', 'link_stopped_at' => '2026-11-22T15:00:00+00:00']),
        ], 'limit' => 500]]);
        $html = $this->as('Dev')->get('/chat/artifacts')->assertOk()->getContent();
        $this->assertStringContainsString('Anyone with the link', $html);
        $this->assertStringContainsString('Newest always shown', $html);
        $this->assertStringContainsString('Embedded on 2 sites', $html);
        $this->assertStringNotContainsString('Only you see them', $html);
        $this->assertStringContainsString('Taken down by Databook: Sample reason.', $html);
        $this->assertStringContainsString('Link stopped by Databook', $html, 'U8 (re-review 2026-11-23)');
        $this->assertStringContainsString('action="' . route('ask.artifact.delete', ['artifact' => 'Yy3dEf6hIj9kLm2n']) . '"', $html);
        $this->assertStringNotContainsString('href="' . route('ask.artifact', ['artifact' => 'Yy3dEf6hIj9kLm2n']) . '"', $html, 'it cannot be opened');
    }

    public function test_an_empty_list_says_how_to_save_and_a_failing_api_says_so(): void
    {
        $this->api(['/ask/artifacts' => ['artifacts' => [], 'limit' => 500]]);
        $this->as('Dev')->get('/chat/artifacts')->assertOk()->assertSee('Nothing saved yet.');
        $this->api(['/ask/artifacts' => ['__status' => 503, '__body' => []]]);
        $this->as('Dev')->get('/chat/artifacts')->assertOk()->assertSee("can't be loaded right now", false);
    }

    public function test_save_sends_only_the_conversation_turn_and_item_as_the_person(): void
    {
        $this->api(['/ask/artifacts' => ['__status' => 201, '__body' => ['artifact' => $this->artifactRow(), 'created' => true]]]);
        $r = $this->as('Dev')->postJson('/chat/artifacts', ['conversation_id' => self::CID, 'turn' => 2, 'item' => 'sp1',
            'title' => 'ignored', 'rows' => [['vendor' => 'injected']]])->assertOk()
            ->assertJson(['id' => self::AID, 'created' => true, 'url' => route('ask.artifact', ['artifact' => self::AID])]);
        $this->assertStringContainsString('no-store', $r->headers->get('Cache-Control'));
        $call = array_values(array_filter($this->calls(), fn ($c) => $c['uri'] === '/ask/artifacts'))[0];
        $this->assertSame(['POST', 'token-of-Dev'], [$call['method'], $call['user']]);
        $this->assertSame(['conversation_id' => self::CID, 'turn' => 2, 'item' => 'sp1'], $call['body'], 'never the page\'s data');
    }

    public function test_save_refuses_bad_input_before_the_api_and_passes_the_apis_refusals_through(): void
    {
        $this->api(['/ask/artifacts' => ['__status' => 429, '__body' => ['detail' => 'You have 500 saved artifacts.']]]);
        foreach ([['conversation_id' => 'bad id!', 'turn' => 1, 'item' => 'sp1'], ['conversation_id' => self::CID, 'turn' => '1', 'item' => 'sp1'],
                  ['conversation_id' => self::CID, 'turn' => 1, 'item' => '<x>']] as $bad)
            $this->as('Dev')->postJson('/chat/artifacts', $bad)->assertStatus(422);
        $this->assertSame([], $this->askCalls());
        $this->as('Dev')->postJson('/chat/artifacts', ['conversation_id' => self::CID, 'turn' => 1, 'item' => 'answer'])
            ->assertStatus(429)->assertJson(['detail' => 'You have 500 saved artifacts.']);
        $this->flushSession();
        $this->postJson('/chat/artifacts', ['conversation_id' => self::CID, 'turn' => 1, 'item' => 'sp1'])->assertStatus(401);
    }

    public function test_a_saved_table_is_drawn_from_its_data_with_its_versions(): void
    {
        $this->api(['/ask/artifacts/' => $this->artifactRead(['data' => self::TABLE, 'view' => [], 'call' => null, 'as_of' => '2026-11-20T12:00:00+00:00']),
                    '/ask/quota' => ['allowed' => true]]);
        $r = $this->as('Dev')->get('/chat/artifacts/' . self::AID)->assertOk();
        $html = $r->getContent();
        $this->assertStringContainsString('no-store', $r->headers->get('Cache-Control'));
        $this->assertStringContainsString('data-db-artifact', $html);
        $this->assertStringContainsString('js/db-artifact.js', $html);
        $this->assertStringContainsString('Sample: paid &lt;b&gt;by&lt;/b&gt; vendor', $html);
        $this->assertStringContainsString('From the chat', $html);
        $this->assertStringContainsString('href="' . route('ask.conversation', ['conversation' => self::CID]) . '"', $html);
        $this->assertStringContainsString('Version 1 of 1', $html);
        $this->assertStringContainsString('Data as of November 20, 2026', $html);
        // The artifact, then its preview links for the Share panel (C3).
        $this->assertSame([['GET', '/ask/artifacts/' . self::AID, 'token-of-Dev'], ['GET', '/ask/quota', 'token-of-Dev'],
                           ['GET', '/ask/artifacts/' . self::AID . '/previews', 'token-of-Dev']], $this->askCalls());
    }

    public function test_a_saved_answer_is_escaped_text_with_its_sources_and_the_ai_tag(): void
    {
        $this->api(['/ask/artifacts/' => $this->artifactRead(['body_md' => "Sample Carting was paid **\$100**.[^1]\n\n<script>alert(1)</script> [x](javascript:alert(2))",
            'tables' => [['data' => self::TABLE]], 'removed' => [['sentence' => 'A removed claim.']], 'human_edited' => false,
            'sources' => [['n' => 1, 'kind' => 'city', 'title' => 'Checkbook: Sanitation', 'link' => 'https://databook.nyc/x'],
                          ['n' => 2, 'kind' => 'web', 'title' => 'Bad link', 'link' => 'javascript:alert(3)']]], ['kind' => 'doc'])]);
        $html = $this->as('Dev')->get('/chat/artifacts/' . self::AID)->assertOk()->getContent();
        $this->assertStringContainsString('<strong>$100</strong>', $html);
        $this->assertStringContainsString('&lt;script&gt;alert(1)&lt;/script&gt;', $html);
        $this->assertStringNotContainsString('<script>alert(1)', $html);
        $this->assertDoesNotMatchRegularExpression('/(href|src)="\s*javascript:/i', $html, 'no unsafe link: as text at most');
        $this->assertStringContainsString('href="#src-1"', $html);
        $this->assertStringContainsString('<a href="https://databook.nyc/x"', $html);
        $this->assertStringContainsString('A removed claim.', $html);
        $this->assertStringContainsString('db-analysis-tag', $html, 'an AI-written page carries the tag');
        $this->assertStringContainsString('data-db-artifact', $html, 'its tables are drawn from data');
        $this->assertStringContainsString(route('ask.artifact.download', ['artifact' => self::AID]), $html);
    }

    public function test_a_document_downloads_as_markdown_and_a_table_does_not(): void
    {
        $this->api(['/ask/artifacts/' => $this->artifactRead(['body_md' => 'Sample text.', 'tables' => [], 'removed' => [],
            'sources' => [['n' => 1, 'title' => 'Checkbook', 'link' => 'https://databook.nyc/x']]], ['kind' => 'doc', 'title' => 'My Note!'])]);
        $r = $this->as('Dev')->get('/chat/artifacts/' . self::AID . '/download')->assertOk();
        $this->assertStringContainsString('filename="my-note.md"', $r->headers->get('Content-Disposition'));
        $this->assertStringContainsString("# My Note!\n\nSample text.", $r->getContent());
        $this->assertStringContainsString('1. Checkbook <https://databook.nyc/x>', $r->getContent());
        $this->api(['/ask/artifacts/' => $this->artifactRead(['data' => self::TABLE])]);
        $this->as('Dev')->get('/chat/artifacts/' . self::AID . '/download')->assertNotFound();
    }

    private const TABLE2 = ['kind' => 'table', 'tool' => 'get_spending', 'id' => 'sp1', 'title' => 'Sample: paid by vendor',
        'columns' => [['key' => 'vendor', 'label' => 'Vendor', 'format' => 'text'], ['key' => 'agency', 'label' => 'Agency', 'format' => 'text'],
                      ['key' => 'paid', 'label' => 'Paid', 'format' => 'money']],
        'rows' => [['vendor' => 'Sample Carting', 'agency' => 'Dept A', 'paid' => 100], ['vendor' => 'Sample Salt', 'agency' => 'Dept B', 'paid' => 300]],
        'chart' => ['kind' => 'bar', 'label' => 'vendor', 'value' => 'paid']];

    private function viewedContent(array $view, array $shownRows): array
    {
        $shown = array_merge(self::TABLE2, ['rows' => $shownRows]);
        return ['data' => self::TABLE2, 'view' => $view, 'call' => null, 'as_of' => null,
            'shown' => ['table' => $shown, 'caption' => $view['caption'] ?? null, 'rows_saved' => 2,
                        'rows_matching' => count($shownRows), 'view' => $view]];
    }

    public function test_the_page_draws_the_view_the_api_derived_with_its_caption_and_controls(): void
    {
        $view = ['caption' => 'Only the big one', 'filters' => [['key' => 'paid', 'op' => 'gt', 'value' => 150]]];
        $this->api(['/ask/artifacts/' => $this->artifactRead($this->viewedContent($view, [self::TABLE2['rows'][1]]))]);
        $html = $this->as('Dev')->get('/chat/artifacts/' . self::AID)->assertOk()->getContent();
        $this->assertStringContainsString('Sample Salt', $html);
        $this->assertStringNotContainsString('Sample Carting', $html, 'the shown table, not the saved data');
        $this->assertStringContainsString('Only the big one', $html);
        $this->assertStringContainsString('Filtered: 1 of the 2 saved rows match.', $html);
        $this->assertStringContainsString('action="' . route('ask.artifact.view', ['artifact' => self::AID]) . '"', $html);
        $this->assertStringContainsString('name="base_version" value="1"', $html);
        $this->assertMatchesRegularExpression('/<option value="gt" selected>is over<\/option>/', $html, 'the form shows the view as it stands');
    }

    public function test_the_view_controls_send_the_whole_view_on_the_version_shown_and_keep_what_they_do_not_show(): void
    {
        $view = ['labels' => ['paid' => 'Amount'], 'filters' => [['key' => 'agency', 'op' => 'eq', 'value' => 'Dept A'],
                                                                ['key' => 'paid', 'op' => 'gt', 'value' => 1]]];
        $this->api(['/ask/artifacts/' . self::AID . '/view' => ['artifact' => $this->artifactRow(['head_version' => 2]), 'changed' => true,
                        'note' => 'Sorted by Paid, highest first'],
                    '/ask/artifacts/' => $this->artifactRead($this->viewedContent($view, self::TABLE2['rows']))]);
        $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/view', [
            'base_version' => '1', 'title' => 'Sample: paid by vendor', 'caption' => '  Two   vendors ',
            'cols' => ['paid', 'vendor', 'nope'], 'sort' => 'paid:desc', 'filter_key' => 'agency', 'filter_op' => 'contains',
            'filter_value' => 'Dept', 'limit' => '10', 'chart' => 'column:paid', 'rows' => [['vendor' => 'injected']],
        ])->assertRedirect(route('ask.artifact', ['artifact' => self::AID]))
          ->assertSessionHas('askStatus', 'Version 2: Sorted by Paid, highest first.');
        $call = array_values(array_filter($this->calls(), fn ($c) => str_ends_with($c['uri'], '/view')))[0];
        $this->assertSame(['POST', 'token-of-Dev'], [$call['method'], $call['user']]);
        $this->assertSame(['base_version' => 1, 'view' => [
            'labels' => ['paid' => 'Amount'],                                   // kept: no control shows it
            'filters' => [['key' => 'agency', 'op' => 'contains', 'value' => 'Dept'], ['key' => 'paid', 'op' => 'gt', 'value' => 1]],
            'caption' => 'Two vendors', 'columns' => ['vendor', 'paid'], 'sort' => ['key' => 'paid', 'dir' => 'desc'],
            'limit' => 10, 'chart' => ['kind' => 'column', 'label' => 'vendor', 'value' => 'paid'],
        ]], $call['body'], 'no rows, no unknown column, the saved title is no setting');
    }

    public function test_a_view_the_api_refuses_says_why_and_an_old_version_offers_restore_not_controls(): void
    {
        $this->api(['/ask/artifacts/' . self::AID . '/view' => ['__status' => 409, '__body' => ['detail' => 'This artifact changed in another tab. Reload to see its newest version.']],
                    '/ask/artifacts/' => $this->artifactRead($this->viewedContent([], self::TABLE2['rows']))]);
        $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/view', ['base_version' => '1', 'cols' => ['vendor']])
            ->assertSessionHas('askError', 'This artifact changed in another tab. Reload to see its newest version.');
        $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/view', ['base_version' => '1', 'cols' => []])
            ->assertSessionHas('askError', 'Keep at least one column.');
        $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/view', ['base_version' => 'x', 'cols' => ['vendor']])->assertStatus(422);

        $old = $this->artifactRead($this->viewedContent([], self::TABLE2['rows']), ['head_version' => 3]);
        $this->api(['/ask/artifacts/' . self::AID . '/versions/1/restore' => ['artifact' => $this->artifactRow(['head_version' => 4])],
                    '/ask/artifacts/' => $old]);
        $html = $this->as('Dev')->get('/chat/artifacts/' . self::AID . '?version=1')->assertOk()->getContent();
        $this->assertStringContainsString('Restore version 1', $html);
        $this->assertStringContainsString('action="' . route('ask.artifact.restore', ['artifact' => self::AID, 'n' => 1]) . '"', $html);
        $this->assertStringNotContainsString('Change how this table looks', $html, 'an old version is not edited in place');
        $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/versions/1/restore')
            ->assertSessionHas('askStatus', 'Version 1 restored as the newest version.');
        $this->assertContains(['POST', '/ask/artifacts/' . self::AID . '/versions/1/restore', 'token-of-Dev'], $this->askCalls());
    }

    public function test_version_arrows_step_through_the_kept_versions_and_suggestions_sit_above_the_thread(): void
    {
        // Owner, 2026-11-23: claude.ai's ‹ › beside the version menu; and on an empty thread the
        // suggestions sat at the column's foot, under the empty thread that fills the column.
        $read = $this->artifactRead($this->viewedContent([], self::TABLE2['rows']), ['head_version' => 5]);
        $read['version']['n'] = 3;
        $read['versions'] = array_map(fn ($n) => ['n' => $n, 'made_by' => 'view', 'note' => null, 'created_at' => '2026-11-20T12:00:00+00:00'], [5, 3, 1]);
        $this->api(['/ask/artifacts/' => $read, '/ask/quota' => ['allowed' => true]]);
        $html = $this->as('Dev')->get('/chat/artifacts/' . self::AID . '?version=3')->assertOk()->getContent();
        $this->assertStringContainsString('href="' . route('ask.artifact', ['artifact' => self::AID, 'version' => 1]) . '" aria-label="Version 1, the one before"', $html,
            'the one before is the kept 1, not a pruned 2');
        $this->assertStringContainsString('href="' . route('ask.artifact', ['artifact' => self::AID]) . '" aria-label="Version 5, the one after"', $html,
            'the newest links without a version');

        $read['version']['n'] = 5;
        $this->api(['/ask/artifacts/' => $read, '/ask/quota' => ['allowed' => true]]);
        $html = $this->as('Dev')->get('/chat/artifacts/' . self::AID)->assertOk()->getContent();
        $this->assertStringNotContainsString('the one after', $html, 'nothing after the newest');
        $this->assertLessThan(strpos($html, 'id="artThread"'), strpos($html, 'id="artSuggest"'), 'the suggestions come before the thread');

        $read['versions'] = [['n' => 5, 'made_by' => 'save', 'note' => null, 'created_at' => '2026-11-20T12:00:00+00:00']];
        $this->api(['/ask/artifacts/' => $read, '/ask/quota' => ['allowed' => true]]);
        $html = $this->as('Dev')->get('/chat/artifacts/' . self::AID)->assertOk()->getContent();
        $this->assertStringNotContainsString('db-art-vstep', $html, 'one version: no arrows');
    }

    public function test_a_table_has_its_own_chat_with_its_thread_on_the_newest_version_only(): void
    {
        $read = $this->artifactRead($this->viewedContent([], self::TABLE2['rows']), ['head_version' => 3]);
        $read['version']['n'] = 3;
        $read['thread'] = ['id' => 'Th3dEf6hIj9kLm2nQ1sTaa', 'turns' => [
            ['turn' => 1, 'question' => 'hide <b>agency</b>', 'answer' => 'Hid Agency.', 'artifact_version' => 2],
            ['turn' => 2, 'question' => 'sort it', 'answer' => 'This artifact changed in another tab, so nothing was changed.', 'artifact_version' => null],
            ['turn' => 3, 'question' => 'columns please', 'answer' => 'Made it a column chart of Paid.', 'artifact_version' => 3]]];
        $this->api(['/ask/artifacts/' => $read, '/ask/quota' => ['allowed' => true]]);
        $html = $this->as('Dev')->get('/chat/artifacts/' . self::AID)->assertOk()->getContent();
        $this->assertStringContainsString('id="artChat"', $html);
        $this->assertStringContainsString('data-artifact="' . self::AID . '"', $html);
        $this->assertStringContainsString('data-thread="Th3dEf6hIj9kLm2nQ1sTaa"', $html);
        $this->assertStringContainsString('data-ticket-url="' . route('ask.ticket') . '"', $html);
        $this->assertStringContainsString('hide &lt;b&gt;agency&lt;/b&gt;', $html, 'a question is text');
        $this->assertStringContainsString('action="' . route('ask.artifact.restore', ['artifact' => self::AID, 'n' => 2]) . '"', $html,
            'an earlier turn\'s version can be restored');
        $this->assertStringNotContainsString(route('ask.artifact.restore', ['artifact' => self::AID, 'n' => 3]), $html, 'the newest is not');
        $this->assertStringNotContainsString('For example:', $html, 'suggestions only on an empty thread');
        $this->assertStringContainsString('js/ask-artifact-chat.js', $html);

        unset($read['thread']);
        $this->api(['/ask/artifacts/' => $read, '/ask/quota' => ['allowed' => true]]);
        $html = $this->as('Dev')->get('/chat/artifacts/' . self::AID)->assertOk()->getContent();
        $this->assertStringContainsString('data-thread=""', $html);
        $this->assertStringContainsString('data-suggest="Sort by Paid, highest first"', $html, 'suggestions from its own columns');
        $read['version']['n'] = 1;
        $this->api(['/ask/artifacts/' => $read, '/ask/quota' => ['allowed' => true]]);
        $html = $this->as('Dev')->get('/chat/artifacts/' . self::AID . '?version=1')->assertOk()->getContent();
        $this->assertStringNotContainsString('id="artChat"', $html, 'an old version has no chat');
        $this->api(['/ask/artifacts/' => $this->artifactRead(['body_md' => 'Text.', 'tables' => [], 'sources' => []], ['kind' => 'doc']), '/ask/quota' => ['allowed' => true]]);
        $html = $this->as('Dev')->get('/chat/artifacts/' . self::AID)->getContent();
        $this->assertStringContainsString('id="artChat"', $html, 'a document has its chat too (B4)');
        $this->assertStringContainsString('data-suggest="Make it shorter"', $html);
        $this->assertStringContainsString('figure no source returned is removed', $html);
    }

    public function test_run_again_shows_for_an_open_lookup_and_sends_only_the_version_shown(): void
    {
        $content = $this->viewedContent([], self::TABLE2['rows']) + ['rerunnable' => true];
        $content['as_of'] = '2026-11-20T12:00:00+00:00';
        $this->api(['/ask/artifacts/' . self::AID . '/rerun' => ['version' => 2, 'note' => 'Ran the lookup again'],
                    '/ask/artifacts/' => $this->artifactRead($content)]);
        $html = $this->as('Dev')->get('/chat/artifacts/' . self::AID)->assertOk()->getContent();
        $this->assertStringContainsString('action="' . route('ask.artifact.rerun', ['artifact' => self::AID]) . '"', $html);
        $this->assertStringContainsString('Data as of November 20, 2026', $html);
        $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/rerun', ['base_version' => '1', 'args' => ['agency' => 'x']])
            ->assertSessionHas('askStatus', 'Version 2: Ran the lookup again.');
        $call = array_values(array_filter($this->calls(), fn ($c) => str_ends_with($c['uri'], '/rerun')))[0];
        $this->assertSame(['base_version' => 1], $call['body'], 'the button changes no argument');

        $this->api(['/ask/artifacts/' . self::AID . '/rerun' => ['__status' => 502, '__body' => ['detail' => 'The lookup failed; nothing was changed. Try again later.']],
                    '/ask/artifacts/' => $this->artifactRead(['rerunnable' => false] + $content)]);
        $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/rerun', ['base_version' => '1'])
            ->assertSessionHas('askError', 'The lookup failed; nothing was changed. Try again later.');
        $this->assertStringNotContainsString('ask.artifact.rerun', $this->as('Dev')->get('/chat/artifacts/' . self::AID)->getContent());
        $this->assertStringNotContainsString(route('ask.artifact.rerun', ['artifact' => self::AID]),
            $this->as('Dev')->get('/chat/artifacts/' . self::AID)->getContent(), 'a project tool\'s table has no Run again');
    }

    public function test_a_document_can_be_typed_into_previewed_without_saving_and_marked_when_saved(): void
    {
        $doc = $this->artifactRead(['body_md' => 'Sample text.', 'tables' => [], 'sources' => [], 'removed' => []], ['kind' => 'doc']);
        $this->api(['/ask/artifacts/' . self::AID . '/text' => ['artifact' => $this->artifactRow(['kind' => 'doc', 'head_version' => 2]), 'changed' => true],
                    '/ask/artifacts/' => $doc]);
        $html = $this->as('Dev')->get('/chat/artifacts/' . self::AID)->assertOk()->getContent();
        $this->assertStringContainsString('action="' . route('ask.artifact.text', ['artifact' => self::AID]) . '"', $html);
        $this->assertStringContainsString('>Sample text.</textarea>', $html);
        $this->assertStringNotContainsString('class="db-art-edited"', $html);

        $html = $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/text',
            ['base_version' => '1', 'body_md' => "**Mine** <script>alert(1)</script>", 'action' => 'preview'])->assertOk()->getContent();
        $this->assertStringContainsString('Preview of your text', $html);
        $this->assertStringContainsString('<strong>Mine</strong> &lt;script&gt;', $html, 'the draft drawn escaped');
        $this->assertStringNotContainsString('<script>alert(1)', $html);
        $this->assertSame([], array_values(array_filter($this->calls(), fn ($c) => str_ends_with($c['uri'], '/text'))), 'a preview saves nothing');

        $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/text', ['base_version' => '1', 'body_md' => "Mine\r\nnow", 'action' => 'save'])
            ->assertSessionHas('askStatus', 'Version 2: your text is saved.');
        $call = array_values(array_filter($this->calls(), fn ($c) => str_ends_with($c['uri'], '/text')))[0];
        $this->assertSame(['base_version' => 1, 'body_md' => "Mine\nnow"], $call['body']);
        $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/text', ['base_version' => '1', 'body_md' => '   '])
            ->assertSessionHas('askError', 'The text is empty.');

        $doc['version']['content']['human_edited'] = true;
        $doc['version']['made_by'] = 'manual';
        $this->api(['/ask/artifacts/' => $doc]);
        $this->assertStringContainsString('class="db-art-edited"', $this->as('Dev')->get('/chat/artifacts/' . self::AID)->getContent());
    }

    public function test_a_person_ask_is_not_open_to_gets_no_copy_and_no_chat(): void
    {
        // Review 2026-11-22 U3: they were offered a copy they could not change or find again.
        // U16: a refused copy says so beside the button, never inside "Report a problem".
        $this->api(['/ask/quota' => ['allowed' => false], '/ask/shared/artifact' => ['page' => $this->publicTable(), 'artifact_id' => self::AID, 'level' => 'public']]);
        $html = $this->as('Dev')->get('/artifact/' . self::TOKEN)->assertOk()->getContent();
        $this->assertStringNotContainsString('Make a copy to change', $html);
        $this->as('Dev')->post('/artifact/' . self::TOKEN . '/copy')->assertRedirect()
            ->assertSessionHas('copyError', fn ($m) => str_contains($m, 'not open to your account'))->assertSessionMissing('reportError');
        $this->assertNull(collect($this->calls())->firstWhere('uri', '/ask/shared/artifact/copy'), 'no copy was made');
        $this->flushSession();
        $this->assertStringContainsString('Make a copy to change', $this->get('/artifact/' . self::TOKEN)->getContent(), 'signed out: offered, with sign-in');
        // Re-review 2026-11-23 C5: a failed check is "could not check", never "not open to you".
        $this->api(['/ask/quota' => ['__status' => 503, '__body' => []], '/ask/shared/artifact' => ['page' => $this->publicTable(), 'artifact_id' => self::AID, 'level' => 'public']]);
        $this->assertStringContainsString('Make a copy to change', $this->as('Dev')->get('/artifact/' . self::TOKEN)->getContent());
        $this->as('Dev')->post('/artifact/' . self::TOKEN . '/copy')->assertSessionHas('copyError', fn ($m) => str_contains($m, 'could not be checked'));
    }

    public function test_an_embed_sites_error_stays_in_the_open_panel_beside_its_field(): void
    {
        // Re-review 2026-11-23 A5: the error came back with the panel closed and the field unmarked.
        $content = ['data' => self::TABLE, 'view' => [], 'call' => null, 'as_of' => null];
        $this->api(['/ask/artifacts/' . self::AID . '/share/embed' => ['__status' => 422, '__body' => ['detail' => 'Sample: not a site.']],
                    '/ask/artifacts/' => $this->artifactRead($content, ['share' => 'public', 'shared_version' => 1, 'embed_origins' => ['https://example.org']])]);
        $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/share/embed', ['origins' => 'not a site'])
            ->assertSessionHas('embedError', 'Sample: not a site.');
        $html = $this->as('Dev')->withSession(['embedError' => 'Sample: not a site.', 'embedOrigins' => 'not a site'])
            ->get('/chat/artifacts/' . self::AID)->assertOk()->getContent();
        $this->assertMatchesRegularExpression('/db-art-share"\s+open data-keep-open/', $html);
        $this->assertStringContainsString('aria-invalid="true"', $html);
        $this->assertStringContainsString('id="artEmbedError" role="alert">Sample: not a site.', $html);
        $this->assertStringContainsString('>not a site</textarea>', $html, 'what was typed comes back (A10)');
    }

    // ── Ratings (docs/ASK-FEEDBACK-PLAN.md F2) ──────────────────────────────────────────────

    public function test_a_chat_carries_its_rated_turns_and_a_rating_names_only_what_is_rated(): void
    {
        $turns = [['turn' => 1, 'question' => 'Q?', 'answer' => 'A.', 'removed' => [], 'out_of_scope' => false, 'tools' => []]];
        $this->api(['/ask/quota' => self::OPEN, '/ask/conversations/' . self::CID => ['id' => self::CID, 'title' => 'T', 'turns' => 1,
                        'transcript' => $turns, 'created_at' => 'x', 'updated_at' => 'x'],
                    '/ask/conversations' => $this->conversations(),
                    '/ask/feedback/mine' => ['feedback' => [['id' => 5, 'kind' => 'turn', 'conversation_id' => self::CID, 'turn' => 1, 'rating' => 'down'],
                                                            ['id' => 6, 'kind' => 'turn', 'conversation_id' => 'OtherChat12345', 'turn' => 2, 'rating' => 'up']]],
                    '/ask/feedback' => ['__status' => 201, '__body' => ['feedback' => ['id' => 7, 'rating' => 'up']]]]);
        $html = $this->as('Dev')->get('/chat/c/' . self::CID)->assertOk()->getContent();
        $this->assertStringContainsString('data-rate-url="' . route('ask.rate') . '"', $html);
        preg_match('#<script type="application/json" id="askRated">(.*?)</script>#s', $html, $m);
        $this->assertSame(['1' => 'down'], json_decode($m[1], true), 'only this chat\'s rated turns');

        $this->as('Dev')->withoutMiddleware(\App\Http\Middleware\VerifyCsrfToken::class)
            ->postJson('/chat/rate', ['conversation_id' => self::CID, 'turn' => 1, 'rating' => 'up', 'reasons' => ['too_slow', 'nope'],
                                     'comment' => '  Fine.  ', 'answer' => 'Smuggled text'])
            ->assertOk()->assertJson(['ok' => true]);
        $sent = collect($this->calls())->firstWhere(fn ($c) => $c['method'] === 'POST' && $c['uri'] === '/ask/feedback');
        $this->assertSame(['kind' => 'turn', 'conversation_id' => self::CID, 'turn' => 1, 'rating' => 'up', 'reasons' => ['too_slow'],
                           'comment' => 'Fine.'], $sent['body'], 'never the answer\'s text: the api copies it from the chat');
        $this->assertSame('token-of-Dev', $sent['user']);
        $this->as('Dev')->withoutMiddleware(\App\Http\Middleware\VerifyCsrfToken::class)
            ->postJson('/chat/rate', ['conversation_id' => self::CID, 'turn' => 1, 'rating' => 'meh'])->assertStatus(422);
    }

    public function test_an_artifact_version_is_rated_from_its_page_and_my_feedback_lists_and_withdraws(): void
    {
        $content = ['data' => self::TABLE, 'view' => [], 'call' => null, 'as_of' => null];
        $this->api(['/ask/feedback/mine' => ['feedback' => [['id' => 9, 'kind' => 'artifact', 'artifact_id' => self::AID, 'artifact_version' => 1,
                        'about' => 'Sample <b>table</b>', 'rating' => 'down', 'reason_words' => ['Hard to read'], 'comment' => 'Sample <i>note</i>',
                        'status' => 'new', 'updated_at' => '2026-11-23T12:00:00+00:00']]],
                    '/ask/feedback/9/withdraw' => ['withdrawn' => true],
                    '/ask/feedback' => ['__status' => 201, '__body' => ['feedback' => ['id' => 10]]],
                    '/ask/artifacts/' => $this->artifactRead($content), '/ask/quota' => ['allowed' => true]]);
        $page = $this->as('Dev')->get('/chat/artifacts/' . self::AID)->assertOk()->getContent();
        $this->assertStringContainsString('action="' . route('ask.artifact.rate', ['artifact' => self::AID]) . '"', $page);
        $this->assertStringContainsString('Sending shares this version with Databook', $page);
        $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/rate', ['version' => '1', 'rating' => 'down', 'reasons' => ['hard_to_read'], 'comment' => 'x'])
            ->assertRedirect(route('ask.artifact', ['artifact' => self::AID, 'version' => 1]))->assertSessionHas('askStatus');
        $sent = collect($this->calls())->firstWhere(fn ($c) => $c['method'] === 'POST' && $c['uri'] === '/ask/feedback');
        $this->assertSame(['kind' => 'artifact', 'artifact_id' => self::AID, 'artifact_version' => 1, 'rating' => 'down',
                           'reasons' => ['hard_to_read'], 'comment' => 'x'], $sent['body']);

        $mine = $this->as('Dev')->get('/my/feedback')->assertOk()->assertHeader('Cache-Control', 'no-store, private')->getContent();
        $this->assertStringContainsString('Sample &lt;b&gt;table&lt;/b&gt;', $mine);
        $this->assertStringContainsString('Sample &lt;i&gt;note&lt;/i&gt;', $mine);
        $this->assertStringContainsString('Waiting for a reviewer', $mine);
        $this->as('Dev')->post('/my/feedback/9/withdraw')->assertRedirect(route('my.feedback'))->assertSessionHas('status');
        $this->flushSession();
        $this->get('/my/feedback')->assertRedirect();
        // The frontend smoke's baseline (identity off on CI): refused before the controller, as /my/following.
        config(['identity.enabled' => false]);
        $this->get('/my/feedback')->assertStatus(403);
    }

    public function test_a_failed_text_save_keeps_the_draft_on_the_page(): void
    {
        // Review 2026-11-22 U8: the page came back with the stored text while saying "copy it".
        $doc = $this->artifactRead(['body_md' => 'Stored text.', 'tables' => [], 'sources' => [], 'removed' => []], ['kind' => 'doc', 'head_version' => 2]);
        $doc['version']['n'] = 2;                    // the newest, made while the person typed
        $this->api(['/ask/artifacts/' . self::AID . '/text' => ['__status' => 409, '__body' => ['detail' => 'It changed meanwhile.']],
                    '/ask/artifacts/' => $doc]);
        $html = $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/text', ['base_version' => '1', 'body_md' => 'My long draft.', 'action' => 'save'])
            ->assertOk()->getContent();
        $this->assertStringContainsString('>My long draft.</textarea>', $html);
        // Re-review 2026-11-23 U1: the draft now rests on the newest version, so Save works next time.
        $this->assertStringContainsString('Version 2 was made while you typed', $html);
        $this->assertStringContainsString('name="base_version" value="2"', $html);
    }

    public function test_a_new_link_is_shown_inside_the_open_share_panel_and_survives_the_embed_save(): void
    {
        // U4: the once-shown link was under the panel that opened over it. U5: saving the embed
        // sites dropped it, so the embed code said YOUR-LINK.
        $content = ['data' => self::TABLE, 'view' => [], 'call' => null, 'as_of' => null];
        $link = url('/artifact/' . self::TOKEN);
        $this->api(['/ask/artifacts/' . self::AID . '/share/embed' => ['embed_origins' => ['https://example.org']],
                    '/ask/artifacts/' => $this->artifactRead($content, ['share' => 'public', 'shared_version' => 1, 'embed_origins' => ['https://example.org']])]);
        $html = $this->as('Dev')->withSession(['shareLink' => $link])->get('/chat/artifacts/' . self::AID)->assertOk()->getContent();
        $panel = substr($html, strpos($html, 'db-art-share-panel'));
        $this->assertLessThan(strpos($panel, '</details>'), strpos($panel, 'The link (shown only once)'), 'inside the panel');
        $this->assertStringContainsString('name="link" value="' . $link . '"', $html, 'the embed form carries it back');
        // ⚠ Start clean: withSession's shareLink would otherwise still be there and prove nothing
        // (live check 2026-11-23: url() dropped the slash, and this test passed anyway).
        $this->flushSession();
        $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/share/embed', ['origins' => 'https://example.org', 'link' => $link])
            ->assertSessionHas('shareLink', $link);
        $this->flushSession();                       // withSession and the flash carry over: start clean
        $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/share/embed', ['origins' => 'https://example.org', 'link' => 'https://evil.example/artifact/' . self::TOKEN])
            ->assertSessionMissing('shareLink');
        $html = $this->as('Dev')->withSession(['shareLink' => $link])->get('/chat/artifacts/' . self::AID)->getContent();
        $this->assertStringContainsString(e('<iframe src="' . $link . '/embed" title="'), $html, 'the code carries the link and a title (A4)');
    }

    public function test_someone_elses_artifact_is_a_404_and_a_bad_id_never_reaches_the_api(): void
    {
        $this->api(['/ask/artifacts/' => ['__status' => 404, '__body' => ['detail' => 'no such artifact']]]);
        $this->as('Dev')->get('/chat/artifacts/' . self::AID)->assertNotFound();
        foreach (['rename' => ['title' => 'x'], 'copy' => [], 'delete' => []] as $action => $body)
            $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/' . $action, $body)->assertNotFound();
        $before = count($this->askCalls());
        $this->as('Dev')->get('/chat/artifacts/short')->assertNotFound();
        $this->as('Dev')->get('/chat/artifacts/' . self::AID . '%27--')->assertNotFound();
        $this->assertSame($before, count($this->askCalls()));
        $this->flushSession();
        $this->get('/chat/artifacts/' . self::AID)->assertRedirect();
        $this->post('/chat/artifacts/' . self::AID . '/delete')->assertStatus(401);
    }

    public function test_rename_copy_and_delete_go_to_the_api_as_the_person(): void
    {
        $this->api(['/ask/artifacts/' . self::AID . '/rename' => ['artifact' => $this->artifactRow()],
                    '/ask/artifacts/' . self::AID . '/copy' => ['__status' => 201, '__body' => ['artifact' => $this->artifactRow(['id' => 'Cc3dEf6hIj9kLm2n'])]],
                    '/ask/artifacts/' . self::AID . '/delete' => ['deleted' => true]]);
        $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/rename', ['title' => "  New \n name "])
            ->assertRedirect(route('ask.artifact', ['artifact' => self::AID]))->assertSessionHas('askStatus', 'Renamed.');
        $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/copy')
            ->assertRedirect(route('ask.artifact', ['artifact' => 'Cc3dEf6hIj9kLm2n']));
        $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/delete')
            ->assertRedirect(route('ask.artifacts'))->assertSessionHas('askStatus', 'Artifact deleted.');
        $this->assertSame([['POST', '/ask/artifacts/' . self::AID . '/rename', 'token-of-Dev'],
                           ['POST', '/ask/artifacts/' . self::AID . '/copy', 'token-of-Dev'],
                           ['POST', '/ask/artifacts/' . self::AID . '/delete', 'token-of-Dev']], $this->askCalls());
        $this->assertSame(['title' => 'New name'], $this->calls()[0]['body']);
        $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/rename', ['title' => '   '])->assertStatus(422);
    }

    public function test_the_chat_links_artifacts_marks_what_it_saved_and_says_what_a_delete_keeps(): void
    {
        $this->api(['/ask/quota' => self::OPEN, '/ask/conversations' => $this->conversations(),
                    '/ask/conversations/' . self::CID => ['id' => self::CID, 'title' => "Sanitation's Microsoft spending",
                        'transcript' => [['turn' => 1, 'question' => 'Q', 'answer' => 'A', 'tools' => [], 'artifacts' => []]]],
                    '/ask/artifacts' => ['artifacts' => [$this->artifactRow(), $this->artifactRow(['id' => 'Zz3dEf6hIj9kLm2n', 'origin_item' => 'answer'])]]]);
        $html = $this->as('Dev')->get('/chat/c/' . self::CID)->assertOk()->getContent();
        $this->assertStringContainsString('href="' . route('ask.artifacts') . '"', $html);
        $this->assertMatchesRegularExpression('/data-art-count[^>]*>2</', $html);
        $this->assertStringContainsString('data-artifacts-url="' . route('ask.artifacts.save') . '"', $html);
        $this->assertStringContainsString('<script type="application/json" id="askSaved">{"1:sp1":"' . self::AID . '","1:answer":"Zz3dEf6hIj9kLm2n"}</script>', $html);
        $this->assertStringContainsString('Its 2 saved artifacts stay in Artifacts.', $html);
        $this->assertStringContainsString('data-confirm="Delete this conversation and its private answers? This cannot be undone."', $html,
            'a chat with nothing saved says nothing about artifacts');
    }

    public function test_a_deleted_conversation_says_its_artifacts_stay(): void
    {
        $this->api(['/ask/conversations/' . self::CID . '/delete' => ['deleted' => true, 'answers_deleted' => 1, 'artifacts_kept' => 3]]);
        $this->as('Dev')->post('/chat/c/' . self::CID . '/delete')
            ->assertSessionHas('askStatus', 'Conversation deleted. Its 3 saved artifacts stay in Artifacts.');
    }

    // ── Phase C1: the shared page's template, for its owner only (SharedPage) ──────────────────

    private function publicTable(array $over = []): array
    {
        return array_merge(['kind' => 'table', 'title' => 'Sample: paid <b>by</b> vendor', 'byline' => 'A Databook reader',
            'version' => 3, 'version_date' => '2026-11-21T15:00:00+00:00', 'caption' => 'Sample figures only',
            'filtered' => true, 'rows_saved' => 4, 'rows_matching' => 2, 'as_of' => '2026-11-20T12:00:00+00:00',
            'table' => ['kind' => 'table', 'id' => 'sp1', 'title' => 'Sample: paid by vendor', 'rows' => [['vendor' => 'Sample Carting']],
                        'columns' => [['key' => 'vendor', 'label' => 'Vendor', 'format' => 'text']]]], $over);
    }

    /** Every <script> in the page: [has src, type]. */
    private function scripts(string $html): array
    {
        preg_match_all('/<script\b([^>]*)>/i', $html, $m);
        return array_map(fn ($a) => [str_contains($a, 'src='), preg_match('/type="([^"]+)"/', $a, $t) ? $t[1] : null], $m[1]);
    }

    public function test_the_preview_is_the_shared_template_under_its_strict_headers(): void
    {
        $this->api(['/ask/artifacts/' . self::AID . '/preview' => ['page' => $this->publicTable(), 'restricted' => false, 'head_version' => 5]]);
        $r = $this->as('Dev')->get('/chat/artifacts/' . self::AID . '/preview?version=3')->assertOk();
        $this->assertSame(\App\Custom\SharedPage::CSP, $r->headers->get('Content-Security-Policy'));
        $this->assertStringContainsString('no-store', $r->headers->get('Cache-Control'));
        $this->assertStringContainsString('private', $r->headers->get('Cache-Control'));
        $this->assertStringContainsString('no-transform', $r->headers->get('Cache-Control'), 'the edge injects nothing');
        $this->assertSame('noindex, nofollow', $r->headers->get('X-Robots-Tag'));
        $this->assertSame('no-referrer', $r->headers->get('Referrer-Policy'));
        $this->assertFalse($r->headers->has('X-Frame-Options'), 'the CSP frame-ancestors decides (FrameOptions leaves it)');
        $html = $r->getContent();
        // Review 2026-11-22 U14: which version, which one viewers see, and a way back.
        $this->assertStringContainsString('Preview of version 3, as others would see it. Only you can see this preview. It is not shared.', $html);
        $this->assertStringContainsString('>Back to your artifact</a>', $html);
        $this->api(['/ask/artifacts/' . self::AID . '/preview' => ['page' => $this->publicTable(), 'restricted' => false, 'head_version' => 5, 'viewers_see' => 2]]);
        $this->assertStringContainsString('Viewers of its link see version 2.',
            $this->as('Dev')->get('/chat/artifacts/' . self::AID . '/preview?version=3')->assertOk()->getContent());
        $this->assertStringContainsString('Sample: paid &lt;b&gt;by&lt;/b&gt; vendor', $html, 'a title is text');
        $this->assertStringContainsString('Made by A Databook reader with Ask Databook · version of November 21, 2026', $html);
        $this->assertStringContainsString('Filtered: 2 of the 4 saved rows match.', $html);
        $this->assertStringContainsString('Databook data as of November 20, 2026.', $html);
        $this->assertStringContainsString('<meta name="robots" content="noindex, nofollow">', $html);
        // The CSP allows no inline script or style: every script has a src, or is a data block.
        foreach ($this->scripts($html) as [$src, $type])
            $this->assertTrue($src || $type === 'application/json', 'an inline script: ' . json_encode([$src, $type]));
        $this->assertContains([false, 'application/json'], $this->scripts($html), 'the table travels as data');
        $this->assertDoesNotMatchRegularExpression('/<style\b|\sstyle="|\son[a-z]+=/i', $html, 'no inline style or handler');
        $this->assertStringNotContainsString('googletagmanager', $html, 'no Analytics');
        $this->assertSame([['GET', '/ask/artifacts/' . self::AID . '/preview?version=3', 'token-of-Dev']], $this->askCalls());
    }

    public function test_a_document_with_script_or_a_javascript_link_renders_inert(): void
    {
        $doc = ['kind' => 'doc', 'title' => 'Sample note', 'byline' => 'Dev Person', 'version' => 2,
            'version_date' => '2026-11-21T15:00:00+00:00', 'human_edited' => true, 'tables' => [],
            'body_md' => "Paid \$100.[^1] Also[^9].\n\n<script>alert(1)</script> <img src=x onerror=alert(2)> [click](javascript:alert(3))",
            'sources' => [['n' => 1, 'title' => 'Sample page', 'link' => 'https://databook.nyc/x'], ['n' => 2, 'title' => 'Bad', 'link' => 'javascript:alert(4)']]];
        $this->api(['/ask/artifacts/' . self::AID . '/preview' => ['page' => $doc, 'restricted' => true, 'head_version' => 2]]);
        $html = $this->as('Dev')->get('/chat/artifacts/' . self::AID . '/preview')->assertOk()->getContent();
        $this->assertStringContainsString('&lt;script&gt;alert(1)&lt;/script&gt;', $html);
        $this->assertStringNotContainsString('<img', $html);
        $this->assertDoesNotMatchRegularExpression('/href="\s*javascript:/i', $html, 'an unsafe link is never a link');
        $this->assertStringContainsString('<sup><a href="#src-1" class="db-art-cite">1</a></sup>', $html);
        $this->assertStringNotContainsString('#src-9', $html, 'a mark with no source leads nowhere, so it is dropped');
        $this->assertStringContainsString('Edited by its author', $html);
        $this->assertStringContainsString('Made by Dev Person with Ask Databook', $html);
        $this->assertStringContainsString('members-only material, so it can never get a public link', $html);
        foreach ($this->scripts($html) as [$src, $type])
            $this->assertTrue($src || $type === 'application/json');
    }

    public function test_the_preview_is_its_owners_only_and_a_failing_api_is_not_a_blank_page(): void
    {
        $this->get('/chat/artifacts/' . self::AID . '/preview')->assertRedirect();
        $this->api(['/ask/artifacts/' . self::AID . '/preview' => ['__status' => 404, '__body' => ['detail' => 'no such artifact']]]);
        $this->as('Dev')->get('/chat/artifacts/' . self::AID . '/preview')->assertNotFound();
        $this->api(['/ask/artifacts/' . self::AID . '/preview' => ['page' => ['kind' => 'nope']]]);
        $this->as('Dev')->get('/chat/artifacts/' . self::AID . '/preview')->assertStatus(503);
        $this->get('/chat/artifacts/not-an-id/preview')->assertNotFound();
    }

    // ── Phase C2: sharing by link ─────────────────────────────────────────────────────────────

    private const TOKEN = 'Sh4r3dT0k3nSampleOnly0aaaaaaaaaaaaaaaaaaaaa';

    public function test_a_shared_link_is_the_one_404_when_off_unknown_or_stopped(): void
    {
        $this->assertSame(43, strlen(self::TOKEN));
        foreach ([['identity.enabled' => false], ['identity.enabled' => true, 'ask.enabled' => false]] as $off) {
            config($off);
            $r = $this->get('/artifact/' . self::TOKEN)->assertNotFound();
            $this->assertSame(\App\Custom\SharedPage::CSP, $r->headers->get('Content-Security-Policy'));
        }
        config(['identity.enabled' => true, 'ask.enabled' => true]);
        $this->api(['/ask/shared/artifact' => ['__status' => 404, '__body' => ['detail' => 'not found']]]);
        $r = $this->get('/artifact/' . self::TOKEN)->assertNotFound()->assertSee('This page', false)->assertSee("isn't here", false);
        $this->assertStringContainsString('no-store', $r->headers->get('Cache-Control'));
        $this->assertSame('noindex, nofollow', $r->headers->get('X-Robots-Tag'));
        $this->assertStringNotContainsString(self::TOKEN, $r->getContent(), 'a miss never echoes the key');
        $call = $this->calls()[0];
        $this->assertSame(['POST', '/ask/shared/artifact'], [$call['method'], $call['uri']]);
        $this->assertSame(['token' => self::TOKEN], $call['body'], 'the key travels in the body, never an address');
        $this->get('/artifact/too-short')->assertNotFound();
    }

    public function test_a_shared_page_draws_the_pinned_version_under_the_strict_headers_with_a_report_form(): void
    {
        $this->api(['/ask/shared/artifact' => ['page' => $this->publicTable(), 'artifact_id' => self::AID, 'level' => 'public']]);
        $r = $this->get('/artifact/' . self::TOKEN)->assertOk();
        $this->assertSame(\App\Custom\SharedPage::CSP, $r->headers->get('Content-Security-Policy'));
        $this->assertSame('no-referrer', $r->headers->get('Referrer-Policy'));
        $html = $r->getContent();
        $this->assertStringContainsString('Made by A Databook reader with Ask Databook', $html);
        $this->assertStringNotContainsString('Preview:', $html, 'no preview bar on a shared page');
        $this->assertStringNotContainsString(self::AID, $html, 'the artifact id is not printed');
        $this->assertStringContainsString('Report a problem with this page', $html);
        $this->assertStringContainsString('to report a problem', $html, 'signed out: asked to sign in');
        foreach ($this->scripts($html) as [$src, $type])
            $this->assertTrue($src || $type === 'application/json');
        $signedIn = $this->as('Dev')->get('/artifact/' . self::TOKEN)->assertOk()->getContent();
        $this->assertStringContainsString('action="' . route('shared.artifact.report', ['token' => self::TOKEN]) . '"', $signedIn);
        $this->assertStringContainsString('name="_token"', $signedIn, 'the form carries its CSRF field');
    }

    public function test_a_signed_in_link_tells_a_signed_out_viewer_why_and_offers_sign_in_and_back(): void
    {
        // Review 2026-11-22 U9: one line saying why before the identity provider.
        $this->api(['/ask/shared/artifact' => ['__status' => 401, '__body' => ['detail' => 'signin']]]);
        $r = $this->get('/artifact/' . self::TOKEN);
        $r->assertStatus(401)->assertSee('only to people signed in to Databook')
            ->assertSee(e(route('identity.signin', ['return' => '/artifact/' . self::TOKEN])), false);
        $this->assertSame('no-referrer', $r->headers->get('Referrer-Policy'));
        $this->assertStringContainsString('no-store', (string) $r->headers->get('Cache-Control'));
    }

    public function test_a_report_names_the_artifact_never_the_link(): void
    {
        $this->api(['/ask/shared/artifact' => ['page' => $this->publicTable(), 'artifact_id' => self::AID, 'level' => 'public'],
                    '/page-reports' => ['ok' => true, 'project_label' => 'Databook']]);
        $this->as('Dev')->post('/artifact/' . self::TOKEN . '/report', ['category' => 'other', 'message' => 'This names a private person.'])
            ->assertRedirect('/artifact/' . self::TOKEN . '#report')
            ->assertSessionHas('reportOk');
        $report = collect($this->calls())->firstWhere('uri', '/page-reports');
        $this->assertSame('/artifact', $report['body']['page_path']);
        $this->assertSame('artifact', $report['body']['target_kind']);
        $this->assertSame('artifact/' . self::AID, $report['body']['target_id']);
        $this->assertStringNotContainsString(self::TOKEN, $report['raw'], 'the report never stores the key');
        $this->flushSession();
        $this->post('/artifact/' . self::TOKEN . '/report', ['message' => 'x'])->assertRedirect();
    }

    public function test_share_shows_a_new_link_once_and_passes_the_apis_refusal_through(): void
    {
        $this->api(['/ask/artifacts/' . self::AID . '/share' => ['share' => 'public', 'shared_version' => 2, 'token' => self::TOKEN, 'head_version' => 2]]);
        $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/share', ['level' => 'public'])
            ->assertRedirect(route('ask.artifact', ['artifact' => self::AID]))
            ->assertSessionHas('shareLink', route('shared.artifact', ['token' => self::TOKEN]));
        $sent = collect($this->calls())->firstWhere('uri', '/ask/artifacts/' . self::AID . '/share');
        $this->assertSame(['level' => 'public', 'new_link' => false], $sent['body']);
        $this->api(['/ask/artifacts/' . self::AID . '/share' => ['__status' => 422, '__body' => ['detail' => 'This holds a project\'s members-only material.']]]);
        $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/share', ['level' => 'link'])
            ->assertSessionHas('askError', 'This holds a project\'s members-only material.')->assertSessionMissing('shareLink');
        $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/share', ['level' => 'everyone'])->assertSessionHas('askError');
    }

    private const USAGE = [
        'day' => '2026-12-02', 'probe_person' => 999001, 'test_floor' => 999000,
        'totals' => [
            'people' => ['who' => 'people', 'questions' => 26, 'cost_usd' => 0.237399, 'questions_7d' => 5, 'cost_7d' => 0.009543,
                         'questions_30d' => 18, 'cost_30d' => 0.123615, 'first_day' => '2026-10-06', 'last_day' => '2026-12-02'],
            'public' => ['who' => 'public', 'questions' => 7, 'cost_usd' => 0.01255, 'questions_7d' => 0, 'cost_7d' => 0,
                         'questions_30d' => 3, 'cost_30d' => 0.002492, 'first_day' => '2026-10-28', 'last_day' => '2026-11-24'],
            'probe' => ['who' => 'probe', 'questions' => 888, 'cost_usd' => 7.577791, 'questions_7d' => 102, 'cost_7d' => 0.896238,
                        'questions_30d' => 469, 'cost_30d' => 4.041939, 'first_day' => '2026-10-06', 'last_day' => '2026-12-02'],
            'test' => ['who' => 'test', 'questions' => 13, 'cost_usd' => 0.338883, 'questions_7d' => 0, 'cost_7d' => 0,
                       'questions_30d' => 0, 'cost_30d' => 0, 'first_day' => '2026-10-06', 'last_day' => '2026-10-06'],
        ],
        'real_use' => ['questions' => 33, 'cost_usd' => 0.249949, 'questions_7d' => 5, 'cost_7d' => 0.009543, 'questions_30d' => 21, 'cost_30d' => 0.126107],
        'all' => ['questions' => 934, 'cost_usd' => 8.166623],
        'weeks' => [['period' => '2026-11-30', 'people' => ['questions' => 5, 'cost_usd' => 0.009543], 'probe' => ['questions' => 38, 'cost_usd' => 0.343319]]],
        'days' => [['period' => '2026-12-02', 'people' => ['questions' => 5, 'cost_usd' => 0.009543], 'probe' => ['questions' => 8, 'cost_usd' => 0.07769]]],
        'people' => [
            ['person_id' => 11, 'who' => 'people', 'questions' => 5, 'cost_usd' => 0.009543, 'days' => 1, 'public_questions' => 1, 'public_cost_usd' => 0.001344,
             'first_day' => '2026-11-09', 'last_day' => '2026-12-02', 'conversations' => 1, 'turns' => 5, 'refused' => 2, 'ratings' => 2],
            ['person_id' => 999001, 'who' => 'probe', 'questions' => 888, 'cost_usd' => 7.577791, 'days' => 58, 'public_questions' => 0, 'public_cost_usd' => 0,
             'first_day' => '2026-10-06', 'last_day' => '2026-12-02', 'conversations' => 0, 'turns' => 0, 'refused' => 0, 'ratings' => 0],
        ],
        'refusals' => [['person_id' => 11, 'conversation_id' => 'iqAKKtOtVd1_oJ869cDMaQ', 'project' => null, 'turn' => 1,
                        'question' => 'what popular <b>civil service</b> titles pay the most?', 'at' => '2026-12-02T11:07:23+00:00']],
        'refusal_counts' => [['mode' => 'workspace', 'project' => '', 'refused' => 2]],
        'feedback' => [['id' => 5, 'person_id' => 11, 'kind' => 'turn', 'conversation_id' => 'iqAKKtOtVd1_oJ869cDMaQ', 'turn' => 5, 'artifact_id' => null,
                        'artifact_version' => null, 'rating' => 'down', 'reasons' => ['wrong'], 'comment' => 'Not right', 'status' => 'new',
                        'created_at' => '2026-12-02T11:13:01+00:00', 'question' => 'how many contracts with microsoft', 'title' => null]],
        'public_projects' => [['project' => 'civil-service-reform', 'tickets' => 6, 'answered' => 6, 'refused' => 0, 'other' => 0, 'signed_in' => 3,
                               'cost_usd' => 0.012154, 'first_at' => '2026-10-28T18:43:01+00:00', 'last_at' => '2026-11-24T22:24:58+00:00']],
        'public_questions' => [['id' => 813, 'project' => 'civil-service-reform', 'person_id' => null, 'outcome' => 'answered', 'cost_usd' => 0.000752,
                                'created_at' => '2026-11-24T22:24:58+00:00', 'question' => 'What is this site about?']],
        'names' => ['11' => 'Sample Reader'],
    ];

    public function test_the_ask_usage_page_is_admins_only_and_keeps_the_probe_out_of_real_use(): void
    {
        $this->api(['/restricted/ask-usage' => self::USAGE]);
        $this->as('Vol', ['volunteer'])->get('/admin/usage/ask')->assertStatus(403);
        $this->as('Aide', ['reviewer'])->get('/admin/usage/ask')->assertStatus(403);
        $r = $this->as('Boss')->get('/admin/usage/ask')->assertOk();
        $this->assertStringContainsString('no-store', $r->headers->get('Cache-Control'));
        $html = $r->getContent();
        // Real use: 26 people + 7 public = 33, $0.2499; the probe's 888 / $7.58 on its own line.
        $this->assertMatchesRegularExpression('/Questions, all time.*?>\s*33\s*</s', $html);
        $this->assertStringContainsString('$0.2499 since October 6, 2026', $html);
        $this->assertMatchesRegularExpression('/Health-check probe \(scripts\/ask-health.sh, person 999001\).*?not real use.*?>888<.*?\$7\.58/s', $html);
        $this->assertStringContainsString('The health check is 93% of all spend.', $html);
        $this->assertStringContainsString('Sample Reader', $html);
        $this->assertStringContainsString('href="' . route('admin.ask-usage.person', ['id' => 11]) . '"', $html);
        $this->assertStringNotContainsString('href="' . route('admin.ask-usage.person', ['id' => 999001]) . '"', $html, 'the probe has no drill-in link');
        $this->assertStringContainsString('what popular &lt;b&gt;civil service&lt;/b&gt; titles pay the most?', $html, 'a refused question, escaped');
        $this->assertStringContainsString('#c-iqAKKtOtVd1_oJ869cDMaQ-t1', $html);
        $this->assertStringContainsString('Not right', $html);
        $this->assertStringContainsString('civil-service-reform', $html);
        $this->assertStringContainsString('What is this site about?', $html);
    }

    public function test_one_person_s_ask_usage_shows_a_refused_turn_and_their_tickets(): void
    {
        $person = ['person_id' => 11, 'who' => 'people', 'name' => 'Sample Reader', 'names_available' => true,
            'conversations' => [['id' => 'iqAKKtOtVd1_oJ869cDMaQ', 'title' => 'civil service titles', 'project' => null, 'model' => 'default',
                'created_at' => '2026-12-02T11:07:23+00:00', 'updated_at' => '2026-12-02T11:12:11+00:00', 'archived_at' => null, 'artifact_id' => null, 'turns' => 2,
                'transcript' => [
                    ['turn' => 1, 'at' => '2026-12-02T11:07:23+00:00', 'question' => 'which titles pay most without an exam?', 'answer' => 'Out of scope.',
                     'answer_chars' => 13, 'tools' => [], 'out_of_scope' => true, 'limited' => false, 'record_id' => null, 'cost_usd' => null, 'model' => null],
                    ['turn' => 2, 'at' => '2026-12-02T11:08:10+00:00', 'question' => 'micropurchases in 2025', 'answer' => 'About 12,000.',
                     'answer_chars' => 13, 'tools' => ['get_contract_stats'], 'out_of_scope' => false, 'limited' => false, 'record_id' => 941, 'cost_usd' => 0.001781, 'model' => 'deepseek'],
                ]]],
            'tickets' => [['id' => 938, 'mode' => 'workspace', 'project' => null, 'created_at' => '2026-12-02T11:07:20+00:00', 'redeemed_at' => null,
                'settled_at' => null, 'outcome' => 'out_of_scope', 'cost_usd' => 0.000707, 'tools' => [], 'web' => false, 'refunded' => false, 'record_id' => null]],
            'usage' => [['day' => '2026-12-02', 'questions' => 5, 'cost_usd' => 0.009543]],
            'feedback' => [['id' => 4, 'kind' => 'turn', 'conversation_id' => 'iqAKKtOtVd1_oJ869cDMaQ', 'turn' => 2, 'artifact_id' => null, 'artifact_version' => null,
                'rating' => 'up', 'reasons' => [], 'comment' => null, 'status' => 'new', 'created_at' => '2026-12-02T11:08:25+00:00']]];
        $this->api(['/restricted/ask-usage/people/11' => $person]);
        $this->as('Vol', ['volunteer'])->get('/admin/usage/ask/people/11')->assertStatus(403);
        $html = $this->as('Boss')->get('/admin/usage/ask/people/11')->assertOk()->getContent();
        $this->assertStringContainsString('<h1 class="mb-1">Sample Reader</h1>', $html);
        $this->assertStringContainsString('id="c-iqAKKtOtVd1_oJ869cDMaQ-t1"', $html);
        $this->assertStringContainsString('which titles pay most without an exam?', $html);
        $this->assertSame(2, substr_count($html, 'refused: out of scope'), 'the refused turn and its ticket');
        $this->assertStringContainsString('$0.0018', $html);
        $this->assertStringContainsString('rated up', $html);
        $this->assertStringContainsString('Lookups: get_contract_stats', $html);
    }

    public function test_ask_usage_for_nobody_is_a_404_and_a_failed_read_says_so(): void
    {
        $this->api(['/restricted/ask-usage/people/4242' => ['detail' => 'no Ask use by this person']], 404);
        $this->as('Boss')->get('/admin/usage/ask/people/4242')->assertStatus(404);
        $this->api([], 500);
        $this->assertStringContainsString("Usage can't be read right now", $this->as('Boss2')->get('/admin/usage/ask')->assertOk()->getContent());
        $this->as('Boss3')->get('/admin/usage/ask/people/abc')->assertStatus(404);
    }

    private const TOOLS = [
        'groups' => [
            ['name' => 'places', 'summary' => 'Use this group for questions about a place.', 'tools' => [
                ['name' => 'get_building', 'title' => 'Building profile (BIN)', 'use_when' => 'Use when the question is about one building.',
                 'floor' => null, 'off' => null, 'eval' => ['questions' => 3, 'right' => 2, 'failed' => 1],
                 'outside' => ['calls' => 14, 'sessions' => 5, 'days' => 3, 'last_day' => '2026-12-05']],
                ['name' => 'get_public_safety', 'title' => 'Crime complaints by precinct', 'use_when' => 'Use when asked about crime.',
                 'floor' => null, 'off' => ['by' => 11, 'by_name' => 'Sample Admin', 'at' => '2026-12-05T15:00:00+00:00', 'why' => 'Wrong precinct totals'],
                 'eval' => null, 'outside' => ['calls' => 0]],
            ]],
            ['name' => 'jobs', 'summary' => 'Use this group for the civil service.', 'tools' => [
                ['name' => 'get_top_salaries', 'title' => 'Top salaries', 'use_when' => 'Use when asked who was paid the most.',
                 'floor' => 'names City employees beside their pay', 'off' => null, 'eval' => null, 'outside' => ['calls' => 0]],
            ]],
        ],
        'eval_run' => ['label' => 'weekly-2026-11-30', 'run_on' => '2026-11-30', 'agent_model' => 'deepseek/deepseek-v4-flash'],
        'eval_available' => true, 'gone' => [],
        'usage' => ['window_days' => 30, 'coverage' => ['days' => 30, 'ok' => 29, 'partial' => [], 'missing' => ['2026-12-01']]],
    ];

    public function test_the_ask_tools_page_is_admins_only_and_shows_each_tools_switch_line_and_check(): void
    {
        $this->api(['/restricted/ask-tools' => self::TOOLS]);
        $this->as('Vol', ['volunteer'])->get('/admin/ask/tools')->assertStatus(403);
        $this->as('Mod', ['moderator'])->get('/admin/ask/tools')->assertStatus(403);
        $r = $this->as('Boss')->get('/admin/ask/tools')->assertOk();
        $this->assertStringContainsString('no-store', $r->headers->get('Cache-Control'));
        $html = $r->getContent();
        $this->assertStringContainsString('Use when the question is about one building.', $html);
        // Central's review of #1636: the page says which chats the switches reach, and which they do not.
        $this->assertStringContainsString('the short chat on public pages, nothing else', $html);
        $this->assertStringContainsString("A project site's assistant and the AI helpers", html_entity_decode($html, ENT_QUOTES));
        $this->assertStringContainsString('Use this group for questions about a place.', $html);
        $this->assertMatchesRegularExpression('/2 right of 3.*?1 failed/s', $html);
        $this->assertStringContainsString('unmeasured', $html);
        $this->assertStringContainsString('Sample Admin', $html);
        $this->assertStringContainsString('Wrong precinct totals', $html);
        $this->assertStringContainsString('action="' . route('admin.ask-tools.on', ['tool' => 'get_public_safety']) . '"', $html);
        $this->assertStringContainsString('action="' . route('admin.ask-tools.off', ['tool' => 'get_building']) . '"', $html);
        // The floor has no switch at all.
        $this->assertStringContainsString('never offered', $html);
        $this->assertStringNotContainsString(route('admin.ask-tools.off', ['tool' => 'get_top_salaries']), $html);
        $this->assertStringContainsString('weekly-2026-11-30', $html);
        // Outside use beside each tool (routers/mcp_usage.py), read against the window's coverage.
        $this->assertMatchesRegularExpression('/14 calls\s*<div class="text-muted">on 3 days/', $html);
        $this->assertStringContainsString('29 of 30 days fully counted', $html);
        $this->assertStringContainsString('href="' . route('admin.usage.mcp') . '"', $html);
    }

    private const MCP_USAGE = [
        'recorded' => true, 'window_days' => 30, 'first_day' => '2026-08-21', 'last_day' => '2026-12-06',
        'own_split_from' => '2026-12-07',
        'coverage' => ['days' => 30, 'ok' => 28, 'partial' => ['2026-11-20'], 'missing' => ['2026-12-01']],
        'totals' => ['outside' => 23, 'own' => 1180],
        'weeks' => [['week' => '2026-11-30', 'outside' => 12, 'own' => 300, 'days' => 6]],
        'clients' => [
            ['client' => 'bot:Claude-User', 'label' => 'Claude, fetching for a person', 'own' => false, 'calls' => 20, 'tools' => 4, 'days' => 9],
            ['client' => 'self:audit', 'label' => "Databook's daily tool audit", 'own' => true, 'calls' => 1180, 'tools' => 40, 'days' => 29],
        ],
        'tools' => [['name' => 'get_building', 'title' => 'Building profile (BIN)', 'group' => 'places', 'calls' => 14, 'sessions' => 5, 'days' => 3, 'last_day' => '2026-12-05']],
        'unused' => [['name' => 'get_exams', 'title' => 'Civil service exams', 'group' => 'jobs']],
    ];

    public function test_the_mcp_usage_page_is_admins_only_and_reads_every_figure_against_coverage(): void
    {
        $this->api(['/restricted/mcp-usage' => self::MCP_USAGE, '/restricted/usage/api' => ['collected' => true, 'window_days' => 30,
            'api' => [['path' => '/oce/contracts', 'client' => 'script:python', 'requests' => 902, 'ip_days' => 12]]]]);
        $this->as('Vol', ['volunteer'])->get('/admin/usage/mcp')->assertStatus(403);
        $this->as('Mod', ['moderator'])->get('/admin/usage/mcp')->assertStatus(403);
        $r = $this->as('Boss')->get('/admin/usage/mcp')->assertOk();
        $this->assertStringContainsString('no-store', $r->headers->get('Cache-Control'));
        $html = html_entity_decode($r->getContent(), ENT_QUOTES);
        $this->assertStringContainsString('28 of 30 days in the last 30 are fully counted', $html);
        $this->assertStringContainsString('A day not counted is unknown, not quiet', $html);
        $this->assertStringContainsString('Claude, fetching for a person', $html);
        $this->assertMatchesRegularExpression("/Databook's daily tool audit.*?Databook's own/s", $html);
        $this->assertStringContainsString('Building profile (BIN)', $html);
        $this->assertStringContainsString('get_exams', $html);
        $this->assertStringContainsString('weeks before then overstate outside use', $html);
        // Folded into Usage (2026-12-07): its tab, beside the public api's own counts; the old address moves.
        $this->assertStringContainsString('/oce/contracts', $html);
        $this->assertStringContainsString('aria-current="page"', $html);
        $this->as('Boss3')->get('/admin/mcp-usage')->assertStatus(301)->assertRedirect('/admin/usage/mcp');
    }

    public function test_the_mcp_usage_page_says_not_recorded_never_zero_and_survives_a_failed_api(): void
    {
        $this->api(['/restricted/mcp-usage' => ['recorded' => false, 'window_days' => 30]]);
        $html = $this->as('Boss')->get('/admin/usage/mcp')->assertOk()->getContent();
        $this->assertStringContainsString('Nothing recorded yet', $html);
        $this->api(['/restricted/mcp-usage' => ['detail' => 'boom']], 503);
        $this->assertStringContainsString("Usage can't be read right now", $this->as('Boss2')->get('/admin/usage/mcp')->assertOk()->getContent());
    }

    public function test_switching_a_tool_off_needs_a_reason_and_posts_it_to_the_api(): void
    {
        $this->api(['/restricted/ask-tools/get_building/off' => ['tool' => 'get_building', 'off' => true]]);
        $this->as('Boss')->post('/admin/ask/tools/get_building/off', ['why' => ''])
            ->assertRedirect(route('admin.ask-tools') . '#tool-get_building')->assertSessionHas('toolError');
        $this->assertSame([], array_values(array_filter($this->calls(), fn ($c) => str_contains($c['uri'], '/off'))));
        $this->as('Boss2')->post('/admin/ask/tools/get_building/off', ['why' => 'Wrong lot figures'])
            ->assertRedirect(route('admin.ask-tools') . '#tool-get_building')->assertSessionHas('toolOk');
        $posts = array_values(array_filter($this->calls(), fn ($c) => $c['uri'] === '/restricted/ask-tools/get_building/off'));
        $this->assertCount(1, $posts);
        $this->assertSame('POST', $posts[0]['method']);
        $this->assertSame('Wrong lot figures', (is_array($posts[0]['body']) ? $posts[0]['body'] : json_decode($posts[0]['body'], true))['why']);
        $this->as('Vol', ['volunteer'])->post('/admin/ask/tools/get_building/on')->assertStatus(403);
        $this->as('Boss3')->post('/admin/ask/tools/Not-A-Tool/on')->assertStatus(404);
    }

    public function test_the_ask_tools_page_says_so_when_the_api_cannot_be_read(): void
    {
        $this->api([], 500);
        $this->assertStringContainsString("The tools can't be read right now", $this->as('Boss')->get('/admin/ask/tools')->assertOk()->getContent());
    }

    public function test_the_shared_artifacts_admin_pages_are_admins_only(): void
    {
        $this->api(['/ask/shared/admin' => ['artifacts' => [['id' => self::AID, 'kind' => 'table', 'title' => 'Sample <i>t</i>',
            'share' => 'public', 'shared_version' => 2, 'shared_at' => '2026-11-21T15:00:00+00:00', 'head_version' => 3,
            'owner_person_id' => 7, 'taken_down_at' => null, 'taken_down_reason' => null]]]]);
        $this->as('Vol', ['volunteer'])->get('/admin/shared-artifacts')->assertStatus(403);
        $html = $this->as('Boss')->get('/admin/shared-artifacts')->assertOk()->getContent();
        $this->assertStringContainsString('Sample &lt;i&gt;t&lt;/i&gt;', $html);
        $this->assertStringContainsString('2 of 3', $html);
        $this->assertStringContainsString('artifact/' . self::AID, $html);
        $this->assertStringContainsString('#person-7"', $html, 'U18: the owner links to their own row');
    }

    public function test_an_admin_can_stop_a_link_reversibly_and_each_tool_confirms_under_the_strict_csp(): void
    {
        // Review 2026-11-22 U13: takedown was the only tool, with no confirm, and said "for good".
        $this->api(['/ask/shared/admin/' . self::AID . '/stop' => ['stopped' => true],
                    '/ask/shared/admin/' . self::AID => ['page' => $this->publicTable(), 'share' => 'public', 'owner_person_id' => 7,
                                                         'taken_down_at' => null, 'taken_down_reason' => null]]);
        $r = $this->as('Boss')->get('/admin/shared-artifacts/' . self::AID)->assertOk();
        $html = $r->getContent();
        $this->assertStringContainsString('Stop the link', $html);
        $this->assertStringContainsString('data-confirm="Take it down for good?', $html);
        $this->assertStringContainsString('Copies people already made and pages a project site placed are not affected.', $html);
        $this->assertStringNotContainsString('onsubmit=', $html, 'an inline handler never runs under the CSP');
        $this->assertStringContainsString('js/db-confirm.js', $html);
        $this->as('Boss')->post('/admin/shared-artifacts/' . self::AID . '/stop')->assertRedirect(route('admin.shared-artifacts'))
            ->assertSessionHas('takedownOk', fn ($m) => str_contains($m, 'may share it again'));
        $this->as('Vol', ['volunteer'])->post('/admin/shared-artifacts/' . self::AID . '/stop')->assertStatus(403);
    }

    public function test_the_share_panel_says_who_sees_which_version_and_offers_only_what_applies(): void
    {
        $content = ['data' => self::TABLE, 'view' => [], 'call' => null, 'as_of' => '2026-11-20T12:00:00+00:00'];
        $this->api(['/ask/artifacts/' => $this->artifactRead($content)]);
        $html = $this->as('Dev')->get('/chat/artifacts/' . self::AID)->assertOk()->getContent();
        $this->assertStringContainsString('Private to you', $html);
        $this->assertStringContainsString('Create link', $html);
        $this->assertStringNotContainsString('Stop sharing', $html);
        // U22: a new link starts at the narrower level, signed-in users.
        $this->assertMatchesRegularExpression('/value="link"\s+checked/', $html);
        $this->assertDoesNotMatchRegularExpression('/value="public"\s+checked/', $html);
        // U7: the delete confirm says what goes with it.
        $this->assertStringContainsString('its own chat of changes? This cannot be undone.', $html);

        $this->api(['/ask/artifacts/' => $this->artifactRead($content, ['share' => 'public', 'shared_version' => 1, 'head_version' => 1])]);
        $html = $this->as('Dev')->get('/chat/artifacts/' . self::AID)->assertOk()->getContent();
        $this->assertStringContainsString('Shared with anyone who has the link', $html);
        $this->assertStringContainsString('Viewers see version 1. You are on version 1.', $html);
        $this->assertStringNotContainsString('Update shared version', $html, 'nothing newer to show');
        $this->assertStringContainsString('Stop sharing', $html);
        $this->assertStringContainsString('Make a new link', $html);

        $read = $this->artifactRead($content, ['share' => 'link', 'shared_version' => 1, 'head_version' => 2]);
        $read['version']['n'] = 2;
        $this->api(['/ask/artifacts/' => $read]);
        $html = $this->as('Dev')->get('/chat/artifacts/' . self::AID)->assertOk()->getContent();
        $this->assertStringContainsString('Viewers see version 1. You are on version 2.', $html);
        $this->assertStringContainsString('Update shared version', $html);

        $this->api(['/ask/artifacts/' => $this->artifactRead($content, ['restricted' => true])]);
        $html = $this->as('Dev')->get('/chat/artifacts/' . self::AID)->assertOk()->getContent();
        $this->assertStringContainsString("so it can't be shared by link", $html);
        $this->assertStringNotContainsString('Create link', $html);
    }

    // ── Phase C3: preview links ───────────────────────────────────────────────────────────────

    public function test_a_preview_link_says_it_is_not_published_and_when_it_expires(): void
    {
        $this->api(['/ask/shared/preview' => ['page' => $this->publicTable(), 'expires_at' => '2026-11-28T15:00:00+00:00', 'audience' => 'public']]);
        $r = $this->get('/preview/' . self::TOKEN)->assertOk();
        $this->assertSame(\App\Custom\SharedPage::CSP, $r->headers->get('Content-Security-Policy'));
        $this->assertStringContainsString('no-store', $r->headers->get('Cache-Control'));
        $this->assertStringContainsString('Preview shared by its author · not published · this link expires November 28, 2026', $r->getContent());
        $this->assertStringNotContainsString('Report a problem', $r->getContent(), 'a preview is not a publication');
        $call = $this->calls()[0];
        $this->assertSame(['POST', '/ask/shared/preview', ['token' => self::TOKEN]], [$call['method'], $call['uri'], $call['body']]);

        $this->api(['/ask/shared/preview' => ['page' => $this->publicTable(), 'expires_at' => '2026-11-28T15:00:00+00:00', 'audience' => 'members']]);
        $this->get('/preview/' . self::TOKEN)->assertOk()->assertSee('for project members only');
        $this->api(['/ask/shared/preview' => ['__status' => 401, '__body' => ['detail' => 'signin']]]);
        $this->get('/preview/' . self::TOKEN)->assertStatus(401)->assertSee('Sign in to see this page');
        $this->api(['/ask/shared/preview' => ['__status' => 404, '__body' => ['detail' => 'not found']],
                    '/project-sites/_preview' => ['__status' => 404, '__body' => ['detail' => 'not found']]]);
        $this->get('/preview/' . self::TOKEN)->assertNotFound()->assertSee('This page', false);
        config(['ask.enabled' => false]);
        $this->get('/preview/' . self::TOKEN)->assertNotFound();
    }

    public function test_a_preview_link_is_shown_once_and_listed_with_revoke_while_live(): void
    {
        $this->api(['/ask/artifacts/' . self::AID . '/previews' => ['preview' => ['id' => 4], 'token' => self::TOKEN]]);
        $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/previews', ['days' => '30', 'label' => 'For the editor'])
            ->assertSessionHas('previewLink', route('shared.preview', ['token' => self::TOKEN]));
        $sent = collect($this->calls())->firstWhere('uri', '/ask/artifacts/' . self::AID . '/previews');
        $this->assertSame(['days' => 30, 'label' => 'For the editor'], $sent['body']);
        $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/previews', ['days' => '3'])->assertSessionHas('askError');

        $content = ['data' => self::TABLE, 'view' => [], 'call' => null, 'as_of' => '2026-11-20T12:00:00+00:00'];
        $this->api(['/ask/artifacts/' . self::AID . '/previews' => ['previews' => [
            ['id' => 4, 'label' => 'For <b>the</b> editor', 'version' => 1, 'audience' => 'public', 'expires_at' => '2026-11-28T15:00:00+00:00',
             'revoked' => false, 'expired' => false, 'last_opened_at' => '2026-11-22T15:00:00+00:00', 'opens' => 2],
            ['id' => 3, 'label' => null, 'version' => 1, 'audience' => 'public', 'expires_at' => '2026-11-20T15:00:00+00:00',
             'revoked' => true, 'expired' => false, 'last_opened_at' => null, 'opens' => 0]]],
            '/ask/artifacts/' => $this->artifactRead($content)]);
        $html = $this->as('Dev')->get('/chat/artifacts/' . self::AID)->assertOk()->getContent();
        $this->assertStringContainsString('For &lt;b&gt;the&lt;/b&gt; editor · Expires November 28, 2026 · opened 2×, last November 22, 2026', $html);
        $this->assertStringContainsString('Preview of version 1 · Revoked · not opened yet', $html);
        $this->assertSame(1, substr_count($html, '/previews/4/revoke'), 'a live link can be revoked');
        $this->assertStringNotContainsString('/previews/3/revoke', $html, 'a revoked one cannot');

        $this->api(['/ask/artifacts/' . self::AID . '/previews' => ['previews' => []],
                    '/ask/artifacts/' => $this->artifactRead($content, ['restricted' => true, 'restricted_to' => 'sample-project'])]);
        $this->assertStringContainsString('Only members of its project can open it.', $this->as('Dev')->get('/chat/artifacts/' . self::AID)->getContent());
        $this->api(['/ask/artifacts/' => $this->artifactRead($content, ['restricted' => true, 'restricted_to' => null])]);
        $this->assertStringNotContainsString('Create preview link', $this->as('Dev')->get('/chat/artifacts/' . self::AID)->getContent(),
            'restricted with no project: no preview link');
    }

    public function test_a_citation_mark_inside_a_tag_or_code_leaves_the_markup_whole_and_outside_links_are_marked(): void
    {
        // Review 2026-11-23 L3: a [^n] in a link's title or an image's alt used to be swapped
        // inside the attribute. L4: a person's link off databook.nyc is marked nofollow, noopener.
        $html = \App\Custom\SharedPage::markdown("Paid.[^1] [a](https://example.org/x \"t[^1]\") ![b[^1]](https://databook.nyc/i.png) `[^1]`"
            . " [ours](https://databook.nyc/o/1)", [['n' => 1]]);
        $this->assertSame(1, substr_count($html, '<sup>'), 'one mark, in text only: ' . $html);
        $this->assertStringContainsString('title="t[^1]"', $html);
        $this->assertStringContainsString('<code>[^1]</code>', $html);
        $this->assertStringContainsString('<a rel="nofollow noopener noreferrer" class="db-ext-link" href="https://example.org/x"', $html);
        $this->assertMatchesRegularExpression('#<a href="https://databook.nyc/o/1">ours</a>#', $html, 'our own links stay plain');
        $this->assertSame(0, substr_count(\App\Custom\SharedPage::markdown('No such source.[^4]', [['n' => 1]]), '<sup>'));
        $this->assertSame(1, substr_count(\App\Http\Controllers\AskArtifacts::markdown('Owner page.[^4]'), '<sup>'), 'the owner sees every mark');
    }

    // ── Phase E4 and E5 ───────────────────────────────────────────────────────────────────────

    public function test_a_viewer_copies_a_shared_artifact_into_their_own_and_signed_out_signs_in_first(): void
    {
        $this->api(['/ask/quota' => ['allowed' => true], '/ask/shared/artifact' => ['page' => $this->publicTable(), 'artifact_id' => self::AID, 'level' => 'public'],
                    '/ask/shared/artifact/copy' => ['__status' => 201, '__body' => ['artifact' => ['id' => 'Cp3dEf6hIj9kLm2n', 'title' => 'Copy']]]]);
        $this->assertStringContainsString('action="' . route('shared.artifact.copy', ['token' => self::TOKEN]) . '"',
            $this->get('/artifact/' . self::TOKEN)->assertOk()->getContent());
        $r = $this->post('/artifact/' . self::TOKEN . '/copy');
        $r->assertRedirect();
        $this->assertStringContainsString('/sign-in?return=' . urlencode('/artifact/' . self::TOKEN), $r->headers->get('Location'));
        $this->as('Dev')->post('/artifact/' . self::TOKEN . '/copy')
            ->assertRedirect(route('ask.artifact', ['artifact' => 'Cp3dEf6hIj9kLm2n']))->assertSessionHas('askStatus');
        $sent = collect($this->calls())->firstWhere('uri', '/ask/shared/artifact/copy');
        $this->assertSame(['token' => self::TOKEN], $sent['body']);
    }

    public function test_always_the_newest_version_is_sent_with_the_level_and_the_panel_says_so(): void
    {
        $this->api(['/ask/artifacts/' . self::AID . '/share' => ['share' => 'public', 'shared_version' => 2, 'token' => null, 'head_version' => 2]]);
        $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/share', ['level' => 'public', 'latest_set' => '1', 'latest' => '1']);
        $sent = collect($this->calls())->firstWhere('uri', '/ask/artifacts/' . self::AID . '/share');
        $this->assertSame(['level' => 'public', 'new_link' => false, 'latest' => true], $sent['body']);
        $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/share', ['level' => 'public', 'new_link' => '1']);
        $sent = collect($this->calls())->where('uri', '/ask/artifacts/' . self::AID . '/share')->last();
        $this->assertArrayNotHasKey('latest', $sent['body'], 'a new link leaves the switch as it is');

        $content = ['data' => self::TABLE, 'view' => [], 'call' => null, 'as_of' => null];
        $read = $this->artifactRead($content, ['share' => 'public', 'shared_version' => 1, 'head_version' => 3, 'share_latest' => true]);
        $read['version']['n'] = 3;
        $this->api(['/ask/artifacts/' => $read]);
        $html = $this->as('Dev')->get('/chat/artifacts/' . self::AID)->assertOk()->getContent();
        $this->assertStringContainsString('Viewers always see the newest version, 3.', $html);
        $this->assertStringNotContainsString('Update shared version', $html);
        $this->assertMatchesRegularExpression('#name="latest" value="1"\s+checked#', $html);
    }

    // ── E2: embedding ─────────────────────────────────────────────────────────────────────────

    public function test_an_embed_sets_no_cookie_acts_as_no_one_and_is_framed_only_by_the_listed_sites(): void
    {
        $this->api(['/ask/shared/artifact' => ['page' => $this->publicTable(), 'artifact_id' => self::AID, 'level' => 'public',
                                               'embed_origins' => ['https://example.org', 'https://news.example.com']]]);
        $r = $this->as('Dev')->get('/artifact/' . self::TOKEN . '/embed')->assertOk();
        $this->assertSame([], $r->headers->getCookies(), 'no session, no cookie');
        $csp = $r->headers->get('Content-Security-Policy');
        $this->assertStringContainsString("frame-ancestors https://example.org https://news.example.com", $csp);
        $this->assertStringNotContainsString("frame-ancestors 'self'", $csp);
        $this->assertStringContainsString("script-src 'self'", $csp);
        $this->assertFalse($r->headers->has('X-Frame-Options'));
        $this->assertSame(null, collect($this->calls())->firstWhere('uri', '/ask/shared/artifact')['user'], 'the embed acts as no one');
        $html = $r->getContent();
        $this->assertStringContainsString('Open on Databook.nyc', $html);
        $this->assertStringNotContainsString('Report a problem', $html);
        $this->assertStringNotContainsString('name="_token"', $html);

        foreach ([['level' => 'public', 'embed_origins' => []], ['level' => 'link', 'embed_origins' => ['https://example.org']],
                  ['level' => 'public', 'embed_origins' => ["https://x.org 'unsafe-inline'"]]] as $over) {
            $this->api(['/ask/shared/artifact' => ['page' => $this->publicTable(), 'artifact_id' => self::AID] + $over]);
            $this->get('/artifact/' . self::TOKEN . '/embed')->assertNotFound();
        }
    }

    public function test_an_api_failure_is_try_again_never_withdrawn_and_a_report_keeps_its_words(): void
    {
        // Review 2026-11-22 S11: every embed said "isn't here / may have been stopped" during an
        // api restart, and a report sent then was lost.
        $this->api(['/ask/shared/artifact' => ['__status' => 503, '__body' => ['detail' => 'down']]]);
        $r = $this->get('/artifact/' . self::TOKEN . '/embed')->assertStatus(503)->assertSee("can't be shown right now", false);
        $this->assertStringContainsString('frame-ancestors https:', (string) $r->headers->get('Content-Security-Policy'));
        $this->as('Dev')->post('/artifact/' . self::TOKEN . '/report', ['category' => 'other', 'message' => 'Sample words'])
            ->assertRedirect()->assertSessionHas('reportError', fn ($m) => str_contains($m, 'could not be sent'))
            ->assertSessionHasInput('message', 'Sample words');
    }

    public function test_a_markdown_image_is_its_alt_text_never_a_request(): void
    {
        // Review 2026-11-22 S8: a typed image would load from any host on a project-site page.
        $html = \App\Custom\SharedPage::markdown('See ![a sample chart](https://tracker.example.org/p.png) here.', null);
        $this->assertStringNotContainsString('<img', $html);
        $this->assertStringContainsString('[a sample chart]', $html);
        $this->assertStringNotContainsString('tracker.example.org', $html);
        // U6 (re-review 2026-11-23): an embed's marks are plain numbers.
        $this->assertSame('<p>Paid.<sup>1</sup></p>', trim(\App\Custom\SharedPage::plainCites(\App\Custom\SharedPage::markdown('Paid.[^1]', [['n' => 1]]))));
    }

    public function test_the_panel_offers_embedding_only_for_anyone_with_the_link_and_sends_the_sites(): void
    {
        $content = ['data' => self::TABLE, 'view' => [], 'call' => null, 'as_of' => null];
        $this->api(['/ask/artifacts/' => $this->artifactRead($content, ['share' => 'public', 'shared_version' => 1,
            'embed_origins' => ['https://example.org']])]);
        $html = $this->as('Dev')->get('/chat/artifacts/' . self::AID)->assertOk()->getContent();
        $this->assertStringContainsString('Let these sites embed it', $html);
        $this->assertStringContainsString('YOUR-LINK/embed', $html);
        $this->api(['/ask/artifacts/' => $this->artifactRead($content, ['share' => 'link', 'shared_version' => 1])]);
        $this->assertStringNotContainsString('Let these sites embed it', $this->as('Dev')->get('/chat/artifacts/' . self::AID)->getContent());

        $this->api(['/ask/artifacts/' . self::AID . '/share/embed' => ['embed_origins' => ['https://example.org']]]);
        $this->as('Dev')->post('/chat/artifacts/' . self::AID . '/share/embed', ['origins' => "https://example.org\n\nhttps://b.org"])
            ->assertSessionHas('askStatus');
        $sent = collect($this->calls())->firstWhere('uri', '/ask/artifacts/' . self::AID . '/share/embed');
        $this->assertSame(['origins' => ['https://example.org', 'https://b.org']], $sent['body']);
    }

    // ── the one-chat view (docs/ONE-CHAT-PLAN.md S0, Basic AI view) ─────────────

    private const T1 = 'Topic_one_id_00000000001';
    private const T2 = 'Topic_two_id_00000000002';

    private function topics(): array
    {
        return ['topics' => [
            ['id' => self::T1, 'title' => 'DCAS <b>contracts</b>', 'turns' => 1, 'created_at' => '2026-11-20T15:00:00+00:00',
             'updated_at' => '2026-11-20T15:01:00+00:00', 'transcript' => [['turn' => 1, 'question' => 'Which DCAS contracts end soonest?',
                 'answer' => 'Three <script>alert(1)</script>', 'removed' => [], 'tools' => [], 'record_id' => 41]]],
            ['id' => self::T2, 'title' => 'Parks budget', 'turns' => 1, 'created_at' => '2026-11-24T15:00:00+00:00',
             'updated_at' => '2026-11-24T15:01:00+00:00', 'transcript' => [['turn' => 1, 'question' => 'Parks budget?',
                 'answer' => '$1.2B.', 'removed' => [], 'tools' => [], 'record_id' => 42]]],
        ], 'more' => true];
    }

    public function test_basic_view_opens_on_one_conversation_with_each_topics_own_saves_and_ratings(): void
    {
        $this->api(['/ask/quota' => self::OPEN, '/ask/view' => ['view' => 'basic', 'chosen' => true],
                    '/ask/stream' => $this->topics(),
                    '/ask/artifacts' => ['artifacts' => [['id' => 'Art0000000000001', 'origin_conversation' => self::T1,
                                                          'origin_turn' => 1, 'origin_item' => 'answer']]],
                    '/ask/feedback/mine' => ['feedback' => [['kind' => 'turn', 'conversation_id' => self::T2, 'turn' => 1,
                                                             'rating' => 'up']]]]);
        $r = $this->as('Dev')->get('/chat')->assertOk();
        $html = $r->getContent();
        $this->assertStringContainsString('no-store', $r->headers->get('Cache-Control'));
        $this->assertStringContainsString('data-stream="1"', $html);
        $this->assertStringContainsString('data-join-url="' . route('ask.topic.join', ['conversation' => '__ID__']) . '"', $html);
        $this->assertStringContainsString('id="askFresh"', $html);
        $this->assertStringContainsString('Older topics are in your list of chats', $html);
        // No chat list, no New chat, no model or project picker: one conversation.
        foreach (['class="db-chat-list"', 'New chat', 'id="askModel"', 'id="askProject"'] as $never)
            $this->assertStringNotContainsString($never, $html, $never);
        // The model's text and a hostile title reach the page only as escaped JSON.
        $this->assertStringNotContainsString('<script>alert(1)</script>', $html);
        $this->assertStringNotContainsString('<b>contracts</b>', $html);
        preg_match('#<script type="application/json" id="askStream">(.*?)</script>#s', $html, $m);
        $topics = json_decode($m[1], true);
        $this->assertSame([self::T1, self::T2], array_column($topics, 'id'));
        $this->assertSame(['1:answer' => 'Art0000000000001'], $topics[0]['saved']);
        $this->assertSame([], $topics[1]['saved']);
        $this->assertSame(['1' => 'up'], $topics[1]['rated']);
        $this->assertSame('Three <script>alert(1)</script>', $topics[0]['transcript'][0]['answer']);
        $this->assertSame([['GET', '/ask/quota', 'token-of-Dev'], ['GET', '/ask/view', 'token-of-Dev'],
                           ['GET', '/ask/stream', 'token-of-Dev'], ['GET', '/ask/artifacts', 'token-of-Dev'],
                           ['GET', '/ask/feedback/mine', 'token-of-Dev']], $this->askCalls());
    }

    public function test_advanced_view_a_chats_own_page_and_a_dossiers_link_keep_the_list(): void
    {
        $this->api(['/ask/quota' => self::OPEN, '/ask/view' => ['view' => 'advanced'], '/ask/conversations' => $this->conversations()]);
        $html = $this->as('Dev')->get('/chat')->assertOk()->getContent();
        $this->assertStringNotContainsString('data-stream="1"', $html);
        $this->assertStringContainsString('class="db-chat-list"', $html);
        $this->assertNotContains(['GET', '/ask/stream', 'token-of-Dev'], $this->askCalls());

        // Basic, but arriving from a contract's dossier: the list view, which saves evidence; no view asked.
        $this->api(['/ask/quota' => self::OPEN, '/ask/view' => ['view' => 'basic'], '/ask/conversations' => $this->conversations()]);
        $html = $this->as('Dev')->get('/chat?contract=CT1-002-20268802000&qid=every-1')->assertOk()->getContent();
        $this->assertStringNotContainsString('data-stream="1"', $html);
        $this->assertNotContains(['GET', '/ask/view', 'token-of-Dev'], $this->askCalls());

        // The api cannot say which view: the list, never an empty conversation.
        $this->api(['/ask/quota' => self::OPEN, '/ask/view' => ['view' => 'basic'],
                    '/ask/stream' => ['__status' => 503, '__body' => []], '/ask/conversations' => $this->conversations()]);
        $html = $this->as('Dev')->get('/chat')->assertOk()->getContent();
        $this->assertStringNotContainsString('data-stream="1"', $html);
        $this->assertStringContainsString('class="db-chat-list"', $html);
    }

    public function test_a_stream_ticket_names_no_chat_and_fresh_wins(): void
    {
        $this->api(['/ask/ticket' => ['ticket' => str_repeat('t', 40), 'expires_in' => 120]]);
        $this->as('Dev')->postJson('/chat/ticket', ['stream' => true])->assertOk();
        $this->postJson('/chat/ticket', ['stream' => true, 'fresh' => true])->assertOk();
        $this->postJson('/chat/ticket', [])->assertOk();
        $sent = array_values(array_filter($this->calls(), fn ($c) => $c['uri'] === '/ask/ticket'));
        $this->assertSame(['stream' => true], $sent[0]['body']);
        $this->assertSame(['fresh' => true], $sent[1]['body']);
        $this->assertNull($sent[2]['body']);
    }

    public function test_same_topic_as_before_is_the_persons_own_and_says_why_it_could_not(): void
    {
        $this->api(['/ask/stream/' . self::T2 . '/join' => ['joined_into' => self::T1, 'turns' => 2]]);
        $this->as('Dev')->postJson('/chat/stream/' . self::T2 . '/join')->assertOk()->assertJson(['joined_into' => self::T1]);
        $this->assertSame([['POST', '/ask/stream/' . self::T2 . '/join', 'token-of-Dev']], $this->askCalls());

        $this->api(['/ask/stream/' . self::T1 . '/join' => ['__status' => 409, '__body' => ['detail' => 'There is no earlier topic to join.']]]);
        $this->as('Dev')->postJson('/chat/stream/' . self::T1 . '/join')->assertStatus(409)
            ->assertJson(['detail' => 'There is no earlier topic to join.']);

        $this->flushSession();
        $this->postJson('/chat/stream/' . self::T1 . '/join')->assertStatus(401);
    }

    public function test_the_ai_view_is_chosen_in_account(): void
    {
        $this->api(['/ask/view' => ['view' => 'basic', 'chosen' => true]]);
        $this->as('Dev')->post('/my/account/ask/view', ['view' => 'basic'])
            ->assertRedirect(route('identity.account') . '#ai-view');
        $posted = array_values(array_filter($this->calls(), fn ($c) => $c['method'] === 'POST' && $c['uri'] === '/ask/view'));
        $this->assertSame(['view' => 'basic'], $posted[0]['body']);
        $this->post('/my/account/ask/view', ['view' => 'expert'])->assertStatus(422);
        // The account page shows the view the api says, checked.
        $html = $this->get('/my/account')->assertOk()->getContent();
        $this->assertMatchesRegularExpression('/id="ai-view-basic"\s+checked/', $html);
        $this->assertDoesNotMatchRegularExpression('/id="ai-view-advanced"\s+checked/', $html);
        $this->assertStringContainsString('action="' . route('ask.view') . '"', $html);
    }

    public function test_the_old_ask_addresses_move_to_chat_with_their_query_and_method(): void
    {
        // The chat's address until 2026-11-24: bookmarks, emails and saved links keep working.
        $this->get('/ask')->assertStatus(301)->assertRedirect('/chat');
        $this->get('/ask?agency=Police%20Department&q=Which%20contracts')
            ->assertStatus(301)->assertRedirect('/chat?agency=Police%20Department&q=Which%20contracts');
        $this->get('/ask/c/' . self::CID)->assertStatus(301)->assertRedirect('/chat/c/' . self::CID);
        $this->get('/ask/artifacts/Art0000000000001?version=2')->assertStatus(301)
            ->assertRedirect('/chat/artifacts/Art0000000000001?version=2');
        // A page loaded before the move posts to its old address: 308 keeps the method and body.
        $this->post('/ask/ticket', ['stream' => true])->assertStatus(308)->assertRedirect('/chat/ticket');
        // Whatever is switched on: a redirect, never a 404 of its own.
        config(['identity.enabled' => false]);
        $this->get('/ask')->assertStatus(301);
        $this->get('/chat')->assertNotFound();
    }
}
