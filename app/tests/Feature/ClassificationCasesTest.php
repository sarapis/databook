<?php

namespace Tests\Feature;

use App\Http\Middleware\VerifyCsrfToken;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * Group H classification cases (docs/GROUP-H-CLASSIFIER-CURATION-PLAN.md §3): the two
 * Digital Services queues the classifier runs fill. The api decides who decides and
 * what a decision writes (api/tests/test_classification_cases.py); these pin what the
 * app renders from its payload and what it relays: an empty queue says WHICH empty, a
 * publisher may be typed as well as picked, a ruling is chosen from the owner's list.
 */
class ClassificationCasesTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const ISS = 'https://accounts.test/';

    private $server;
    private string $log = '';
    private string $body = '';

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
        // pro_grant arrives with main's identity work: run it where it exists.
        $migrations = array_values(array_filter(['2026_10_01_000000_create_accounts_tables.php', '2026_10_20_000000_pro_grant.php',
            '2026_10_02_000000_add_vendor_review_role.php', '2026_10_02_100000_create_role_signin.php',
            '2026_10_03_000000_add_trusted_role.php', '2026_11_06_000000_only_admins_sign_in_strongly.php'], fn ($m) => file_exists(database_path("migrations/$m"))));
        foreach ($migrations as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
    }

    protected function tearDown(): void
    {
        if ($this->server) {
            proc_terminate($this->server);
            proc_close($this->server);
        }
        foreach ([$this->log, $this->body] as $f)
            if ($f && file_exists($f))
                unlink($f);
        parent::tearDown();
    }

    private function api(array $answer): void
    {
        $this->log = tempnam(sys_get_temp_dir(), 'apirec');
        $this->body = tempnam(sys_get_temp_dir(), 'apibody');
        file_put_contents($this->body, json_encode($answer));
        $port = $this->startStubApi(['API_RECORDER_LOG' => $this->log, 'API_RECORDER_STATUS' => '200',
            'API_RECORDER_BODY' => $this->body]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private function reviewer(): self
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => 'rae@example.org', 'display_name' => 'Rae', 'created_at' => now()]);
        $db->table('grants')->insert(['person_id' => $id, 'role' => 'reviewer', 'granted_at' => now()]);
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-$id",
            'access_expires_at' => time() + 3600]]);
    }

    private function recorded(): array
    {
        $lines = array_filter(explode("\n", (string) file_get_contents($this->log)));
        return array_map(fn ($l) => json_decode($l, true), array_values($lines));
    }

    /** The publisher-cases payload as the api serves it. */
    public static function publisherQueue(): array
    {
        return ['queue' => 'publisher-cases', 'mode' => 'decide', 'kind' => 'data',
            'question' => 'Who publishes this product line?',
            'verbs' => ['amend', 'accept', 'reject'],
            'verb_labels' => ['amend' => 'Publisher is the one chosen or typed above',
                'accept' => 'Two publishers: keep it as its own product line', 'reject' => 'Not a product (a generic name)'],
            'pair_labels' => [], 'pair_question' => '', 'amend_label' => 'Publisher', 'amend_values' => [],
            'amend_lookup' => [['IBM', 'IBM'], ['IBM SPSS', 'IBM SPSS'], ['Oracle', 'Oracle']],
            'amend_text' => ['label' => 'Or type the publisher', 'placeholder' => 'e.g. Esri',
                'hint' => 'The company that makes the product, never the reseller that sells it. A line belongs to one publisher: when it bundles two makers’ products, choose the main one, or keep it as its own product line.'],
            'empty_note' => '', 'records_label' => 'Products and vendors in this product line',
            'seed' => 'api/seed/license_family_publisher.csv',
            'items' => [['item_id' => 'IBM SPSS', 'subject' => 'IBM SPSS', 'proposal' => 'Publisher not known',
                'proposal_value' => null, 'confidence' => 'none', 'why' => 'no maker recorded',
                'evidence' => [['label' => 'value', 'value' => '$0.5M', 'kind' => 'money', 'href' => ''],
                    ['label' => 'Product lines', 'value' => '1', 'kind' => 'number', 'href' => ''],
                    ['label' => 'Why the rules could not decide', 'value' => 'no maker recorded', 'kind' => 'text', 'href' => '']],
                'records' => [['what' => 'Product line', 'name' => 'IBM SPSS', 'contracts' => 10],
                    ['what' => 'Vendor', 'name' => 'IBM CORP', 'contracts' => 6]],
                'record_columns' => [['what', '', 'left'], ['name', 'Name', 'left'], ['contracts', 'Contracts', 'right']],
                'records_note' => 'Every product spelling in this product line, then the vendors that sold it (up to 15).',
                'amend_options' => [['IBM SPSS', 'IBM SPSS'], ['IBM', 'IBM']],
                'links' => [], 'history' => [], 'decision' => null, 'in_seed' => false, 'my_answer' => null]],
            'queues' => [], 'terms' => []];
    }

    /** The tech-scope-cases payload as the api serves it. */
    public static function techQueue(): array
    {
        return ['queue' => 'tech-scope-cases', 'mode' => 'decide', 'kind' => 'data',
            'question' => "Is this contract technology, under the owner's rulings?",
            'verbs' => ['accept', 'amend'],
            'verb_labels' => ['accept' => 'Technology', 'amend' => 'Not technology, under the ruling chosen above'],
            'pair_labels' => [], 'pair_question' => '', 'amend_label' => 'Ruling',
            'amend_values' => ['Banking or card facility', 'Water or parking meters', 'Other: not technology (say why in the note)'],
            'amend_lookup' => [], 'amend_text' => [], 'empty_note' => '', 'records_label' => 'Records',
            'seed' => 'api/seed/contract_enrichment_curated.csv',
            'items' => [['item_id' => 'CT1-001-X', 'subject' => 'OEM surge staffing consulting',
                'proposal' => 'Classifier: Technology · IT services', 'proposal_value' => 'technology',
                'confidence' => 'none', 'why' => 'consulting for a tech office',
                'evidence' => [['label' => 'Vendor', 'value' => 'ACME STAFFING LLC', 'kind' => 'text', 'href' => ''],
                    ['label' => 'value', 'value' => '$82.0M', 'kind' => 'money', 'href' => '']],
                'records' => [], 'record_columns' => [], 'records_note' => '', 'amend_options' => [],
                'links' => [], 'history' => [], 'decision' => null, 'in_seed' => false, 'my_answer' => null]],
            'queues' => [], 'terms' => []];
    }

    public function test_an_empty_queue_says_which_empty(): void
    {
        $q = ['items' => [], 'empty_note' => 'No cases yet: the classifier runs fill this queue, and none has written a case to it so far.'] + self::publisherQueue();
        $this->api($q);
        $this->reviewer()->get('/review/publisher-cases')->assertOk()
            ->assertSee('No cases yet: the classifier runs fill this queue')
            ->assertDontSee('Nothing to review in this queue right now')
            ->assertSee('<h1 class="mb-1">Publisher cases</h1>', false);
    }

    public function test_a_publisher_may_be_picked_or_typed(): void
    {
        $this->api(self::publisherQueue());
        $this->reviewer()->get('/review/publisher-cases/IBM%20SPSS')->assertOk()
            ->assertSee('<select name="value" id="amend-value"', false)
            ->assertSee('<option value="IBM"', false)
            ->assertSee('<input type="text" name="value_text" id="amend-text"', false)
            ->assertSee('Or type the publisher')->assertSee('keep it as its own product line')
            ->assertSee('value="accept" type="submit"', false)
            ->assertSee('value="amend" type="submit"', false)->assertSee('Not a product (a generic name)')
            ->assertSee('IBM CORP');
    }

    public function test_a_typed_publisher_is_relayed_in_place_of_the_picked_one(): void
    {
        $this->api(['ok' => true]);
        $this->withoutMiddleware(VerifyCsrfToken::class)->reviewer()
            ->post(route('review.decide', ['publisher-cases', 'IBM SPSS']), ['verb' => 'amend', 'value' => 'IBM SPSS',
                'value_text' => '  Magnet Forensics ', 'note' => 'the maker'])
            ->assertRedirect(route('review.queue', ['publisher-cases']));
        $calls = array_values(array_filter($this->recorded(), fn ($c) => str_contains($c['uri'] ?? '', '/decisions')));
        $this->assertCount(1, $calls);
        $this->assertSame('Magnet Forensics', $calls[0]['body']['value']);
        $this->assertSame('amend', $calls[0]['body']['verb']);
    }

    public function test_an_untyped_publisher_sends_the_picked_one(): void
    {
        $this->api(['ok' => true]);
        $this->withoutMiddleware(VerifyCsrfToken::class)->reviewer()
            ->post(route('review.decide', ['publisher-cases', 'IBM SPSS']), ['verb' => 'amend', 'value' => 'IBM', 'value_text' => ''])
            ->assertRedirect();
        $calls = array_values(array_filter($this->recorded(), fn ($c) => str_contains($c['uri'] ?? '', '/decisions')));
        $this->assertSame('IBM', $calls[0]['body']['value']);
    }

    public function test_a_technology_case_offers_the_owners_rulings_and_no_typed_value(): void
    {
        $this->api(self::techQueue());
        $this->reviewer()->get('/review/tech-scope-cases/CT1-001-X')->assertOk()
            ->assertSee('>Ruling</label>', false)
            ->assertSee('<option value="Water or parking meters"', false)
            ->assertDontSee('name="value_text"', false)
            ->assertSee('Not technology, under the ruling chosen above')->assertSee('$82.0M');
    }
}
