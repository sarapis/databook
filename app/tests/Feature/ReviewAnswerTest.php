<?php

namespace Tests\Feature;

use App\Http\Middleware\VerifyCsrfToken;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * Volunteers answer data tasks; moderators see every answer side by side
 * (docs/VOLUNTEER-TRUST-TIERS-PLAN.md PR 3). The api decides who may answer
 * which queue (api/tests/test_data_answers.py); these pin what the app renders
 * from its payload and what it relays. The stub answers every call with one
 * body, so each test serves the payload its page reads.
 */
class ReviewAnswerTest extends TestCase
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
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_02_000000_add_vendor_review_role.php', '2026_10_02_100000_create_role_signin.php',
                  '2026_10_03_000000_add_trusted_role.php', '2026_10_20_000000_pro_grant.php', '2026_11_06_000000_only_admins_sign_in_strongly.php'] as $m)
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

    /** The recording stub api, answering every call with `$answer`. */
    private function api(array $answer): void
    {
        $this->log = tempnam(sys_get_temp_dir(), 'apirec');
        $this->body = tempnam(sys_get_temp_dir(), 'apibody');
        file_put_contents($this->body, json_encode($answer));
        $env = ['API_RECORDER_LOG' => $this->log, 'API_RECORDER_STATUS' => '200', 'API_RECORDER_BODY' => $this->body];
        $port = null;
        $port = $this->startStubApi($env);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private function calls(): int
    {
        return count(array_filter(explode("\n", (string) file_get_contents($this->log))));
    }

    /** A person with these roles, signed in. Returns their id. */
    private function person(string $name, array $roles): int
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => $name, 'created_at' => now()]);
        foreach ($roles as $r)
            $db->table('grants')->insert(['person_id' => $id, 'role' => $r, 'granted_at' => now()]);
        return $id;
    }

    private function signedInAs(int $id): self
    {
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-$id",
            'access_expires_at' => time() + 3600]]);
    }

    private function recorded(): array
    {
        $lines = array_filter(explode("\n", (string) file_get_contents($this->log)));
        return array_map(fn ($l) => json_decode($l, true), array_values($lines));
    }

    private function dataQueue(string $mode, ?array $mine = null): array
    {
        return ['queue' => 'org-vendors', 'mode' => $mode, 'kind' => 'data', 'question' => 'Same entity?',
            'verbs' => ['accept', 'reject'], 'verb_labels' => ['accept' => 'Yes, same', 'reject' => 'No, different'],
            'pair_labels' => [], 'records_label' => 'Contracts it matched', 'seed' => 'api/seed/x.csv',
            'items' => [['item_id' => '17', 'subject' => 'Civic Org', 'proposal' => 'CIVIC ORG INC',
                'proposal_value' => '99', 'confidence' => 'medium', 'why' => 'suffix match',
                'evidence' => [], 'records' => [], 'record_columns' => [], 'records_note' => '',
                'links' => [], 'history' => [], 'decision' => null, 'in_seed' => false, 'my_answer' => $mine]],
            'queues' => [], 'terms' => []];
    }

    /** A licence-replacement item, as the api serves it (owner audit, 2026-10-05). */
    private function licenceQueue(): array
    {
        return ['queue' => 'license-replacements', 'mode' => 'decide', 'kind' => 'data',
            'question' => 'Is this open-source product a viable replacement?',
            'verbs' => ['accept', 'reject', 'amend'], 'verb_labels' => ['accept' => 'Yes', 'reject' => 'No', 'amend' => 'Amend to the candidate above'],
            'pair_labels' => ['Licensed product', 'Open-source candidate'], 'pair_question' => 'A replacement?',
            'amend_label' => 'Confidence', 'amend_values' => ['strong', 'partial', 'adjacent'],
            'records_label' => 'Contracts it matched', 'seed' => 'api/seed/x.csv',
            'items' => [['item_id' => 'Office', 'subject' => 'Microsoft Office 365', 'proposal' => 'LibreOffice',
                'proposal_value' => 'LibreOffice', 'confidence' => 'high', 'why' => 'catalogue match',
                'evidence' => [['label' => 'Catalogue confidence', 'value' => 'partial', 'kind' => 'text', 'href' => null]],
                'records' => [], 'record_columns' => [], 'records_note' => '',
                'links' => [], 'history' => [], 'decision' => null, 'in_seed' => false, 'my_answer' => null]],
            'queues' => [], 'terms' => []];
    }

    public function test_a_licence_replacement_is_amended_to_its_own_values(): void
    {
        $this->api($this->licenceQueue());
        $page = $this->signedInAs($this->person('Rae', ['reviewer']))->get('/review/license-replacements/Office')->assertOk();
        $page->assertSee('<label class="form-label" for="amend-value"', false)->assertSee('>Confidence</label>', false)
            ->assertSee('<option value="partial"  selected >', false)       // the item's current confidence
            ->assertSee('<option value="strong"', false)
            ->assertDontSee('<option value="program"', false)
            ->assertSee('A replacement?')->assertDontSee('same&nbsp;entity?', false);
    }

    public function test_a_queue_that_serves_no_amend_values_offers_no_amend(): void
    {
        $q = $this->licenceQueue();
        $q['amend_values'] = [];
        $this->api($q);
        $this->signedInAs($this->person('Rae', ['reviewer']))->get('/review/license-replacements/Office')->assertOk()
            ->assertDontSee('name="value"', false)->assertDontSee('value="amend"', false);
    }

    public function test_an_empty_queue_says_so_and_a_comparison_queue_names_its_sides(): void
    {
        $q = $this->licenceQueue();
        $this->api(['items' => []] + $q);
        $this->signedInAs($this->person('Rae', ['reviewer']))->get('/review/license-replacements')->assertOk()
            ->assertSee('Nothing to review in this queue right now')->assertDontSee('<th>Kind</th>', false);
    }

    public function test_a_comparison_queue_table_uses_its_own_column_names(): void
    {
        $this->api($this->licenceQueue());
        $this->signedInAs($this->person('Rae', ['reviewer']))->get('/review/license-replacements')->assertOk()
            ->assertSee('<th>Licensed product</th>', false)->assertSee('<th>Open-source candidate</th>', false)
            ->assertDontSee('<th>Kind</th>', false)->assertDontSee('Committed');
    }

    public function test_the_redesigned_item_page(): void
    {
        // Owner design audit, 2026-10-05.
        $q = $this->licenceQueue();
        $q['items'][0]['evidence'] = [
            ['label' => 'Licensed product', 'value' => 'Microsoft Office 365', 'kind' => 'text', 'href' => null],   // repeats the subject
            ['label' => 'Government adopters', 'value' => '156', 'kind' => 'number', 'href' => null],
            ['label' => 'Kind', 'value' => 'oss-replacement', 'kind' => 'text', 'href' => null],
            ['label' => 'Source', 'value' => 'https://github.com/tdf/libreoffice-metadata', 'kind' => 'text', 'href' => null],
        ];
        $q['items'][0]['decision'] = ['verb' => 'reject', 'actor' => 'Rae', 'value' => null];
        $q['items'][] = ['item_id' => 'Acrobat', 'subject' => 'Adobe Acrobat', 'proposal' => 'PDF Arranger'] + $q['items'][0];
        $q['items'][1]['decision'] = null;
        $this->api($q);
        $page = $this->signedInAs($this->person('Rae', ['reviewer']))->get('/review/license-replacements/Acrobat')->assertOk();
        $page->assertSee('<title>Adobe Acrobat · License replacements · Databook', false)
            ->assertSee('&larr; License replacements', false)->assertDontSee('&larr; license-replacements', false)
            ->assertSee('Item 2 of 2')->assertSee('&middot; 1 open', false)
            ->assertSee('href="' . route('review.item', ['license-replacements', 'Office']) . '">&larr; Previous', false)
            ->assertSee('<h1 class="mb-3"', false)->assertSee('Is this open-source product a viable replacement?')
            ->assertSee('<label class="form-label" for="decision-note"', false)
            ->assertSee('<label class="visually-hidden" for="link-url">', false);

        $page = $this->get('/review/license-replacements/Office')->assertOk();
        // numbers are tiles; words and links are facts; a repeat of the subject is dropped
        $page->assertSee('<div class="db-stat-value">156</div>', false)
            ->assertDontSee('<div class="db-stat-value">oss-replacement</div>', false)
            ->assertSee('<dd class="mb-0"', false)->assertSee('oss-replacement')
            ->assertSee('href="https://github.com/tdf/libreoffice-metadata"', false)
            ->assertDontSee('<dt class="text-muted" style="font-size: var(--db-text-2xs); font-weight: var(--db-weight-semibold); text-transform: uppercase; letter-spacing: var(--db-tracking-caps); padding-top: 2px;">Licensed product</dt>', false)
            // the decision in the queue's words, and the current button marked
            ->assertSee('Decided: <strong>No</strong>, by Rae.', false)
            ->assertSee('value="reject" type="submit" aria-pressed="true"', false)
            ->assertSee('value="accept" type="submit" aria-pressed="false"', false)
            ->assertSee('Skip to next open', false);
    }

    public function test_a_volunteer_gets_an_answer_form_and_no_reviewers_tools(): void
    {
        $this->api($this->dataQueue('answer'));
        $page = $this->signedInAs($this->person('Val', ['volunteer']))->get('/review/org-vendors/17')->assertOk();
        $page->assertSee('Your answer')->assertSee('action="' . route('review.answer', ['org-vendors', '17']) . '"', false)
            ->assertSee('Yes, same')->assertSee('name="source_url"', false)
            ->assertDontSee('Your decision')->assertDontSee('Related links')
            ->assertDontSee('action="' . route('review.decide', ['org-vendors', '17']) . '"', false);
    }

    public function test_a_volunteer_sees_their_own_answer_is_waiting(): void
    {
        $this->api($this->dataQueue('answer', ['id' => 3, 'verb' => 'accept', 'value' => null, 'status' => 'pending', 'created_at' => 'now']));
        $this->signedInAs($this->person('Val', ['volunteer']))->get('/review/org-vendors/17')->assertOk()
            ->assertSee('waiting for a moderator')->assertSee('Answering again replaces it.');
    }

    public function test_an_answer_is_relayed_to_the_api_with_its_note_and_source(): void
    {
        $this->api(['ok' => true]);
        $this->withoutMiddleware(VerifyCsrfToken::class)
            ->signedInAs($this->person('Val', ['volunteer']))
            ->post('/review/org-vendors/17/answer', ['verb' => 'reject', 'note' => 'different EIN',
                'source_url' => 'https://example.org/ein', 'proposal_sig' => 'a1b2c3d4e5f60718'])
            ->assertRedirect(route('review.queue', ['org-vendors']));
        $calls = array_values(array_filter($this->recorded(), fn ($c) => str_contains($c['uri'] ?? '', '/answers')));
        $this->assertCount(1, $calls);
        $this->assertStringEndsWith('/review/queues/org-vendors/answers', $calls[0]['uri']);
        // the proposal the page showed goes with it (review 2026-11-14 M8)
        $this->assertSame(['item_id' => '17', 'verb' => 'reject', 'value' => null, 'note' => 'different EIN',
            'source_url' => 'https://example.org/ein', 'proposal_sig' => 'a1b2c3d4e5f60718'], $calls[0]['body']);
    }

    public function test_a_moderator_accepts_one_named_answer_per_row(): void
    {
        $this->api(['queue' => 'data-answers', 'mode' => 'decide', 'kind' => 'moderation',
            'question' => 'Is this answer right?', 'verbs' => ['accept', 'reject'],
            'verb_labels' => ['accept' => 'Accept this answer', 'reject' => 'Reject every answer'],
            'pair_labels' => [], 'records_label' => "Volunteers' answers", 'seed' => '',
            'items' => [['item_id' => 'org-vendors:17', 'subject' => 'Civic Org', 'proposal' => 'CIVIC ORG INC',
                'proposal_value' => '99', 'proposal_sig' => 'feedfacecafebeef', 'confidence' => 'medium',
                'why' => 'suffix match', 'evidence' => [],
                'records' => [
                    ['answer_id' => 41, 'who' => 'Vee', 'answer' => 'Yes', 'note' => 'same EIN', 'source' => 'https://example.org/a', 'sent' => 'x'],
                    ['answer_id' => 42, 'who' => 'Wes', 'answer' => 'No', 'note' => '', 'source' => '', 'sent' => 'y']],
                'record_columns' => [], 'records_note' => '', 'links' => [], 'history' => [], 'decision' => null,
                'in_seed' => false, 'my_answer' => null]],
            'queues' => [], 'terms' => []]);
        $page = $this->signedInAs($this->person('Mo', ['reviewer']))->get('/review/data-answers/org-vendors:17')->assertOk();
        $page->assertSeeInOrder(["Volunteers' answers", 'Vee', 'name="value" value="41"', 'Wes', 'name="value" value="42"'], false)
            ->assertSee('Reject every answer')->assertDontSee('Related links')
            // the generic Accept (which would name no answer) is not offered
            ->assertDontSee('>Accept this answer<', false);
        // every form that decides posts the proposal this page showed (review 2026-11-14 M8):
        // the two named accepts and the reject
        $this->assertSame(3, substr_count($page->getContent(), 'name="proposal_sig" value="feedfacecafebeef"'));
    }

    // ── trusted volunteers and spot checks (PR 4) ────────────────────────────

    public function test_a_trusted_volunteer_is_told_their_answer_counts_at_once(): void
    {
        $this->api(array_merge($this->dataQueue('answer'), ['trusted' => true]));
        $this->signedInAs($this->person('Tia', ['volunteer']))->get('/review/org-vendors/17')->assertOk()
            ->assertSee('You are trusted for this queue')->assertDontSee('A moderator checks your answer');
    }

    public function test_a_counted_answer_says_so(): void
    {
        $this->api(['ok' => true, 'counted' => true]);
        $this->withoutMiddleware(VerifyCsrfToken::class)
            ->signedInAs($this->person('Tia', ['volunteer']))
            ->post('/review/org-vendors/17/answer', ['verb' => 'accept'])
            ->assertSessionHas('counted', '17')->assertSessionMissing('answered');
    }

    public function test_a_spot_check_offers_confirm_and_an_overturn_on_its_own_queue(): void
    {
        $this->api(['queue' => 'data-answers', 'mode' => 'decide', 'kind' => 'moderation',
            'question' => 'Is this answer right?', 'verbs' => ['accept', 'reject'],
            'verb_labels' => ['accept' => 'Accept this answer', 'reject' => 'Reject every answer'],
            'pair_labels' => [], 'records_label' => "Volunteers' answers", 'seed' => '',
            'items' => [['item_id' => 'check:41', 'subject' => 'Civic Org', 'proposal' => 'CIVIC ORG INC',
                'proposal_value' => '99', 'confidence' => 'medium', 'why' => 'suffix match', 'evidence' => [],
                'records' => [['answer_id' => 41, 'who' => 'Tia', 'answer' => 'Yes', 'note' => '', 'source' => '',
                    'sent' => 'x', 'check' => true, 'of_queue' => 'org-vendors', 'of_item' => '17']],
                'record_columns' => [], 'records_note' => 'Spot check', 'links' => [], 'history' => [],
                'decision' => null, 'in_seed' => false, 'my_answer' => null]],
            'queues' => [], 'terms' => []]);
        $page = $this->signedInAs($this->person('Mo', ['reviewer']))->get('/review/data-answers/check:41')->assertOk();
        $page->assertSee('Spot check of a trusted answer')->assertSee('>Confirm<', false)
            ->assertSee('href="' . route('review.item', ['org-vendors', '17']) . '"', false)
            ->assertDontSee('Reject every answer');
    }
}
