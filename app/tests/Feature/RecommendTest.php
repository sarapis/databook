<?php

namespace Tests\Feature;

use App\Identity\Invitations;
use App\Mail\RecommendationMail;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;
use Illuminate\Support\Facades\Mail;
use Tests\TestCase;

/**
 * Suggesting someone to answer a question (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §2 J3, §5, §8; PR 4).
 * The api decides who and when (routers/site_questions.py); these pin the app's part: the form says
 * ONE thing whatever happened; the sender picks each button from the accounts (an invitation that
 * lands on THE question, or a sign-in to it) and reports every send back; the email names who
 * suggested them and quotes them escaped, carries the one-click stop, and never the recommender's
 * address; the email's own pages record nothing on GET and work without sign-in.
 */
class RecommendTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const ISS = 'https://accounts.test/';
    private const SIGNUP = 'https://accounts.test/if/flow/databook-enrollment/';
    private const SITE = '/sites/digital-services';
    private const API = '/project-sites/digital-services';
    private const TOKEN = 'tok_abcdefghijklmnopqrstuvwxyz0123456789';

    /** @var resource|null */
    private $server;
    private array $files = [];
    private string $log = '';

    protected function setUp(): void
    {
        parent::setUp();
        config(['identity.enabled' => true, 'identity.issuer' => self::ISS, 'identity.signup_url' => self::SIGNUP,
                'identity.internal_base' => null, 'identity.authentik_api_token' => 'sync-token',
                'apis.fapi_entry' => 'http://127.0.0.1:1', 'cache.default' => 'array', 'site.shell' => 'off',
                'database.connections.accounts' => self::accountsConnection()]);
        DB::purge('accounts');
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_16_000000_create_invitation.php',
                  '2026_10_16_100000_add_invitation_authentik.php', '2026_10_16_200000_add_invitation_project.php',
                  '2026_10_20_000000_pro_grant.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
        Cache::flush();
        Http::fake(fn ($request) => str_contains($request->url(), '/flows/instances/')
            ? Http::response(['results' => [['pk' => 'flow-pk', 'slug' => 'databook-enrollment']]])
            : (str_contains($request->url(), '/stages/invitation/invitations/')
                ? Http::response(['pk' => '00000000-0000-4000-8000-000000000001'], 201) : Http::response('not faked', 500)));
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
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-of-$name", 'access_expires_at' => time() + 3600]]);
    }

    /** An account is a person with a sign-in (a person made for a reply address has none yet). */
    private function withSignIn(int $personId): void
    {
        DB::connection('accounts')->table('identity')->insert(['person_id' => $personId, 'issuer' => self::ISS,
            'subject' => 'sub-' . $personId, 'email' => 'x' . $personId . '@example.org', 'email_verified_at' => now()]);
    }

    private function live(string $audience = 'public'): array
    {
        $live = json_decode(file_get_contents(base_path('tests/stubs/project-site-live.json')), true);
        $live['manifest']['questions'][0]['audience'] = $audience;
        return $live + ['comments' => ['questions' => [], 'documents' => []], 'viewer' => ['member' => false, 'manager' => false]];
    }

    private const ITEM = ['id' => 7, 'project' => 'digital-services', 'token' => self::TOKEN, 'name' => 'Jordan',
        'note' => "You ran <b>this</b> at DCAS", 'by' => 'Sam Ortiz', 'passed_on' => false,
        'question' => ['number' => 1, 'slug' => 'government-evidence', 'html' => '<p>What is the least evidence?</p>',
                       'for' => ['DCAS staff'], 'resolution' => null, 'site' => 'Digital Services',
                       'moves' => [['ref' => 'T18', 'title' => 'Add <i>monthly</i> figures', 'status_label' => 'Open', 'waits' => true]],
                       'affects' => ['the Titles explorer'], 'answers' => 2]];

    // ── the form on the question page ───────────────────────────────────────

    public function test_signed_out_the_page_offers_sign_in_and_a_members_only_question_has_no_form(): void
    {
        $this->api([self::API => $this->live()]);
        $this->get(self::SITE . '/questions/1')->assertOk()
            ->assertSee('Know someone who could answer this?')->assertSee('to suggest someone.')
            ->assertDontSee('name="email"', false);
        $this->api([self::API => $this->live('members')]);
        $this->as('Member')->get(self::SITE . '/questions/1')->assertDontSee('Know someone who could answer this?');
    }

    public function test_the_form_sends_what_it_says_and_shows_the_one_answer(): void
    {
        $this->api([self::API => $this->live(), self::API . '/questions/1/arrival' => ['suggested_by' => []],
                    self::API . '/questions/1/recommendations' => ['ok' => true, 'message' => "Thanks. We'll email them, unless they have asked us not to."]]);
        $me = $this->as('Sam');
        $me->get(self::SITE . '/questions/1')->assertOk()
            ->assertSeeInOrder(['Know someone who could answer this?', 'name="email"', 'name="name"', 'name="note"', 'Suggest them'], false);
        $me->post(self::SITE . '/questions/1/recommend', ['email' => 'jordan@example.org', 'name' => 'Jordan', 'note' => 'You ran it'])
            ->assertRedirect(config('app.url') . self::SITE . '/questions/1#recommend')
            ->assertSessionHas('recommend_ok', "Thanks. We'll email them, unless they have asked us not to.");
        $sent = array_values(array_filter($this->recorded(), fn ($r) => $r['method'] === 'POST'));
        $this->assertSame(self::API . '/questions/1/recommendations', $sent[0]['uri']);
        $this->assertSame(['email' => 'jordan@example.org', 'name' => 'Jordan', 'note' => 'You ran it'], $sent[0]['body']);
        $this->assertSame('token-of-Sam', $sent[0]['user']);
    }

    public function test_only_the_readers_own_limit_is_said_and_anything_else_is_generic(): void
    {
        $this->api([self::API . '/questions/1/recommendations' => ['__status' => 429, '__body' => ['detail' => 'You can suggest 3 people a day and 10 a week. Try again later.']]]);
        $this->as('Sam')->post(self::SITE . '/questions/1/recommend', ['email' => 'x@example.org'])
            ->assertSessionHas('recommend_error', 'You can suggest 3 people a day and 10 a week. Try again later.');
        $this->api([self::API . '/questions/1/recommendations' => ['__status' => 404, '__body' => ['detail' => 'only a public question can be sent']]]);
        $this->as('Val')->post(self::SITE . '/questions/1/recommend', ['email' => 'x@example.org'])
            ->assertSessionHas('recommend_error', 'It was not sent. Please try again.');
    }

    public function test_someone_suggested_is_welcomed_with_who_and_their_words_escaped(): void
    {
        $this->api([self::API => $this->live(), self::API . '/questions/1/arrival' => ['suggested_by' => [
            ['by' => 'Sam Ortiz', 'note' => 'You <i>ran</i> this'], ['by' => 'a Databook User', 'note' => null]]]]);
        $this->as('Jordan')->get(self::SITE . '/questions/1')->assertOk()
            ->assertSeeInOrder(['Sam Ortiz</strong> suggested you for this question.', 'You &lt;i&gt;ran&lt;/i&gt; this',
                                'Someone</strong> suggested you', 'Each of them will be told you answered.'], false);
    }

    /**
     * §10.4: a forwarded email's button signs in as its addressee, so the page says whose account
     * this is, with "Not you?". Only for the browser that came by the link, for that person, on
     * that question: never for someone who signed in another way, nor after they switched account.
     */
    public function test_signed_in_by_the_emails_button_the_question_says_whose_account_with_not_you(): void
    {
        $this->api([self::API => $this->live(), self::API . '/questions/1/arrival' => ['suggested_by' => []]]);
        $link = ['token' => self::TOKEN, 'email' => 'jordan@example.org', 'question' => self::SITE . '/questions/1'];
        $this->as('Jordan')->withSession(['answer_link' => $link])->get(self::SITE . '/questions/1')->assertOk()
            ->assertSee('Signed in as <strong>Jordan</strong> by the button in your email.', false)
            ->assertSee(route('answer.link.not-you'), false);
        $this->flushSession();
        $this->as('Jordan')->get(self::SITE . '/questions/1')->assertOk()->assertDontSee('Not you?');
        $this->flushSession();
        $this->as('Pat')->withSession(['answer_link' => $link])->get(self::SITE . '/questions/1')->assertOk()->assertDontSee('Not you?');
        $this->flushSession();
        $this->as('Jordan')->withSession(['answer_link' => ['question' => self::SITE . '/questions/2'] + $link])
            ->get(self::SITE . '/questions/1')->assertOk()->assertDontSee('Not you?');
    }

    // ── a private answer (§9 R2) ────────────────────────────────────────────

    public function test_the_private_choice_shows_only_to_those_the_api_allows_and_the_team_sees_private_answers(): void
    {
        $this->api([self::API => $this->live(), self::API . '/questions/1/arrival' => ['suggested_by' => []],
                    self::API . '/questions/1/private-answers' => ['answers' => [], 'may_send' => false, 'manager' => false]]);
        $this->as('Pat')->get(self::SITE . '/questions/1')->assertOk()->assertDontSee('Send privately to the project team');
        $this->flushSession();
        $this->api([self::API => $this->live(), self::API . '/questions/1/arrival' => ['suggested_by' => []],
                    self::API . '/questions/1/private-answers' => ['may_send' => true, 'manager' => true, 'answers' => [
                        ['id' => 9, 'body' => 'Off the <b>record</b>', 'credit' => 'Jordan R', 'date' => '2026-11-14', 'mine' => false]]]]);
        $this->as('Mo')->get(self::SITE . '/questions/1')->assertOk()
            ->assertSee('name="private" value="1"', false)
            ->assertSee('Send privately to the project team.')
            ->assertSeeInOrder(['Only the project team reads these.', 'Off the &lt;b&gt;record&lt;/b&gt;', 'From Jordan R, November 14, 2026. Sent privately'], false);
    }

    public function test_answering_privately_sends_the_flag_and_says_where_it_went(): void
    {
        $this->api([self::API . '/comments' => ['ok' => true, 'comment' => ['id' => 5, 'private' => true], 'href' => self::SITE . '/questions']]);
        $this->as('Jordan')->post('/sites/digital-services/comments', ['target_kind' => 'question', 'target_id' => 'government-evidence',
                'body' => 'Only for you.', 'private' => '1', 'return' => self::SITE . '/questions/1'])
            ->assertSessionHas('site_comment_ok', 'Thanks. Your answer went privately to the project team: only its managers read it.');
        $this->as('Jordan')->post('/sites/digital-services/comments', ['target_kind' => 'document', 'target_id' => 'brief',
                'body' => 'A comment.', 'private' => '1', 'return' => self::SITE]);
        $bodies = collect($this->recorded())->where('uri', self::API . '/comments')->pluck('body')->values();
        $this->assertTrue($bodies[0]['private']);
        $this->assertArrayNotHasKey('private', $bodies[1], 'a comment on a document is never sent as private');
    }

    // ── the account page: the sign-in links still working, each with a Revoke (§8) ──

    public function test_the_account_page_lists_the_working_sign_in_links_and_revokes_one(): void
    {
        $this->api(['/project-sites/_my/sign-in-links' => ['links' => [
                        ['id' => 31, 'project' => 'digital-services', 'number' => 4, 'site' => 'Digital <b>Services</b>',
                         'sent_at' => '2026-11-10T12:00:00Z', 'expires_at' => '2026-11-24T12:00:00Z']]],
                    '/project-sites/_my/sign-in-links/31/revoke' => ['ok' => true],
                    '/project-sites/_my/sign-in-links/32/revoke' => ['__status' => 404, '__body' => ['detail' => 'gone']]]);
        $this->as('Jordan')->get('/my/account')->assertOk()
            ->assertSee('Sign-in links in your email')
            ->assertSee('href="/sites/digital-services/questions/4">Q4 on Digital &lt;b&gt;Services&lt;/b&gt;</a>', false)
            ->assertSee('until November 24, 2026')
            ->assertSee(route('identity.answer-link.revoke', ['id' => 31]), false);
        $this->as('Jordan')->post('/my/account/sign-in-links/31/revoke')
            ->assertRedirect(route('identity.account') . '#sign-in-links')->assertSessionHas('account_ok');
        $this->as('Jordan')->post('/my/account/sign-in-links/32/revoke')->assertSessionHas('account_error', 'That link had already stopped working.');
        $calls = collect($this->recorded())->pluck('uri')->all();
        $this->assertContains('/project-sites/_my/sign-in-links/31/revoke', $calls);
        // signed out: nothing is asked of the api
        $this->flushSession();
        $this->post('/my/account/sign-in-links/31/revoke')->assertRedirect();
        $this->assertSame(1, collect($this->recorded())->where('uri', '/project-sites/_my/sign-in-links/31/revoke')->count());
    }

    public function test_with_no_working_links_the_account_page_shows_no_section_and_says_so_when_it_cannot_tell(): void
    {
        $this->api(['/project-sites/_my/sign-in-links' => ['links' => []]]);
        $this->as('Jordan')->get('/my/account')->assertOk()->assertDontSee('Sign-in links in your email');
        $this->flushSession();
        $this->api(['/project-sites/_my/sign-in-links' => ['__status' => 500, '__body' => ['detail' => 'down']]]);
        $this->as('Jordan')->get('/my/account')->assertOk()->assertSee('We could not check your sign-in links just now.');
    }

    // ── the email's own pages (no sign-in) ──────────────────────────────────

    public function test_the_not_me_page_records_nothing_on_get_and_each_choice_posts(): void
    {
        $this->api(['/project-sites/_recommendations/link' => ['project' => 'digital-services', 'number' => 1, 'state' => 'sent',
                        'public' => true, 'site' => 'Digital Services', 'email' => 'jordan@example.org'],
                    '/project-sites/_recommendations/decline' => ['ok' => true],
                    '/project-sites/_recommendations/optout' => ['ok' => true],
                    '/project-sites/_recommendations/pass-on' => ['ok' => true, 'message' => "Thanks. We'll email them, unless they have asked us not to."]]);
        $this->get('/r/' . self::TOKEN)->assertOk()
            ->assertSee('Not the right person for Q1?')->assertSee('Pass it on')->assertSee('/reminders/stop', false)
            ->assertDontSee('googletagmanager.com', false)->assertSee('<meta name="referrer" content="no-referrer">', false)  // review 2026-11-20 M1
            ;
        $this->assertSame(['/project-sites/_recommendations/link'], array_column($this->recorded(), 'uri'), 'a GET only reads');
        $this->post('/r/' . self::TOKEN . '/decline')->assertOk()->assertSee("We won't send you Q1 again");
        $this->post('/r/' . self::TOKEN . '/pass-on', ['email' => 'pat@example.org', 'note' => 'Pat knows'])
            ->assertOk()->assertSee("We'll email them");
        $uris = array_column($this->recorded(), 'uri');
        $this->assertContains('/project-sites/_recommendations/decline', $uris);
        $pass = collect($this->recorded())->firstWhere('uri', '/project-sites/_recommendations/pass-on');
        $this->assertSame(['token' => self::TOKEN, 'email' => 'pat@example.org', 'name' => '', 'note' => 'Pat knows'], $pass['body']);
    }

    public function test_a_mail_clients_one_click_stop_needs_no_session_or_csrf_token(): void
    {
        $this->api(['/project-sites/_recommendations/link' => ['project' => 'digital-services', 'number' => 1, 'public' => true, 'email' => null],
                    '/project-sites/_recommendations/optout' => ['ok' => true]]);
        $this->withMiddleware()->call('POST', '/r/' . self::TOKEN . '/stop', ['List-Unsubscribe' => 'One-Click'])->assertOk()
            ->assertSee("will not email you anyone's suggestions again");
        $this->assertSame(['token' => self::TOKEN], collect($this->recorded())->firstWhere('uri', '/project-sites/_recommendations/optout')['body']);
    }

    public function test_a_link_we_did_not_send_says_so(): void
    {
        $this->api(['/project-sites/_recommendations/link' => ['__status' => 404, '__body' => ['detail' => 'no']]]);
        $this->get('/r/' . self::TOKEN)->assertStatus(410);
        $this->get('/r/short')->assertNotFound();
    }

    // ── the sender ──────────────────────────────────────────────────────────

    public function test_the_sender_invites_an_address_with_no_account_to_land_on_the_question(): void
    {
        Mail::fake();
        $this->api(['/project-sites/_recommendations/due' => ['people' => [['email' => 'Jordan@Example.org', 'items' => [self::ITEM]]]],
                    '/project-sites/_recommendations/sent' => ['marked' => 1]]);
        $this->artisan('recommendations:send')->assertSuccessful();
        Mail::assertSent(RecommendationMail::class, function (RecommendationMail $m) {
            $this->assertTrue($m->hasTo('jordan@example.org'));
            $this->assertSame('Sam Ortiz thinks you could answer a question on Digital Services', $m->envelope()->subject);
            $this->assertStringStartsWith(config('app.url') . '/invite/', $m->items[0]['link']);
            $this->assertFalse($m->items[0]['signed_up']);
            return true;
        });
        $inv = DB::connection('accounts')->table('invitation')->where('email', 'jordan@example.org')->first();
        $this->assertSame('digital-services', $inv->project);
        $this->assertSame(self::SITE . '/questions/1', json_decode($inv->project_context, true)['landing']);
        $sent = collect($this->recorded())->firstWhere('uri', '/project-sites/_recommendations/sent');
        $this->assertSame(['ids' => [7], 'ok' => true, 'invitation_id' => (int) $inv->id], $sent['body']);
        // their first sign-in lands on the question itself
        // a real person: applied_person_id is a foreign key (Postgres enforces it; sqlite did not)
        $pid = DB::connection('accounts')->table('person')->insertGetId(['email' => 'jordan@example.org', 'display_name' => 'Jordan', 'created_at' => now()]);
        $person = (object) ['id' => $pid, 'email' => 'jordan@example.org'];
        $this->assertSame(self::SITE . '/questions/1', app(Invitations::class)->landingOnSignIn($person));
    }

    /**
     * R1: someone suggested to answer ONE question signs up on "Answer a question on Databook", not
     * as a volunteer. The Authentik invitation names that flow and the link opens it; an open
     * invitation made earlier for the volunteer sign-up is left alone, its emailed link still working
     * (review 2026-11-20 L2: it used to be given the new token), and never reused.
     */
    public function test_a_suggestion_signs_up_on_the_answer_flow_and_leaves_a_volunteer_invitation_working(): void
    {
        $answer = 'https://accounts.test/if/flow/databook-answer-enrollment/';
        config(['identity.answer_signup_url' => $answer]);
        Http::swap(new \Illuminate\Http\Client\Factory());
        Http::fake(function ($request) {
            if (str_contains($request->url(), '/flows/instances/'))
                return Http::response(['results' => [['pk' => 'pk-of-' . $request->data()['slug']]]]);
            if ($request->method() === 'POST')
                return Http::response(['pk' => '00000000-0000-4000-8000-00000000000' . ($request->data()['flow'] === 'pk-of-databook-answer-enrollment' ? '2' : '9')], 201);
            return Http::response(null, 204);
        });
        Mail::fake();
        DB::connection('accounts')->table('invitation')->insert(['email' => 'jordan@example.org', 'token_hash' => str_repeat('0', 64),
            'created_at' => now(), 'sent_at' => now(), 'ak_invitation' => '00000000-0000-4000-8000-000000000001']);
        $this->api(['/project-sites/_recommendations/due' => ['people' => [['email' => 'jordan@example.org', 'items' => [self::ITEM]]]],
                    '/project-sites/_recommendations/sent' => ['marked' => 1]]);
        $this->artisan('recommendations:send')->assertSuccessful();

        $sent = Http::recorded()->map(fn ($p) => [$p[0]->method(), parse_url($p[0]->url(), PHP_URL_PATH), $p[0]->data()['flow'] ?? null])->all();
        $this->assertNotContains(['DELETE', '/api/v3/stages/invitation/invitations/00000000-0000-4000-8000-000000000001/', null], $sent);
        $this->assertContains(['POST', '/api/v3/stages/invitation/invitations/', 'pk-of-databook-answer-enrollment'], $sent);
        $this->assertNotContains(['POST', '/api/v3/stages/invitation/invitations/', 'pk-of-databook-enrollment'], $sent);
        $volunteer = DB::connection('accounts')->table('invitation')->orderBy('id')->first();
        $this->assertSame(str_repeat('0', 64), $volunteer->token_hash, 'the volunteer invitation keeps its link');
        $this->assertSame('00000000-0000-4000-8000-000000000001', $volunteer->ak_invitation);
        $this->assertSame(2, DB::connection('accounts')->table('invitation')->count(), 'the suggestion is its own invitation');

        $link = null;
        Mail::assertSent(RecommendationMail::class, function (RecommendationMail $m) use (&$link) {
            $link = $m->items[0]['link'];
            return true;
        });
        $token = basename((string) $link);
        $this->withoutMiddleware(\App\Http\Middleware\VerifyCsrfToken::class)->post("/invite/$token")
            ->assertRedirect($answer . '?itoken=00000000-0000-4000-8000-000000000002');
    }

    public function test_the_sender_signs_an_account_holder_in_to_the_question_and_reports_a_failure(): void
    {
        $this->withSignIn(DB::connection('accounts')->table('person')->insertGetId(['email' => 'jordan@example.org', 'display_name' => 'Jordan', 'created_at' => now()]));
        Mail::fake();
        $this->api(['/project-sites/_recommendations/due' => ['people' => [['email' => 'jordan@example.org', 'items' => [self::ITEM]]]],
                    '/project-sites/_recommendations/sent' => ['marked' => 1]]);
        $this->artisan('recommendations:send')->assertSuccessful();
        Mail::assertSent(RecommendationMail::class, fn (RecommendationMail $m) => $m->items[0]['signed_up'] === true
            && str_contains($m->items[0]['link'], 'return=' . urlencode(self::SITE . '/questions/1')));
        $this->assertSame(0, DB::connection('accounts')->table('invitation')->count(), 'an account gets no invitation');

        Mail::shouldReceive('to')->andThrow(new \RuntimeException('resend said no'));
        $this->api(['/project-sites/_recommendations/due' => ['people' => [['email' => 'kim@example.org', 'items' => [self::ITEM]]]],
                    '/project-sites/_recommendations/sent' => ['marked' => 1]]);
        $this->artisan('recommendations:send')->assertFailed();
        $sent = collect($this->recorded())->firstWhere('uri', '/project-sites/_recommendations/sent');
        $this->assertFalse($sent['body']['ok'], 'a failed send is reported, and tried again by the api');
    }

    /**
     * Review 2026-11-20 M8: a suggestion sent but not recorded (the api refused /sent every try) is
     * recorded by the next run before it asks who is due, so it is never emailed again every five minutes.
     */
    public function test_a_send_the_api_did_not_record_is_recorded_first_by_the_next_run_and_never_resent(): void
    {
        \Illuminate\Support\Sleep::fake();
        Mail::fake();
        $due = ['/project-sites/_recommendations/due' => ['people' => [['email' => 'jordan@example.org', 'items' => [self::ITEM]]]]];
        $this->api($due + ['/project-sites/_recommendations/sent' => ['__status' => 503, '__body' => ['detail' => 'restarting']]]);
        $this->artisan('recommendations:send')->assertFailed();
        Mail::assertSentCount(1);

        Mail::fake();
        $this->api($due + ['/project-sites/_recommendations/sent' => ['__status' => 503, '__body' => ['detail' => 'restarting']]]);
        $this->artisan('recommendations:send')->assertFailed();
        Mail::assertNothingSent();

        Mail::fake();
        $this->api(['/project-sites/_recommendations/due' => ['people' => []], '/project-sites/_recommendations/sent' => ['marked' => 1]]);
        $this->artisan('recommendations:send')->assertSuccessful();
        $calls = $this->recorded();
        $this->assertSame('/project-sites/_recommendations/sent', $calls[0]['uri']);
        $this->assertSame([7], $calls[0]['body']['ids']);
        $this->assertTrue($calls[0]['body']['ok']);
        $this->assertSame('/project-sites/_recommendations/due', $calls[1]['uri']);
        Mail::assertNothingSent();
    }

    public function test_a_dry_run_sends_and_records_nothing(): void
    {
        Mail::fake();
        $this->api(['/project-sites/_recommendations/due' => ['people' => [['email' => 'jordan@example.org', 'items' => [self::ITEM]]]]]);
        $this->artisan('recommendations:send', ['--dry-run' => true])->assertSuccessful();
        Mail::assertNothingSent();
        $this->assertNotContains('/project-sites/_recommendations/sent', array_column($this->recorded(), 'uri'));
    }

    // ── My Questions (/my/questions; owner, 2026-11-16) ─────────────────────

    public function test_my_questions_lists_every_question_sent_with_who_their_words_and_where_it_stands(): void
    {
        $this->api(['/project-sites/_my/suggested-questions' => ['questions' => [
            ['project' => 'digital-services', 'number' => 3, 'site' => 'Digital Services', 'html' => '<p>Which tools?</p>', 'for' => [],
             'resolution' => null, 'moves' => [['ref' => 'T9', 'title' => 'List <i>the</i> tools', 'status_label' => 'Open']], 'answers' => 0,
             'sent_at' => '2026-11-15T22:43:00Z', 'status' => 'open',
             'referrers' => [['by' => 'Sam Ortiz', 'note' => 'You <b>know</b> this', 'passed_on' => false], ['by' => null, 'note' => null, 'passed_on' => false]]],
            ['project' => 'digital-services', 'number' => 1, 'site' => 'Digital Services', 'html' => '<p>What is the least evidence?</p>',
             'for' => ['DCAS staff'], 'resolution' => 'Two deployments.', 'moves' => [], 'answers' => 2, 'sent_at' => '2026-11-01T10:00:00Z',
             'status' => 'answered', 'referrers' => [['by' => 'Someone we asked', 'note' => null, 'passed_on' => true]]],
        ]]]);
        $this->as('Jordan')->get('/my/questions')->assertRedirect(route('my.tasks', ['show' => 'referred']))->assertStatus(301);
        $this->as('Jordan')->get('/my/tasks?show=referred')->assertOk()
            ->assertSee('aria-current="page">Tasks</a>', false)
            ->assertSeeInOrder(['Q3', 'Digital Services', 'Waiting for your answer', 'Sam Ortiz', 'referred you', 'November 15, 2026',
                                'You &lt;b&gt;know&lt;/b&gt; this', 'A Databook user', 'Which tools?', 'Your answer helps decide:',
                                'T9 · List &lt;i&gt;the&lt;/i&gt; tools', 'Answer this question', '0 answers so far',
                                'Q1', 'Resolved', 'Someone we asked', 'passed it on to you', 'Directed at: DCAS staff',
                                'Resolved:</strong> Two deployments.', 'See the question', '2 answers so far'], false)
            ->assertSee(self::SITE . '/questions/3', false);
        $this->assertContains('/project-sites/_my/suggested-questions', array_column($this->recorded(), 'uri'));
    }

    public function test_tasks_lists_what_waits_on_the_person_through_each_sources_own_read(): void
    {
        // docs/TASKS-PLAN.md §3: a referred question still open, a site task assigned to them; an answered
        // question is not waiting; "Open to anyone" holds no assigned row.
        $this->api(['/project-sites/_my/suggested-questions' => ['questions' => [
                        ['project' => 'digital-services', 'number' => 3, 'site' => 'Digital Services', 'status' => 'open', 'resolution' => null,
                         'html' => '<p>Which <b>tools</b> does the City run?</p>', 'answers' => 1, 'sent_at' => now()->subDays(2)->toIso8601String(),
                         'referrers' => [['by' => 'Sam Ortiz', 'note' => null, 'passed_on' => false]]],
                        ['project' => 'digital-services', 'number' => 1, 'site' => 'Digital Services', 'status' => 'answered', 'resolution' => null]]],
                    '/project-sites/_tasks/mine' => ['projects' => ['digital-services' => ['count' => 2, 'tasks' => [
                        ['number' => 5, 'ref' => 'T5', 'title' => 'List <b>the</b> tools', 'status' => 'open', 'status_label' => 'Open'],
                        ['number' => 6, 'ref' => 'T6', 'title' => 'Check the licences', 'status' => 'in_progress', 'status_label' => 'In Progress',
                         'updated_at' => now()->subDay()->toIso8601String()]]]]],
                    // Done (owner, 2026-12-04): their site tasks closed as done in the last 30 days, through the api's own read.
                    '/project-sites/_tasks/closed' => ['projects' => ['digital-services' => ['count' => 1, 'tasks' => [
                        ['number' => 4, 'ref' => 'T4', 'title' => 'Name the vendors', 'status' => 'done', 'status_label' => 'Done',
                         'closed_at' => now()->subDays(3)->toIso8601String()]]]]],
                    '/project-sites/_my/waiting-suggestions' => ['projects' => []],
                    '/project-sites/_my/referrals' => ['referrals' => []]]);
        $html = $this->as('Jordan')->get('/my/tasks')->assertOk()->assertSee('aria-current="page">Tasks<span class="db-wsrow-count" title="Tasks waiting on you">2<', false)
            // Board 2 (design review M10): the rail (Show with its counts, Kinds, Your projects) beside cards, each the
            // question's own text with who referred it, when, and its answers; the dated one first (waiting longest).
            ->assertSeeInOrder(['aria-label="Your tasks"', 'Waiting on you<span class="db-tasks-rail-n">2</span>', 'In progress<span class="db-tasks-rail-n">1</span>',
                                'Done<span class="db-tasks-rail-n">2</span>', 'Kinds', 'Questions<span class="db-tasks-rail-n">1</span>',
                                'Site tasks<span class="db-tasks-rail-n">1</span>', 'Your projects', 'Find more projects',
                                'Answer a question · Q3 · Digital Services', 'Which tools does the City run?',
                                'Referred to you by Sam Ortiz, who thought you&#039;d know · asked 2 days ago · 1 answer so far',
                                'Task · T5 · Digital Services', 'List &lt;b&gt;the&lt;/b&gt; tools', 'Assigned to you · Open'], false)
            // On a phone, Show is one select with every list's count (re-review N9: seven tabs ran ~974px at 375).
            ->assertSee('<option value="waiting" selected>Waiting on you (2)</option>', false)
            ->assertSee('<option value="done" >Done (2)</option>', false)
            ->assertSee(self::SITE . '/questions/3', false)->assertSee(self::SITE . '/tasks/5', false)->getContent();
        $this->assertStringNotContainsString(self::SITE . '/questions/1"', $html, 'answered: not waiting');
        $this->assertStringNotContainsString('Check the licences', $html, 'in progress: its own list');
        $open = $this->as('Jordan')->get('/my/tasks?show=open')->assertOk()->getContent();
        $this->assertStringNotContainsString('T5 · ', $open);
        $this->assertStringNotContainsString('Referred to you', $open);
        // In progress: a site task being worked; Done: a referred question they answered.
        $this->as('Jordan')->get('/my/tasks?show=progress')->assertOk()
            ->assertSeeInOrder(['Task · T6 · Digital Services', 'Check the licences', 'Assigned to you · In Progress · updated 1 day ago'], false)
            ->assertDontSee('List &lt;b&gt;the&lt;/b&gt; tools', false);
        $this->as('Jordan')->get('/my/tasks?show=done')->assertOk()
            ->assertSee('Answer a question · Q1', false)->assertSeeInOrder(['You answered · 0 answers', 'See it'], false)
            ->assertSeeInOrder(['Task · T4 · Digital Services', 'Name the vendors', 'Assigned to you · done 3 days ago', 'See it'], false)
            ->assertSee(self::SITE . '/tasks/4', false)
            ->assertSee('and your site tasks closed as done in the last 30 days.');
        $this->assertContains('/project-sites/_tasks/closed?days=30', array_column($this->recorded(), 'uri'));
        // The Workspace row's Tasks count is what this page lists under Waiting on you (TasksCount; design review m1).
        $this->as('Jordan')->get('/my/tasks')->assertOk()
            ->assertSee('Tasks<span class="db-wsrow-count" title="Tasks waiting on you">2<span class="visually-hidden"> waiting on you</span></span>', false);
        // Kinds: only questions. Sorts: waiting longest, newest, by project; an undated row (a count) keeps its place last.
        $this->as('Jordan')->get('/my/tasks?kind=question')->assertOk()
            ->assertSee('Which tools does the City run?')->assertDontSee('List &lt;b&gt;the&lt;/b&gt; tools', false);
        $this->as('Jordan')->get('/my/tasks?sort=project')->assertOk()->assertSee('<option value="project" selected>By project</option>', false);
        $rows = [['label' => 'u', 'site' => 'B', 'date' => null], ['label' => 'old', 'site' => 'C', 'date' => '2026-11-01T00:00:00Z'],
                 ['label' => 'new', 'site' => 'A', 'date' => '2026-11-20T00:00:00Z']];
        $order = fn ($sort) => array_column(\App\Http\Controllers\MyTasks::sorted($rows, $sort), 'label');
        $this->assertSame(['old', 'new', 'u'], $order('waiting'));
        $this->assertSame(['new', 'old', 'u'], $order('newest'));
        $this->assertSame(['new', 'u', 'old'], $order('project'));
        // Re-review N9: the api's words for an unnamed referrer are never printed as a name, and a cut question ends in "…".
        $line = fn (array $r) => \App\Http\Controllers\MyTasks::referredLine(['referrers' => [$r], 'answers' => 0]);
        $this->assertSame("Referred to you by someone on the project, who thought you'd know · 0 answers so far", $line(['by' => 'a Databook User']));
        $this->assertSame("Passed on to you by someone the project asked, who thought you'd know · 0 answers so far",
                          $line(['by' => 'Someone we asked', 'passed_on' => true]));
        $this->assertSame("Passed on to you by Ana, who thought you'd know · 0 answers so far", $line(['by' => 'Ana', 'passed_on' => true]));
        foreach (\App\Http\Controllers\MyTasks::UNNAMED as $u)
            $this->assertStringNotContainsString($u, $line(['by' => $u]));
        $cut = \App\Http\Controllers\MyTasks::questionText(['html' => '<p>' . str_repeat('word ', 60) . '</p>']);
        $this->assertStringEndsWith('…', $cut);
        $this->assertStringNotContainsString('...', $cut);
        $this->as('Jordan')->get('/my/projects')->assertStatus(301)->assertRedirect(route('my.tasks'));
    }

    public function test_tasks_shows_a_projects_waiting_suggestions_from_the_apis_own_read(): void
    {
        // Owner, 2026-12-03: a project's Managers see its suggestions waiting for an OK or held; the api answers only
        // for the projects the person manages, so the page lists what it is given.
        $this->api(['/project-sites/_my/suggested-questions' => ['questions' => []], '/project-sites/_my/referrals' => ['referrals' => []],
                    '/project-sites/_tasks/mine' => ['projects' => []],
                    '/project-sites/_my/waiting-suggestions' => ['projects' => ['digital-services' => ['queued' => 2, 'held' => 1],
                                                                                'quiet' => ['queued' => 0, 'held' => 0]]]]);
        $html = $this->as('Jordan')->get('/my/tasks')->assertOk()
            ->assertSeeInOrder(['Suggestions', '2 suggestions need your OK · 1 suggestion held', 'You manage this project', 'Review'], false)
            ->assertSee('/my/projects/digital-services/site/questions#suggestions', false)->getContent();
        $this->assertStringNotContainsString('0 suggestion', $html, 'a project with none waiting has no row');
        $this->assertContains('/project-sites/_my/waiting-suggestions', array_column($this->recorded(), 'uri'));
    }

    public function test_an_email_with_several_questions_invites_no_reply_and_leads_to_my_questions(): void
    {
        $one = self::ITEM + ['link' => 'https://databook.nyc/a/one', 'signed_up' => true, 'not_me_url' => 'https://databook.nyc/r/one',
                             'reply_address' => 'q1.aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa@reply.databook.nyc', 'list_link' => 'https://databook.nyc/a/one?to=questions'];
        $two = array_replace_recursive($one, ['by' => 'Val Volunteer', 'note' => 'Also <b>you</b>', 'link' => 'https://databook.nyc/a/two',
                                              'not_me_url' => 'https://databook.nyc/r/two', 'question' => ['number' => 3, 'html' => '<p>Which tools?</p>']]);
        $m = new RecommendationMail([$one, $two], 'x', null);
        $this->assertSame([], $m->envelope()->replyTo, 'several questions: no Reply-To');
        $html = $m->render();
        $this->assertSame(1, preg_match('~asked to help answer 2 questions.*Sam Ortiz.*What is the least evidence\?.*href="https://databook.nyc/a/one".*Answer this one'
            . '.*Val Volunteer.*Which tools\?.*Also &lt;b&gt;you&lt;/b&gt;.*href="https://databook.nyc/a/two".*Answer this one.*href="https://databook.nyc/r/two".*Not for me'
            . '.*href="https://databook.nyc/a/one\?to=questions".*See all your questions.*My Questions page~s', $html));
        foreach (['reply to this email', 'reply.databook.nyc', 'Not the right person?'] as $gone)
            $this->assertStringNotContainsStringIgnoringCase($gone, $html);
        $this->assertStringNotContainsStringIgnoringCase('reply', $m->render() . (string) $m->textView);
        $single = new RecommendationMail([$one], 'x', null);
        $this->assertSame('q1.aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa@reply.databook.nyc', $single->envelope()->replyTo[0]->address, 'one question: reply answers it');
        $this->assertStringContainsString('Or simply reply to this email.', $single->render());
        $this->assertStringNotContainsString('See all your questions', $single->render());
    }

    public function test_the_one_click_link_can_land_on_my_questions_and_nowhere_else(): void
    {
        config(['identity.enabled' => true]);
        $this->get('/a/' . str_repeat('a', 32) . '?to=questions')->assertOk()
            ->assertSee('/a/' . str_repeat('a', 32) . '?to=questions', false)->assertSee('Open your questions');
        $this->get('/a/' . str_repeat('a', 32) . '?to=https://evil.example')->assertOk()
            ->assertSee('action="' . url('/a/' . str_repeat('a', 32)) . '" id="answerOpen"', false)->assertSee('Open the question');
    }

    /**
     * Review 2026-11-20 L1: the several-questions email's buttons reach My Questions. Every hop takes
     * a PATH on this site (the sign-in's return, /a/continue, the invitation's first landing), and
     * an absolute route('my.questions') was dropped by each, landing the reader elsewhere.
     */
    public function test_an_email_with_several_questions_lands_on_my_questions_through_every_hop(): void
    {
        Mail::fake();
        $two = array_replace_recursive(self::ITEM, ['id' => 8, 'question' => ['number' => 3]]);
        $this->api(['/project-sites/_recommendations/due' => ['people' => [['email' => 'jordan@example.org', 'items' => [self::ITEM, $two]]]],
                    '/project-sites/_recommendations/sent' => ['marked' => 2]]);
        $this->artisan('recommendations:send')->assertSuccessful();
        $inv = DB::connection('accounts')->table('invitation')->where('email', 'jordan@example.org')->sole();
        $this->assertSame('/my/questions', json_decode($inv->project_context, true)['landing']);
        $pid = DB::connection('accounts')->table('person')->insertGetId(['email' => 'jordan@example.org', 'display_name' => 'Jordan', 'created_at' => now()]);
        $this->assertSame('/my/questions', app(Invitations::class)->landingOnSignIn((object) ['id' => $pid, 'email' => 'jordan@example.org']),
            'their first sign-in lands on My Questions');

        // The one-click link's last hop (/a/continue) keeps My Questions, and only a site path besides.
        $this->withSession(['answer_link_return' => '/my/questions'])->get('/a/continue')
            ->assertRedirect(route('identity.signin', ['return' => '/my/questions']));
        $this->withSession(['answer_link_return' => 'https://evil.example/my/questions'])->get('/a/continue')
            ->assertRedirect(route('identity.signin'));
    }

    public function test_an_admin_with_several_questions_signs_in_back_to_my_questions_as_a_path(): void
    {
        Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_10_02_100000_create_role_signin.php', '--force' => true]);
        Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_11_06_000000_only_admins_sign_in_strongly.php', '--force' => true]);
        $db = DB::connection('accounts');
        $boss = $db->table('person')->insertGetId(['email' => 'boss@example.org', 'display_name' => 'Boss', 'created_at' => now()]);
        $this->withSignIn($boss);
        $db->table('grants')->insert(['person_id' => $boss, 'role' => 'admin', 'granted_at' => now()]);
        Mail::fake();
        $two = array_replace_recursive(self::ITEM, ['id' => 8, 'question' => ['number' => 3]]);
        $this->api(['/project-sites/_recommendations/due' => ['people' => [['email' => 'boss@example.org', 'items' => [self::ITEM, $two]]]],
                    '/project-sites/_recommendations/sent' => ['marked' => 2]]);
        $this->artisan('recommendations:send')->assertSuccessful();
        Mail::assertSent(RecommendationMail::class, fn (RecommendationMail $m) =>
            $m->items[0]['list_link'] === route('identity.signin', ['return' => '/my/questions']));
    }

    /**
     * Review 2026-11-20 L2: a new suggestion is its own invitation. It never gives a new token to an
     * open invitation to the address, so an earlier email's link keeps working and another project's
     * "invited" state stays; linkFor re-uses only an invitation it made itself.
     */
    public function test_a_new_invitation_link_never_stops_an_earlier_emailed_one(): void
    {
        Mail::fake();
        $other = array_replace_recursive(self::ITEM, ['id' => 9, 'project' => 'civil-service-reform', 'question' => ['number' => 4]]);
        $this->api(['/project-sites/_recommendations/due' => ['people' => [['email' => 'jordan@example.org', 'items' => [self::ITEM]],
                                                                           ['email' => 'jordan@example.org', 'items' => [$other]]]],
                    '/project-sites/_recommendations/sent' => ['marked' => 1]]);
        $this->artisan('recommendations:send')->assertSuccessful();
        $links = [];
        Mail::assertSent(RecommendationMail::class, function (RecommendationMail $m) use (&$links) {
            $links[] = basename((string) $m->items[0]['link']);
            return true;
        });
        $inv = app(Invitations::class);
        $this->assertCount(2, $links);
        $this->assertTrue($inv->isOpen($links[0]), "the first email's link still works");
        $this->assertTrue($inv->isOpen($links[1]));
        $this->assertSame(['jordan@example.org' => 'invited'], $inv->statusFor(['jordan@example.org'], 'digital-services'));
        $this->assertSame(['jordan@example.org' => 'invited'], $inv->statusFor(['jordan@example.org'], 'civil-service-reform'));

        // linkFor (a confirmed subscription) never takes another invitation's token...
        $before = DB::connection('accounts')->table('invitation')->orderBy('id')->pluck('token_hash', 'id')->all();
        $this->assertNotNull($inv->linkFor('jordan@example.org'));
        $this->assertSame($before, array_intersect_key(DB::connection('accounts')->table('invitation')->orderBy('id')->pluck('token_hash', 'id')->all(), $before));
        $this->assertSame(3, DB::connection('accounts')->table('invitation')->count());
        // ...and re-uses only its own.
        $this->assertNotNull($inv->linkFor('jordan@example.org'));
        $this->assertSame(3, DB::connection('accounts')->table('invitation')->count());
    }

    public function test_my_questions_lists_the_referrals_you_sent_saying_only_whether_each_was_answered(): void
    {
        $this->api(['/project-sites/_my/suggested-questions' => ['questions' => []],
                    '/project-sites/_my/referrals' => ['referrals' => [
            ['project' => 'digital-services', 'number' => 3, 'site' => 'Digital Services', 'question' => '<p>Which tools?</p>',
             'name' => 'Jordan <b>R</b>', 'email' => 'jordan@example.org', 'note' => null, 'created_at' => '2026-11-14T10:00:00Z',
             'answered' => true, 'answer_id' => 88],
            ['project' => 'digital-services', 'number' => 1, 'site' => 'Digital Services', 'question' => null,
             'name' => null, 'email' => null, 'note' => null, 'created_at' => '2026-07-01T10:00:00Z', 'answered' => false, 'answer_id' => null],
        ]]]);
        // Its own list since the design review (2026-12-03, M10): "Questions you referred", each by its text.
        $this->as('Sam')->get('/my/tasks?show=sent')->assertOk()
            ->assertSeeInOrder(['The people you suggested', 'We don', 'Jordan &lt;b&gt;R&lt;/b&gt;', 'jordan@example.org',
                                self::SITE . '/questions/3#c88', 'Which tools?', 'Q3', 'November 14, 2026', 'Answered',
                                'Address removed after 90 days', 'Q1', 'July 1, 2026', 'Not yet'], false);
        $this->api(['/project-sites/_my/suggested-questions' => ['questions' => []], '/project-sites/_my/referrals' => ['referrals' => []]]);
        $this->as('Sam')->get('/my/tasks?show=sent')->assertOk()->assertSee('suggested anyone yet');
        $this->as('Sam')->get('/my/tasks?show=referred')->assertOk()->assertDontSee('suggested anyone yet');
    }

    public function test_my_questions_says_so_when_there_are_none_or_the_api_fails(): void
    {
        $this->api(['/project-sites/_my/suggested-questions' => ['questions' => []]]);
        $this->as('Jordan')->get('/my/tasks?show=referred')->assertOk()->assertSee('No one has sent you a question yet.');
        $this->api(['/project-sites/_my/suggested-questions' => ['__status' => 500, '__body' => ['detail' => 'x']]]);
        $this->as('Jordan')->get('/my/tasks?show=referred')->assertOk()->assertSee('could not be loaded just now');
        $this->flushSession();
        $this->get('/my/tasks?show=referred')->assertRedirect();      // signed out: the sign-in gate
    }

    // ── the email ───────────────────────────────────────────────────────────

    public function test_the_email_names_who_quotes_them_escaped_and_offers_a_way_out(): void
    {
        $item = self::ITEM + ['link' => 'https://databook.nyc/invite/abc', 'signed_up' => false, 'not_me_url' => 'https://databook.nyc/r/' . self::TOKEN];
        $m = new RecommendationMail([$item], 'https://databook.nyc/r/' . self::TOKEN . '/stop', 'https://databook.nyc/sites/x/reminders/stop?e=j&s=1');
        $html = $m->render();
        // the wording and order the owner set (2026-11-16)
        $this->assertSame(1, preg_match('~Sam Ortiz referred you to help answer this question on Databook&#039;s Digital Services project:'
            . '.*For DCAS staff.*What is the least evidence\?.*Their note to you:.*You ran &lt;b&gt;this&lt;/b&gt; at DCAS'
            . '.*Your answer helps decide:.*T18 · Add &lt;i&gt;monthly&lt;/i&gt; figures.*\(Open\).*Answer on our website'
            . '.*No password needed\..*Not the right person\?.*Tell us someone else we should ask'
            . '.*Control if and how Databook contacts you.*Stop emails about Digital Services.*nonprofit project of <a href="https://sarapis.org"~s', $html));
        $this->assertStringNotContainsString('2 people have answered', $html);
        $this->assertStringNotContainsString('Every question you', $html, 'no account yet: no link to a page they cannot open');
        $signed = (new RecommendationMail([array_merge($item, ['signed_up' => true])], 'x', null))->render();
        $this->assertStringContainsString('href="' . e(route('my.tasks', ['show' => 'referred'])) . '"', $signed);
        $this->assertStringNotContainsString('sam@', $html, "the recommender's address is never in it");
        $this->assertSame('<https://databook.nyc/r/' . self::TOKEN . '/stop>', $m->headers()->text['List-Unsubscribe']);
        $this->assertSame([], $m->envelope()->replyTo, 'no Reply-To: never the recommender (C5)');
        $two = new RecommendationMail([$item, array_replace_recursive($item, ['by' => 'Val Volunteer', 'question' => ['number' => 3]])], 'x', null);
        $this->assertSame('2 people referred you to 2 questions on Databook', $two->envelope()->subject);
        $anon = new RecommendationMail([array_merge($item, ['by' => 'a Databook User'])], 'x', null);
        $this->assertSame('A Databook user thinks you could answer a question on Digital Services', $anon->envelope()->subject);
        $this->assertStringContainsString('A Databook user referred you to help answer', $anon->render());
        $passed = new RecommendationMail([array_merge($item, ['by' => '', 'passed_on' => true])], 'x', null);
        $this->assertStringContainsString('Someone we asked passed you this question from Databook&#039;s Digital Services project:', $passed->render());
    }

    public function test_an_account_holder_gets_the_one_click_link_and_an_admin_their_passkey(): void
    {
        Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_10_02_100000_create_role_signin.php', '--force' => true]);
        Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_11_06_000000_only_admins_sign_in_strongly.php', '--force' => true]);
        $db = DB::connection('accounts');
        $this->withSignIn($db->table('person')->insertGetId(['email' => 'jordan@example.org', 'display_name' => 'Jordan', 'created_at' => now()]));
        $boss = $db->table('person')->insertGetId(['email' => 'boss@example.org', 'display_name' => 'Boss', 'created_at' => now()]);
        $this->withSignIn($boss);
        $db->table('grants')->insert(['person_id' => $boss, 'role' => 'admin', 'granted_at' => now()]);
        Mail::fake();
        $item = self::ITEM + ['link_token' => 'lnk_abcdefghijklmnopqrstuvwxyz0123456789'];
        $this->api(['/project-sites/_recommendations/due' => ['people' => [['email' => 'jordan@example.org', 'items' => [$item]],
                                                                           ['email' => 'boss@example.org', 'items' => [$item]]]],
                    '/project-sites/_recommendations/sent' => ['marked' => 1]]);
        $this->artisan('recommendations:send')->assertSuccessful();
        Mail::assertSent(RecommendationMail::class, fn (RecommendationMail $m) => $m->hasTo('jordan@example.org')
            && $m->items[0]['link'] === route('answer.link', ['token' => 'lnk_abcdefghijklmnopqrstuvwxyz0123456789']));
        Mail::assertSent(RecommendationMail::class, fn (RecommendationMail $m) => $m->hasTo('boss@example.org')
            && str_contains($m->items[0]['link'], '/sign-in?return='));
    }

    public function test_a_person_made_for_a_reply_address_still_gets_the_sign_up_not_a_sign_in(): void
    {
        // E1 (QUESTIONS-ANSWER-FLOW-PLAN §10.2): a person with no sign-in yet has no account to sign in to.
        DB::connection('accounts')->table('person')->insert(['email' => 'jordan@example.org', 'display_name' => '', 'created_at' => now()]);
        Mail::fake();
        $this->api(['/project-sites/_recommendations/due' => ['people' => [['email' => 'jordan@example.org',
                        'items' => [self::ITEM + ['link_token' => 'lnk_abcdefghijklmnopqrstuvwxyz0123456789']]]]],
                    '/project-sites/_recommendations/sent' => ['marked' => 1]]);
        $this->artisan('recommendations:send')->assertSuccessful();
        Mail::assertSent(RecommendationMail::class, fn (RecommendationMail $m) => $m->items[0]['signed_up'] === false
            && str_starts_with($m->items[0]['link'], config('app.url') . '/invite/'));
    }
}
