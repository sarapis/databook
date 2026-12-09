<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * A review item page renders whatever SHAPE its proposal value has. Several queues carry an
 * object there (site-comments and page-reports {status, project, members_only},
 * contract-reviews {recommendation, value_for_money, …}, contract-annotations' values), and
 * review/item cast it to a string: every such item page was a 500 (found 2026-10-30 on
 * /review/page-reports/3). No test rendered one before; this renders each shape.
 */
class ReviewItemValueShapesTest extends TestCase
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
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_20_000000_pro_grant.php',
                  '2026_10_02_000000_add_vendor_review_role.php', '2026_10_02_100000_create_role_signin.php',
                  '2026_10_03_000000_add_trusted_role.php', '2026_11_06_000000_only_admins_sign_in_strongly.php'] as $m)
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

    private function admin(): self
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => 'ada@example.org', 'display_name' => 'Ada', 'created_at' => now()]);
        $db->table('grants')->insert(['person_id' => $id, 'role' => 'admin', 'granted_at' => now()]);
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-$id",
            'access_expires_at' => time() + 3600]]);
    }

    /** One queue's payload, as routers/review.py serves it, with this proposal value. */
    private static function queue(string $name, $value): array
    {
        return ['queue' => $name, 'mode' => 'decide', 'kind' => 'moderation',
            'question' => 'Is this report about the page right, and has it been fixed?',
            'verbs' => ['accept', 'reject', 'dismiss'],
            'verb_labels' => ['accept' => 'Fixed — tell the reporter', 'reject' => 'Not a problem', 'dismiss' => 'Spam or abuse'],
            'pair_labels' => [], 'pair_question' => '', 'amend_label' => '', 'amend_values' => [],
            'amend_lookup' => [], 'amend_text' => [], 'empty_note' => '', 'records_label' => 'The report',
            'seed' => 'database', 'queues' => [], 'terms' => [],
            'items' => [['item_id' => '3', 'subject' => 'Civil Service Reform · /t/12702',
                'proposal' => 'The series also includes 12704.', 'proposal_value' => $value,
                'confidence' => 'none', 'why' => 'a report about Code 12702',
                'evidence' => [['label' => 'Page', 'value' => '/t/12702', 'kind' => 'link', 'href' => '/t/12702'],
                    ['label' => 'Their words', 'value' => 'The series also includes 12704.', 'kind' => 'text', 'href' => '']],
                'records' => [], 'record_columns' => [], 'records_note' => '', 'amend_options' => [],
                'links' => [], 'history' => [], 'decision' => null, 'in_seed' => false, 'my_answer' => null]]];
    }

    public static function shapes(): array
    {
        return [
            'page-reports: an object' => ['page-reports', ['status' => 'pending', 'project' => 'civil-service-reform', 'members_only' => false]],
            'site-comments: an object' => ['site-comments', ['status' => 'published', 'project' => 'digital-services', 'members_only' => false]],
            'contract-reviews: a nested object' => ['contract-reviews', ['recommendation' => 'rebid', 'value_for_money' => 2, 'tags' => ['a', 'b']]],
            'a list' => ['contract-annotations', ['CT1-1', 'CT1-2']],
            'null' => ['page-reports', null],
            'a string' => ['program-names', 'program'],
            'a number' => ['org-names', 170010841],
        ];
    }

    #[\PHPUnit\Framework\Attributes\DataProvider('shapes')]
    public function test_an_item_page_renders_whatever_shape_its_value_has(string $queue, $value): void
    {
        $this->api(self::queue($queue, $value));
        $this->admin()->get("/review/$queue/3")->assertOk()
            ->assertSee('The series also includes 12704.')->assertSee('Fixed — tell the reporter');
    }
}
