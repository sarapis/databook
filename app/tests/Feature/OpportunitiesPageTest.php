<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * Opportunities, /sites/digital-services/opportunities (docs/OPPORTUNITIES-PLAN.md step 3):
 * one public list of upcoming solicitations and renewals, and a page per entry. Every AI
 * value carries its AI mark; a reviewed one, Reviewed; contributions, Volunteer.
 */
class OpportunitiesPageTest extends TestCase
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

    private function api(array $routes, string $status = '200'): void
    {
        $this->log = $this->tmp('apirec');
        $env = ['API_RECORDER_LOG' => $this->log, 'API_RECORDER_STATUS' => $status,
                'API_RECORDER_ROUTES' => $this->tmp('apiroutes', json_encode($routes))];
        $port = $this->startStubApi($env);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private function uris(): array
    {
        $lines = array_filter(explode("\n", (string) file_get_contents($this->log)));
        return array_values(array_filter(array_map(fn ($l) => json_decode($l, true)['uri'], array_values($lines)), fn ($u) => str_starts_with($u, '/oce/opportunities')));
    }

    public static function renewal(array $over = []): array
    {
        return array_replace_recursive([
            'kind' => 'renewal', 'id' => 'CT1-858-20268802626', 'title' => 'FIGMA FY27 RENEWAL',
            'agency' => ['name' => 'Office of Technology and Innovation', 'org_id' => 170010858,
                         'published_as' => 'DEPARTMENT OF INFORMATION TECHNOLOGY AND TELECOMMUNICATIONS'],
            'vendor' => ['name' => 'COMPULINK TECHNOLOGIES INC', 'id' => '1624955'],
            'value' => ['amount' => 633093.5, 'kind' => 'committed', 'recorded' => true],
            'decision' => ['date' => '2027-08-05', 'months_away' => 9.5, 'basis' => 'contract end date',
                           'end_date' => '2027-08-05'],
            'method' => 'MWBE Non Competitive Small Purchase', 'purchase_kind' => 'software-licence',
            'product' => ['product' => 'Figma', 'product_line' => 'Figma', 'publisher' => 'Figma',
                          'slug' => 'figma', 'status' => 'line'],
            'oss' => ['candidates' => [
                ['candidate' => 'Penpot', 'kind' => 'oss-replacement', 'confidence' => 'strong',
                 'licence' => 'MPL-2.0', 'url' => 'https://github.com/penpot/penpot', 'why' => 'Design tool.',
                 'provenance' => 'reviewed'],
                ['candidate' => 'Quant-UX', 'kind' => 'oss-replacement', 'confidence' => 'adjacent',
                 'licence' => 'GPL-3.0', 'url' => '', 'why' => '', 'provenance' => 'ai']],
                'has_candidate' => true, 'unit' => 'publisher', 'line_known' => true],
            'ai_coding' => ['verdict' => 'possible', 'kind' => 'customise-open-source', 'oss_base' => '',
                            'scope_notes' => 'A design review workflow.', 'evidence' => 'build_vs_buy high',
                            'tier' => 'ai', 'model' => 'gemini-3.5-flash-lite', 'assessed_at' => '2026-10-21',
                            'provenance' => 'ai'],
            'customise' => ['base' => 'Penpot', 'provenance' => 'ai', 'base_source' => 'reviewed candidate'],
            'rating' => 6, 'provenance' => 'calculated',
            'rating_breakdown' => [
                'open_source' => ['points' => 3.5, 'max' => 3.5, 'why' => 'Penpot: strong, reviewed', 'provenance' => 'reviewed'],
                'ai_coding' => ['points' => 1.575, 'max' => 3.5, 'why' => 'possible, AI, not reviewed (counts 90%)', 'provenance' => 'ai'],
                'size' => ['points' => 1, 'max' => 3, 'band' => '$100K to $1M', 'why' => 'committed value, $100K to $1M',
                           'value' => 633093.5, 'value_basis' => 'committed'],
                'strength_points' => 5.075, 'total_points' => 6.075, 'why_none' => null],
            'replaced_by' => [['epin' => '85827Y1387', 'title' => '85827Y1387-FIGMA FY27 RENEWAL',
                               'decision_date' => null, 'confidence' => 0.935, 'reviewed' => false]],
            'link' => null,
        ], $over);
    }

    public static function upcoming(array $over = []): array
    {
        return array_replace_recursive([
            'kind' => 'upcoming', 'id' => '85827Y1387', 'title' => '85827Y1387-FIGMA FY27 RENEWAL',
            'agency' => ['name' => 'Office of Technology and Innovation', 'org_id' => 170010858,
                         'published_as' => 'DEPARTMENT OF INFORMATION TECHNOLOGY AND TELECOMMUNICATIONS'],
            'vendor' => null, 'value' => ['amount' => null, 'kind' => null, 'recorded' => false],
            'decision' => ['date' => null, 'months_away' => 0.0,
                           'basis' => "planned: PASSPort's planned date has passed, release pending"],
            'method' => 'Small Purchase', 'purchase_kind' => 'software-licence',
            'product' => ['product' => 'Figma', 'product_line' => 'Figma', 'publisher' => 'Figma',
                          'slug' => 'figma', 'status' => 'line'],
            'oss' => ['candidates' => [], 'has_candidate' => false, 'unit' => 'publisher', 'line_known' => true],
            'ai_coding' => null, 'customise' => null,
            'link' => ['contract_id' => 'CT1-858-20268802626', 'confidence' => 0.935, 'reviewed' => false,
                       'matched_on' => ['agency' => 'OTI', 'product_line' => 'Figma', 'title_words' => ['figma']],
                       'in_renewal_queue' => true, 'title' => 'FIGMA FY27 RENEWAL',
                       'vendor' => ['name' => 'COMPULINK TECHNOLOGIES INC'],
                       'value' => ['amount' => 633093.5, 'kind' => 'committed'], 'end_date' => '2027-08-05'],
            'rating' => null, 'provenance' => 'calculated',
            'rating_breakdown' => [
                'open_source' => ['points' => 0.0, 'max' => 3.5, 'why' => 'no open-source candidate on record', 'provenance' => null],
                'ai_coding' => ['points' => 0.0, 'max' => 3.5, 'why' => 'not yet assessed', 'provenance' => null],
                'size' => ['points' => 1, 'max' => 3, 'band' => '$100K to $1M',
                           'why' => 'the committed value of the contract it likely replaces, $100K to $1M',
                           'value' => 633093.5, 'value_basis' => 'linked_contract'],
                'strength_points' => 0.0, 'total_points' => 1.0,
                'why_none' => 'no open-source candidate or AI-coding opportunity is on record for this product'],
        ], $over);
    }

    private static function list(array $rows, array $over = []): array
    {
        return array_replace(['available' => true, 'as_of' => '2026-10-21',
            'counts' => ['renewal' => 1229, 'upcoming' => 46, 'linked' => 8, 'with_oss_candidate' => 66,
                         'with_ai_coding' => 3, 'planning_window' => 362, 'decision_ahead' => 1143,
                         'overdue' => 135, 'undated' => 0],
            'filtered_total' => count($rows), 'page' => 1, 'total_pages' => 1, 'rows' => $rows,
            'options' => ['agencies' => [['name' => 'Office of Technology and Innovation', 'org_id' => 170010858]],
                          'purchase_kinds' => ['software-licence']],
            'rules' => ['planning_window_months' => [6, 12]]], $over);
    }

    /** Identity on, with an accounts database: a page as a signed-in person sees it. */
    private function identity(): void
    {
        config(['identity.enabled' => true, 'identity.issuer' => 'https://accounts.test/',
                'database.connections.accounts' => self::accountsConnection()]);
        \Illuminate\Support\Facades\DB::purge('accounts');
        \Illuminate\Support\Facades\Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_10_01_000000_create_accounts_tables.php', '--force' => true]);
        \Illuminate\Support\Facades\Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_10_20_000000_pro_grant.php', '--force' => true]);
    }

    private ?int $person = null;

    private function signedIn(): self
    {
        $this->person ??= \Illuminate\Support\Facades\DB::connection('accounts')->table('person')->insertGetId(
            ['email' => 'ana@example.org', 'display_name' => 'Ana', 'created_at' => now()]);
        return $this->withSession(['identity' => ['person_id' => $this->person, 'access_token' => 'token-of-Ana',
            'access_expires_at' => time() + 3600]]);
    }

    public function test_the_default_view_is_the_decisions_ahead_soonest_first_and_every_value_carries_its_mark(): void
    {
        $master = self::renewal(['id' => 'MMA1-858-20261', 'title' => 'CITYWIDE MASTER',
            'value' => ['amount' => 50e6, 'kind' => 'registered'], 'rating' => null, 'ai_coding' => null,
            'customise' => null, 'oss' => ['candidates' => [], 'has_candidate' => false],
            'product' => ['status' => 'none'], 'replaced_by' => []]);
        $this->api(['/oce/opportunities' => self::list([self::renewal(), $master])]);
        $page = $this->get('/sites/digital-services/opportunities')->assertOk();
        $uri = $this->uris()[0];
        // Owner, 2026-10-21: future decisions, soonest first, renewals and solicitations both.
        $this->assertStringContainsString('when=ahead', $uri);
        $this->assertStringContainsString('sort=soonest', $uri);
        $this->assertStringNotContainsString('kind=', $uri);
        $this->assertStringNotContainsString('preset=', $uri);
        $page->assertSee('Opportunities')
             ->assertSee('aria-current="page" >Decision date, soonest first', false)
             ->assertSee('<option value="ahead" selected>Upcoming: a decision date ahead</option>', false)
             ->assertSee('<option value="">Both</option>', false)
             ->assertSee('Overdue: renewal pending or planned date passed')
             ->assertSee('Decision in 6–12 months (planning window)')
             ->assertSee('Value, largest first')->assertSee('Opportunity rating, highest first')
             ->assertSee('Has open-source alternative')->assertSee('AI-coding opportunity')
             ->assertSee('/sites/digital-services/opportunities/renewal/CT1-858-20268802626', false)
             ->assertSee('In the list: 1,229 contracts up for renewal and', false)->assertSee('46 upcoming technology solicitations', false)
             ->assertSee('1,143 with a decision ahead and 135 overdue.', false)
             ->assertSee('3 are assessed as an AI-coding opportunity')
             // A master's figure is a registered amount, labelled, never scored.
             ->assertSee('$50.0M registered amount (master agreement)', false)
             ->assertSee('Penpot')->assertSee('Quant-UX')
             ->assertSee('db-prov--reviewed', false)->assertSee('db-prov--ai', false)
             // No AI-coding column in the list (owner, 2026-10-21): the entry page keeps it.
             ->assertDontSee('Possible opportunity')->assertDontSee('<th>AI coding</th>', false)
             ->assertSee('db-analysis-tag', false)
             // The rating, out of 10, and a Calculated mark on its column that OPENS onto the
             // formula (owner, 2026-10-21: clicking it did nothing); no rating reads "—".
             ->assertSee('6 / 10')->assertSee('—')
             ->assertSee('<th class="db-num">Rating <details class="db-prov db-prov--derived db-prov--compact" data-db-prov>', false)
             ->assertSee('Out of 10, with the same fixed bands every day')
             ->assertSee('$10M or more 3, $1M to $10M 2, $100K to $1M 1', false)
             ->assertSee('Not a licensed product');
    }

    public function test_the_filters_and_sorts_are_forwarded_to_the_one_reader(): void
    {
        $this->api(['/oce/opportunities' => self::list([self::upcoming()])]);
        $this->get('/sites/digital-services/opportunities?sort=value&kind=upcoming&build_ai=1&oss=1&within=6&org=170010858&purchase=software-licence&value_min=1000000')
             ->assertOk()->assertSee('Likely replaces <a href="http://localhost/procurement/contract/CT1-858-20268802626">CT1-858-20268802626</a> (suggested match)', false)
             // Identity off: no form to suggest through, so no link.
             ->assertSee('None on record')->assertDontSee('Add an alternative');
        $uri = $this->uris()[0];
        foreach (['kind=upcoming', 'ai_coding=1', 'has_oss=1', 'months_max=6', 'org=170010858',
                  'purchase_kind=software-licence', 'value_min=1000000', 'sort=value', 'when=ahead'] as $p)
            $this->assertStringContainsString($p, $uri);
        $this->assertStringNotContainsString('preset=', $uri);
        // The old views' links land on the same entries: score -> the score sort ...
        $this->get('/sites/digital-services/opportunities?view=score&within=99&value_min=7');
        $uri = $this->uris()[1];
        $this->assertStringContainsString('sort=score', $uri);
        $this->assertStringNotContainsString('months_max', $uri, 'only the offered windows are forwarded');
        $this->assertStringNotContainsString('value_min', $uri);
        // ... planning -> the planning-window FILTER, soonest first.
        $this->get('/sites/digital-services/opportunities?view=planning');
        $this->assertStringContainsString('when=planning_window', $this->uris()[2]);
        $this->assertStringContainsString('sort=soonest', $this->uris()[2]);
        // Overdue is its own filter; "within N months" means nothing beside it.
        $this->get('/sites/digital-services/opportunities?when=overdue&within=6')->assertOk()
             ->assertSee('<option value="overdue" selected>', false)->assertDontSee('id="opp-within"', false);
        $this->assertStringContainsString('when=overdue', $this->uris()[3]);
        $this->assertStringNotContainsString('months_max', $this->uris()[3]);
        $this->get('/sites/digital-services/opportunities?when=any');
        $this->assertStringNotContainsString('when=', $this->uris()[4], 'any date: every entry');
    }

    public function test_an_empty_combination_says_which_filter_excludes_what(): void
    {
        $this->api(['/oce/opportunities' => self::list([], ['relaxed' => ['kind' => 362, 'when' => 49]])]);
        $this->get('/sites/digital-services/opportunities?kind=upcoming&when=planning')->assertOk()
             ->assertSee('0</strong> entries match', false)
             ->assertSee('No solicitation has its decision in 6 to 12 months.')
             ->assertSee('data-empty-explained', false)
             ->assertSee('<a href="http://localhost/sites/digital-services/opportunities?when=planning">Type: both</a> (362 entries);', false)
             ->assertSee('<a href="http://localhost/sites/digital-services/opportunities?when=any&amp;kind=upcoming">Decision: any date</a> (49 entries).', false);
    }

    public function test_add_an_alternative_goes_through_sign_in_and_back_to_the_suggestion_form(): void
    {
        $this->identity();
        $this->api(['/oce/opportunities' => self::list([self::upcoming()])]);
        $form = '/sites/digital-services/opportunities/upcoming/85827Y1387/add#add-suggest';
        $this->get('/sites/digital-services/opportunities')->assertOk()
             ->assertSee('Add an alternative')->assertDontSee('None on record')
             ->assertSee(e(route('identity.signin', ['return' => $form])), false);
        $this->signedIn()->get('/sites/digital-services/opportunities')->assertOk()
             ->assertSee('href="http://localhost' . $form . '" data-add-alternative', false);
    }

    public function test_contract_links_open_the_workspace_only_for_a_signed_in_person(): void
    {
        $this->identity();
        $this->api(['/oce/opportunities/upcoming/85827Y1387' => self::entry(self::upcoming()),
                    '/oce/opportunities/renewal/CT1-858-20268802626' => self::entry(self::renewal()),
                    '/oce/opportunities' => self::list([self::renewal(), self::upcoming()])]);
        foreach (['/sites/digital-services/opportunities/upcoming/85827Y1387',
                  '/sites/digital-services/opportunities/renewal/CT1-858-20268802626',
                  '/sites/digital-services/opportunities'] as $path) {
            $out = $this->get($path)->assertOk()
                ->assertSee('href="http://localhost/procurement/contract/CT1-858-20268802626"', false);
            $this->assertStringNotContainsString('/review/', $out->getContent(), "$path signed out links the Workspace");
            $this->signedIn()->get($path)->assertOk()
                ->assertSee('href="http://localhost/review/opportunities/renewal/CT1-858-20268802626"', false)
                ->assertDontSee('href="http://localhost/procurement/contract/CT1-858-20268802626"', false);
            $this->flushSession();
        }
        // The entry page's own "None on record" is "Add an alternative" too.
        $this->get('/sites/digital-services/opportunities/upcoming/85827Y1387')
             ->assertSee('No open-source alternative is on record for this product yet.')->assertSee('Add an alternative');
    }

    public function test_an_unavailable_list_says_so(): void
    {
        $this->api(['/oce/opportunities' => ['__status' => 500, '__body' => ['detail' => 'x']]]);
        $this->get('/sites/digital-services/opportunities')->assertOk()
             ->assertSee('The list of opportunities is not available right now.');
    }

    private static function entry(array $e, array $over = []): array
    {
        return array_replace(['available' => true, 'found' => true, 'as_of' => '2026-10-21', 'entry' => $e,
            'brief' => null, 'contributions' => ['available' => true, 'evidence' => [], 'corrections' => [],
            'reviews' => [], 'context' => []], 'contributors' => [],
            'rules' => ['link_threshold' => 0.75, 'roles' => []]], $over);
    }

    public function test_an_upcoming_entry_shows_its_suggested_link_its_ai_brief_and_what_people_added(): void
    {
        $this->api(['/oce/opportunities/upcoming/85827Y1387' => self::entry(self::upcoming(), [
            'brief' => ['kind' => 'solicitation', 'provenance' => 'ai', 'summary' => 'Figma licences for OTI designers.',
                        'checks' => ['Check the seat count.'], 'questions' => ['Was Penpot considered?'],
                        'model' => 'gemini-3.1-flash-lite', 'made_at' => '2026-10-09'],
            'contributions' => ['available' => true,
                'evidence' => [['body' => 'The renewal notice names 40 seats.', 'source_url' => 'https://a1.nyc.gov/x',
                                'credit' => 'Jane Doe', 'published_at' => '2026-10-20', 'reviewed_at' => '2026-10-20']],
                'corrections' => [['label' => 'What this buys', 'value' => 'Office productivity', 'credit' => 'a Databook User',
                                   'published_at' => '2026-10-19', 'reviewed_at' => null, 'source_url' => 'https://b.example']],
                'reviews' => [],
                'context' => [['role' => 'agency', 'role_label' => 'agency staff (unofficial)',
                               'body' => 'The team uses it for prototypes only.', 'source_url' => '',
                               'published_at' => '2026-10-20', 'reviewed_at' => '2026-10-20']]],
            'contributors' => ['Jane Doe', 'a Databook User']])]);
        $this->get('/sites/digital-services/opportunities/upcoming/85827Y1387')->assertOk()
             ->assertSee('Upcoming solicitation')
             ->assertSee('No estimate published')
             ->assertSee("Planned: PASSPort's planned date has passed, release pending")
             ->assertSee('CT1-858-20268802626')->assertSee('Suggested match')
             ->assertSee('A suggested match, not yet reviewed.')
             ->assertSee('0.94 (shown at 0.75 or above)', false)
             ->assertSee('Figma licences for OTI designers.')->assertSee('Was Penpot considered?')
             ->assertSee('gemini-3.1-flash-lite, October 9, 2026', false)
             ->assertSee('The renewal notice names 40 seats.')->assertSee('Jane Doe, reviewed 2026-10-20', false)
             ->assertSee('a Databook User, published 2026-10-19 by a trusted contributor', false)
             ->assertSee('Context from agency staff (unofficial):', false)
             ->assertSee("nothing here is an agency's position", false)
             ->assertSee('Not assessed yet for this product.')
             ->assertSee('No rating: no open-source candidate or AI-coding opportunity is on record for this product.');
    }

    public function test_a_renewal_entry_shows_its_replacement_its_ai_coding_assessment_and_the_customise_case(): void
    {
        $this->api(['/oce/opportunities/renewal/CT1-858-20268802626' => self::entry(self::renewal())]);
        $this->get('/sites/digital-services/opportunities/renewal/CT1-858-20268802626')->assertOk()
             ->assertSee('Contract up for renewal')
             ->assertSee('$633K committed', false)
             ->assertSee('85827Y1387-FIGMA FY27 RENEWAL')
             ->assertSee('suggested match, confidence 0.94', false)
             ->assertSee('Could a small City team build it with AI coding?')
             ->assertSee('Possible opportunity')
             ->assertSee('Customise an open-source alternative:', false)
             // Its own rating, part by part, under a Calculated mark that opens onto the formula.
             ->assertSee('Opportunity rating <details class="db-prov db-prov--derived" data-db-prov>', false)
             ->assertSee('6 / 10')->assertSee('points, rounded')
             ->assertSee('3.5 of 3.5')->assertSee('1.58 of 3.5')->assertSee('1 of 3')
             ->assertSee('committed value, $100K to $1M ($633K)', false)
             ->assertSee('the reviewed open-source candidate for this product')
             ->assertSee('No brief has been drafted for this entry yet.')
             ->assertSee('/sites/digital-services/products/figma', false);
    }

    public function test_an_entry_the_list_does_not_hold_is_a_404_and_a_bad_kind_never_reaches_the_api(): void
    {
        $this->api(['/oce/opportunities/renewal/CT1-000-1' => ['available' => true, 'found' => false]]);
        $this->get('/sites/digital-services/opportunities/renewal/CT1-000-1')->assertNotFound();
        $this->get('/sites/digital-services/opportunities/other/CT1-000-1')->assertNotFound();
        $this->assertCount(1, $this->uris());
    }
}
