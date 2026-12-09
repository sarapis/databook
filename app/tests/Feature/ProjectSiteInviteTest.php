<?php

namespace Tests\Feature;

use App\Http\Middleware\VerifyCsrfToken;
use App\Mail\InvitationMail;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;
use Illuminate\Support\Facades\Mail;
use Tests\TestCase;

/**
 * "Invite to answer" on a project's Questions tab (PROJECT-SITES-PLAN decision 46, owner
 * 2026-10-16: option A): App\Http\Controllers\ProjectSiteAdmin::inviteAddressee. The api is
 * a stub serving the editor's content rows; the api decides who is an editor, so its 403
 * is this page's 403 and nothing is sent.
 */
class ProjectSiteInviteTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private array $files = [];

    protected function setUp(): void
    {
        parent::setUp();
        config([
            'identity.enabled' => true,
            'identity.issuer' => 'https://accounts.test/',
            'identity.signup_url' => 'https://accounts.test/if/flow/databook-enrollment/',
            'identity.authentik_api_token' => '',
            'apis.fapi_entry' => 'http://127.0.0.1:1',
            'cache.default' => 'array',
            'database.connections.accounts' => self::accountsConnection(),
        ]);
        DB::purge('accounts');
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_16_000000_create_invitation.php', '2026_10_16_100000_add_invitation_authentik.php',
                  '2026_10_16_200000_add_invitation_project.php', '2026_10_20_000000_pro_grant.php', '2026_11_01_000000_project_admin_role.php', '2026_11_24_000000_access_model_roles.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
        Cache::flush();
        Mail::fake();
        Http::fake(fn () => Http::response('not faked', 500));    // Authentik: best effort, refused here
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

    private function api(array $routes): void
    {
        $r = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode($routes));
        $port = $this->startStubApi(['API_RECORDER_LOG' => $this->files[] = tempnam(sys_get_temp_dir(), 'apirec'),
                                     'API_RECORDER_ROUTES' => $r]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private function editor(): self
    {
        $id = DB::connection('accounts')->table('person')->insertGetId(['email' => 'ed@databook.test',
            'display_name' => 'Ed Editor', 'created_at' => now()]);
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => 'token-of-ed',
            'access_expires_at' => time() + 3600]]);
    }

    private function content(): array
    {
        $q = fn ($n, $status, $audience, $to) => ['slug' => "q$n", 'number' => $n, 'status' => $status,
            'audience' => $audience, 'to' => $to, 'body_md' => "Is **thing $n** right?", 'doc_slug' => 'guide', 'group' => 'general'];
        return [
            'project' => 'undata',
            'config' => ['project' => ['id' => 'undata', 'name' => 'UN Data Commons'],
                         'addressees' => ['platform-team' => ['name' => 'Platform team'], 'sarapis' => ['name' => 'Sarapis']]],
            'addressee_people' => ['platform-team' => ['ana@un.test', 'ben@un.test']],
            'documents' => [], 'pages' => [],
            'questions' => [
                $q(1, 'open', 'public', 'platform-team'),
                $q(2, 'open', 'public', 'sarapis, platform-team'),
                $q(3, 'resolved', 'public', 'platform-team'),     // not waiting
                $q(4, 'open', 'members', 'platform-team'),        // members cannot answer yet
                $q(5, 'open', 'public', 'sarapis'),               // someone else's
            ],
        ];
    }

    private function invite(string $key, array $form = [])
    {
        return $this->editor()->withoutMiddleware(VerifyCsrfToken::class)
            ->post("/my/projects/undata/site/addressees/$key/invite", $form);
    }

    public function test_each_person_is_invited_to_the_open_public_questions_waiting_on_their_addressee(): void
    {
        $this->api(['/project-sites/undata/content' => $this->content(), '/project-sites/_reminders/stopped/undata' => ['stopped' => []]]);
        $this->invite('platform-team')->assertRedirect('/my/projects/undata/site/questions')
            ->assertSessionHas('siteNotice', 'Platform team: 2 invited.');
        Mail::assertSent(InvitationMail::class, 2);
        Mail::assertSent(InvitationMail::class, function (InvitationMail $m) {
            $this->assertSame([1, 2], array_column($m->project['questions'], 'number'));
            $this->assertSame('Is thing 1 right?', $m->project['questions'][0]['text'], 'markdown is read as text');
            $this->assertStringEndsWith('/sites/undata/questions#q1', $m->project['questions'][0]['url']);
            $this->assertSame('Platform team', $m->project['addressee']);
            return true;
        });
        $this->assertSame(['undata', 'undata'], DB::connection('accounts')->table('invitation')->pluck('project')->all());
    }

    public function test_one_address_can_be_invited_and_only_one_that_is_listed(): void
    {
        $this->api(['/project-sites/undata/content' => $this->content(), '/project-sites/_reminders/stopped/undata' => ['stopped' => []]]);
        $this->invite('platform-team', ['email' => 'ben@un.test'])->assertSessionHas('siteNotice', 'Platform team: 1 invited.');
        Mail::assertSent(InvitationMail::class, fn ($m) => $m->hasTo('ben@un.test'));
        $this->invite('platform-team', ['email' => 'stranger@else.test'])->assertNotFound();
        Mail::assertSent(InvitationMail::class, 1);
    }

    public function test_an_address_that_stopped_these_emails_is_not_invited(): void
    {
        $this->api(['/project-sites/undata/content' => $this->content(), '/project-sites/_reminders/stopped/undata' => ['stopped' => ['ana@un.test']]]);
        $this->invite('platform-team')->assertSessionHas('siteNotice', 'Platform team: 1 invited, 1 stopped these emails, so not sent.');
        Mail::assertSent(InvitationMail::class, 1);
        Mail::assertNotSent(InvitationMail::class, fn ($m) => $m->hasTo('ana@un.test'));
    }

    public function test_when_the_stopped_list_cannot_be_read_nothing_is_sent(): void
    {
        $this->api(['/project-sites/undata/content' => $this->content(), '/project-sites/_reminders/stopped/undata' => ['__status' => 503, '__body' => []]]);
        $this->invite('platform-team')->assertSessionHas('siteError');
        Mail::assertNothingSent();
    }

    public function test_nothing_is_sent_when_no_one_is_listed_or_nothing_waits(): void
    {
        $c = $this->content();
        $this->api(['/project-sites/undata/content' => $c]);
        $this->invite('sarapis')->assertSessionHas('siteError', 'No one is listed for that addressee yet.');
        Mail::assertNothingSent();
    }

    public function test_the_questions_tab_offers_the_invitation_and_settings_says_who_has_joined(): void
    {
        $this->api(['/project-sites/undata/content' => $this->content(), '/project-sites/_reminders/stopped/undata' => ['stopped' => []]]);
        DB::connection('accounts')->table('person')->insert(['email' => 'ben@un.test', 'display_name' => 'Ben', 'created_at' => now()]);
        $this->editor()->get('/my/projects/undata/site/questions')->assertOk()
            ->assertSee('Invite to answer')
            ->assertSee('/my/projects/undata/site/addressees/platform-team/invite', false)
            ->assertDontSee('/addressees/sarapis/invite', false);       // no one listed for Sarapis
        // Who they wait on, and who has joined, are Settings › Questions: a Project admin's.
        // The refusal uses the access model's words, never the retired volunteer/reviewer roles
        // (design review 2026-12-03, M21; a Workspace project's own refusal is ProjectMembersTest's).
        $this->editor()->get('/my/projects/undata/site/settings')->assertForbidden()
            ->assertDontSee('Volunteer, reviewer and admin')->assertSee('Your feed');
        $this->projectAdmin()->get('/my/projects/undata/site/settings')->assertOk()
            ->assertSee('1 joined · 1 not invited', false)
            ->assertSee('2 open public questions waiting', false);
    }

    private function projectAdmin(): self
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => 'pat@databook.test', 'display_name' => 'Pat Admin', 'created_at' => now()]);
        $db->table('grants')->insert(['person_id' => $id, 'role' => 'project-admin', 'scope' => 'project:undata', 'granted_at' => now()]);
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => 'token-of-pat',
            'access_expires_at' => time() + 3600]]);
    }

    public function test_a_non_editor_gets_the_apis_403_and_nothing_is_sent(): void
    {
        $this->api(['/project-sites/undata/content' => ['__status' => 403, '__body' => ['detail' => 'only editors']]]);
        $this->invite('platform-team')->assertForbidden();
        Mail::assertNothingSent();
        $this->assertSame(0, DB::connection('accounts')->table('invitation')->count());
    }

    // ── The workspace view (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §2 J5, C4; PR 6) ────────

    public function test_the_questions_tab_shows_answers_suggestions_waiting_tasks_and_the_city_queue(): void
    {
        $this->api(['/project-sites/undata/content' => $this->content(),
                    '/project-sites/undata/questions/overview' => [
                        'questions' => ['q1' => ['number' => 1, 'answers' => 3, 'resolved' => true, 'resolution' => 'Use the <b>band</b>.',
                                                 'suggestions' => ['sent' => 2, 'joined' => 1, 'answered' => 1, 'queued' => 1],
                                                 'waiting_tasks' => [['number' => 18, 'status_label' => 'Open', 'closed' => false]]]],
                        'waiting' => [['id' => 41, 'question' => 1, 'email' => 'pat@dcas.nyc.gov', 'name' => 'Pat', 'note' => 'Pat <runs> it',
                                       'state' => 'queued', 'held_reason' => null, 'by' => 'Sam Ortiz', 'passed_on' => false, 'created_at' => '2026-11-15'],
                                      ['id' => 42, 'question' => 1, 'email' => null, 'name' => null, 'note' => null,
                                       'state' => 'held', 'held_reason' => 'weekly', 'by' => 'Val', 'passed_on' => false, 'created_at' => '2026-11-15']]],
                    '/project-sites/undata/recommendations/41/approve' => ['ok' => true],
                    '/project-sites/undata/recommendations/42/revoke' => ['__status' => 409, '__body' => ['detail' => 'that suggestion is not waiting on a decision']]]);
        $html = $this->editor()->get('/my/projects/undata/site/questions')->assertOk()
            ->assertSeeInOrder(['Answers', 'Suggested', 'Tasks waiting', 'Q1', '>3</a>', '4 sent · 2 joined · 1 answered', '1 waiting for your OK',
                                '/sites/undata/tasks/18', 'T18', 'Open', 'Resolved: Use the &lt;b&gt;band&lt;/b&gt;.'], false)
            ->assertSeeInOrder(['Suggestions waiting', 'pat@dcas.nyc.gov', 'Sam Ortiz', 'Pat &lt;runs&gt; it', 'A City address: needs your OK',
                                '/recommendations/41/approve', '/recommendations/41/revoke',
                                '(address cleared)', 'Held: waits for this week', '/recommendations/42/revoke'], false)
            ->getContent();
        $this->assertStringNotContainsString('/recommendations/42/approve', $html, 'only a City address waits for an OK');
        $this->editor()->withoutMiddleware(VerifyCsrfToken::class)->post('/my/projects/undata/site/recommendations/41/approve')
            ->assertRedirect('/my/projects/undata/site/questions#suggestions')->assertSessionHas('siteNotice');
        $this->editor()->withoutMiddleware(VerifyCsrfToken::class)->post('/my/projects/undata/site/recommendations/42/revoke')
            ->assertSessionHas('siteError', 'that suggestion is not waiting on a decision');
        $this->editor()->withoutMiddleware(VerifyCsrfToken::class)->post('/my/projects/undata/site/recommendations/42/delete')->assertNotFound();
    }

    public function test_the_tab_still_works_when_the_overview_cannot_be_read(): void
    {
        $this->api(['/project-sites/undata/content' => $this->content(),
                    '/project-sites/undata/questions/overview' => ['__status' => 503, '__body' => []]]);
        $this->editor()->get('/my/projects/undata/site/questions')->assertOk()
            ->assertSee('Q1')->assertDontSee('Tasks waiting')->assertDontSee('Suggestions waiting');
    }

    // ── Held replies (QUESTIONS-ANSWER-FLOW-PLAN §10.3–10.4, PR 5) ─────────────────

    public function test_a_held_forwarded_reply_is_posted_under_its_sender_or_declined_with_one_line(): void
    {
        \Illuminate\Support\Facades\Mail::fake();
        $ov = ['questions' => [], 'waiting' => [], 'replies' => [
            ['id' => 61, 'question' => 1, 'from' => 'pat@example.org', 'wrote_to' => 'jordan@example.org', 'reason' => 'forwarded',
             'answer' => "Pat's <answer>", 'created_at' => '2026-11-15', 'verified' => true, 'approvable' => true]]];
        $this->api(['/project-sites/undata/content' => $this->content(), '/project-sites/undata/questions/overview' => $ov,
                    '/project-sites/undata/replies/61/approve' => ['ok' => true, 'comment_id' => 9, 'to' => 'pat@example.org',
                        'takedown_token' => 'tdk_abcdefghijklmnopqrstuvwxyz', 'number' => 1, 'site' => 'UN Data Commons'],
                    '/project-sites/undata/replies/62/decline' => ['ok' => true, 'to' => null, 'number' => 1]]);
        $this->editor()->get('/my/projects/undata/site/questions')->assertOk()
            ->assertSeeInOrder(['Replies waiting', 'from pat@example.org, on the reply address we sent jordan@example.org',
                                'forwarded: not from the person we wrote to', 'Pat&#039;s &lt;answer&gt;', 'Post it as their answer', 'Decline'], false);
        $this->editor()->withoutMiddleware(VerifyCsrfToken::class)->post('/my/projects/undata/site/replies/61/approve')
            ->assertRedirect('/my/projects/undata/site/questions#replies')->assertSessionHas('siteNotice');
        $pat = DB::connection('accounts')->table('person')->where('email', 'pat@example.org')->first();
        $this->assertNotNull($pat, 'posted under Pat, a person made for the address (E1)');
        \Illuminate\Support\Facades\Mail::assertSent(\App\Mail\ReplyReceiptMail::class, fn ($m) => $m->kind === 'posted' && $m->hasTo('pat@example.org')
            && str_contains($m->render(), '/reply/takedown/tdk_abcdefghijklmnopqrstuvwxyz'));
        \Illuminate\Support\Facades\Mail::fake();
        $this->editor()->withoutMiddleware(VerifyCsrfToken::class)->post('/my/projects/undata/site/replies/62/decline')
            ->assertSessionHas('siteNotice', 'Declined.');
        \Illuminate\Support\Facades\Mail::assertNothingSent();         // the api said the sender may not be written to
    }

    /** Review 2026-11-20 L4: a held reply whose sender failed DMARC says so, whatever it is held for. */
    public function test_a_held_reply_from_an_unverified_sender_says_so_whatever_it_is_held_for(): void
    {
        $ov = ['questions' => [], 'waiting' => [], 'replies' => [
            ['id' => 61, 'question' => 1, 'from' => 'mayor@example.gov', 'wrote_to' => 'jordan@example.org', 'reason' => 'forwarded',
             'answer' => 'Forged', 'created_at' => '2026-11-15', 'verified' => false, 'approvable' => false],
            ['id' => 62, 'question' => 1, 'from' => 'pat@example.org', 'wrote_to' => 'jordan@example.org', 'reason' => 'forwarded',
             'answer' => 'Real', 'created_at' => '2026-11-15', 'verified' => true, 'approvable' => true],
            ['id' => 63, 'question' => 1, 'from' => 'jordan@example.org', 'wrote_to' => 'jordan@example.org', 'reason' => 'dmarc',
             'answer' => 'Mine', 'created_at' => '2026-11-15', 'verified' => false, 'approvable' => true]]];
        $this->api(['/project-sites/undata/content' => $this->content(), '/project-sites/undata/questions/overview' => $ov]);
        $html = $this->editor()->get('/my/projects/undata/site/questions')->assertOk()->getContent();
        $this->assertMatchesRegularExpression('~from mayor@example.gov, on the reply address we sent jordan@example.org · forwarded: not from the person we wrote to · the sender could not be verified</p>~', $html);
        $this->assertMatchesRegularExpression('~from pat@example.org, on the reply address we sent jordan@example.org · forwarded: not from the person we wrote to</p>~', $html);
        $this->assertSame(1, substr_count($html, 'from jordan@example.org · the sender could not be verified'), 'said once');

        // Owner, 2026-11-20 (option a): unverified AND not the address we wrote to = decline only.
        $approve = fn (int $id) => 'replies/' . $id . '/approve';
        $this->assertStringNotContainsString($approve(61), $html, 'no Post button for an unverified forwarded reply');
        $this->assertStringContainsString($approve(62), $html, 'a verified forwarded reply approves as before');
        $this->assertStringContainsString($approve(63), $html, 'an unverified reply from the address we wrote to approves as before');
        $this->assertSame(1, substr_count($html, 'It cannot be posted: it was not sent by the person we wrote to'));
        $this->assertStringContainsString('replies/61/decline', $html);
        $this->editor()->withoutMiddleware(VerifyCsrfToken::class)->post('/my/projects/undata/site/replies/61/approve')
            ->assertRedirect('/my/projects/undata/site/questions#replies');
        $this->assertNull(DB::connection('accounts')->table('person')->where('email', 'mayor@example.gov')->first(),
            'no person is made for an address it only claims');
    }
}
