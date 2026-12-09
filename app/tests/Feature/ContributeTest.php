<?php

namespace Tests\Feature;

use App\Http\Middleware\VerifyCsrfToken;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * Volunteer contributions on the Renewal Review dossier (Contribute, the
 * dossier's dialog and annotations, /my/contributions). The api checks every
 * value and grant itself (api/tests/test_annotate.py); these pin what the APP
 * offers, sends and renders.
 */
class ContributeTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const ISS = 'https://accounts.test/';
    private const CID = 'CT1-858-20221111111';

    /** @var resource|null */
    private $server;
    private array $files = [];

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

    /** A stub api answering by path; every request is recorded. */
    private function api(array $routes = [], int $status = 200): void
    {
        $env = ['API_RECORDER_LOG' => $this->tmp('apirec'), 'API_RECORDER_STATUS' => (string) $status];
        if ($routes)
            $env['API_RECORDER_ROUTES'] = $this->tmp('apiroutes', json_encode($routes));
        $port = $this->startStubApi($env);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
        $this->log = $env['API_RECORDER_LOG'];
    }

    private string $log = '';

    private function recorded(): array
    {
        $lines = array_filter(explode("\n", (string) file_get_contents($this->log)));
        return array_map(fn ($l) => json_decode($l, true), array_values($lines));
    }

    private function as(string $name, array $roles): self
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => $name, 'created_at' => now()]);
        foreach ($roles as $r)
            $db->table('grants')->insert(['person_id' => $id, 'role' => $r, 'granted_at' => now()]);
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-of-$name",
            'access_expires_at' => time() + 3600]]);
    }

    /** The review page's three calls: the queue, the annotations, the form. */
    private function pageApi(array $annotations = []): void
    {
        $this->api([
            '/oce/digital-reform/all' => [
                'stats' => ['total' => 1], 'composition' => [],
                'expiring' => ['contracts' => [[
                    'contract_id' => self::CID, 'ctr_id' => '101', 'vendor_name' => 'ACME WEB',
                    'agency' => 'DoITT', 'contract_title' => 'Website hosting',
                    'start_date' => '01/01/2022', 'end_date' => '12/31/2026', 'days_to_expiry' => 90,
                    'award_amount' => 1000000, 'current_amount' => 1200000,
                    'function_category' => 'Office productivity', 'build_vs_buy' => 'high',
                    'ai_rationale' => 'commodity hosting', 'flags' => [], 'notices' => [],
                    'successor' => null,
                ]], 'total' => 1, 'total_pages' => 1, 'page' => 1],
            ],
            '/annotate/contracts' => ['contracts' => $annotations],
            '/annotate/fields' => ['categories' => ['Website/CMS', 'GIS/mapping'],
                'not_digital' => 'not-digital', 'opinions' => ['agree', 'disagree', 'unsure'], 'min_raters' => 3],
        ]);
    }

    // ── who is offered what ─────────────────────────────────────────────────

    public function test_identity_off_nothing_exists_and_the_old_dialog_is_gone(): void
    {
        // The Renewal review queue's "Is this right?" dialog went with its page (Opportunities
        // plan step 6): contributions go through an entry's "Add to this entry"
        // (OpportunityAddTest). /contribute no longer exists, signed in or not.
        config(['identity.enabled' => false]);
        $this->pageApi();
        // Every signed-in person's page since 2026-10-30 (workspace:person): with identity off
        // it is refused like /my/projects.
        $this->get('/my/contributions')->assertForbidden();
        $this->withoutMiddleware(VerifyCsrfToken::class)->post('/contribute', ['contract_id' => self::CID])->assertNotFound();
        config(['identity.enabled' => true]);
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $this->as('Vol', ['volunteer'])->post('/contribute', ['contract_id' => self::CID, 'field' => 'note'])->assertNotFound();
        $this->assertEmpty(array_filter(array_column($this->recorded(), 'uri'), fn ($u) => str_starts_with($u, '/annotate')));
    }

    public function test_the_contributor_is_told_whether_it_published_or_waits(): void
    {
        // Owner, 2026-10-08: a trusted volunteer's correction publishes at once; the one
        // sentence every contribution form uses says which (Contribute::sentMessage).
        $trusted = \App\Http\Controllers\Contribute::sentMessage(['submission' => ['trusted' => true]], 'x');
        $this->assertStringContainsString('Published (trusted)', $trusted);
        $this->assertStringNotContainsString('Waiting for a reviewer', $trusted);
        $waits = \App\Http\Controllers\Contribute::sentMessage(['submission' => ['trusted' => false]], 'x');
        $this->assertStringContainsString('Waiting for a reviewer', $waits);
        $this->assertStringNotContainsString('Published', $waits);
    }

    public function test_the_public_contracts_page_links_the_queue_only_for_someone_signed_in(): void
    {
        $this->pageApi();
        $out = $this->get('/sites/digital-services/contracts');
        $this->assertSame(200, $out->getStatusCode());
        $out->assertDontSee('/review/renewals', false)->assertDontSee('Open the Renewal Review Queue', false);
        $in = $this->as('Reader', [])->get('/sites/digital-services/contracts');
        $this->assertSame(200, $in->getStatusCode());
        $in->assertSee('href="' . route('review.renewals') . '"', false)->assertSee('Open the Renewal Review Queue', false);
    }

    public function test_the_old_public_addresses_move_to_the_workspace_with_their_filters(): void
    {
        // The api refuses every call here; the site's restricted-route list is known (empty),
        // or SiteArtifact fails closed with a 503 (review 2026-11-14 L3).
        Cache::put('site_restricted:digital-services', [], 3600);
        // Since Opportunities step 6 the queue is the Workspace's Opportunities task: each old
        // address 301s straight there with the filters the new queue has (WorkspaceMoves);
        // the sign-in that follows keeps them, so the reader lands on the filtered queue.
        $this->get('/review/renewals?expiring_agency=DoITT&expiring_page=2')
            ->assertStatus(301)->assertRedirect('/review/opportunities?kind=renewal&agency=DoITT');
        $this->get('/review/opportunities?kind=renewal&agency=DoITT')
            ->assertRedirect(route('identity.signin', ['return' => '/review/opportunities?kind=renewal&agency=DoITT']));
        $this->get('/sites/digital-services/contracts/review?expiring_agency=DoITT&expiring_page=2')
            ->assertStatus(301)->assertRedirect('/review/opportunities?kind=renewal&agency=DoITT');
        $this->get('/sites/digital-services/contracts/review/export?expiring_flag=renewal_chain')
            ->assertStatus(301)->assertRedirect('/review/opportunities/export?expiring_flag=renewal_chain');
        // an old queue link on the Contracts page still finds the queue
        $this->get('/sites/digital-services/contracts?expiring_flag=renewal_chain')
            ->assertRedirect('/review/opportunities?kind=renewal&flag=renewal_chain');
        // the section's OLD addresses (before 2026-10-11) still arrive, filters intact:
        // one hop to the new address, which then moves as above (nginx answers the first
        // hop in production; this is the app's fallback)
        $this->get('/research/digital-reform/contracts/review?expiring_agency=DoITT&expiring_page=2')
            ->assertStatus(301)->assertRedirect('/sites/digital-services/contracts/review?expiring_agency=DoITT&expiring_page=2');
        $this->get('/research/digital-reform?segment=x')
            ->assertStatus(301)->assertRedirect('/sites/digital-services?segment=x');
    }

    public function test_my_contributions_say_published_trusted_and_what_a_spot_check_found(): void
    {
        $this->api(['/annotate/mine' => ['contributions' => [
            ['id' => 2, 'contract_id' => self::CID, 'field' => 'note', 'kind' => 'note', 'value' => null,
             'body' => 'a note', 'source_url' => 'https://x.test/', 'status' => 'accepted', 'trusted' => true,
             'check_result' => null, 'created_at' => '2026-10-08T02:00:00+00:00', 'decided_at' => null],
            ['id' => 1, 'contract_id' => self::CID, 'field' => 'category', 'kind' => 'correction',
             'value' => ['tech_relevant' => false], 'body' => null, 'source_url' => 'https://x.test/',
             'status' => 'rejected', 'trusted' => true, 'check_result' => 'failed',
             'created_at' => '2026-10-07T02:00:00+00:00', 'decided_at' => null],
        ]]]);
        $this->as('Trusty', ['volunteer'])->get('/my/contributions')->assertOk()
            ->assertSee('Published (trusted)')->assertSee('spot check: overturned')->assertSee('Not accepted')
            ->assertDontSee('Waiting for a reviewer');
    }

    public function test_my_contributions_lists_status_and_escapes(): void
    {
        $this->api(['/annotate/mine' => ['contributions' => [
            ['id' => 2, 'contract_id' => self::CID, 'field' => 'note', 'kind' => 'note', 'value' => null,
             'body' => '<b>hi</b> there', 'source_url' => 'https://x.test/', 'status' => 'pending',
             'created_at' => '2026-10-01T02:00:00+00:00', 'decided_at' => null],
            ['id' => 1, 'contract_id' => self::CID, 'field' => 'category', 'kind' => 'correction',
             'value' => ['tech_relevant' => false], 'body' => null, 'source_url' => 'https://x.test/',
             'status' => 'accepted', 'created_at' => '2026-09-30T02:00:00+00:00', 'decided_at' => null],
        ]]]);
        $this->as('Vol', ['volunteer'])->get('/my/contributions')->assertOk()
            ->assertSee('Waiting for a reviewer')->assertSee('Published')->assertSee('Not a digital contract')
            ->assertSee('&lt;b&gt;hi&lt;/b&gt; there', false);
        $this->assertSame('token-of-Vol', $this->recorded()[0]['user']);
    }

    public function test_my_contributions_open_on_the_same_totals_the_feed_prints(): void
    {
        // Re-review 2026-12-04, N8: everything listed, counted all time by where it stands (the api's one count), in the
        // Feed rail's words; a count the api could not make prints nothing.
        $this->api(['/annotate/mine' => ['contributions' => []],
                    '/review/contributions/totals' => ['totals' => ['live' => 1204, 'waiting' => 2, 'not_accepted' => 0,
                                                                    'private' => 3, 'total' => 1209]]]);
        $this->as('Vol', ['volunteer'])->get('/my/contributions')->assertOk()
            ->assertSee('1,204 published · 2 waiting for review · 3 sent privately')->assertDontSee('0 not accepted');
        $this->api(['/annotate/mine' => ['contributions' => []]]);
        $this->as('Vol', ['volunteer'])->get('/my/contributions')->assertOk()->assertDontSee('published ·');
    }

    public function test_a_contribution_on_a_solicitation_links_its_brief_never_a_contract(): void
    {
        $this->api(['/annotate/mine' => ['contributions' => [
            ['id' => 3, 'target_kind' => 'solicitation', 'target_id' => '83627Y0157', 'epin' => '83627Y0157',
             'contract_id' => null, 'field' => 'current_contract', 'kind' => 'correction',
             'value' => ['contract_id' => null, 'new_purchase' => true], 'body' => null, 'source_url' => 'https://x.test/',
             'status' => 'pending', 'created_at' => '2026-10-08T02:00:00+00:00', 'decided_at' => null],
            ['id' => 2, 'target_kind' => 'solicitation', 'target_id' => '83627Y0157', 'epin' => '83627Y0157',
             'contract_id' => null, 'field' => 'category', 'kind' => 'correction',
             'value' => ['tech_relevant' => false, 'function_category' => 'Non-tech'], 'body' => null,
             'source_url' => 'https://x.test/', 'status' => 'accepted', 'created_at' => '2026-10-08T01:00:00+00:00', 'decided_at' => null],
        ]]]);
        $this->as('Vol', ['volunteer'])->get('/my/contributions')->assertOk()
            ->assertSee('Solicitation <a href="' . route('review.opportunity', ['kind' => 'upcoming', 'id' => '83627Y0157']) . '">83627Y0157</a>', false)
            ->assertSee('A new purchase: replaces no contract')->assertSee('Not a technology purchase')
            ->assertDontSee('/procurement/contract/', false);
    }

    public function test_my_contributions_lists_my_answers_to_data_tasks(): void
    {
        $this->api([
            '/annotate/mine' => ['contributions' => []],
            '/review/answers/mine' => ['answers' => [
                ['queue' => 'org-vendors', 'item_id' => '7', 'verb' => 'reject', 'value' => null,
                 'note' => '<i>different EIN</i>', 'source_url' => '', 'status' => 'pending',
                 'check_result' => null, 'created_at' => '2026-10-03T02:00:00+00:00'],
                ['queue' => 'program-names', 'item_id' => 'p1', 'verb' => 'amend', 'value' => 'Fair Fares',
                 'note' => '', 'source_url' => '', 'status' => 'counted',
                 'check_result' => 'failed', 'created_at' => '2026-10-02T02:00:00+00:00'],
            ]],
        ]);
        $this->as('Vol', ['volunteer'])->get('/my/contributions')->assertOk()
            ->assertSee('Your answers in work queues')
            ->assertSee('Waiting for a moderator')->assertSee('Counted (trusted)')
            ->assertSee('spot check: overturned')->assertSee('Fair Fares')
            ->assertSee('&lt;i&gt;different EIN&lt;/i&gt;', false);
        $mine = array_values(array_filter($this->recorded(), fn ($r) => $r['uri'] === '/review/answers/mine'));
        $this->assertCount(1, $mine);
        $this->assertSame('token-of-Vol', $mine[0]['user'], 'the api must know whose answers to return');
    }

    public function test_my_site_answers_say_which_tasks_they_led_to(): void
    {
        // docs/CONTRIBUTION-LOOP-PLAN.md §4: the api returns each answer's tasks through the
        // site's one read rule; the page links each and says "—" for an answer that led to none.
        $this->api([
            '/annotate/mine' => ['contributions' => []],
            '/project-sites/comments/mine' => ['comments' => [
                ['id' => 41, 'project' => 'civil-service-reform', 'target_kind' => 'question', 'target_id' => 'budget-years',
                 'body' => 'Ask IBO first', 'status' => 'published', 'created_at' => '2026-10-31T12:00:00+00:00',
                 'moderated_at' => null, 'led_to' => [
                    ['project' => 'civil-service-reform', 'number' => 16, 'ref' => 'T16', 'title' => 'Ask <IBO>',
                     'status' => 'idea', 'status_label' => 'Idea']]],
                ['id' => 42, 'project' => 'civil-service-reform', 'target_kind' => 'question', 'target_id' => 'other',
                 'body' => 'No task here', 'status' => 'published', 'created_at' => '2026-10-31T13:00:00+00:00',
                 'moderated_at' => null, 'led_to' => []]]],
        ]);
        $this->as('Vol', ['volunteer'])->get('/my/contributions')->assertOk()
            ->assertSee('<th>Led to</th>', false)
            ->assertSee(route('project-site.task', ['project' => 'civil-service-reform', 'number' => 16]), false)
            ->assertSee('title="Ask &lt;IBO&gt;"', false)
            ->assertSeeInOrder(['Ask IBO first', 'T16', 'Idea', 'No task here', '&mdash;'], false);
    }

    public function test_an_answer_links_to_its_own_question_page(): void
    {
        // Owner, 2026-11-16: "Yes" on Ops Q33 linked to the Questions list, not Q33. The api
        // returns each answer's question number; with none (a question gone), the list.
        $this->api([
            '/annotate/mine' => ['contributions' => []],
            '/project-sites/comments/mine' => ['comments' => [
                ['id' => 20, 'project' => 'ops', 'target_kind' => 'question', 'target_id' => 'judge-share',
                 'question_number' => 33, 'body' => 'Yes', 'status' => 'published',
                 'created_at' => '2026-11-16T20:53:03+00:00', 'moderated_at' => null, 'led_to' => []],
                ['id' => 21, 'project' => 'ops', 'target_kind' => 'question', 'target_id' => 'gone',
                 'question_number' => null, 'body' => 'Older', 'status' => 'published',
                 'created_at' => '2026-11-15T10:00:00+00:00', 'moderated_at' => null, 'led_to' => []]]],
        ]);
        $this->as('Vol', ['volunteer'])->get('/my/contributions')->assertOk()
            ->assertSee('href="' . route('project-site.question', ['project' => 'ops', 'number' => 33]) . '">ops · Q33</a>', false)
            ->assertSee('href="' . route('project-site.questions', ['project' => 'ops']) . '">ops</a>', false);
    }

    public function test_answers_that_cannot_be_loaded_say_so(): void
    {
        $this->api(['/annotate/mine' => ['contributions' => []]], 500);
        $this->as('Vol', ['volunteer'])->get('/my/contributions')->assertOk()
            ->assertSee('Your answers could not be loaded');
    }

    // ── moderating opinions ─────────────────────────────────────────────────

    public function test_only_reviewers_reach_the_opinions_page(): void
    {
        $this->api(['/annotate/opinions' => ['opinions' => [], 'people' => []]]);
        $this->as('Vol', ['volunteer'])->get('/review/opinions')->assertForbidden();
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $this->as('Vol2', ['volunteer'])->post('/review/opinions/void', ['person_id' => 7])->assertForbidden();
        $this->assertSame([], $this->recorded(), 'a volunteer reached the api');
    }

    public function test_the_opinions_page_shows_reasons_escaped_with_who_and_status(): void
    {
        $this->api(['/annotate/opinions' => [
            'opinions' => [
                ['id' => 1, 'contract_id' => self::CID, 'vendor_name' => 'ACME WEB', 'person_id' => 7,
                 'name' => 'Vendor Staffer', 'opinion' => 'disagree', 'reason' => '<i>we</i> are irreplaceable',
                 'status' => 'counted', 'created_at' => '2026-10-01T02:00:00+00:00', 'voided_at' => null, 'voided_by' => null],
                ['id' => 2, 'contract_id' => self::CID, 'vendor_name' => 'ACME WEB', 'person_id' => 8,
                 'name' => 'Pat', 'opinion' => 'agree', 'reason' => null, 'status' => 'voided',
                 'created_at' => '2026-10-01T01:00:00+00:00', 'voided_at' => '2026-10-01T03:00:00+00:00', 'voided_by' => 'person:999'],
            ],
            'people' => [['person_id' => 7, 'name' => 'Vendor Staffer', 'counted' => 1, 'voided' => 0, 'contracts' => 1],
                         ['person_id' => 8, 'name' => 'Pat', 'counted' => 0, 'voided' => 1, 'contracts' => 1]],
        ]]);
        $this->as('Rev', ['reviewer'])->get('/review/opinions')->assertOk()
            ->assertSee('Vendor Staffer')->assertSee('&lt;i&gt;we&lt;/i&gt; are irreplaceable', false)
            ->assertSee('Void all of theirs')->assertSee('Restore all')->assertSee('Voided');
    }

    public function test_a_moderation_sends_the_person_and_the_contract_as_the_reviewer(): void
    {
        $this->api(['/annotate/opinions/' => ['ok' => true, 'changed' => 3]]);
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $this->as('Rev', ['reviewer'])->post('/review/opinions/void', ['person_id' => '7', 'contract_id' => self::CID])
            ->assertRedirect(route('review.opinions'))->assertSessionHas('recorded', 'Voided 3 opinions.');
        $call = $this->recorded()[0];
        $this->assertSame('/annotate/opinions/void', $call['uri']);
        $this->assertSame('token-of-Rev', $call['user']);
        $this->assertSame(7, $call['body']['person_id']);
        $this->assertSame(self::CID, $call['body']['contract_id']);
        $this->assertNull($call['body']['actor'], 'with identity on, no name may be sent beside the token');
        // Only void and restore exist: anything else never reaches the opinions api
        // (it falls to the generic decision route, whose api refuses an unknown queue).
        $this->as('Rev2', ['reviewer'])->post('/review/opinions/delete', ['person_id' => 7]);
        $this->assertNotContains('/annotate/opinions/delete', array_column($this->recorded(), 'uri'));
    }

    // ── an accept reaches the cached pages ──────────────────────────────────

    public function test_a_decision_on_a_contribution_moves_the_cached_payload_to_a_fresh_key(): void
    {
        $this->api(['/review/queues/' => ['ok' => true]]);
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $this->as('Rev', ['reviewer'])->post('/review/program-names/x', ['verb' => 'accept']);
        $this->assertSame(0, (int) Cache::get('digital_reform_generation', 0),
            'another queue must not throw away the section\'s cache');
        $this->as('Rev2', ['reviewer'])->post('/review/contract-annotations/7', ['verb' => 'accept']);
        $this->assertSame(1, (int) Cache::get('digital_reform_generation'));
    }
}
