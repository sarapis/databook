<?php

namespace Tests\Feature;

use App\Custom\FollowEmailSamples;
use App\Mail\FollowUpdateMail;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Mail;
use Tests\TestCase;

/**
 * /admin/emails (FollowEmailsAdmin): the follow emails rendered with sample data, HTML and plain
 * text, the X-Databook-Mail header naming each, and the api's counts by type over 7 and 30 days.
 * The api is the recorder stub (tests/stubs/api-recorder.php).
 */
class FollowEmailsAdminTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const ISS = 'https://accounts.test/';
    /** @var resource|null */
    private $server;
    private array $tmp = [];

    protected function setUp(): void
    {
        parent::setUp();
        config([
            'identity.enabled' => true,
            'identity.issuer' => self::ISS,
            'identity.internal_base' => null,
            'cache.default' => 'array',
            'database.connections.accounts' => self::accountsConnection(),
        ]);
        DB::purge('accounts');
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_02_000000_add_vendor_review_role.php', '2026_10_02_100000_create_role_signin.php',
                  '2026_10_03_000000_add_trusted_role.php', '2026_10_20_000000_pro_grant.php', '2026_11_01_000000_project_admin_role.php', '2026_11_24_000000_access_model_roles.php', '2026_11_06_000000_only_admins_sign_in_strongly.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
    }

    protected function tearDown(): void
    {
        if ($this->server)
            self::stopStubApi($this->server);
        foreach ($this->tmp as $f)
            @unlink($f);
        parent::tearDown();
    }

    private function person(string $name, array $roles = []): int
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => strtolower($name) . '@example.org', 'display_name' => $name, 'created_at' => now()]);
        $db->table('identity')->insert(['person_id' => $id, 'issuer' => self::ISS,
            'subject' => sprintf('00000000-0000-4000-8000-%012d', $id), 'email' => strtolower($name) . '@example.org',
            'email_verified_at' => now(), 'linked_at' => now(), 'last_seen_at' => now()]);
        foreach ($roles as $r) {
            [$role, $sc] = array_pad(explode('@', $r, 2), 2, null);
            $db->table('grants')->insert(['person_id' => $id, 'role' => $role, 'scope' => $sc, 'granted_at' => now()]);
        }
        return $id;
    }

    private function asPerson(int $id): self
    {
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-$id", 'access_expires_at' => time() + 3600]]);
    }

    private function api(array $routes): void
    {
        $f = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($f, json_encode($routes));
        $log = tempnam(sys_get_temp_dir(), 'apirec');
        $this->tmp = [$f, $log];
        $port = $this->startStubApi(['API_RECORDER_LOG' => $log, 'API_RECORDER_ROUTES' => $f]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private const STATS = ['active' => 3, 'emails' => [
        '7' => ['confirm_requested' => 4, 'confirmed' => 3, 'welcome' => 3, 'digest' => 12, 'immediate' => 5, 'stopped' => 1],
        '30' => ['confirm_requested' => 9, 'confirmed' => 7, 'welcome' => 7, 'digest' => 48, 'immediate' => 1234, 'stopped' => 2],
    ]];

    // ── who may open it ────────────────────────────────────────────────────

    public function test_only_an_admin_may_open_it(): void
    {
        $this->get('/admin/emails')->assertRedirect('/sign-in?return=%2Fadmin%2Femails');
        foreach (['moderator', 'ai', 'manager@project:ops', 'project-admin@project:ops'] as $r)
            $this->asPerson($this->person('P' . strtok($r, '@'), [$r]))->get('/admin/emails')->assertForbidden();
    }

    // ── what it shows ──────────────────────────────────────────────────────

    public function test_it_shows_the_counts_and_every_email_in_html_and_plain_text(): void
    {
        $this->api(['/restricted/follows/stats' => self::STATS]);
        $res = $this->asPerson($this->person('Ada', ['admin']))->get('/admin/emails')->assertOk()
            ->assertHeader('Cache-Control', 'no-store, private');
        $html = $res->getContent();
        $row = function (string $label) use ($html) {
            $at = strpos($html, "<strong>$label</strong>");
            $this->assertNotFalse($at, $label);
            return strip_tags(substr($html, $at, strpos($html, '</tr>', $at) - $at));
        };
        $this->assertMatchesRegularExpression('/Digests sent.*\b12\b.*\b48\b/s', $row('Digests sent'));
        $this->assertMatchesRegularExpression('/\b5\b.*1,234/s', $row('Right-away emails sent'));
        $this->assertMatchesRegularExpression('/\b4\b.*\b9\b/s', $row('Confirmations requested'));
        foreach (['Confirmed', 'Welcomes', 'Follows stopped'] as $l)
            $row($l);

        // Each email: its subject, its Resend tag, its HTML (in a sandboxed frame) and its text.
        foreach (['confirm' => 'Confirm your Databook updates: Emergency Medical Specialist-EMT',
                  'welcome' => 'You are following Emergency Medical Specialist-EMT on Databook',
                  'digest' => 'Your Databook updates today (2)'] as $type => $subject) {
            $at = strpos($html, 'id="email-' . $type . '"');
            $this->assertNotFalse($at, $type);
            $card = substr($html, $at, strpos($html, '</section>', $at) - $at);
            $this->assertStringContainsString(e($subject), $card, $type);
            $this->assertStringContainsString('X-Databook-Mail: follow-' . $type, $card, $type);
            $this->assertMatchesRegularExpression('/<iframe [^>]*sandbox [^>]*srcdoc="&lt;/', $card, "$type: the HTML, escaped into a sandboxed frame");
            $this->assertStringContainsString('<pre ', $card, "$type: the plain text");
        }
        $this->assertStringNotContainsString('id="email-immediate"', $html, 'no sample of an email that is no longer sent');
        // The fixtures' updates, the same sentences the real send renders (FollowTest's journey).
        $this->assertStringContainsString('names were certified to Fire Department (FDNY) on November 20, 2026, up to list number 240.', $html);
        $this->assertStringContainsString('an application window opens January 5, 2027', $html);
        // No real address and no working link: the readers' addresses are never shown, every stop
        // and manage link carries the all-zero sample signature.
        $this->assertStringNotContainsString('digest@example.org', $html);
        $this->assertStringNotContainsString('now@example.org', $html);
        $this->assertStringNotContainsString('6a57aa387bd25c13d67d182c6a64bf25', $html, "a fixture's real-shaped stop signature");
        $this->assertStringContainsString(e(route('follow.off', ['id' => 1, 'sig' => FollowEmailSamples::SAMPLE_SIG])), $html);
    }

    public function test_the_previews_render_without_the_api_and_say_the_counts_are_missing(): void
    {
        $this->api([]);         // the stub answers 404 for everything
        $this->asPerson($this->person('Ada', ['admin']))->get('/admin/emails')->assertOk()
            ->assertSee('The counts could not be read from the API')
            ->assertSee('id="email-digest"', false);
    }

    public function test_every_sample_is_the_real_mailable_with_its_tag(): void
    {
        foreach (array_keys(FollowEmailSamples::TYPES) as $type) {
            $m = FollowEmailSamples::make($type);
            $this->assertSame('follow-' . $type, $m->headers()->text['X-Databook-Mail'], $type);
            $this->assertSame([], $m->envelope()->tags, $type);
            $this->assertNotSame('', trim(FollowEmailSamples::text($m)), $type);
            $this->assertStringContainsString('databook.nyc', $m->render(), $type);
        }
        $this->assertNull(FollowEmailSamples::make('broadcast'));
    }

    // ── how they are named in Resend's log ─────────────────────────────

    public function test_each_follow_email_names_itself_in_a_header_and_goes_by_smtp_unchanged(): void
    {
        // Resend's SMTP has no tag header (docs: send-with-smtp, read 2026-11-25): the header shows in
        // each email's detail in the shared log, and sending by Resend's API is the owner's call (#1473).
        Mail::fake();
        foreach (array_keys(FollowEmailSamples::TYPES) as $type)
            Mail::to('reader@example.org')->send(FollowEmailSamples::make($type));
        $seen = [];
        foreach ([\App\Mail\TitleFollowConfirmMail::class, \App\Mail\FollowWelcomeMail::class, FollowUpdateMail::class] as $class)
            Mail::assertSent($class, function ($m) use (&$seen) {
                $seen[] = $m->headers()->text['X-Databook-Mail'];
                return true;
            });
        sort($seen);
        // One email a day (§3b): no right-away email, so no sample of one.
        $this->assertSame(['follow-confirm', 'follow-digest', 'follow-welcome'], $seen);
        $this->assertStringNotContainsString("'follow'", file_get_contents(config_path('mail.php')), 'no separate follow mailer');
    }
}
