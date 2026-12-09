<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * The Digital Services Workspace's two tasks (docs/OPPORTUNITIES-PLAN.md §4.4, step 6):
 * Opportunities (one queue, one dossier, one form; it replaced Renewal review and Upcoming
 * solicitations) and Open-source and AI-coding assessments (it replaced Open-source
 * alternatives and License replacements). Every old address 301s to the new task's page
 * for the same item. The api owns every rule (api/tests/test_opportunities_workspace.py);
 * these pin what the APP calls, offers and renders. (This file was SolicitationBriefsTest:
 * the brief's tests moved with the brief, into an upcoming entry's dossier.)
 */
class OpportunitiesWorkspaceTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const ISS = 'https://accounts.test/';
    private const EPIN = '83627Y0157';
    private const CID = 'CT1-858-20231234567';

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
            'cache.default' => 'array',
            'database.connections.accounts' => self::accountsConnection(),
        ]);
        DB::purge('accounts');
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

    private function tmp(string $prefix, ?string $content = null): string
    {
        $f = tempnam(sys_get_temp_dir(), $prefix);
        if ($content !== null)
            file_put_contents($f, $content);
        return $this->files[] = $f;
    }

    private function api(array $routes): void
    {
        $env = ['API_RECORDER_LOG' => $this->tmp('apirec'), 'API_RECORDER_STATUS' => '200',
                'API_RECORDER_ROUTES' => $this->tmp('apiroutes', json_encode($routes + ['/review/queues' => ['queues' => []]]))];
        $port = $this->startStubApi($env);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
        $this->log = $env['API_RECORDER_LOG'];
    }

    private function calls(): array
    {
        $lines = array_filter(explode("\n", (string) file_get_contents($this->log)));
        return array_map(fn ($l) => json_decode($l, true), array_values($lines));
    }

    private function posts(): array
    {
        return array_values(array_filter($this->calls(), fn ($c) => $c['method'] === 'POST'));
    }

    private function as(string $name, array $roles): self
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => $name, 'created_at' => now()]);
        foreach ($roles as $r) {
            [$role, $scope] = array_pad(explode('@', $r, 2), 2, null);      // "member@project:digital-services"
            $db->table('grants')->insert(['person_id' => $id, 'role' => $role, 'scope' => $scope, 'granted_at' => now()]);
        }
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-$name",
            'access_expires_at' => time() + 3600]]);
    }

    // ── fixtures: what the api serves ─────────────────────────────────────────

    private static function entry(string $kind, string $id, array $over = []): array
    {
        return array_replace([
            'kind' => $kind, 'id' => $id, 'title' => $kind === 'renewal' ? 'Microsoft licences' : '83627Y0157-SAP Secure Enterprise Maintenance',
            'agency' => ['name' => 'Department of Finance', 'org_id' => 7, 'published_as' => 'DEPARTMENT OF FINANCE'],
            'vendor' => $kind === 'renewal' ? ['name' => 'MICROSOFT CORP', 'id' => null] : null,
            'value' => $kind === 'renewal' ? ['amount' => 1200000.0, 'kind' => 'committed', 'recorded' => true]
                                            : ['amount' => null, 'kind' => null, 'recorded' => false],
            'decision' => $kind === 'renewal' ? ['date' => '2027-06-30', 'months_away' => 8.3, 'basis' => 'contract end date', 'end_date' => '2027-06-30']
                                               : ['date' => '2026-11-02', 'months_away' => 0.4, 'basis' => 'responses due'],
            'method' => 'Small Purchase', 'purchase_kind' => 'software-licence',
            'product' => ['product' => 'SAP', 'product_line' => 'SAP ERP', 'publisher' => 'SAP', 'slug' => 'sap', 'status' => 'line'],
            'oss' => ['candidates' => [['candidate' => 'Odoo', 'confidence' => 'partial', 'provenance' => 'ai', 'why' => 'An open ERP.',
                                        'url' => '', 'licence' => 'LGPL']],
                      'has_candidate' => true, 'unit' => 'line', 'line_known' => true],
            'ai_coding' => ['verdict' => 'no', 'kind' => '', 'tier' => 'ai', 'provenance' => 'ai', 'oss_base' => '',
                            'scope_notes' => 'A platform.', 'evidence' => 'An ERP.', 'model' => 'flash-lite',
                            'assessed_at' => '2026-10-20', 'product_line' => 'SAP ERP', 'unit' => 'line'],
            'customise' => null, 'link' => null, 'replaced_by' => [], 'flags' => [], 'rating_breakdown' => [], 'rating' => null,
        ], $over);
    }

    private static function one(array $entry, array $contrib = []): array
    {
        return ['available' => true, 'found' => true, 'as_of' => '2026-10-21', 'entry' => $entry, 'brief' => null,
                'contributions' => $contrib + ['available' => true, 'evidence' => [], 'corrections' => [], 'reviews' => [], 'context' => []],
                'contributors' => [], 'rules' => []];
    }

    private const BRIEF = [
        'solicitation' => ['epin' => self::EPIN, 'name' => '83627Y0157-SAP Secure Enterprise Maintenance',
            'agency' => 'DEPARTMENT OF FINANCE', 'status' => 'Released', 'release_date' => '2026-09-25',
            'due_date' => '2026-11-02', 'method' => 'Small Purchase', 'commodity' => 'Maintenance - Software'],
        'context' => [
            'notices' => [['title' => 'SAP maintenance', 'type' => 'Intent to Award', 'agency' => 'DOF', 'date' => '2026-09-25',
                           'url' => 'https://a856-cityrecord.nyc.gov/RequestDetail/2026092501']],
            'contracts' => [['contract_id' => 'CT1-836-20211111111', 'contract_title' => 'SAP maintenance', 'vendor_name' => 'SAP AMERICA',
                             'matched_on' => ['licence product SAP']]],
        ],
        'draft' => null,
        'questions' => [],
        'annotations' => [],
        'mine' => [],
    ];

    private const QID = 's-0123456789ab';

    private const DRAFT = ['draft' => ['summary' => 'Finance is renewing SAP support.', 'checks' => ['Confirm the contract.'],
        'questions' => ['Why a small purchase?'], 'removed' => ['It costs $9,000,000.'], 'model' => 'gemini-3.1-flash-lite',
        'made_at' => '2026-10-08T03:00:00+00:00'], 'generated' => true,
        'questions' => [['id' => self::QID, 'kind' => 'check', 'text' => 'Confirm the contract.'],
                        ['id' => 's-ba9876543210', 'kind' => 'question', 'text' => 'Why a small purchase?']]];

    private static function renewalRoutes(): array
    {
        $cid = self::CID;
        return [
            "/oce/opportunities/renewal/$cid" => self::one(self::entry('renewal', $cid, ['flags' => ['non_competitive']])),
            "/oce/digital-reform/review/$cid" => [
                'contract' => ['contract_id' => $cid, 'contract_title' => 'Microsoft licences', 'agency' => 'DOF', 'value' => 1200000,
                               'end_date' => '06/30/2027', 'spent' => null, 'build_vs_buy' => 'low', 'ai_rationale' => 'A licensed platform.',
                               'purchase_class' => 'software-licence', 'amount_kind' => 'committed',
                               'flags' => [['key' => 'non_competitive', 'label' => 'Sole source or negotiated']]],
                'questions' => [['id' => 'non_competitive', 'group' => 'flags', 'source' => 'flag', 'text' => 'Why was it not competed?',
                                 'why' => 'It was a sole source.', 'prompt' => 'About contract: Why was it not competed?']],
                'groups' => ['flags' => 'Raised by its flags', 'ai' => 'Suggested by AI'],
                'snapshot' => ['hash' => str_repeat('ab', 32), 'signed_at' => '2026-10-20', 'bundle_url' => 'https://databook.nyc/typed/x.json']],
            "/contract-review/$cid/ai-questions" => ['questions' => [['id' => 'q-ai-1', 'group' => 'ai', 'source' => 'ai',
                'text' => 'Is every licence used?', 'why' => 'Licences can go unused.']]],
            "/contract-review/$cid/evidence" => ['evidence' => [['id' => 7, 'question_id' => 'non_competitive', 'question_text' => 'Why was it not competed?',
                'record_id' => 901, 'answer_question' => 'Why was CT1 a sole source?', 'saved_at' => '2026-10-10T00:00:00+00:00']]],
            "/contract-review/$cid/review" => ['mine' => ['id' => 1, 'recommendation' => 'renew', 'value_for_money' => 3, 'oss_opportunity' => 2,
                'oss_alternative' => '', 'oss_link' => '', 'proprietary_alt' => '', 'confidence' => 'medium', 'rationale' => 'Still needed &amp; used.',
                'evidence_ids' => [7], 'publish' => false, 'status' => 'pending', 'created_at' => '2026-10-10T00:00:00'],
                'others' => null, 'recommendations' => ['renew' => 'Renew as it stands'], 'confidence' => [], 'counts_directly' => false, 'min_raters' => 3],
        ];
    }

    // ── 1. the 301 map ─────────────────────────────────────────────────────────

    /** Old address => where it 301s. App\Custom\WorkspaceMoves owns the map. */
    public static function moves(): array
    {
        return [
            '/review/renewals' => '/review/opportunities?kind=renewal',
            '/review/renewals?expiring_flag=non_competitive&expiring_year=2027&expiring_method=Sole' =>
                '/review/opportunities?kind=renewal&flag=non_competitive&year=2027',
            '/review/renewals?expiring_license=1&expiring_product=Autodesk&expiring_agency=DOT' =>
                '/review/opportunities?kind=renewal&agency=DOT&product=Autodesk&license=1',
            '/review/renewals/export?expiring_flag=non_competitive' => '/review/opportunities/export?expiring_flag=non_competitive',
            '/review/renewals/' . self::CID => '/review/opportunities/renewal/' . self::CID,
            '/review/solicitations' => '/review/opportunities?kind=upcoming',
            '/review/solicitations?status=Planned' => '/review/opportunities?kind=upcoming',
            '/review/solicitations/' . self::EPIN => '/review/opportunities/upcoming/' . self::EPIN,
            '/review/open-source' => '/review/assessments',
            '/sites/digital-services/contracts/review?expiring_agency=DOF' => '/review/opportunities?kind=renewal&agency=DOF',
            '/sites/digital-services/contracts/review/export' => '/review/opportunities/export',
        ];
    }

    public function test_every_old_workspace_address_301s_to_the_new_task_with_its_item_and_filters(): void
    {
        $this->api([]);
        foreach (self::moves() as $old => $new) {
            $r = $this->get($old);
            $r->assertStatus(301);
            $loc = parse_url($r->headers->get('Location'));
            $want = parse_url($new);
            parse_str($loc['query'] ?? '', $gotQ);
            parse_str($want['query'] ?? '', $wantQ);
            ksort($gotQ);
            ksort($wantQ);
            $this->assertSame([$want['path'], $wantQ], [$loc['path'], $gotQ], "$old moved to the wrong place");
            // ...and the new page is live: a visitor is asked to sign in, never a 404.
            $path = $want['path'] . (isset($want['query']) ? '?' . $want['query'] : '');
            $this->get($path)->assertRedirect(route('identity.signin', ['return' => $path]));
        }
    }

    // ── 2. the queue ───────────────────────────────────────────────────────────

    public function test_the_queue_reads_the_one_list_in_its_order_and_states_the_lists_counts(): void
    {
        $this->api(['/oce/opportunities' => ['available' => true, 'as_of' => '2026-10-21',
            'counts' => ['total' => 1275, 'renewal' => 1229, 'upcoming' => 46, 'planning_window' => 140],
            'filtered_total' => 2, 'page' => 1, 'total_pages' => 1, 'rules' => ['planning_window_months' => [6, 12]],
            'options' => ['agencies' => [['name' => 'Department of Finance', 'org_id' => 7]]],
            'rows' => [self::entry('renewal', self::CID), self::entry('upcoming', self::EPIN)]]]);
        $page = $this->as('Pat', [])->get('/review/opportunities?flag=non_competitive&license=1&year=2027')->assertOk();
        $page->assertSee('In the queue: 1,229 contracts up for renewal and 46 upcoming technology solicitations; 140 in the planning window.', false)
            ->assertSeeInOrder(['Planning window: decision in 6 to 12 months',
                'href="' . route('review.opportunity', ['kind' => 'renewal', 'id' => self::CID]) . '"', 'Microsoft licences',
                'Every other entry, soonest decision first',
                'href="' . route('review.opportunity', ['kind' => 'upcoming', 'id' => self::EPIN]) . '"'], false)
            ->assertSee('Flag: non competitive')->assertSee('Software licences only')->assertSee('Ends in 2027')
            ->assertSee('db-prov--ai', false)                                         // the AI-suggested candidate and assessment
            // one menu (docs/ONE-MENU-PLAN.md): a task is its project's Your work, not a menu item
            ->assertSee('data-label="Projects" aria-expanded="true"', false)->assertDontSee('data-label="Opportunities"', false);
        $get = array_values(array_filter($this->calls(), fn ($c) => str_starts_with($c['uri'], '/oce/opportunities')))[0]['uri'];
        parse_str(parse_url($get, PHP_URL_QUERY), $q);
        $this->assertSame(['flag' => 'non_competitive', 'license_only' => '1', 'limit' => '50', 'sort' => 'workspace', 'year' => '2027'], $q);
    }

    // ── 3. one dossier ─────────────────────────────────────────────────────────

    public function test_a_renewals_dossier_shows_the_entry_its_research_and_the_reviews_already_stored(): void
    {
        config(['ask.enabled' => true]);
        $this->api(self::renewalRoutes());
        $page = $this->as('Val', ['member@project:digital-services'])->get('/review/opportunities/renewal/' . self::CID)->assertOk();
        $this->assertSame(['/contract-review/' . self::CID . '/ai-questions'], array_column($this->posts(), 'uri'),
            'a volunteer\'s open makes the AI questions, as the old dossier did');
        $research = route('ask', ['contract' => self::CID, 'qid' => 'non_competitive', 'q' => 'About contract: Why was it not competed?']);
        $page->assertSeeInOrder(['Microsoft licences', 'Sole source or negotiated', 'Build-vs-buy: low', 'Signed snapshot',
                'typedstandards.org/verify?url=', 'Add to this entry',
                'href="' . route('research.digital-reform.opportunity.add', ['kind' => 'renewal', 'id' => self::CID]) . '"',
                'Opportunity', 'Odoo', 'db-prov--ai', 'AI coding', 'Research',
                'Why was it not competed?', 'Evidence:', 'Why was CT1 a sole source?',
                'action="' . route('review.renewals.evidence.remove', ['contract' => self::CID, 'evidence' => 7]) . '"',
                'href="' . e($research) . '"', 'Is every licence used?',
                'Renewal reviews', 'Your review', 'Waiting for a reviewer', 'Renew as it stands'], false)
            ->assertSee('Still needed &amp;amp; used.', false)                       // what a person typed renders escaped
            ->assertDontSee('Submit my review')                                       // one form: "Add to this entry"
            ->assertSee('data-label="Projects" aria-expanded="true"', false);
    }

    public function test_an_upcoming_dossier_makes_the_brief_on_a_volunteers_first_open_and_marks_it_ai(): void
    {
        $this->api(['/oce/opportunities/upcoming/' . self::EPIN => self::one(
                        self::entry('upcoming', self::EPIN),
                        ['corrections' => [['label' => 'The contract this solicitation replaces', 'value' => 'CT1-836-20211111111',
                                            'credit' => 'a Databook User', 'reviewed_at' => '2026-10-09', 'provenance' => 'volunteer']],
                         'evidence' => [['body' => '<script>alert(1)</script> a rebid', 'source_url' => 'javascript:alert(1)',
                                         'credit' => 'Val Volunteer', 'reviewed_at' => '2026-10-09', 'provenance' => 'volunteer']]]),
                    '/solicitation-briefs/' . self::EPIN => array_replace(self::BRIEF, ['mine' => [[
                        'id' => 9, 'field' => 'current_contract', 'label' => 'The contract this solicitation replaces, or none',
                        'value' => ['contract_id' => null, 'new_purchase' => true], 'status' => 'pending',
                        'created_at' => '2026-10-08T05:00:00+00:00']]]),
                    '/solicitation-briefs/' . self::EPIN . '/draft' => self::DRAFT]);
        $page = $this->as('Val', ['member@project:digital-services'])->get('/review/opportunities/upcoming/' . self::EPIN)->assertOk();
        $this->assertSame(['/solicitation-briefs/' . self::EPIN . '/draft'], array_column($this->posts(), 'uri'));
        $page->assertSeeInOrder(['AI brief', 'db-prov--ai', 'Finance is renewing SAP support.', 'What to check',
                'Confirm the contract.', 'Questions worth asking', 'Why a small purchase?',
                '1 sentence was removed because it carried a figure not in the City&#039;s records.',
                'Possible current contracts', 'never confirmed', 'SAP AMERICA', 'City Record notices',
                'https://a856-cityrecord.nyc.gov/RequestDetail/2026092501',
                'What people added', 'The contract this solicitation replaces', 'db-prov--volunteer',
                'What you sent about this solicitation', 'none, a new purchase', 'Waiting for a reviewer'], false)
            ->assertDontSee('$9,000,000')
            // what a person wrote renders escaped, and a source that is not http(s) is never a link
            ->assertSee('&lt;script&gt;alert(1)&lt;/script&gt; a rebid', false)->assertSee('Val Volunteer')
            ->assertDontSee('<script>alert(1)</script>', false)->assertDontSee('href="javascript:', false);
    }

    public function test_someone_not_yet_a_volunteer_never_spends_a_draft_and_is_invited(): void
    {
        $this->api(['/oce/opportunities/upcoming/' . self::EPIN => self::one(self::entry('upcoming', self::EPIN)),
                    '/solicitation-briefs/' . self::EPIN => self::BRIEF] + self::renewalRoutes());
        $this->as('Pending', [])->get('/review/opportunities/upcoming/' . self::EPIN)->assertOk()
            ->assertSee('No brief yet: one is made the first time a volunteer opens this page.')
            ->assertSee('Apply to volunteer')->assertDontSee('Research this');
        $this->as('Pending2', [])->get('/review/opportunities/renewal/' . self::CID)->assertOk()
            ->assertSee('Apply to volunteer')->assertDontSee('Research this');
        $this->assertSame([], $this->posts(), 'nothing that costs money is made for someone who is not a volunteer');
    }

    public function test_a_failed_brief_says_so_and_keeps_the_entry(): void
    {
        $this->api(['/oce/opportunities/upcoming/' . self::EPIN => self::one(self::entry('upcoming', self::EPIN)),
                    '/solicitation-briefs/' . self::EPIN => self::BRIEF,
                    '/solicitation-briefs/' . self::EPIN . '/draft' => ['draft' => null, 'unavailable' => true]]);
        $this->as('Val', ['member@project:digital-services'])->get('/review/opportunities/upcoming/' . self::EPIN)->assertOk()
            ->assertSee('The AI brief could not be made just now')->assertSee('SAP AMERICA')->assertSee('Odoo');
    }

    public function test_an_entry_not_in_todays_list_is_a_404_and_an_outage_a_503(): void
    {
        $this->api(['/oce/opportunities/upcoming/' . self::EPIN => ['available' => true, 'found' => false],
                    '/oce/opportunities/renewal/' . self::CID => ['__status' => 500, '__body' => ['detail' => 'down']]]);
        $this->as('Pat', [])->get('/review/opportunities/upcoming/' . self::EPIN)->assertNotFound();
        $this->as('Pat2', [])->get('/review/opportunities/renewal/' . self::CID)->assertStatus(503);
        $this->as('Pat3', [])->get('/review/opportunities/other/' . self::CID)->assertNotFound();
    }

    public function test_research_records_that_cannot_be_read_are_said_and_the_entry_stands(): void
    {
        $this->api(['/oce/opportunities/upcoming/' . self::EPIN => self::one(self::entry('upcoming', self::EPIN), ['available' => false]),
                    '/solicitation-briefs/' . self::EPIN => ['__status' => 503, '__body' => ['detail' => 'down']]]);
        $this->as('Pat', [])->get('/review/opportunities/upcoming/' . self::EPIN)->assertOk()
            ->assertSee('The research on this entry could not be read just now.')
            ->assertSee('Contributions are not available right now.')->assertSee('Odoo');
    }

    // ── 4. Ask's evidence still lands in the dossier ───────────────────────────

    public function test_the_chat_page_saves_evidence_and_leads_back_to_the_dossier(): void
    {
        config(['ask.enabled' => true]);
        $this->api(['/ask/quota' => ['allowed' => true, 'questions_left' => 20, 'limit' => 20, 'ceiling' => false],
                    '/ask/conversations' => ['conversations' => []]]);
        $page = $this->as('Val', ['member@project:digital-services'])
            ->get('/chat?solicitation=' . self::EPIN . '&qid=' . self::QID . '&q=About%20solicitation')->assertOk();
        $page->assertSee('data-evidence-url="' . route('review.solicitations.evidence', ['epin' => self::EPIN]) . '"', false)
            ->assertSee('data-contract-url="' . route('review.opportunity', ['kind' => 'upcoming', 'id' => self::EPIN]) . '"', false)
            ->assertSee('data-review-param="solicitation" data-review-id="' . self::EPIN . '" data-back-label="Back to the solicitation"', false)
            ->assertDontSee('data-feedback-url', false);
        $this->as('Val2', ['member@project:digital-services'])->get('/chat?solicitation=not!valid&qid=' . self::QID)->assertOk()
            ->assertDontSee('data-evidence-url', false);
    }

    public function test_saving_and_removing_evidence_go_to_the_api_as_the_person_and_back_to_the_dossier(): void
    {
        $this->api(['/solicitation-briefs/' . self::EPIN . '/evidence' => ['evidence' => []]]);
        $this->withoutMiddleware(\App\Http\Middleware\VerifyCsrfToken::class);
        $this->as('Val', ['member@project:digital-services'])->postJson('/review/solicitations/' . self::EPIN . '/evidence',
            ['record_id' => 901, 'question_id' => self::QID])->assertOk()->assertJson(['evidence' => []]);
        $post = $this->posts()[0];
        $this->assertSame(['/solicitation-briefs/' . self::EPIN . '/evidence', ['record_id' => 901, 'question_id' => self::QID], 'token-Val'],
            [$post['uri'], $post['body'], $post['user']]);
        $this->as('Val2', ['member@project:digital-services'])->post('/review/solicitations/' . self::EPIN . '/evidence/31/remove')
            ->assertRedirect(route('review.opportunity', ['kind' => 'upcoming', 'id' => self::EPIN]));
        $this->as('Val3', ['member@project:digital-services'])->post('/review/renewals/' . self::CID . '/evidence/7/remove')
            ->assertRedirect(route('review.opportunity', ['kind' => 'renewal', 'id' => self::CID]));
    }

    // ── 5. the assessments task ────────────────────────────────────────────────

    public function test_the_assessments_task_holds_its_three_queues_with_their_counts(): void
    {
        $this->api(['/review/queues' => ['queues' => [
                        ['queue' => 'license-replacements', 'kind' => 'data', 'awaiting' => 3],
                        ['queue' => 'ai-coding', 'kind' => 'data', 'awaiting' => 2],
                        ['queue' => 'assessment-rehome', 'kind' => 'data', 'awaiting' => 0],
                        ['queue' => 'tech-scope-cases', 'kind' => 'data', 'awaiting' => 5]]],
                    '/oce/licenses' => ['available' => false, 'reason' => 'stub']]);
        $page = $this->as('Val', ['member@project:digital-services'])->get('/review/assessments')->assertOk();
        $page->assertSeeInOrder(['Open-source and AI-coding assessments', 'product line',
                'Open-source replacements', '3 waiting', 'href="' . route('review.queue', ['queue' => 'license-replacements']) . '"',
                'AI-coding assessments', '2 waiting', 'href="' . route('review.queue', ['queue' => 'ai-coding']) . '"',
                'Assessments to re-home', '0 waiting', 'href="' . route('review.queue', ['queue' => 'assessment-rehome']) . '"'], false)
            ->assertDontSee('href="' . route('review.queue', ['queue' => 'tech-scope-cases']) . '" class="db-btn', false)
            // the one menu lists no task (docs/ONE-MENU-PLAN.md): a task is its project's Your work
            ->assertSee('data-label="Projects" aria-expanded="true"', false)
            ->assertDontSee('data-label="License replacements"', false)
            ->assertDontSee('data-label="Technology scope cases"', false);
        // Someone who is not a volunteer is told how to take part, and no queue is read for them.
        $this->as('Pat', [])->get('/review/assessments')->assertOk()->assertSee('Volunteer to judge');
    }

    public function test_a_folded_queues_own_page_marks_the_assessments_task(): void
    {
        $this->api(['/review/queues' => ['queues' => [['queue' => 'ai-coding', 'kind' => 'data', 'awaiting' => 2]]],
                    '/review/queues/ai-coding/items' => ['queue' => 'ai-coding', 'items' => [], 'total' => 0]]);
        // The one menu marks the project the task is in (WorkspaceProjects::taskOf, then its project).
        $this->as('Val', ['member@project:digital-services'])->get('/review/ai-coding')
            ->assertSee('data-label="Projects" aria-expanded="true"', false);
    }
}
