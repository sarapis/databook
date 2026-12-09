<?php

namespace Tests\Feature;

use App\Custom\NoticeLinks;
use App\Mail\ContributionNoticesMail;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Mail;
use Tests\TestCase;

/**
 * /my/notifications, the contribution-notice email and its command (docs/CONTRIBUTION-LOOP-PLAN.md
 * §5.5; App\Http\Controllers\Notifications, App\Console\Commands\NoticesSend). The api
 * (routers/person_notices.py) holds the choices and decides what is due; these pin what
 * the app offers, sends and reports back: the page needs a person, a save sends the choices
 * as chosen, the stop link works without sign-in only when signed, and the command mails
 * one email per person and marks the sent AND the withheld notices, so nothing goes twice.
 */
class NotificationsTest extends TestCase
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

    private function as(string $name): self
    {
        $id = DB::connection('accounts')->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => $name, 'created_at' => now()]);
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-of-$name",
            'access_expires_at' => time() + 3600]]);
    }

    private const SETTINGS = [
        'kinds' => [['kind' => 'task_made', 'label' => 'A task was made from your answer, or from a question you answered'],
                    ['kind' => 'task_closed', 'label' => 'A task made from your answer is Done or Dropped']],
        'deliveries' => [['delivery' => 'immediate', 'label' => 'Immediately'], ['delivery' => 'digest', 'label' => 'Daily digest'],
                         ['delivery' => 'off', 'label' => 'Off']],
        'default' => 'digest', 'everything' => null, 'kind_choices' => ['task_made' => null, 'task_closed' => 'immediate'],
        'projects' => [['project' => 'civil-service-reform', 'name' => 'Civil <Service> Reform', 'choice' => 'off']],
        'resolved' => ['task_made' => 'digest', 'task_closed' => 'immediate'],
        'reminders' => [['project' => 'civil-service-reform', 'name' => 'Civil Service Reform', 'stopped' => true]],
        'title_follows' => [['id' => 12, 'title_code' => '10251', 'unsub_sig' => 'abc123']],
    ];

    public function test_signed_out_there_is_no_page(): void
    {
        $this->api(['/notices/settings' => self::SETTINGS]);
        $this->get('/my/notifications')->assertRedirect();
        $this->assertSame([], $this->recorded());
    }

    public function test_with_identity_off_notifications_is_refused_like_my_contributions(): void
    {
        // scripts/frontend-smoke-baseline.tsv's row: CI's empty stack runs with identity off.
        $this->api([]);
        config(['identity.enabled' => false]);
        $this->get('/my/notifications')->assertStatus(403);
        $this->get('/my/contributions')->assertStatus(403);
        $this->get('/my/map')->assertStatus(403);              // the Feed's map page: the same gate
        $this->get('/my/following')->assertStatus(403);
    }

    public function test_the_page_shows_every_email_with_its_choice_escaped(): void
    {
        $this->api(['/notices/settings' => self::SETTINGS, '/follows/mine' => ['cadence' => 'weekly',
            'cadences' => [['cadence' => 'weekly', 'label' => 'Weekly, on Monday'], ['cadence' => 'daily', 'label' => 'Daily']],
            'deliveries' => [['delivery' => 'immediate', 'label' => 'Right away'], ['delivery' => 'digest', 'label' => 'In my digest']],
            'follows' => [['id' => 12, 'kind' => 'list_position', 'label' => 'Captain &lt;Correction&gt;', 'url' => 'https://databook.nyc/t/70467/candidates',
                'delivery' => 'immediate', 'params' => ['list_no' => 142.5]]]]]);
        $this->as('Jo')->get('/my/notifications')->assertOk()
            ->assertHeader('Cache-Control', 'no-store, private')
            ->assertSee('Default (Daily digest)')
            ->assertSee('<option value="immediate" selected>Immediately</option>', false)    // task_closed's own choice
            ->assertSee('Civil &lt;Service&gt; Reform', false)
            ->assertSee('<option value="off" selected>Off</option>', false)                  // the project's choice
            ->assertSee('Turn on')                                                           // its reminders are stopped
            // Re-review N14: where referred questions go, never "no project asks you questions" beside Tasks' list.
            ->assertSee('Questions referred to you arrive in <a href="' . route('my.tasks', ['show' => 'referred']) . '">Tasks</a>.', false)
            ->assertDontSee('No project asks you questions')
            ->assertSee('<h1 class="mb-1">Notification settings</h1>', false)                // as the account menu names it
            // What you follow is Following's alone (Board 7's footnote; design review 2026-12-03 M9): a link, never a
            // second list of follows or a second email cadence.
            ->assertSee('Your follows, and the email about them, are on <a href="' . route('my.following') . '">Following</a>', false)
            ->assertDontSee('your list number 142.5')
            ->assertDontSee('Weekly, on Monday')
            ->assertDontSee('name="cadence"', false)->assertDontSee('name="delivery[', false)
            ->assertSee(route('my.notifications'), false);                                   // the account menu
        $this->assertSame('token-of-Jo', $this->recorded()[0]['user'], 'the api reads THEIR settings');
        $this->assertNotContains('/follows/mine', array_column($this->recorded(), 'uri'), 'it no longer reads the follows');
    }

    public function test_a_save_sends_the_choices_as_chosen(): void
    {
        $this->api(['/notices/settings' => self::SETTINGS]);
        $me = $this->as('Jo');
        $me->post('/my/notifications', ['everything' => 'off', 'kind' => ['task_made' => 'default', 'task_closed' => 'bogus'],
                                        'project' => ['civil-service-reform' => 'immediate']])->assertRedirect('/my/notifications');
        $me->post('/my/notifications/reminders', ['project' => 'civil-service-reform', 'stopped' => '0'])->assertRedirect('/my/notifications');
        $sent = array_values(array_filter($this->recorded(), fn ($r) => $r['method'] !== 'GET'));
        $this->assertSame(['PUT', '/notices/settings'], [$sent[0]['method'], $sent[0]['uri']]);
        $this->assertSame([['project' => '', 'kind' => '*', 'delivery' => 'off'],
                           ['project' => '', 'kind' => 'task_made', 'delivery' => 'default'],
                           ['project' => '', 'kind' => 'task_closed', 'delivery' => 'default'],   // an unknown choice is "default"
                           ['project' => 'civil-service-reform', 'kind' => '*', 'delivery' => 'immediate']], $sent[0]['body']['choices']);
        $this->assertSame(['project' => 'civil-service-reform', 'stopped' => false], $sent[1]['body']);
        $this->assertSame('token-of-Jo', $sent[0]['user']);
    }

    public function test_the_stop_link_works_signed_and_only_signed(): void
    {
        $this->api(['/notices/stop-all' => ['ok' => true]]);
        $this->get(NoticeLinks::stopUrl(11))->assertOk()->assertSee('Stop these emails?');
        $this->post(NoticeLinks::stopUrl(11))->assertOk()->assertSee('Emails stopped');
        $this->get('/notifications/stop/12/' . NoticeLinks::signature(11))->assertForbidden();
        $this->post('/notifications/stop/11/' . str_repeat('0', 64))->assertForbidden();
        $sent = array_values(array_filter($this->recorded(), fn ($r) => $r['method'] === 'POST'));
        $this->assertCount(1, $sent);
        $this->assertSame(['/notices/stop-all', ['person_id' => 11]], [$sent[0]['uri'], $sent[0]['body']]);
    }

    private const DUE = ['mode' => 'digest', 'withheld' => [99], 'people' => [
        ['person_id' => 11, 'email' => 'jo@example.org', 'name' => 'Jo Smith', 'ids' => [3, 4], 'projects' => [
            ['project' => 'civil-service-reform', 'site' => 'Civil Service Reform', 'url' => 'https://databook.nyc/sites/civil-service-reform',
             'made' => [['ref' => 'T5', 'number' => 5, 'title' => 'A <list>', 'kind' => 'made', 'label' => 'Planned, not started yet',
                         'from' => ['label' => 'your answer to Q23 and 2 more', 'url' => 'https://databook.nyc/sites/civil-service-reform/questions#c812'],
                         'status_label' => 'Idea', 'reason' => 'answer', 'from_line' => 'Q23 (an answer) and 2 more', 'note' => null,
                         'url' => 'https://databook.nyc/sites/civil-service-reform/tasks/5']],
             'done' => [['ref' => 'T7', 'number' => 7, 'title' => 'Seven', 'kind' => 'live', 'label' => 'Done',
                         'line' => "Shipped <now>: the Civil List's band, on /t/56058/overview.", 'see_url' => 'https://databook.nyc/t/56058/overview',
                         'status_label' => 'Done', 'reason' => 'answer', 'from_line' => 'a request', 'note' => 'Live (#1164). Shipped <now>',
                         'url' => 'https://databook.nyc/sites/civil-service-reform/tasks/7'],
                        ['ref' => 'T1', 'number' => 1, 'title' => 'One', 'kind' => 'combined', 'label' => 'Combined with T7', 'line' => null,
                         'see_url' => null, 'status_label' => 'Dropped', 'reason' => 'answer', 'note' => 'Merged into T7.',
                         'url' => 'https://databook.nyc/sites/civil-service-reform/tasks/1']]]]]]];

    public function test_the_digest_mails_each_person_once_and_marks_sent_and_withheld(): void
    {
        Mail::fake();
        $this->api(['/notices/due' => self::DUE, '/notices/sent' => ['marked' => 3]]);
        $this->artisan('notices:send', ['mode' => 'digest'])->assertSuccessful();
        Mail::assertSent(ContributionNoticesMail::class, function ($m) {
            $html = $m->render();
            return $m->hasTo('jo@example.org') && $m->digest
                && str_contains($html, 'A &lt;list&gt;') && str_contains($html, 'Shipped &lt;now&gt;')
                && str_contains($html, 'Hello Jo,') && str_contains($html, route('my.contributions'))
                && str_contains($html, route('my.notifications')) && str_contains($html, NoticeLinks::stopUrl(11))
                && $m->envelope()->subject === 'One of your suggestions is live';
        });
        Mail::assertSentCount(1);
        $calls = $this->recorded();
        $this->assertSame('/notices/due?mode=digest', $calls[0]['uri']);
        $this->assertNull($calls[0]['user'] ?? null, 'the command runs as the machine, never as a person');
        $marked = array_values(array_filter($calls, fn ($c) => $c['uri'] === '/notices/sent'));
        $this->assertSame([['ids' => [99]], ['ids' => [3, 4]]], array_column($marked, 'body'), 'withheld, then each person as they are sent');
        $this->assertSame([], array_values(array_filter($calls, fn ($c) => $c['uri'] === '/project-sites/_reminders/sent')),
                          'no reminder was due, so none is recorded');
    }

    private const WAITING = ['reminders' => [
        ['project' => 'civil-service-reform', 'site' => 'Civil Service Reform', 'email' => 'Jo@example.org', 'has_account' => true,
         'as' => ['Agency HR and budget staff'], 'waiting' => 2, 'slugs' => ['menu-and-home', 'budget-years'],
         'questions' => [['number' => 24, 'slug' => 'menu-and-home', 'text' => 'Is the <menu> right?', 'url' => 'https://databook.nyc/sites/civil-service-reform/questions#q24'],
                         ['number' => 34, 'slug' => 'budget-years', 'text' => 'Which years?', 'url' => 'https://databook.nyc/sites/civil-service-reform/questions#q34']]],
        // Due a reminder but no digest today: the weekly job sends it, not this one.
        ['project' => 'civil-service-reform', 'site' => 'Civil Service Reform', 'email' => 'sam@example.org', 'has_account' => true,
         'as' => ['Agency HR and budget staff'], 'waiting' => 1, 'slugs' => ['menu-and-home'], 'questions' => []]]];

    /**
     * Review 2026-11-20 M8: each person is recorded right after their email, never once at the
     * end. When the api will not record one, the run stops there (nobody after them is mailed),
     * and the next run records it BEFORE it asks who is due; while it still cannot, it sends nothing.
     */
    public function test_each_person_is_recorded_as_sent_and_an_unrecorded_one_is_never_sent_again(): void
    {
        \Illuminate\Support\Sleep::fake();
        Mail::fake();
        $p = self::DUE['people'][0];
        $due = self::DUE;
        $due['withheld'] = [];
        $due['people'] = [$p, ['person_id' => 12, 'ids' => [5]] + $p];
        $this->api(['/notices/due' => $due, '/notices/sent' => ['__status' => 503, '__body' => ['detail' => 'restarting']]]);
        $this->artisan('notices:send', ['mode' => 'immediate'])->assertFailed();
        Mail::assertSentCount(1);
        $this->assertCount(\App\Custom\SendRecord::TRIES, array_filter($this->recorded(), fn ($c) => $c['uri'] === '/notices/sent'));

        // the api still refuses: the next run sends nothing and does not even ask who is due
        Mail::fake();
        $this->api(['/notices/due' => $due, '/notices/sent' => ['__status' => 503, '__body' => ['detail' => 'restarting']]]);
        $this->artisan('notices:send', ['mode' => 'digest'])->assertFailed();
        Mail::assertNothingSent();
        $this->assertSame([], array_values(array_filter($this->recorded(), fn ($c) => str_starts_with($c['uri'], '/notices/due'))));

        // the api is back: person 11's ids are recorded first, then the run goes on
        $this->api(['/notices/due' => ['mode' => 'immediate', 'withheld' => [], 'people' => []], '/notices/sent' => ['marked' => 2]]);
        $this->artisan('notices:send', ['mode' => 'immediate'])->assertSuccessful();
        $calls = $this->recorded();
        $this->assertSame(['/notices/sent', ['ids' => [3, 4]]], [$calls[0]['uri'], $calls[0]['body']]);
        $this->assertSame('/notices/due?mode=immediate', $calls[1]['uri']);
    }

    public function test_the_sender_spaces_its_emails_so_resend_never_sees_a_burst(): void
    {
        // 2026-11-08: Resend answered 429 to 3 of 13 emails sent in 0.7s. Three people: two gaps.
        Mail::fake();
        $p = self::DUE['people'][0];
        $due = self::DUE;
        $due['people'] = [$p, ['person_id' => 12] + $p, ['person_id' => 13] + $p];
        $this->api(['/notices/due' => $due, '/notices/sent' => ['marked' => 3]]);
        $t = microtime(true);
        $this->artisan('notices:send', ['mode' => 'immediate'])->assertSuccessful();
        Mail::assertSentCount(3);
        $this->assertGreaterThanOrEqual(2 * \App\Console\Commands\FollowsSend::GAP_MS / 1000, microtime(true) - $t);
    }

    public function test_the_digest_carries_the_questions_waiting_on_its_reader_and_records_that_reminder(): void
    {
        Mail::fake();
        $this->api(['/notices/due' => self::DUE, '/notices/sent' => ['marked' => 3],
                    '/project-sites/_reminders' => self::WAITING, '/project-sites/_reminders/sent' => ['recorded' => 1]]);
        $this->artisan('notices:send', ['mode' => 'digest'])->assertSuccessful();
        Mail::assertSentCount(1);
        Mail::assertSent(ContributionNoticesMail::class, function ($m) {
            $html = $m->render();
            return $m->hasTo('jo@example.org') && count($m->waiting) === 1
                && str_contains($html, '2 new questions need your view') && str_contains($html, 'Answer 2 questions')
                && str_contains($html, 'Is the &lt;menu&gt; right?')
                && $m->envelope()->subject === 'One of your suggestions is live · 2 questions for you'
                // ⚠ The site link the reminder job gives is a path: absolute in the email (bug, 2026-11-03).
                && str_contains($html, 'href="' . url('/sites/civil-service-reform/questions?waiting=1') . '"')
                && str_contains($html, e(\App\Custom\SiteReminders::stopUrl('civil-service-reform', 'jo@example.org')));
        });
        $recorded = array_values(array_filter($this->recorded(), fn ($c) => $c['uri'] === '/project-sites/_reminders/sent'));
        $this->assertCount(1, $recorded);
        $this->assertSame(['items' => [['project' => 'civil-service-reform', 'email' => 'jo@example.org',
                                        'slugs' => ['menu-and-home', 'budget-years']]]], $recorded[0]['body'],
                          'only the reminder that went out in a digest is recorded');
    }

    public function test_the_digest_goes_without_the_waiting_section_when_the_reminders_cannot_be_read(): void
    {
        Mail::fake();
        $this->api(['/notices/due' => self::DUE, '/notices/sent' => ['marked' => 3],
                    '/project-sites/_reminders' => ['__status' => 503, '__body' => []]]);
        $this->artisan('notices:send', ['mode' => 'digest'])->assertSuccessful();
        Mail::assertSent(ContributionNoticesMail::class, fn ($m) => $m->waiting === [] && !str_contains($m->render(), 'need your view'));
    }

    public function test_an_immediate_notice_never_asks_for_reminders(): void
    {
        Mail::fake();
        $due = self::DUE; $due['mode'] = 'immediate';
        $this->api(['/notices/due' => $due, '/notices/sent' => ['marked' => 3], '/project-sites/_reminders' => self::WAITING]);
        $this->artisan('notices:send', ['mode' => 'immediate'])->assertSuccessful();
        $this->assertSame([], array_values(array_filter($this->recorded(), fn ($c) => str_starts_with($c['uri'], '/project-sites/'))));
    }

    public function test_a_dry_run_sends_and_marks_nothing_and_a_bad_mode_is_refused(): void
    {
        Mail::fake();
        $this->api(['/notices/due' => self::DUE]);
        $this->artisan('notices:send', ['mode' => 'digest', '--dry-run' => true])->assertSuccessful();
        Mail::assertNothingSent();
        $this->assertSame(['/notices/due?mode=digest', '/project-sites/_reminders'], array_column($this->recorded(), 'uri'),
                          'a dry run reads who is due, and records nothing');
        $this->artisan('notices:send', ['mode' => 'weekly'])->assertFailed();
    }

    public function test_an_immediate_single_notice_says_what_happened_in_its_subject(): void
    {
        $due = self::DUE;
        $due['people'][0]['projects'][0]['made'] = [];
        $both = $due['people'][0]['projects'][0]['done'];
        $due['people'][0]['projects'][0]['done'] = [$both[0]];
        $m = new ContributionNoticesMail('Jo', $due['people'][0]['projects'], 'https://x/settings', 'https://x/stop', false);
        $this->assertSame('T7 is Done: Civil Service Reform', $m->envelope()->subject);
        $due['people'][0]['projects'][0]['done'] = $both;
        $due['people'][0]['projects'][0]['done'] = [$due['people'][0]['projects'][0]['done'][1]];
        $m = new ContributionNoticesMail('Jo', $due['people'][0]['projects'], 'https://x/settings', 'https://x/stop', false);
        $this->assertSame('T1 is Combined with T7: Civil Service Reform', $m->envelope()->subject, 'never "Dropped" for a merge');
        $this->assertSame('<https://x/stop>', $m->headers()->text['List-Unsubscribe']);
    }

    /** The digest as notices:send builds it, rendered both ways. */
    private function digestMail(): ContributionNoticesMail
    {
        $p = self::DUE['people'][0];
        $waiting = [['project' => 'civil-service-reform', 'site' => 'Civil Service Reform', 'waiting' => 1,
                     'questions' => [['number' => 37, 'short' => "Should pensions be added, and is \"Adopted\" fair?",
                                      'text' => 'Long wording', 'url' => 'https://databook.nyc/sites/civil-service-reform/questions#q37']],
                     'url' => url('/sites/civil-service-reform/questions?waiting=1'), 'stop' => 'https://databook.nyc/sites/civil-service-reform/reminders/stop?e=a&s=b']];
        return new ContributionNoticesMail($p['name'], $p['projects'], route('my.notifications'), NoticeLinks::stopUrl(11), true,
                                           $waiting, route('my.contributions'));
    }

    private function bodies(ContributionNoticesMail $m): array
    {
        $data = $m->buildViewData() + $m->content()->with;
        return [view('emails.contribution-notices', $data)->render(), view('emails.contribution-notices-text', $data)->render()];
    }

    public function test_no_link_in_the_digest_is_relative(): void
    {
        [$html, $text] = $this->bodies($this->digestMail());
        preg_match_all('/href="([^"]*)"/', $html, $m);
        $this->assertNotEmpty($m[1]);
        foreach ($m[1] as $href)
            $this->assertMatchesRegularExpression('#^https?://#', html_entity_decode($href), "a relative link is dead in a mail client: $href");
        // A Databook path inside a line is a link, and written out whole in the text version.
        $this->assertStringContainsString('<a href="' . url('/t/56058/overview') . '"', $html);
        $this->assertStringContainsString(url('/t/56058/overview'), $text);
        $this->assertDoesNotMatchRegularExpression('#(?<![\w/.:])/t/56058/overview#', str_replace(url('/t/56058/overview'), '', $text));
    }

    public function test_the_text_version_is_never_html_escaped(): void
    {
        [, $text] = $this->bodies($this->digestMail());
        foreach (['&#039;', '&quot;', '&amp;', '&lt;', '&gt;'] as $entity)
            $this->assertStringNotContainsString($entity, $text);
        $this->assertStringContainsString("the Civil List's band", $text);
        $this->assertStringContainsString('"Adopted"', $text);
        $this->assertStringContainsString('reminders/stop?e=a&s=b', $text);
    }

    public function test_the_digest_leads_with_the_count_and_the_ask_and_names_no_pr(): void
    {
        $m = $this->digestMail();
        [$html, $text] = $this->bodies($m);
        $this->assertSame('One of your suggestions is live · 1 question for you', $m->envelope()->subject);
        $this->assertStringContainsString('1 live · 1 question for you', $html, 'the preheader');
        $this->assertLessThan(strpos($html, 'What changed'), strpos($html, 'needs your view'), 'the questions come first');
        $this->assertSame(1, substr_count($html, 'Answer the question</a>'), 'one primary button');
        $this->assertStringContainsString('Hello Jo,', $text);
        $this->assertStringNotContainsString('Jo Smith', $html, 'the first name only');
        $this->assertStringNotContainsString('#1164', $html, 'no PR number: the reader line, never the note');
        $this->assertStringNotContainsString('Dropped', $html);
        $this->assertStringContainsString('And 1 more on your contributions page', $html, 'the merged task is counted, not carded');
        $this->assertStringContainsString('href="https://databook.nyc/t/56058/overview"', $html, 'See it goes to the page, not the task');
        // "N of your suggestions are live" counts only what has a page to see (owner, 2026-11-03).
        $p = self::DUE['people'][0]['projects'];
        $p[0]['done'][] = ['ref' => 'T15', 'number' => 15, 'title' => 'Research', 'kind' => 'live', 'label' => 'Done', 'line' => 'Found one.',
                           'see_url' => null, 'url' => 'https://databook.nyc/sites/civil-service-reform/tasks/15'];
        $m = new ContributionNoticesMail('Jo', $p, 'https://x/s', 'https://x/stop');
        $this->assertSame(1, $m->summary()['live']);
        $this->assertSame('One of your suggestions is live', $m->envelope()->subject);
    }

    public function test_a_question_a_managers_task_waits_on_leads_the_email(): void
    {
        // docs/QUESTIONS-ANSWER-FLOW-PLAN.md §4.6: the task's managers and assignee hear that Q24 has
        // its first answer; theirs to act on, so it comes first, and alone it is the subject.
        $moved = ['ref' => 'T18', 'title' => "Show the band's <range>", 'move' => 'answered', 'question' => 24,
                  'label' => 'Q24, which T18 waits on, has its first answer',
                  'question_url' => 'https://databook.nyc/sites/p/questions/24', 'url' => 'https://databook.nyc/sites/p/tasks/18'];
        $projects = [['project' => 'p', 'site' => 'Civil Service Reform', 'url' => 'https://databook.nyc/sites/p',
                      'made' => [], 'done' => [], 'moved' => [$moved]]];
        $m = new ContributionNoticesMail('Jo Manager', $projects, 'https://x/settings', 'https://x/stop', false);
        $this->assertSame('Q24, which T18 waits on, has its first answer: Civil Service Reform', $m->envelope()->subject);
        $html = $m->render();
        $this->assertStringContainsString('For your tasks', $html);
        $this->assertStringContainsString('href="https://databook.nyc/sites/p/questions/24"', $html);
        $this->assertStringContainsString('Show the band&#039;s &lt;range&gt;', $html);
        $m = new ContributionNoticesMail('Jo Manager', $projects, 'https://x/settings', 'https://x/stop', true);
        $this->assertSame('Q24, which T18 waits on, has its first answer', $m->headline());
    }

    public function test_a_resolved_question_tells_its_answerer_what_was_decided(): void
    {
        $projects = [['project' => 'p', 'site' => 'Civil Service Reform', 'url' => 'https://databook.nyc/sites/p', 'made' => [], 'done' => [],
                      'resolved' => [['question' => 24, 'text' => "Use the published band's <range>.", 'url' => 'https://databook.nyc/sites/p/questions/24']]]];
        $m = new ContributionNoticesMail('Jo', $projects, 'https://x/settings', 'https://x/stop', false);
        $this->assertSame('Q24, which you answered, is resolved: Civil Service Reform', $m->envelope()->subject);
        $html = $m->render();
        $this->assertStringContainsString('Questions you answered, resolved', $html);
        $this->assertStringContainsString("Use the published band&#039;s &lt;range&gt;.", $html);
        $this->assertStringContainsString('href="https://databook.nyc/sites/p/questions/24"', $html);
        $text = (new ContributionNoticesMail('Jo', $projects, 'https://x/settings', 'https://x/stop'))->render();
        $this->assertSame('Q24, which you answered, is resolved', (new ContributionNoticesMail('Jo', $projects, 'https://x/s', 'https://x/stop'))->headline());
    }
}
