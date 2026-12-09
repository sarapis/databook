<?php

namespace Tests\Feature;

use App\Mail\TitleFollowConfirmMail;
use App\Mail\FollowUpdateMail;
use App\Mail\FollowWelcomeMail;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\Mail;
use Tests\TestCase;

/**
 * Following (docs/FOLLOWING-PLAN.md; owner 2026-10-27, 2026-11-08). The api holds the checks and the
 * store (routers/follows.py, test_follows.py); here: signed in is one click with no email, signed out
 * the app emails the confirm link the api returns and starts nothing without it; a list position
 * sends exam|title|agency and the number; a mail scanner opening a confirm or stop link does
 * nothing; the one-click POSTs need no CSRF token; follows:send sends then records.
 */
class FollowTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private array $files = [];
    private string $log = '';

    protected function setUp(): void
    {
        parent::setUp();
        config(['cache.default' => 'array']);
        Cache::flush();
        Mail::fake();
    }

    protected function tearDown(): void
    {
        if ($this->server)
            self::stopStubApi($this->server);
        foreach ($this->files as $f)
            if (file_exists($f))
                unlink($f);
        parent::tearDown();
    }

    private function api(array $routes): void
    {
        $this->files[] = $this->log = tempnam(sys_get_temp_dir(), 'apirec');
        $this->files[] = $r = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode($routes));
        $port = $this->startStubApi(['API_RECORDER_LOG' => $this->log, 'API_RECORDER_ROUTES' => $r]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private function calls(): array
    {
        return array_map(fn ($l) => json_decode($l, true), array_values(array_filter(explode("\n", (string) file_get_contents($this->log)))));
    }

    public function test_a_follow_by_email_mails_the_confirm_link_the_api_returned(): void
    {
        $this->api(['/follows/email' => ['ok' => true, 'token' => 'tok_abcdefghijkl', 'kind' => 'title', 'label' => 'Police Officer']]);
        $this->post('/t/70210/follow', ['email' => 'reader@example.org', 'cf-turnstile-response' => 'tt', 'opt' => ['postings_open' => '0']])
            ->assertRedirect(url('/t/70210') . '#follow')->assertSessionHas('follow_ok', \App\Http\Controllers\Follow::SENT);
        Mail::assertSent(TitleFollowConfirmMail::class, fn ($m) => $m->hasTo('reader@example.org')
            && $m->link === route('follow.confirm', ['token' => 'tok_abcdefghijkl', 'from' => '/t/70210']) && $m->title === 'Police Officer' && $m->kind === 'title'
            && $m->headers()->text['X-Databook-Mail'] === 'follow-confirm');    // named in Resend's log (/admin/emails)
        $b = $this->calls()[0]['body'];
        $this->assertSame(['title', '70210', 'reader@example.org', 'tt'], [$b['kind'], $b['target'], $b['email'], $b['turnstile']]);
        $this->assertSame(['postings_open' => false], $b['options'], 'an unticked change is sent as false, never left to default');
    }

    public function test_a_list_position_sends_the_list_the_agency_and_the_number(): void
    {
        $this->api(['/follows/email' => ['ok' => true, 'token' => 'tok_abcdefghijkl', 'kind' => 'list_position', 'label' => 'Captain, exam 8518 list']]);
        $this->post('/follow', ['kind' => 'list_position', 'target' => '70467', 'exam' => '8518', 'agency' => '72', 'list_no' => '142.5',
            'margin' => '50', 'email' => 'reader@example.org', 'cf-turnstile-response' => 'tt'])
            ->assertRedirect(url('/t/70467/candidates') . '#active-lists')->assertSessionHas('follow_kind', 'list_position');
        $b = $this->calls()[0]['body'];
        $this->assertSame('8518|70467|72', $b['target']);
        $this->assertSame(['list_no' => '142.5', 'margin' => 50], $b['params']);
        Mail::assertSent(TitleFollowConfirmMail::class, fn ($m) => $m->kind === 'list_position');
    }

    public function test_signed_in_is_one_click_with_no_email_and_no_confirmation(): void
    {
        config(['identity.enabled' => true]);
        $this->api(['/follows/mine' => ['ok' => true, 'follow' => ['id' => 9, 'label' => 'Police Officer']]]);
        $this->withSession(['identity.access_token' => 'person-token'])->post('/t/70210/follow', [])
            ->assertSessionHas('follow_ok', fn ($v) => str_contains($v, 'You follow Police Officer'));
        $c = $this->calls()[0];
        $this->assertSame('/follows/mine', $c['uri']);
        $this->assertSame('person-token', $c['user'], 'the api acts as the signed-in person');
        $this->assertArrayNotHasKey('email', $c['body']);
        Mail::assertNothingSent();
    }

    public function test_params_and_options_reach_the_api_as_objects_even_when_empty(): void
    {
        // The api takes `params` and `options` as JSON objects and refuses a list (422) before storing
        // anything; PHP encodes an empty array as a list, so every title follow (no params) failed,
        // signed in or out (owner, 2026-11-09: a follow that never appeared on the Dashboard).
        config(['identity.enabled' => true]);
        $this->api(['/follows/mine' => ['ok' => true, 'follow' => ['id' => 9, 'label' => 'Police Officer']],
                    '/follows/email' => ['ok' => true, 'token' => 'tok_abcdefghijkl', 'kind' => 'title', 'label' => 'Police Officer']]);
        $this->withSession(['identity.access_token' => 'person-token'])->post('/t/70210/follow', []);
        $this->flushSession();
        $this->post('/t/70210/follow', ['email' => 'reader@example.org', 'cf-turnstile-response' => 'tt']);
        $calls = $this->calls();
        $this->assertSame(['/follows/mine', '/follows/email'], array_column($calls, 'uri'));
        foreach ($calls as $c) {
            $this->assertStringContainsString('"params":{}', $c['raw'], $c['uri']);
            $this->assertStringContainsString('"options":{}', $c['raw'], $c['uri']);
        }
    }

    public function test_a_refusal_sends_nothing_and_says_why(): void
    {
        $this->api(['/follows/email' => ['__status' => 429, '__body' => ['code' => 'rate_limited', 'detail' => 'Several requests have come from this network recently.']]]);
        $this->post('/t/70210/follow', ['email' => 'reader@example.org'])
            ->assertSessionHas('follow_error', 'Several requests have come from this network recently.');
        Mail::assertNothingSent();
    }

    public function test_opening_a_stop_link_unsubscribes_nobody_and_the_one_click_post_needs_no_csrf(): void
    {
        $this->api(['/follows/unsubscribe' => ['ok' => true, 'label' => 'Police Officer', 'url' => 'https://databook.nyc/t/70210'],
            '/follows/unsubscribe-legacy' => ['ok' => true, 'label' => 'Police Officer'],
            '/follows/peek' => ['ok' => true, 'label' => 'Police Officer', 'url' => 'https://databook.nyc/t/70210', 'stopped' => false]]);
        // The page names what it stops (2026-11-25), read through /follows/peek, which changes nothing.
        $this->get('/follow/off/41/abcdef0123456789')->assertOk()->assertSee('Stop the emails')
            ->assertSee('Stop following Police Officer?')->assertSee('Anything else you follow is not changed.');
        $this->get('/follow/stop/41/abcdef0123456789')->assertOk()->assertSee('Stop the emails');
        $this->assertSame(['/follows/peek'], array_column($this->calls(), 'uri'), 'a GET (a mail scanner) only reads the name; nothing stops');
        $this->assertSame(['id' => 41, 'sig' => 'abcdef0123456789'], $this->calls()[0]['body']);
        $this->app->instance('env', 'production');                   // CSRF is checked outside tests
        $this->withMiddleware()->post('/follow/off/41/abcdef0123456789')->assertOk()->assertSee('Emails stopped');
        $this->withMiddleware()->post('/follow/stop/41/abcdef0123456789')->assertOk()->assertSee('Emails stopped');
        $this->assertSame(['/follows/peek', '/follows/unsubscribe', '/follows/unsubscribe-legacy'], array_column($this->calls(), 'uri'),
            'an old title email\'s stop link still works');
    }

    public function test_the_sender_mails_each_reader_once_then_records_every_event(): void
    {
        $this->api(['/restricted/follows/due' => ['mode' => 'digest', 'readers' => [['email' => 'reader@example.org', 'email_hash' => str_repeat('a', 64),
                'cadence' => 'weekly', 'manage' => ['h' => str_repeat('a', 64), 'sig' => str_repeat('b', 32)],
                'follows' => [['id' => 7, 'kind' => 'list_position', 'label' => 'Captain, exam 8518 list', 'url' => 'https://databook.nyc/t/70467/candidates',
                    'unsub_sig' => str_repeat('c', 32), 'events' => [['id' => 3, 'event' => 'certified', 'sentence' => 'Names were certified up to list number 130.',
                        'personal' => 'It went to within 12 of your list number, 142.', 'record_url' => 'https://databook.nyc/t/70467/candidates',
                        'source_url' => 'https://data.cityofnewyork.us/d/a9md-ynri']]]]]]],
            '/restricted/follows/sent' => ['ok' => true, 'recorded' => 1], '/restricted/follows/stats' => ['active' => 1]]);
        $this->artisan('follows:send', ['mode' => 'digest'])->assertSuccessful();
        Mail::assertSent(FollowUpdateMail::class, function ($m) {
            $html = $m->render();
            return $m->hasTo('reader@example.org') && $m->mode === 'digest'
                && str_contains($html, 'It went to within 12 of your list number, 142.')
                && str_contains($html, route('follow.off', ['id' => 7, 'sig' => str_repeat('c', 32)]))
                && str_contains($html, route('follow.manage', ['h' => str_repeat('a', 64), 'sig' => str_repeat('b', 32)]))
                && $m->envelope()->subject === 'Your Databook updates this week (1)';
        });
        $sent = array_values(array_filter($this->calls(), fn ($c) => $c['uri'] === '/restricted/follows/sent'));
        $this->assertSame([[7, 3]], $sent[0]['body']['items']);
        $this->assertSame([str_repeat('a', 64)], $sent[0]['body']['readers'], 'a digest that went is recorded, so it goes once a day');
        $this->artisan('follows:send', ['mode' => 'weekly'])->assertFailed();
        Mail::assertSent(FollowUpdateMail::class, fn ($m) => true);
    }

    public function test_the_stop_routes_are_csrf_exempt_and_the_title_page_offers_the_form(): void
    {
        // Laravel skips CSRF in tests, so the exemption itself is pinned: a mail client's
        // one-click POST carries no session (RFC 8058).
        $except = (new \ReflectionClass(\App\Http\Middleware\VerifyCsrfToken::class))->getDefaultProperties()['except'];
        $this->assertContains('follow/stop/*', $except);
        $this->assertContains('follow/off/*', $except);
        $this->assertContains('follow/stop-all/*', $except);
        config(['services.turnstile.site_key' => '1x00000000000000000000AA']);
        $html = \Illuminate\Support\Facades\Blade::render("@include('sub.title-follow', ['followCode' => '70210'])");
        $this->assertStringContainsString('Follow this title', $html);
        $this->assertStringContainsString('action="' . route('follow.any') . '"', $html);
        $this->assertStringContainsString('data-action="follow"', $html);
        $this->assertStringContainsString('name="opt[certified]"', $html);
        $this->assertStringContainsString(route('feed.title', ['code' => '70210']), $html);
        config(['services.turnstile.site_key' => '']);
        $this->assertStringNotContainsString('Follow this title', \Illuminate\Support\Facades\Blade::render("@include('sub.title-follow', ['followCode' => '70210'])"),
            'signed out with no site key: the form is not offered');
    }

    public function test_an_update_email_carries_one_click_unsubscribe(): void
    {
        $one = [['label' => 'Police Officer', 'url' => url('/t/70210'), 'events' => [['sentence' => 'x']],
            'stop_url' => route('follow.off', ['id' => 41, 'sig' => 'abcdef0123456789'])]];
        $h = (new FollowUpdateMail('immediate', $one, url('/my/notifications')))->headers()->text;
        $this->assertSame('List-Unsubscribe=One-Click', $h['List-Unsubscribe-Post']);
        $this->assertStringContainsString('/follow/off/41/abcdef0123456789', $h['List-Unsubscribe']);
    }

    public function test_the_weekly_postings_summary_lists_five_and_carries_its_three_links(): void
    {
        // (§3b) and the one-time notice for a right-away reader moved to daily, which links to Change.
        // J-migrate (owner, 2026-12-01; canvas board 0d): today's title followers get one weekly line.
        $records = array_map(fn ($i) => ['sentence' => "Posting $i.", 'source_url' => "https://cityjobs.nyc.gov/jobs?q=$i"], range(1, 7));
        $e = \App\Console\Commands\FollowsSend::withLinks(['id' => 5, 'event' => 'postings_summary', 'event_ids' => [5, 6],
            'sentence' => "This week's new postings in Sanitation Worker: 7", 'records' => $records, 'intro' => 'New: Databook now lists each.',
            'record_url' => url('/t/70112/positions'), 'actions' => ['stop' => str_repeat('a', 32), 'daily' => str_repeat('b', 32)]], 41, url('/my/following'));
        $this->assertSame(route('follow.postings.form', ['id' => 41, 'action' => 'stop', 'sig' => str_repeat('a', 32)]), $e['links']['stop']);
        $follows = [['label' => 'Sanitation Worker', 'url' => url('/t/70112'), 'events' => [$e], 'stop_url' => url('/follow/off/41/abc')]];
        $mail = new FollowUpdateMail('digest', $follows, url('/my/following'));
        $html = $mail->render();
        $this->assertStringContainsString("This week&#039;s new postings in Sanitation Worker: 7", $html);
        $this->assertStringContainsString('Posting 5.', $html);
        $this->assertStringNotContainsString('Posting 6.', $html, 'five lines at most (G3)');
        $this->assertStringContainsString('And 2 more', $html);
        foreach (['Stop job postings', 'Get them daily', 'Change what I follow', 'New: Databook now lists each.'] as $t)
            $this->assertStringContainsString($t, $html);
        $text = view('emails.follow-digest-text', ['mode' => 'digest', 'follows' => $follows, 'manageUrl' => url('/my/following')])->render();
        $this->assertStringContainsString('Get them daily: ' . $e['links']['daily'], $text);
        $this->assertStringContainsString("This week's new postings", $text, 'plain text is never escaped');
    }

    public function test_one_email_a_day_tells_a_moved_reader_once_and_groups_by_source(): void
    {
        // FOLLOWING-EXPANSION-PLAN §3b (owner, 2026-12-01): one email a day; the right-away readers told once.
        $f = fn ($label, $group, $n) => ['label' => $label, 'url' => url('/'), 'group' => $group, 'stop_url' => url('/follow/off/1/a'),
            'events' => array_map(fn ($i) => ['sentence' => "$label line $i."], range(1, $n))];
        $mail = new FollowUpdateMail('digest', [$f('Acme Corp', 'more', 1), $f('Captain', 'work', 7)], url('/my/following'), 'daily', null, 'daily-switch');
        $html = $mail->render();
        $this->assertStringContainsString('one email a day at most', $html);
        $this->assertStringContainsString('Change how often', $html);
        $this->assertTrue(strpos($html, 'Your work') < strpos($html, 'More follows'), 'Work first, then More follows');
        $this->assertStringContainsString('Captain line 5.', $html);
        $this->assertStringNotContainsString('Captain line 6.', $html, 'five lines per follow (G3)');
        $this->assertStringContainsString('And 2 more', $html);
        $one = (new FollowUpdateMail('digest', [$f('Captain', 'work', 1)], url('/my/following'), 'daily'))->render();
        $this->assertStringNotContainsString('Your work', $one, 'a heading only when there is more than one group');
        $this->assertStringNotContainsString('one email a day at most', $one, 'no notice unless the api sends one');
        config(['services.turnstile.site_key' => 'site-key']);
        $panel = \Illuminate\Support\Facades\Blade::render('<x-db.follow kind="contract" target="CT1" />');
        $this->assertStringNotContainsString('value="immediate"', $panel);
        $this->assertStringNotContainsString('value="immediate"', file_get_contents(resource_path('views/sub/list-track.blade.php')));
    }

    public function test_a_postings_link_changes_nothing_until_its_button_is_pressed(): void
    {
        $this->api(['/follows/postings' => ['ok' => true, 'label' => 'Sanitation Worker', 'url' => 'https://databook.nyc/t/70112',
            'applied' => false, 'manage' => ['h' => str_repeat('a', 64), 'sig' => str_repeat('b', 32)]]]);
        $this->get('/follow/postings/41/daily/' . str_repeat('c', 32))->assertOk()->assertSee('Get job postings in Sanitation Worker daily?')
            ->assertSee('Get them daily');
        $this->assertFalse($this->calls()[0]['body']['apply'], 'a mail scanner opening the GET changes nothing');
        $this->post('/follow/postings/41/stop/' . str_repeat('c', 32));
        $this->assertTrue($this->calls()[1]['body']['apply']);
        $this->get('/follow/postings/41/delete/' . str_repeat('c', 32))->assertNotFound();
    }

    public function test_opening_the_confirm_link_confirms_nothing_and_the_button_does(): void
    {
        // 2026-11-08: mail scanners open every link in an email; a GET that confirmed would start
        // updates nobody asked for. The page is a button; its POST confirms.
        $this->api(['/follows/confirm' => ['ok' => true, 'kind' => 'title', 'label' => 'Police Officer', 'url' => 'https://databook.nyc/t/70210',
            'manage' => ['h' => str_repeat('a', 64), 'sig' => str_repeat('b', 32)]]]);
        $this->get('/follow/confirm/tok_abcdefghijkl')->assertOk()->assertSee('Confirm my updates')
            ->assertSee(route('follow.confirm.post', ['token' => 'tok_abcdefghijkl']), false);
        $this->assertSame([], $this->calls(), 'a GET (a mail scanner) never reaches the api');
        $this->post('/follow/confirm/tok_abcdefghijkl')->assertOk()->assertSee('You are following Police Officer')
            ->assertSee(route('follow.manage', ['h' => str_repeat('a', 64), 'sig' => str_repeat('b', 32)]), false);
        $this->assertSame('/follows/confirm', $this->calls()[0]['uri']);
    }

    public function test_a_second_request_within_minutes_sends_no_second_email(): void
    {
        $this->api(['/follows/email' => ['ok' => true, 'already_sent' => true, 'label' => 'Police Officer']]);
        $this->post('/t/70210/follow', ['email' => 'reader@example.org', 'cf-turnstile-response' => 'tt'])
            ->assertSessionHas('follow_ok', \App\Http\Controllers\Follow::SENT_AGAIN);
        Mail::assertNothingSent();
    }

    public function test_the_confirmation_email_says_who_it_is_from_and_what_it_is(): void
    {
        // 2026-11-08: "Confirm updates about POLICE OFFICER" / "Someone asked Databook to email this
        // address…" was delivered 19 times and never confirmed. Who, what, and one button.
        $m = new TitleFollowConfirmMail(route('follow.confirm', ['token' => 'tok_abcdefghijkl']), 'ADMINISTRATIVE STAFF ANALYST', '10026');
        $this->assertSame('Confirm your Databook updates: Administrative Staff Analyst', $m->envelope()->subject);
        $html = $m->render();
        $this->assertStringContainsString('Confirm my updates', $html);
        $this->assertStringContainsString('Administrative Staff Analyst', $html);
        $this->assertStringNotContainsString('Someone asked', $html);
        $this->assertStringContainsString('/follow/confirm/tok_abcdefghijkl', $html);
        $list = (new TitleFollowConfirmMail('https://x/follow/confirm/t', 'Captain, exam 8518 list', '70467', 'list_position',
            ['A certification reaches within my margin of my list number']))->render();
        $this->assertStringContainsString('within my margin of my list number', $list);
        $this->assertStringContainsString('never ask for your name', $list);
        $this->assertSame("Confirm your Databook updates: Supervisor's Helper",
            (new TitleFollowConfirmMail('l', "SUPERVISOR'S HELPER", '1'))->envelope()->subject, 'never "Supervisor\'S"');
    }

    public function test_the_candidates_and_exams_tabs_offer_the_one_follow_form(): void
    {
        // FOLLOWING-PLAN §4: the Candidates tab is 13% of US reading time; the prompt opens the
        // header's one form (#followModal), and only when that form exists.
        config(['services.turnstile.site_key' => '']);
        $this->assertSame('', trim(view('sub.title-follow-prompt', ['promptSource' => 'candidates', 'promptText' => 'x'])->render()));
        config(['services.turnstile.site_key' => 'site-key']);
        $html = view('sub.title-follow-prompt', ['promptSource' => 'candidates', 'promptText' => 'When names are certified.'])->render();
        $this->assertStringContainsString('data-bs-target="#followModal"', $html);
        $this->assertStringContainsString('data-follow-source="candidates"', $html);
        foreach (['sub/title-candidates.blade.php' => "'promptSource' => 'candidates'", 'titleexams.blade.php' => "'promptSource' => 'exams'"] as $f => $needle)
            $this->assertStringContainsString($needle, file_get_contents(resource_path('views/' . $f)), $f);
    }

    public function test_the_list_form_offers_each_lists_agencies_and_says_how_far_never_reached(): void
    {
        config(['services.turnstile.site_key' => 'site-key']);
        $html = view('sub.list-track', ['followCode' => '70467', 'cShown' => [['exam_no' => '8518', 'latest_expiry' => '2027-03-21']],
            'listAgencies' => ['lists' => ['8518' => [['agency' => '72', 'name' => 'Department of Correction', 'reached' => 140.5, 'last_certified' => '2026-10-30']]]]])->render();
        $this->assertStringContainsString('Track my place on this list', $html);
        $this->assertStringContainsString('Department of Correction', $html);
        $this->assertStringContainsString('name="list_no"', $html);
        $this->assertStringContainsString('not whether you were called', $html);
        $this->assertStringNotContainsString('you were reached', strtolower($html));
        $none = view('sub.list-track', ['followCode' => '70467', 'cShown' => [['exam_no' => '8518']], 'listAgencies' => false])->render();
        $this->assertStringContainsString('Any agency', $none, 'a failed agencies call still leaves "any agency"');
    }

    public function test_the_manage_link_lists_and_changes_only_through_the_api(): void
    {
        $data = ['follows' => [['id' => 7, 'kind' => 'title', 'label' => 'Police Officer', 'url' => 'https://databook.nyc/t/70210',
            'delivery' => 'digest', 'params' => []]], 'cadence' => 'weekly',
            'cadences' => [['cadence' => 'weekly', 'label' => 'Weekly, on Monday'], ['cadence' => 'daily', 'label' => 'Daily']],
            'deliveries' => [['delivery' => 'immediate', 'label' => 'Right away'], ['delivery' => 'digest', 'label' => 'In my digest'], ['delivery' => 'none', 'label' => 'No email']]];
        $this->api(['/follows/manage' => $data]);
        $h = str_repeat('a', 64); $sig = str_repeat('b', 32);
        $this->get("/follow/manage/$h/$sig")->assertOk()->assertSee('Police Officer')->assertSee('Weekly, on Monday');
        $this->post("/follow/manage/$h/$sig", ['cadence' => 'daily', 'delivery' => ['7' => 'immediate'], 'stop' => ['7' => '0']])->assertOk()->assertSee('Saved.');
        $b = $this->calls()[1]['body'];
        $this->assertSame([$h, $sig, 'daily'], [$b['h'], $b['sig'], $b['cadence']]);
        $this->assertSame([['id' => 7, 'delivery' => 'immediate']], $b['changes']);
    }

    public function test_a_title_feed_is_atom_with_each_event_and_its_source(): void
    {
        $this->api(['/oce/follows/feed' => ['key' => 'title:70210', 'title_code' => '70210', 'title' => 'Police Officer', 'events' => [
            ['id' => 5, 'event' => 'exam_window', 'sentence' => 'Police Officer: an application window opens March 1, 2027.',
             'record_url' => 'https://databook.nyc/t/70210/exams', 'source_url' => 'https://data.cityofnewyork.us/d/4ptz-hmtc',
             'occurred_on' => '2027-03-01', 'created_at' => '2026-11-09T05:50:00+00:00']]]]);
        $res = $this->get('/feeds/title/70210.atom')->assertOk();
        $this->assertStringStartsWith('application/atom+xml', $res->headers->get('Content-Type'));
        $xml = simplexml_load_string($res->getContent());
        $this->assertNotFalse($xml, 'the feed is well-formed XML');
        $this->assertSame('Police Officer: an application window opens March 1, 2027.', (string) $xml->entry[0]->title);
        $this->assertSame('key=title%3A70210', parse_url($this->calls()[0]['uri'], PHP_URL_QUERY));
    }

    // ── Phase 2: a contract and a solicitations search ─────────────────────────

    public function test_a_contract_follow_sends_its_id_and_returns_to_the_contract(): void
    {
        $this->api(['/follows/email' => ['ok' => true, 'token' => 'tok_abcdefghijkl', 'kind' => 'contract', 'label' => 'Cloud hosting (CT1-858-20268800001)',
            'chosen' => ['Its registered amount changes (an amendment)', 'Its end date changes (an extension)', 'The City pays more on it'],
            'delivery' => 'digest', 'cadence' => 'weekly']]);
        $this->post('/follow', ['kind' => 'contract', 'target' => 'CT1-858-20268800001', 'opt' => ['ending_soon' => '0'],
            'email' => 'reader@example.org', 'cf-turnstile-response' => 'tt'])
            ->assertRedirect(route('procurement.contract', ['id' => 'CT1-858-20268800001']) . '#follow');
        $b = $this->calls()[0]['body'];
        $this->assertSame(['contract', 'CT1-858-20268800001', ['ending_soon' => false]], [$b['kind'], $b['target'], $b['options']]);
        Mail::assertSent(TitleFollowConfirmMail::class, fn ($m) => $m->kind === 'contract' && str_contains($m->render(), 'The City pays more on it')
            && !str_contains($m->render(), 'Six months before it ends') && $m->link === route('follow.confirm', ['token' => 'tok_abcdefghijkl',
                'from' => '/procurement/contract/CT1-858-20268800001']));
    }

    public function test_a_school_follow_sends_its_dbn_and_its_pages_address_and_returns_to_it(): void
    {
        $this->api(['/follows/email' => ['ok' => true, 'token' => 'tok_abcdefghijkl', 'kind' => 'school', 'label' => 'P.S. 146',
            'chosen' => ['A Health Department inspection of its cafeteria'], 'delivery' => 'digest', 'cadence' => 'daily']]);
        $this->post('/follow', ['kind' => 'school', 'target' => '15k146', 'code' => 'k146', 'slug' => 'P.S. 146',
            'email' => 'reader@example.org', 'cf-turnstile-response' => 'tt'])
            ->assertRedirect(route('school', ['code' => 'K146', 'slug' => 'ps-146']) . '#follow');
        $b = $this->calls()[0]['body'];
        $this->assertSame(['school', '15K146', ['code' => 'K146', 'slug' => 'ps-146']], [$b['kind'], $b['target'], $b['params']]);
        $this->post('/follow', ['kind' => 'school', 'target' => 'K146', 'code' => 'K146', 'email' => 'reader@example.org',
            'cf-turnstile-response' => 'tt'])->assertSessionHas('follow_error', 'That cannot be followed.');
        $this->assertCount(1, $this->calls(), 'a code that is no DBN never reaches the api');
    }

    public function test_a_facility_follow_sends_its_uid_point_and_lot_and_returns_to_it(): void
    {
        $this->api(['/follows/email' => ['ok' => true, 'token' => 'tok_abcdefghijkl', 'kind' => 'facility', 'label' => 'PS 321 William Penn',
            'chosen' => ['Its record changes'], 'delivery' => 'digest', 'cadence' => 'daily']]);
        $this->post('/follow', ['kind' => 'facility', 'target' => 'abc123def456', 'lat' => '40.6707', 'lng' => '-73.9787', 'bbl' => '3010850001',
            'email' => 'reader@example.org', 'cf-turnstile-response' => 'tt'])
            ->assertRedirect(route('facility', ['uid' => 'abc123def456']) . '#follow');
        $b = $this->calls()[0]['body'];
        $this->assertSame(['facility', 'abc123def456', ['lat' => 40.6707, 'lng' => -73.9787, 'bbl' => '3010850001']], [$b['kind'], $b['target'], $b['params']]);
    }

    public function test_a_council_bill_or_committee_follow_sends_its_file_or_name_and_refuses_anything_else(): void
    {
        $this->api(['/follows/email' => ['ok' => true, 'token' => 'tok_abcdefghijkl', 'kind' => 'council_bill', 'label' => 'Int 0994-2024',
            'chosen' => ['The Council passes it'], 'delivery' => 'digest', 'cadence' => 'daily']]);
        $this->post('/follow', ['kind' => 'council_bill', 'target' => ' Int  0994-2024 ', 'email' => 'reader@example.org', 'cf-turnstile-response' => 'tt'])
            ->assertRedirect(url('/council'));
        $this->post('/follow', ['kind' => 'council_committee', 'target' => 'Committee on Housing and Buildings', 'email' => 'reader@example.org',
            'cf-turnstile-response' => 'tt'])->assertRedirect(url('/council'));
        $this->assertSame([['council_bill', 'Int 0994-2024'], ['council_committee', 'Committee on Housing and Buildings']],
            array_map(fn ($c) => [$c['body']['kind'], $c['body']['target']], $this->calls()));
        foreach ([['council_bill', '994'], ['council_committee', 'Housing'], ['council_bill', '<b>Int 1-2024</b>x']] as [$k, $t])
            $this->post('/follow', ['kind' => $k, 'target' => $t, 'email' => 'reader@example.org', 'cf-turnstile-response' => 'tt'])
                ->assertSessionHas('follow_error', 'That cannot be followed.');
        $this->assertCount(2, $this->calls(), 'a target that is no bill or committee never reaches the api');
    }

    public function test_a_council_member_follow_sends_their_slug_and_refuses_a_free_name(): void
    {
        $this->api(['/follows/email' => ['ok' => true, 'token' => 'tok_abcdefghijkl', 'kind' => 'council_member', 'label' => 'Council Member Lincoln Restler',
            'chosen' => ['Each step of a bill they lead'], 'delivery' => 'digest', 'cadence' => 'daily']]);
        $this->post('/follow', ['kind' => 'council_member', 'target' => ' Lincoln-Restler ', 'email' => 'reader@example.org', 'cf-turnstile-response' => 'tt'])
            ->assertRedirect(url('/council'));
        $this->assertSame([['council_member', 'lincoln-restler']], array_map(fn ($c) => [$c['body']['kind'], $c['body']['target']], $this->calls()));
        foreach (['Lincoln Restler', 'restler', '<b>a-b</b>'] as $t)
            $this->post('/follow', ['kind' => 'council_member', 'target' => $t, 'email' => 'reader@example.org', 'cf-turnstile-response' => 'tt'])
                ->assertSessionHas('follow_error', 'That cannot be followed.');
        $this->assertCount(1, $this->calls(), 'a name that is no member slug never reaches the api');
    }

    public function test_a_service_district_follow_sends_its_key_and_goes_back_to_its_page(): void
    {
        $this->api(['/follows/email' => ['ok' => true, 'token' => 'tok_abcdefghijkl', 'kind' => 'place_district', 'label' => 'Police Precinct 75',
            'chosen' => ['A weekly count'], 'delivery' => 'digest', 'cadence' => 'daily']]);
        $this->post('/follow', ['kind' => 'place_district', 'target' => 'pp:75', 'email' => 'reader@example.org', 'cf-turnstile-response' => 'tt'])
            ->assertRedirect(\App\Custom\DistrictName::href('pp', '75') . '#follow');
        $this->post('/follow', ['kind' => 'place_district', 'target' => 'zipcode:11385', 'email' => 'reader@example.org', 'cf-turnstile-response' => 'tt']);
        $this->assertSame(['pp:75', 'zipcode:11385'], array_map(fn ($c) => $c['body']['target'], $this->calls()));
        foreach (['bb:9', 'fb:46', 'zipcode:113', 'pp:x'] as $t)
            $this->post('/follow', ['kind' => 'place_district', 'target' => $t, 'email' => 'reader@example.org', 'cf-turnstile-response' => 'tt'])
                ->assertSessionHas('follow_error', 'That cannot be followed.');
        $this->assertCount(2, $this->calls());
    }

    public function test_a_council_topic_or_city_record_search_sends_its_words_and_refuses_none(): void
    {
        config(['identity.enabled' => true]);
        $this->api(['/follows/mine' => ['ok' => true, 'follow' => ['id' => 4, 'label' => 'Council bills: "rent"']]]);
        foreach (['council_topic', 'notices'] as $kind)
            $this->withSession(['identity.access_token' => 'person-token'])
                ->post('/follow', ['kind' => $kind, 'q' => "  rent \n stabilization ", 'back' => 'following'])
                ->assertRedirect(route('my.following') . '#following-list');
        $this->assertSame([['council_topic', '', ['q' => 'rent stabilization']], ['notices', '', ['q' => 'rent stabilization']]],
            array_map(fn ($c) => [$c['body']['kind'], $c['body']['target'], $c['body']['params']], $this->calls()));
        $this->withSession(['identity.access_token' => 'person-token'])
            ->post('/follow', ['kind' => 'notices', 'q' => '   '])->assertSessionHas('follow_error', 'Choose some words to follow.');
        $this->assertCount(2, $this->calls(), 'no words never reaches the api');
    }

    public function test_a_search_follow_sends_the_list_pages_filters(): void
    {
        config(['identity.enabled' => true]);
        $this->api(['/follows/mine' => ['ok' => true, 'follow' => ['id' => 3, 'label' => 'Solicitations: "cloud" · RFP']]]);
        $this->withSession(['identity.access_token' => 'person-token'])
            ->post('/follow', ['kind' => 'search', 'q' => ' cloud ', 'method' => 'RFP', 'industry' => ''])
            ->assertRedirect(route('procurement.solicitations', ['q' => 'cloud', 'method' => 'RFP']) . '#follow');
        $this->assertSame(['q' => 'cloud', 'method' => 'RFP'], $this->calls()[0]['body']['params']);
    }

    public function test_the_follow_panel_carries_the_search_and_its_choices(): void
    {
        config(['services.turnstile.site_key' => 'site-key']);
        $html = view('sub.follow-panel', ['fpKind' => 'search', 'fpTarget' => '', 'fpParams' => ['q' => 'cloud', 'method' => 'RFP'],
            'fpTitle' => 'Follow this search', 'fpLead' => 'x', 'fpFeed' => route('feed.solicitations', ['q' => 'cloud'])])->render();
        $this->assertStringContainsString('Follow this search', $html);
        $this->assertStringContainsString('name="q" value="cloud"', $html);
        $this->assertStringContainsString('name="opt[solicitation_released]"', $html);
        $this->assertStringContainsString('data-action="follow"', $html);
        config(['services.turnstile.site_key' => '']);
        $this->assertStringNotContainsString('Follow this search', view('sub.follow-panel', ['fpKind' => 'search', 'fpTarget' => '',
            'fpParams' => [], 'fpTitle' => 'Follow this search', 'fpLead' => 'x', 'fpFeed' => null])->render(), 'signed out, no key: not offered');
    }

    public function test_the_solicitations_feed_passes_the_filters_and_is_atom(): void
    {
        $this->api(['/oce/follows/solicitations-feed' => ['key' => 'solicitations', 'title' => 'Solicitations: "cloud"', 'events' => [
            ['id' => 9, 'event' => 'solicitation_new', 'sentence' => 'OTI: Cloud hosting (RFP), status Planned.',
             'record_url' => 'https://databook.nyc/procurement/solicitation/85626P0007', 'source_url' => 'https://passport.cityofnewyork.us/',
             'occurred_on' => null, 'created_at' => '2026-11-09T05:50:00+00:00']]]]);
        $res = $this->get('/feeds/solicitations.atom?q=cloud')->assertOk();
        $this->assertNotFalse(simplexml_load_string($res->getContent()));
        $this->assertSame('q=cloud', parse_url($this->calls()[0]['uri'], PHP_URL_QUERY));
    }

    public function test_a_digest_header_stops_everything_and_the_one_click_post_works(): void
    {
        // review 2026-11-09: the header pointed at the manage page, whose POST (a mail client's
        // one-click) is CSRF-guarded and changes nothing. It is the signed stop-all now.
        $two = [['label' => 'A', 'url' => 'u', 'events' => [], 'stop_url' => 'https://x/follow/off/1/aa'],
                ['label' => 'B', 'url' => 'u', 'events' => [], 'stop_url' => 'https://x/follow/off/2/bb']];
        $h = str_repeat('a', 64); $sig = str_repeat('b', 32);
        $m = new FollowUpdateMail('digest', $two, route('follow.manage', ['h' => $h, 'sig' => $sig]), 'weekly', route('follow.stopall', ['h' => $h, 'sig' => $sig]));
        $this->assertStringContainsString('/follow/stop-all/' . $h . '/' . $sig, $m->headers()->text['List-Unsubscribe']);
        $this->api(['/follows/stop-all' => ['ok' => true]]);
        $this->get("/follow/stop-all/$h/$sig")->assertOk()->assertSee('Stop the emails');
        $this->assertSame([], $this->calls(), 'a GET never reaches the api');
        $this->app->instance('env', 'production');
        $this->withMiddleware()->post("/follow/stop-all/$h/$sig")->assertOk()->assertSee('Emails stopped');
        $this->assertSame(['h' => $h, 'sig' => $sig], $this->calls()[0]['body']);
    }

    public function test_the_manage_page_keeps_no_email_as_chosen(): void
    {
        $data = ['follows' => [['id' => 7, 'kind' => 'title', 'label' => 'Police Officer', 'url' => 'u', 'delivery' => 'none', 'params' => []]],
            'cadence' => 'weekly', 'cadences' => [['cadence' => 'weekly', 'label' => 'Weekly, on Monday']],
            'deliveries' => [['delivery' => 'immediate', 'label' => 'Right away'], ['delivery' => 'digest', 'label' => 'In my digest'], ['delivery' => 'none', 'label' => 'No email']]];
        $this->api(['/follows/manage' => $data]);
        $html = $this->get('/follow/manage/' . str_repeat('a', 64) . '/' . str_repeat('b', 32))->assertOk()->getContent();
        $this->assertMatchesRegularExpression('#<option value="none"\s+selected\s*>No email</option>#', $html);
    }

    // ── 2026-11-25 walkthrough: welcome, the reader's own choices, one name, one whole run ───────

    private const WELCOME = ['ok' => true, 'first' => true, 'kind' => 'title', 'target' => '91232', 'label' => "Steam Fitter's Helper",
        'url' => 'https://databook.nyc/t/91232', 'manage' => ['h' => 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', 'sig' => 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb'],
        'chosen' => ["An exam's application window is announced", 'A new eligible list is established'], 'delivery' => 'digest',
        'cadence' => 'daily', 'email' => 'now@example.org', 'stop' => ['id' => 2, 'sig' => 'cccccccccccccccccccccccccccccccc'],
        'lately' => [['event' => 'certified', 'sentence' => "Steam Fitter's Helper, exam 3044: names were certified to Police Department (NYPD) on October 26, 2026, up to list number 18.",
            'record_url' => 'https://databook.nyc/t/91232/candidates', 'source_url' => 'https://data.cityofnewyork.us/d/a9md-ynri', 'on' => '2026-10-26', 'news' => false]]];

    public function test_confirming_sends_one_welcome_that_says_what_they_chose_and_how_they_hear(): void
    {
        $this->api(['/follows/confirm' => self::WELCOME]);
        $page = $this->post('/follow/confirm/tok_abcdefghijkl')->assertOk()->assertSee("You are following Steam Fitter's Helper")
            ->assertSee('In your daily email: one a day at most, and none on a day with nothing new.')->assertSee('A new eligible list is established')
            ->getContent();
        $this->assertStringNotContainsString('Right away', $page, 'one email a day at most (§3b): no "right away"');
        $this->assertStringNotContainsString('Names are certified', $page, 'only what they ticked');
        Mail::assertSent(FollowWelcomeMail::class, 1);
        Mail::assertSent(FollowWelcomeMail::class, fn ($m) => $m->headers()->text['X-Databook-Mail'] === 'follow-welcome');
        Mail::assertSent(FollowWelcomeMail::class, function ($m) {
            $m->assertSeeInHtml("You are following", false)->assertSeeInHtml('In your daily email: one a day at most, and none on a day with nothing new.')
                ->assertSeeInHtml('October 26, 2026')->assertSeeInHtml('These came before you followed')
                ->assertSeeInHtml(route('follow.off', ['id' => 2, 'sig' => str_repeat('c', 32)]))
                ->assertSeeInHtml(route('follow.manage', ['h' => str_repeat('a', 64), 'sig' => str_repeat('b', 32)]))
                ->assertDontSeeInHtml('Names are certified from one of its lists');
            $m->assertSeeInText("You are following Steam Fitter's Helper on Databook (https://databook.nyc/t/91232)")
                ->assertSeeInText("- An exam's application window is announced")->assertSeeInText('- October 26, 2026: ')
                ->assertSeeInText('Stop following Steam Fitter\'s Helper: ' . route('follow.off', ['id' => 2, 'sig' => str_repeat('c', 32)]));
            return $m->hasTo('now@example.org') && $m->envelope()->subject === "You are following Steam Fitter's Helper on Databook"
                && str_contains($m->headers()->text['List-Unsubscribe'], '/follow/off/2/') && $m->headers()->text['List-Unsubscribe-Post'] === 'List-Unsubscribe=One-Click';
        });
    }

    public function test_a_second_press_or_a_quiet_follow_sends_no_second_welcome(): void
    {
        $this->api(['/follows/confirm' => ['first' => false, 'lately' => []] + array_diff_key(self::WELCOME, ['email' => 1, 'stop' => 1, 'lately' => 1])]);
        $this->post('/follow/confirm/tok_abcdefghijkl')->assertOk()->assertSee("You are following Steam Fitter's Helper");
        Mail::assertNothingSent();
        $quiet = new FollowWelcomeMail('Police Officer', 'https://databook.nyc/t/70210', 'title', [], 'digest', 'daily', [], 'https://m', 'https://s');
        $quiet->assertSeeInHtml('Nothing we track has changed on it in the past year')->assertSeeInHtml('In your daily email: one a day at most, and none on a day with nothing new.');
    }

    public function test_a_welcome_that_fails_to_send_still_confirms(): void
    {
        Mail::shouldReceive('to')->andThrow(new \RuntimeException('transport down for now@example.org'));
        $this->api(['/follows/confirm' => self::WELCOME]);
        $this->post('/follow/confirm/tok_abcdefghijkl')->assertOk()->assertSee("You are following Steam Fitter's Helper");
    }

    public function test_the_expired_confirm_page_says_so_and_links_back_to_the_page(): void
    {
        $this->api(['/follows/confirm' => ['__status' => 404, '__body' => ['code' => 'no_follow', 'detail' => 'This link is not valid any more.', 'url' => null]]]);
        $this->get('/follow/confirm/tok_abcdefghijkl?from=/t/70210')->assertOk()
            ->assertSee(route('follow.confirm.post', ['token' => 'tok_abcdefghijkl', 'from' => '/t/70210']), false);
        $this->post('/follow/confirm/tok_abcdefghijkl?from=/t/70210')->assertNotFound()->assertSee('This link is not valid any more')
            ->assertSee('href="' . url('/t/70210') . '"', false)->assertSee('Follow again from the page');
        Mail::assertNothingSent();
        // A ?from= that is not one of Databook's follow pages is never linked.
        $html = $this->post('/follow/confirm/tok_abcdefghijkl?from=//evil.example/t/70210')->assertNotFound()->getContent();
        $this->assertStringNotContainsString('evil.example', $html);
        $this->assertStringContainsString('You can follow again from the page you followed it on.', $html);
    }

    public function test_the_confirmation_email_lists_only_what_was_ticked_and_how_often(): void
    {
        $this->api(['/follows/email' => ['ok' => true, 'token' => 'tok_abcdefghijkl', 'kind' => 'title', 'label' => 'Police Officer',
            'chosen' => ["An exam's application window is announced"], 'delivery' => 'digest', 'cadence' => 'daily']]);
        $this->post('/t/70210/follow', ['email' => 'reader@example.org', 'cf-turnstile-response' => 'tt', 'delivery' => 'digest']);
        Mail::assertSent(TitleFollowConfirmMail::class, function ($m) {
            $m->assertSeeInHtml("An exam&#039;s application window is announced", false)->assertSeeInHtml('In your daily email: one a day at most, and none on a day with nothing new.')
                ->assertDontSeeInHtml('a few emails a year')->assertDontSeeInHtml('names are certified')->assertDontSeeInHtml('weekly');
            $m->assertSeeInText("- An exam's application window is announced")->assertSeeInText('How: In your daily email')
                ->assertSeeInText('Confirm my updates: ' . route('follow.confirm', ['token' => 'tok_abcdefghijkl', 'from' => '/t/70210']));
            return true;
        });
        $digest = new TitleFollowConfirmMail('https://x', 'Police Officer', '70210', 'title', ['A new eligible list is established'], 'digest', 'weekly');
        $digest->assertSeeInHtml('In your weekly email, on Mondays. A week with nothing new sends no email.');
        (new TitleFollowConfirmMail('https://x', 'Police Officer', '70210', 'title', [], 'immediate', 'daily'))
            ->assertSeeInHtml('In your daily email', false);   // an old "right away" reads as the email (§3b)
    }

    public function test_the_title_page_says_following_when_the_reader_already_follows(): void
    {
        config(['identity.enabled' => true, 'services.turnstile.site_key' => 'site-key']);
        $this->api(['/follows/mine' => ['follows' => [['id' => 9, 'kind' => 'title', 'target' => '70210', 'label' => 'Police Officer']]]]);
        $this->startSession();
        session(['identity.access_token' => 'person-token']);
        request()->setLaravelSession(session()->driver());
        $html = \Illuminate\Support\Facades\Blade::render("@include('sub.title-follow', ['followCode' => '70210'])");
        $this->assertStringContainsString('Following', $html);
        $this->assertStringContainsString('href="' . route('my.following') . '#following-list"', $html);
        $this->assertStringNotContainsString('Follow this title', $html, 'no second form for a title already followed');
        $prompt = view('sub.title-follow-prompt', ['promptSource' => 'exams', 'promptText' => 'x', 'followCode' => '70210'])->render();
        $this->assertStringContainsString('You follow this title.', $prompt);
        $this->assertSame(1, count(array_filter($this->calls(), fn ($c) => $c['uri'] === '/follows/mine')), 'one read per page, shared');
        // Another title, or an api that cannot say: the form, as before.
        $other = \Illuminate\Support\Facades\Blade::render("@include('sub.title-follow', ['followCode' => '10026'])");
        $this->assertStringContainsString('Follow this title', $other);
    }

    public function test_one_follow_component_draws_every_kind_from_the_kinds_file(): void
    {
        // G4 (docs/FOLLOWING-EXPANSION-PLAN.md §3): one component, its words and options from the
        // kinds file (the api's byte copy, test_follow_kinds.py), so a new kind needs no new view.
        config(['services.turnstile.site_key' => 'site-key']);
        foreach (\App\Custom\FollowKinds::data()['kinds'] as $k) {
            $html = \Illuminate\Support\Facades\Blade::render('<x-db.follow :kind="$k" target="X" />', ['k' => $k['kind']]);
            if (!empty($k['signed_in_only'])) {
                $this->assertStringNotContainsString('name="email"', $html, $k['kind'] . ': no email form signed out');
                continue;
            }
            $this->assertStringContainsString(e($k['button']), $html, $k['kind']);
            $this->assertStringContainsString(e($k['how_often']), $html, $k['kind'] . ': says how often it changes (G3)');
            foreach ($k['options'] as $o)
                $this->assertStringContainsString('name="opt[' . $o['key'] . ']"', $html, $k['kind']);
            $this->assertStringContainsString('name="kind" value="' . $k['kind'] . '"', $html);
        }
        $this->assertSame('', trim(\Illuminate\Support\Facades\Blade::render('<x-db.follow kind="nothing" target="X" />')),
            'a kind the file does not list offers nothing');
        // The Atom feed is public: shown even when following is not offered (no key, signed out; review 12-02).
        config(['services.turnstile.site_key' => '']);
        $noKey = \Illuminate\Support\Facades\Blade::render('<x-db.follow kind="contract" target="CT1" feed="https://databook.nyc/feeds/contracts/CT1.atom" />');
        $this->assertStringContainsString('href="https://databook.nyc/feeds/contracts/CT1.atom"', $noKey);
        $this->assertStringNotContainsString('id="followModal"', $noKey);
        config(['services.turnstile.site_key' => 'site-key']);
        foreach (['sub/title-follow.blade.php', 'sub/follow-panel.blade.php'] as $f)
            $this->assertStringContainsString('<x-db.follow', file_get_contents(resource_path('views/' . $f)), $f);
    }

    public function test_a_title_follower_chooses_each_posting_or_a_weekly_summary(): void
    {
        // §3a J2 / J-migrate (owner, 2026-12-01): new title follows hear each posting, and can choose the summary.
        config(['services.turnstile.site_key' => 'site-key']);
        $html = \Illuminate\Support\Facades\Blade::render("@include('sub.title-follow', ['followCode' => '70210'])");
        $this->assertStringContainsString('name="postings" value="each"', $html);
        $this->assertStringContainsString('name="postings" value="weekly"', $html);
        $this->assertMatchesRegularExpression('~value="each"\s+id="followChpostings0"\s+checked~', $html, 'each is the default');
        config(['identity.enabled' => true]);
        $this->api(['/follows/mine' => ['ok' => true, 'follow' => ['id' => 9, 'label' => 'Police Officer']]]);
        $this->withSession(['identity.access_token' => 'person-token'])->post('/t/70210/follow', ['postings' => 'weekly']);
        $this->assertSame(['postings' => 'weekly'], (array) $this->calls()[0]['body']['params']);
    }

    public function test_a_job_search_is_followed_from_the_jobs_page_by_its_filters(): void
    {
        // §3a J3: words, agency (by org id), minimum salary, full or part time.
        config(['identity.enabled' => true]);
        $this->api(['/follows/mine' => ['ok' => true, 'follow' => ['id' => 12, 'label' => 'Jobs: "analyst"']]]);
        $this->withSession(['identity.access_token' => 'person-token'])
            ->post('/follow', ['kind' => 'job_search', 'q' => ' analyst ', 'org' => '170010012', 'min_salary' => '70000', 'ft' => 'F', 'borough' => ['Queens', 'Bronx', ['x'], ''], 'opt' => ['posting_new' => '1']])
            ->assertRedirect(route('jobs') . '#follow');
        $b = $this->calls()[0]['body'];
        $this->assertSame('job_search', $b['kind']);
        $this->assertEquals(['borough' => ['Queens', 'Bronx'], 'q' => 'analyst', 'org' => '170010012', 'min_salary' => '70000', 'ft' => 'F'], (array) $b['params']);
        // The boroughs are checkboxes in the panel, any number, none ticked by default (owner, 2026-12-02).
        config(['services.turnstile.site_key' => 'site-key']);
        $panel = \Illuminate\Support\Facades\Blade::render('<x-db.follow kind="job_search" />');
        $this->assertStringContainsString('type="checkbox" name="borough[]" value="Queens"', $panel);
        $this->assertStringNotContainsString('name="borough" ', $panel);
        $this->assertStringContainsString('None ticked: any borough.', $panel);
        $this->assertDoesNotMatchRegularExpression('~name="borough\[\]" value="[^"]+"\s+id="[^"]+"\s+checked~', $panel);
        $this->assertStringContainsString('a borough search leaves those out', $panel);
        config(['services.turnstile.site_key' => 'site-key']);
        $src = file_get_contents(resource_path('views/jobs.blade.php'));
        $this->assertStringContainsString('<x-db.follow kind="job_search"', $src);
        $this->assertStringContainsString("AGENCY_IDS[f.agency]", $src, 'the agency goes as its org id, never its name');
    }

    public function test_a_posting_is_saved_and_unsaved_signed_in_only(): void
    {
        // §3a J4 (owner, 2026-12-01): Save on each posting, signed in; a save is a saved_posting follow.
        $this->postJson('/jobs/save', ['job_id' => '712345', 'saved' => '1'])->assertStatus(401);
        config(['identity.enabled' => true]);
        $this->api(['/follows/mine' => ['ok' => true, 'follow' => ['id' => 70]]]);
        $this->withSession(['identity.access_token' => 'person-token'])
            ->postJson('/jobs/save', ['job_id' => '712345', 'saved' => '1'])->assertOk()->assertJson(['saved' => true]);
        $b = $this->calls()[0]['body'];
        $this->assertSame(['saved_posting', '712345', 'digest'], [$b['kind'], $b['target'], $b['delivery']]);
        $this->withSession(['identity.access_token' => 'person-token'])
            ->postJson('/jobs/save', ['job_id' => 'x', 'saved' => '1'])->assertStatus(422);
        $src = file_get_contents(resource_path('views/jobs.blade.php'));
        $this->assertStringContainsString('js-save-posting', $src);
        $this->assertStringContainsString("if (SAVED !== null)", $src, 'no Save button signed out');
    }

    public function test_following_an_organization_returns_to_its_page_by_its_slug(): void
    {
        // Review 12-02: /o/{id} 404s; the routes answer /o/{id}-{slug} only.
        config(['identity.enabled' => true]);
        $this->api(['/follows/mine' => ['ok' => true, 'follow' => ['id' => 5, 'label' => 'Department of Transportation']]]);
        $this->withSession(['identity.access_token' => 'person-token'])
            ->post('/follow', ['kind' => 'org', 'target' => '170010841', 'slug' => 'department-of-transportation'])
            ->assertRedirect(url('/o/170010841-department-of-transportation') . '#follow');
        $this->assertSame(['slug' => 'department-of-transportation'], (array) $this->calls()[0]['body']['params']);
        $this->assertStringContainsString("'slug' => \\Illuminate\\Support\\Str::slug(\$org['name']",
            file_get_contents(resource_path('views/sub/orgheader.blade.php')));
    }

    public function test_a_followed_contract_says_following_through_the_component(): void
    {
        config(['identity.enabled' => true, 'services.turnstile.site_key' => 'site-key']);
        $this->api(['/follows/mine' => ['follows' => [['id' => 4, 'kind' => 'contract', 'target' => 'CT185820261234', 'label' => 'x']]]]);
        $this->startSession();
        session(['identity.access_token' => 'person-token']);
        request()->setLaravelSession(session()->driver());
        $html = \Illuminate\Support\Facades\Blade::render('<x-db.follow kind="contract" target="CT185820261234" />');
        $this->assertStringContainsString('Following', $html);
        $this->assertStringNotContainsString('id="followModal"', $html);
        $other = \Illuminate\Support\Facades\Blade::render('<x-db.follow kind="contract" target="CT100000000001" />');
        $this->assertStringContainsString('Follow this contract', $other);
    }

    public function test_every_link_and_sentence_in_the_flow_sends_readers_to_following(): void
    {
        // One name for where follows live (2026-11-25): /my/following, "Following", never Notifications.
        foreach (['app/Http/Controllers/Follow.php', 'app/Console/Commands/FollowsSend.php', 'resources/views/sub/title-follow.blade.php',
                  'resources/views/sub/title-follow-prompt.blade.php', 'resources/views/sub/follow-panel.blade.php',
                  'resources/views/follow_manage.blade.php', 'resources/views/follow_done.blade.php'] as $f) {
            $src = file_get_contents(base_path($f));
            $this->assertDoesNotMatchRegularExpression('~/my/notifications|my\.notifications|under Notifications~', $src, $f);
        }
        config(['identity.enabled' => true]);
        $this->api(['/follows/mine' => ['ok' => true, 'follow' => ['id' => 9, 'label' => 'Police Officer']]]);
        $this->withSession(['identity.access_token' => 'person-token'])->post('/t/70210/follow', [])
            ->assertSessionHas('follow_ok', 'You follow Police Officer.');
    }

    /** One whole run: what the api's /restricted/follows/due answered in test_follow_journey.py (the
     *  real detector and handlers on Postgres) is sent by follows:send and rendered, both parts. */
    private function journey(string $mode): array
    {
        $due = json_decode(file_get_contents(base_path('tests/fixtures/follow-journey/due-' . $mode . '.json')), true);
        $this->api(['/restricted/follows/due' => $due, '/restricted/follows/sent' => ['ok' => true], '/restricted/follows/stats' => ['active' => 2]]);
        $this->artisan('follows:send', ['mode' => $mode])->assertSuccessful();
        $sent = array_values(array_filter($this->calls(), fn ($c) => $c['uri'] === '/restricted/follows/sent'));
        return [$due, $sent];
    }

    public function test_one_whole_run_a_digest_from_the_detector_to_the_rendered_email(): void
    {
        [$due, $sent] = $this->journey('digest');
        $f = $due['readers'][0]['follows'][0];
        // One email a day (§3b): both readers are in the daily run, each one email.
        Mail::assertSent(FollowUpdateMail::class, 2);
        Mail::assertSent(FollowUpdateMail::class, fn ($m) => $m->hasTo('now@example.org')
            && str_contains($m->render(), 'Steam Fitter&#039;s Helper: an application window opens January 5, 2027')
            && !str_contains($m->render(), 'A certification can skip people'));
        Mail::assertSent(FollowUpdateMail::class, function ($m) use ($f) {
            if (!$m->hasTo('digest@example.org'))
                return false;
            $m->assertSeeInHtml('Emergency Medical Specialist-EMT: an application window opens January 5, 2027 and closes January 26, 2027.')
                ->assertSeeInHtml('names were certified to Fire Department (FDNY) on November 20, 2026, up to list number 240.')
                ->assertSeeInHtml('A certification can skip people')
                ->assertSeeInHtml(route('follow.off', ['id' => $f['id'], 'sig' => $f['unsub_sig']]));
            $m->assertSeeInText('- Emergency Medical Specialist-EMT: an application window opens January 5, 2027')
                ->assertSeeInText('City source: https://data.cityofnewyork.us/d/a9md-ynri')
                ->assertSeeInText('A certification can skip people')
                ->assertSeeInText('Stop following Emergency Medical Specialist-EMT: ' . route('follow.off', ['id' => $f['id'], 'sig' => $f['unsub_sig']]));
            return $m->hasTo('digest@example.org') && $m->envelope()->subject === 'Your Databook updates today (2)'
                && $m->headers()->text['X-Databook-Mail'] === 'follow-digest';
        });
        $this->assertSame(array_map(fn ($e) => [$f['id'], $e['id']], $f['events']), $sent[0]['body']['items']);
        $this->assertSame([$due['readers'][0]['email_hash']], $sent[0]['body']['readers']);
    }

    public function test_the_right_away_run_sends_nothing_since_one_email_a_day(): void
    {
        // FOLLOWING-EXPANSION-PLAN §3b: no right away; the run that sent them finds no one, and says so.
        [$due, $sent] = $this->journey('immediate');
        $this->assertSame([], $due['readers']);
        Mail::assertNothingSent();
        $this->assertSame([], $sent);
    }
}
