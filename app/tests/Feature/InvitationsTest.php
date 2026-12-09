<?php

namespace Tests\Feature;

use App\Identity\AuthentikInvitations;
use App\Identity\Invitations;
use App\Mail\InvitationMail;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;
use Illuminate\Support\Facades\Mail;
use RuntimeException;
use Tests\TestCase;

/**
 * Invitations to create an account (owner, 2026-10-16): /admin/people's "Invite people"
 * form, App\Identity\Invitations and the public /invite/{token} link.
 */
class InvitationsTest extends TestCase
{
    private const ISS = 'https://accounts.test/';
    private const SIGNUP = 'https://accounts.test/if/flow/databook-enrollment/';
    private const FLOW_PK = '7b6f5c4d-3e2f-4a1b-9c8d-0e1f2a3b4c5d';

    /** Authentik's API, faked: URL substrings in $akFail answer 500; every call is logged. */
    private array $akFail = [];
    private array $akCalls = [];
    private int $akSeq = 0;

    protected function setUp(): void
    {
        parent::setUp();
        config([
            'identity.enabled' => true,
            'identity.issuer' => self::ISS,
            'identity.signup_url' => self::SIGNUP,
            'identity.internal_base' => null,
            'identity.authentik_api_token' => 'sync-token',
            'cache.default' => 'array',
            'apis.fapi_entry' => 'http://127.0.0.1:1',
            'database.connections.accounts' => self::accountsConnection(),
        ]);
        DB::purge('accounts');
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_02_100000_create_role_signin.php', '2026_10_03_000000_add_trusted_role.php',
                  '2026_10_07_000000_create_volunteer_application.php', '2026_10_08_000000_project_scoped_grants.php',
                  '2026_10_16_000000_create_invitation.php', '2026_10_16_100000_add_invitation_authentik.php',
                  '2026_10_16_200000_add_invitation_project.php', '2026_10_20_000000_pro_grant.php', '2026_11_01_000000_project_admin_role.php', '2026_11_24_000000_access_model_roles.php', '2026_11_06_000000_only_admins_sign_in_strongly.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
        Mail::fake();
        Http::fake(function ($request) {
            $url = $request->url();
            $this->akCalls[] = ['method' => $request->method(), 'path' => preg_replace('#^https://accounts\.test/api/v3#', '', $url), 'body' => $request->data()];
            foreach ($this->akFail as $f)
                if (str_contains($url, $f))
                    return Http::response('nope', 500);
            if (str_contains($url, '/flows/instances/'))
                return Http::response(['results' => [['pk' => self::FLOW_PK, 'slug' => 'databook-enrollment']]]);
            if (str_contains($url, '/stages/invitation/invitations/'))
                return $request->method() === 'POST'
                    ? Http::response(['pk' => sprintf('00000000-0000-4000-8000-%012d', ++$this->akSeq)], 201)
                    : Http::response('', 204);
            if (str_contains($url, '/core/users/?'))
                return Http::response(['results' => [['pk' => 42]]]);
            if (preg_match('#/core/groups/\?name=([a-z-]+)#', $url, $m))
                return Http::response(['results' => [['pk' => 'pk-' . $m[1]]]]);
            if (str_contains($url, '/add_user/') || str_contains($url, '/remove_user/'))
                return Http::response('', 204);
            return Http::response('not faked', 500);
        });
    }

    // ── helpers ────────────────────────────────────────────────────────────

    private function person(string $email, string $name = 'Ada Admin', string $subject = '11111111-1111-4111-8111-111111111111'): int
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => $email, 'display_name' => $name, 'created_at' => now()]);
        $db->table('identity')->insert(['person_id' => $id, 'issuer' => self::ISS, 'subject' => $subject,
            'email' => $email, 'email_verified_at' => now(), 'linked_at' => now(), 'last_seen_at' => now()]);
        return $id;
    }

    private function admin(): int
    {
        $id = $this->person('ada@databook.test');
        DB::connection('accounts')->table('grants')->insert(['person_id' => $id, 'role' => 'admin', 'granted_at' => now()]);
        return $id;
    }

    private function as(int $id): self
    {
        return $this->withSession(['identity' => ['person_id' => $id, 'access_expires_at' => time() + 3600]]);
    }

    private function invite(int $admin, string $emails, string $message = 'Come help us read contracts.', string $role = '', string $scope = '')
    {
        return $this->as($admin)->withoutMiddleware(\App\Http\Middleware\VerifyCsrfToken::class)
            ->post('/admin/people/invite', ['emails' => $emails, 'message' => $message, 'invite_role' => $role, 'invite_scope' => $scope]);
    }

    private function authentik(array $fail = []): \ArrayObject
    {
        $this->akFail = $fail;
        return new \ArrayObject();
    }

    private function akCalls(string $method, string $part): array
    {
        return array_values(array_filter($this->akCalls, fn ($c) => $c['method'] === $method && str_contains($c['path'], $part)));
    }

    /** The invited person's first sign-in, as Identity::callback runs it after People::signIn. */
    private function firstSignIn(string $email, string $subject = '55555555-5555-4555-8555-555555555555'): array
    {
        $id = $this->person($email, 'New Person', $subject);
        $person = DB::connection('accounts')->table('person')->where('id', $id)->first();
        return [$id, app(Invitations::class)->applyOnSignIn($person)];
    }

    private function rolesOf(int $id): array
    {
        return DB::connection('accounts')->table('grants')->where('person_id', $id)->whereNull('revoked_at')
            ->orderBy('id')->get(['role', 'scope'])->map(fn ($g) => $g->role . ($g->scope ? ':' . $g->scope : ''))->all();
    }

    private function rows()
    {
        return DB::connection('accounts')->table('invitation')->orderBy('id')->get();
    }

    /** The links sent, by address (the raw token only ever exists in the email). */
    private function links(): array
    {
        $out = [];
        Mail::assertSent(InvitationMail::class, function (InvitationMail $m) use (&$out) {
            $out[$m->to[0]['address']] = $m->link;
            return true;
        });
        return $out;
    }

    private function tokenOf(string $link): string
    {
        return substr($link, strrpos($link, '/') + 1);
    }

    /** A person following the link: the GET's page posts at once (InviteLink, review 2026-11-14 L31). */
    private function follow(string $token)
    {
        return $this->withoutMiddleware(\App\Http\Middleware\VerifyCsrfToken::class)->post("/invite/$token");
    }

    // ── who may invite ─────────────────────────────────────────────────────

    public function test_only_an_admin_may_invite(): void
    {
        $this->withoutMiddleware(\App\Http\Middleware\VerifyCsrfToken::class)
            ->post('/admin/people/invite', ['emails' => 'x@example.org'])->assertRedirect();   // signed out → sign-in
        $vol = $this->person('vol@example.org', 'Val', '22222222-2222-4222-8222-222222222222');
        DB::connection('accounts')->table('grants')->insert(['person_id' => $vol, 'role' => 'volunteer', 'granted_at' => now()]);
        $this->as($vol)->withoutMiddleware(\App\Http\Middleware\VerifyCsrfToken::class)
            ->post('/admin/people/invite', ['emails' => 'x@example.org'])->assertForbidden();
        config(['identity.enabled' => false]);
        $this->invite($this->admin(), 'x@example.org')->assertNotFound();
        Mail::assertNothingSent();
        $this->assertCount(0, $this->rows());
    }

    // ── what is sent ───────────────────────────────────────────────────────

    public function test_addresses_are_split_lowercased_and_deduplicated(): void
    {
        [$ok, $bad] = Invitations::parse("Ana@Example.org, ben@example.org;\nana@example.org  <cy@example.org>");
        $this->assertSame(['ana@example.org', 'ben@example.org', 'cy@example.org'], $ok);
        $this->assertSame([], $bad);
        [, $bad] = Invitations::parse('ana@example.org, not-an-address');
        $this->assertSame(['not-an-address'], $bad);
    }

    public function test_each_address_gets_one_email_and_the_table_keeps_only_the_tokens_hash(): void
    {
        $admin = $this->admin();
        $this->invite($admin, 'ana@example.org, ben@example.org', "Line one\nLine two")
            ->assertRedirect('/admin/people/invite')->assertSessionHas('people_ok', 'Invited ana@example.org, ben@example.org.');
        Mail::assertSent(InvitationMail::class, 2);
        $links = $this->links();
        $rows = $this->rows();
        $this->assertSame(['ana@example.org', 'ben@example.org'], $rows->pluck('email')->all());
        foreach ($rows as $r) {
            $token = $this->tokenOf($links[$r->email]);
            $this->assertMatchesRegularExpression('/^[0-9a-f]{48}$/', $token);
            $this->assertSame(hash('sha256', $token), $r->token_hash, 'only the hash is stored');
            $this->assertStringNotContainsString($token, json_encode($r), 'the table never holds a working link');
            $this->assertSame($admin, (int) $r->invited_by);
            $this->assertSame("Line one\nLine two", $r->message);
            $this->assertNotNull($r->sent_at);
            $this->assertSame(1, (int) $r->send_count);
        }
        $this->assertStringStartsWith('http', $links['ana@example.org']);
        $this->assertStringContainsString('/invite/', $links['ana@example.org']);
    }

    public function test_the_email_names_the_inviter_replies_to_them_and_escapes_the_message(): void
    {
        $this->invite($this->admin(), 'ana@example.org', '<b>Hello</b> & welcome');
        Mail::assertSent(InvitationMail::class, function (InvitationMail $m) {
            $this->assertSame('Ada Admin invited you to Databook', $m->envelope()->subject);
            $this->assertSame('ada@databook.test', $m->envelope()->replyTo[0]->address);
            $html = $m->render();
            $this->assertStringContainsString('&lt;b&gt;Hello&lt;/b&gt; &amp; welcome', $html);
            $this->assertStringNotContainsString('<b>Hello</b>', $html);
            $this->assertStringContainsString($m->link, $html);
            return true;
        });
    }

    public function test_an_address_with_an_account_or_an_open_invitation_is_skipped_and_named(): void
    {
        $admin = $this->admin();
        $this->person('member@example.org', 'Mem', '33333333-3333-4333-8333-333333333333');
        $this->invite($admin, 'ana@example.org');
        $this->invite($admin, 'Member@Example.org, ana@example.org, new@example.org')
            ->assertSessionHas('people_ok', 'Invited new@example.org. Already have an account: member@example.org.'
                . ' Already invited (use Resend below): ana@example.org.');
        Mail::assertSent(InvitationMail::class, 2);
        $this->assertSame(['ana@example.org', 'new@example.org'], $this->rows()->pluck('email')->all());
    }

    public function test_bad_input_sends_nothing(): void
    {
        $admin = $this->admin();
        $this->invite($admin, 'ana@example.org, nope')->assertSessionHas('people_error', 'Not sent: not an email address: nope.');
        $this->invite($admin, '  ')->assertSessionHas('people_error');
        $many = implode(',', array_map(fn ($i) => "p$i@example.org", range(1, Invitations::MAX_PER_SEND + 1)));
        $this->invite($admin, $many)->assertSessionHas('people_error', 'Not sent: at most 50 addresses at a time.');
        $this->invite($admin, 'ana@example.org', str_repeat('x', Invitations::MAX_MESSAGE + 1))->assertSessionHas('people_error');
        Mail::assertNothingSent();
        $this->assertCount(0, $this->rows());
    }

    public function test_a_failed_send_is_recorded_listed_as_not_sent_and_said(): void
    {
        Mail::shouldReceive('to')->andThrow(new RuntimeException('Expected response code 250 but got 535'));
        $admin = $this->admin();
        $this->invite($admin, 'ana@example.org')
            ->assertSessionHas('people_error', 'The email could not be sent to ana@example.org. They are listed below as not sent; try Resend.');
        $r = $this->rows()->first();
        $this->assertNull($r->sent_at);
        $this->assertStringContainsString('535', $r->send_error);
        $this->assertSame('not sent', app(Invitations::class)->recent()[0]->status);
    }

    // ── the link ───────────────────────────────────────────────────────────

    public function test_the_link_records_the_click_and_opens_the_sign_up(): void
    {
        $this->invite($this->admin(), 'ana@example.org');
        $token = $this->tokenOf($this->links()['ana@example.org']);
        // A GET (a mail scanner fetching every link) records nothing; its page posts the form.
        $this->get("/invite/$token")->assertOk()->assertHeader('Cache-Control', 'no-store, private')
            ->assertDontSee('googletagmanager.com', false)->assertSee('<meta name="referrer" content="no-referrer">', false)  // review 2026-11-20 M1
            ->assertSee('action="http://localhost/invite/' . $token . '"', false)
            ->assertSee("document.getElementById('inviteOpen').submit();", false);
        $this->assertNull($this->rows()->first()->clicked_at, 'a GET marked the invitation opened');
        $this->follow($token)->assertRedirect(self::SIGNUP . '?itoken=00000000-0000-4000-8000-000000000001');
        $first = $this->rows()->first()->clicked_at;
        $this->assertNotNull($first);
        $this->travel(5)->minutes();
        $this->follow($token)->assertRedirect(self::SIGNUP . '?itoken=00000000-0000-4000-8000-000000000001');
        $this->assertSame($first, $this->rows()->first()->clicked_at, 'the FIRST click is kept');
        $this->assertSame('opened', app(Invitations::class)->recent()[0]->status);
    }

    public function test_an_unknown_or_withdrawn_link_says_so_and_still_offers_the_sign_up(): void
    {
        $admin = $this->admin();
        $this->invite($admin, 'ana@example.org');
        $token = $this->tokenOf($this->links()['ana@example.org']);
        $id = $this->rows()->first()->id;
        $this->as($admin)->withoutMiddleware(\App\Http\Middleware\VerifyCsrfToken::class)
            ->post("/admin/people/invitations/$id/revoke")->assertSessionHas('people_ok');
        $res = $this->get("/invite/$token")->assertStatus(410);
        $res->assertSee('This invitation link no longer works')->assertSee(self::SIGNUP, false);
        $this->follow($token)->assertStatus(410);
        $this->get('/invite/' . str_repeat('a', 48))->assertStatus(410);
        $this->get('/invite/short')->assertNotFound();
        $this->assertNull($this->rows()->first()->clicked_at);
        $this->assertSame('withdrawn', app(Invitations::class)->recent()[0]->status);
    }

    public function test_resend_sends_a_new_link_and_the_old_one_stops_working(): void
    {
        $admin = $this->admin();
        $this->invite($admin, 'ana@example.org');
        $old = $this->tokenOf($this->links()['ana@example.org']);
        $id = $this->rows()->first()->id;
        Mail::fake();
        $this->as($admin)->withoutMiddleware(\App\Http\Middleware\VerifyCsrfToken::class)
            ->post("/admin/people/invitations/$id/resend")->assertSessionHas('people_ok', 'Invitation sent again, with a new link.');
        $new = $this->tokenOf($this->links()['ana@example.org']);
        $this->assertNotSame($old, $new);
        $this->get("/invite/$old")->assertStatus(410);
        $this->follow($new)->assertRedirect(self::SIGNUP . '?itoken=00000000-0000-4000-8000-000000000002');
        $this->assertSame(2, (int) $this->rows()->first()->send_count);
    }

    // ── what the admin sees ────────────────────────────────────────────────

    public function test_an_invited_address_that_signs_up_shows_as_joined_however_it_signed_up(): void
    {
        $admin = $this->admin();
        $this->invite($admin, 'ana@example.org, ben@example.org');
        // Ana signs up without ever opening the link (e.g. with Google directly).
        $this->person('Ana@Example.org', 'Ana', '44444444-4444-4444-8444-444444444444');
        $byEmail = collect(app(Invitations::class)->recent())->keyBy('email');
        $this->assertSame('joined', $byEmail['ana@example.org']->status);
        $this->assertSame('sent', $byEmail['ben@example.org']->status);
    }

    public function test_the_people_page_links_to_its_own_invite_page_which_shows_the_form_and_the_invitations(): void
    {
        $admin = $this->admin();
        $this->invite($admin, 'ana@example.org', 'Please join');
        $people = $this->as($admin)->get('/admin/people')->assertOk()->getContent();
        $this->assertStringContainsString('href="' . route('admin.people.invitePage') . '"', $people, 'a button to the invite page');
        $this->assertStringNotContainsString('id="invite-emails"', $people, 'the form is no longer on /admin/people');
        $html = $this->as($admin)->get('/admin/people/invite')->assertOk()->getContent();
        $this->assertStringContainsString('Invite people', $html);
        $this->assertStringContainsString('action="' . route('admin.people.invite') . '"', $html);
        $this->assertStringContainsString('ana@example.org', $html);
        $this->assertStringContainsString('Please join', $html);
        $this->assertMatchesRegularExpression('#Invitations: 1 invitation · 0 joined · 1 waiting#', $html);
        $this->assertStringContainsString(route('admin.people.invite.resend', ['id' => 1]), $html);
    }

    // ── a role, granted at the first sign-in ───────────────────────────────

    public function test_an_invitation_carries_a_role_and_the_admin_is_told_when_it_applies(): void
    {
        $this->invite($this->admin(), 'ana@example.org', '', 'member', 'project:digital-services')
            ->assertSessionHas('people_ok', fn ($m) => str_starts_with($m, 'Invited ana@example.org as member (')
                && str_ends_with($m, '), granted when they first sign in.'));
        $r = $this->rows()->first();
        $this->assertSame(['member', 'project:digital-services'], [$r->role, $r->scope]);
        $this->assertNull($r->applied_at);
    }

    /** Review 2026-11-14 M21: an open invitation without the role swallowed one with it. */
    public function test_an_open_invitation_without_the_role_does_not_swallow_one_with_it(): void
    {
        $admin = $this->admin();
        $this->invite($admin, 'ana@example.org');                                    // role-less, open
        $this->invite($admin, 'ana@example.org', '', 'member', 'project:digital-services')
            ->assertSessionHas('people_ok', fn ($m) => str_starts_with($m, 'Invited ana@example.org as member ('));
        $this->assertSame([null, 'member'], $this->rows()->pluck('role')->all());
        // the same role and scope again is "already invited"
        $this->invite($admin, 'ana@example.org', '', 'member', 'project:digital-services')
            ->assertSessionHas('people_ok', fn ($m) => str_contains($m, 'Already invited (use Resend below): ana@example.org.'));
        $this->assertCount(2, $this->rows());
        [$id, $granted] = $this->firstSignIn('ana@example.org');
        $this->assertSame(['member'], $granted);
        $this->assertSame(['member:project:digital-services'], $this->rolesOf($id));
    }

    /** Review 2026-11-14 M21 (owner ruling): an EXPIRED open invitation is not "already invited". */
    public function test_an_expired_invitation_does_not_block_a_fresh_one(): void
    {
        $admin = $this->admin();
        $db = DB::connection('accounts');
        $this->invite($admin, 'ana@example.org', '', 'member', 'project:digital-services');
        $this->invite($admin, 'bo@example.org');                                     // role-less
        // one day short of expiry: still "already invited"
        $db->table('invitation')->update(['sent_at' => now()->subDays(AuthentikInvitations::DAYS - 1)]);
        $this->invite($admin, 'ana@example.org, bo@example.org', '', 'member', 'project:digital-services')
            ->assertSessionHas('people_ok', fn ($m) => str_contains($m, 'Already invited (use Resend below): ana@example.org.'));
        $this->invite($admin, 'bo@example.org')
            ->assertSessionHas('people_ok', fn ($m) => str_contains($m, 'Already invited (use Resend below): bo@example.org.'));
        $this->assertCount(3, $this->rows());   // ana's role one, bo's role-less one, bo's volunteer one
        // past it (counted from the last send; never sent, from creation): a new one goes out
        $db->table('invitation')->update(['sent_at' => now()->subDays(AuthentikInvitations::DAYS + 1)]);
        $db->table('invitation')->where('email', 'bo@example.org')->whereNull('role')
            ->update(['sent_at' => null, 'created_at' => now()->subDays(AuthentikInvitations::DAYS + 1)]);
        Mail::fake();
        $this->invite($admin, 'ana@example.org', '', 'member', 'project:digital-services')
            ->assertSessionHas('people_ok', fn ($m) => str_starts_with($m, 'Invited ana@example.org as member (')
                && !str_contains($m, 'Already invited'));
        $this->invite($admin, 'bo@example.org')
            ->assertSessionHas('people_ok', fn ($m) => str_starts_with($m, 'Invited bo@example.org.') && !str_contains($m, 'Already invited'));
        Mail::assertSent(InvitationMail::class, 2);
        // the expired one it replaces (same role and scope) is withdrawn; bo's expired
        // volunteer invitation carries a role the role-less one lacks, so it stays open
        $open = $db->table('invitation')->whereNull('revoked_at')->orderBy('id')->get()
            ->map(fn ($r) => $r->email . ':' . ($r->role ?? '-'))->all();
        $this->assertSame(['bo@example.org:member', 'ana@example.org:member', 'bo@example.org:-'], $open);
        [$id, $granted] = $this->firstSignIn('ana@example.org');
        $this->assertSame(['member'], $granted);
    }

    public function test_admin_or_a_bad_scope_is_refused_before_anything_is_sent(): void
    {
        $admin = $this->admin();
        $this->invite($admin, 'ana@example.org', '', 'admin')
            ->assertSessionHas('people_error', 'Not sent: admin cannot be given by invitation; grant it after they sign up.');
        $this->invite($admin, 'ana@example.org', '', 'member')
            ->assertSessionHas('people_error', fn ($m) => str_contains($m, 'must name the project'));
        $this->invite($admin, 'ana@example.org', '', 'member', 'project:no-such-project')->assertSessionHas('people_error');
        $this->invite($admin, 'ana@example.org', '', '', 'project:digital-services')
            ->assertSessionHas('people_error', 'Not sent: a scope needs a role.');
        Mail::assertNothingSent();
        $this->assertCount(0, $this->rows());
    }

    public function test_the_role_is_granted_at_the_first_sign_in_once(): void
    {
        $admin = $this->admin();
        $this->invite($admin, 'ana@example.org', '', 'member', 'project:digital-services');
        [$id, $granted] = $this->firstSignIn('Ana@Example.org');
        $this->assertSame(['member'], $granted);
        $this->assertSame(['member:project:digital-services'], $this->rolesOf($id));
        $r = $this->rows()->first();
        $this->assertNotNull($r->applied_at);
        $this->assertSame($id, (int) $r->applied_person_id);
        $g = DB::connection('accounts')->table('grants')->where('person_id', $id)->first();
        $this->assertSame($admin, (int) $g->granted_by, 'the inviting admin grants it');
        $this->assertSame('invitation #' . $r->id, $g->note);
        // A second sign-in grants nothing more.
        $person = DB::connection('accounts')->table('person')->where('id', $id)->first();
        $this->assertSame([], app(Invitations::class)->applyOnSignIn($person));
        $this->assertSame(['member:project:digital-services'], $this->rolesOf($id));
    }

    public function test_an_invitation_sent_before_the_access_model_grants_what_its_role_became(): void
    {
        // docs/ACCESS-MODEL-PLAN.md §6: an open invitation as a retired role becomes its successors
        // (App\Identity\Access::successors), and a scope-less reviewer, the owner's call, is refused
        // and recorded rather than guessed.
        $admin = $this->admin();
        $this->invite($admin, 'ana@example.org', '', 'member', 'project:digital-services');
        DB::connection('accounts')->table('invitation')->update(['role' => 'volunteer']);
        [$id, $granted] = $this->firstSignIn('ana@example.org');
        $this->assertSame(['volunteer'], $granted);
        $this->assertSame(['ai', 'member:project:digital-services'], $this->rolesOf($id));

        $this->invite($admin, 'bo@example.org', '', 'moderator');
        DB::connection('accounts')->table('invitation')->where('email', 'bo@example.org')->update(['role' => 'reviewer']);
        [$bo, $granted] = $this->firstSignIn('bo@example.org', '66666666-6666-4666-8666-666666666666');
        $this->assertSame([], $granted);
        $this->assertSame([], $this->rolesOf($bo));
        $this->assertStringContainsString('no automatic successor',
            (string) DB::connection('accounts')->table('invitation')->where('email', 'bo@example.org')->value('grant_error'));
    }

    public function test_no_invitation_role_touches_an_authentik_group(): void
    {
        // D13: only admins sign in strongly, and admin is never given by invitation.
        $this->invite($this->admin(), 'ana@example.org', '', 'moderator');
        [$id, $granted] = $this->firstSignIn('ana@example.org');
        $this->assertSame(['moderator'], $granted);
        $this->assertSame(['moderator'], $this->rolesOf($id));
        $this->assertSame([], $this->akCalls('POST', '/add_user/'));
    }

    public function test_a_failed_grant_is_recorded_grants_nothing_and_never_breaks_sign_in(): void
    {
        // An invitation to a project that has since gone: Grants refuses it at sign-in.
        $this->invite($this->admin(), 'ana@example.org', '', 'member', 'project:digital-services');
        DB::connection('accounts')->table('invitation')->update(['scope' => 'project:a-retired-project']);
        [$id, $granted] = $this->firstSignIn('ana@example.org');
        $this->assertSame([], $granted);
        $this->assertSame([], $this->rolesOf($id), 'no grant');
        $r = $this->rows()->first();
        $this->assertNull($r->applied_at);
        $this->assertStringContainsString('no project called a-retired-project', (string) $r->grant_error);
    }

    public function test_a_withdrawn_invitation_grants_nothing(): void
    {
        $admin = $this->admin();
        $this->invite($admin, 'ana@example.org', '', 'ai');     // no Authentik step: only the withdrawal stops it
        $id = $this->rows()->first()->id;
        $this->as($admin)->withoutMiddleware(\App\Http\Middleware\VerifyCsrfToken::class)
            ->post("/admin/people/invitations/$id/revoke")->assertSessionHas('people_ok');
        [$person, $granted] = $this->firstSignIn('ana@example.org');
        $this->assertSame([], $granted);
        $this->assertSame([], $this->rolesOf($person));
        $this->assertNull($this->rows()->first()->applied_at);
    }

    public function test_the_sign_in_callback_applies_invitations_right_after_resolving_the_person(): void
    {
        $src = file_get_contents(app_path('Http/Controllers/Identity.php'));
        $at = strpos($src, '$person = $this->people->signIn(');
        $apply = strpos($src, 'app(\\App\\Identity\\Invitations::class)->applyOnSignIn($person);');
        $this->assertNotFalse($apply, 'the callback calls applyOnSignIn');
        $this->assertGreaterThan($at, $apply);
        $this->assertLessThan(strpos($src, "->session()->put('identity'"), $apply, 'before the session is written');
    }

    public function test_the_list_shows_the_role_and_whether_it_was_granted(): void
    {
        $admin = $this->admin();
        $this->invite($admin, 'ana@example.org', '', 'member', 'project:digital-services');
        $this->firstSignIn('ana@example.org');
        $html = $this->as($admin)->get('/admin/people/invite')->assertOk()->getContent();
        $this->assertStringContainsString('Role when they first sign in', $html);
        $this->assertStringNotContainsString('<option value="admin"', explode('id="invite-scope"', explode('id="invite-role"', $html)[1])[0]);
        $this->assertMatchesRegularExpression('#Member<span class="text-muted">, [^<]+</span>\s*<div class="text-success">granted</div>#', $html);
    }

    public function test_after_a_send_the_form_is_empty_and_after_a_refusal_it_keeps_what_was_typed(): void
    {
        // withInput() flashes when it is CALLED; it was once built for every send (owner, 2026-10-16).
        $admin = $this->admin();
        $this->invite($admin, 'ana@example.org', 'A note', 'ai')->assertSessionMissing('_old_input');
        $page = $this->as($admin)->get('/admin/people/invite')->getContent();
        $this->assertMatchesRegularExpression('#id="invite-emails"[^>]*>\s*</textarea>#', $page, 'the addresses box is empty again');
        $this->invite($admin, 'nope', 'Keep me')->assertSessionHas('_old_input.emails', 'nope')
            ->assertSessionHas('_old_input.message', 'Keep me');
    }

    public function test_the_invite_page_is_admin_only(): void
    {
        $this->get('/admin/people/invite')->assertRedirect(route('identity.signin', ['return' => '/admin/people/invite']));
        $vol = $this->person('vol@example.org', 'Val', '22222222-2222-4222-8222-222222222222');
        $this->as($vol)->get('/admin/people/invite')->assertForbidden();
    }

    // ── the Authentik invitation behind it (prefill; the invited address skips the second email) ──

    public function test_each_invitation_gets_an_authentik_invitation_and_the_link_carries_it(): void
    {
        $this->invite($this->admin(), 'ana@example.org');
        $post = $this->akCalls('POST', '/stages/invitation/invitations/');
        $this->assertCount(1, $post);
        $this->assertSame(['email' => 'ana@example.org'], $post[0]['body']['fixed_data']);
        $this->assertSame(self::FLOW_PK, $post[0]['body']['flow'], 'only the sign-up flow may use it');
        $this->assertFalse($post[0]['body']['single_use'], 'Authentik deletes a single-use one when the flow merely starts');
        $this->assertNotEmpty($post[0]['body']['expires']);
        $r = $this->rows()->first();
        $this->assertSame('00000000-0000-4000-8000-000000000001', $r->ak_invitation);
        $token = $this->tokenOf($this->links()['ana@example.org']);
        $this->follow($token)->assertRedirect(self::SIGNUP . '?itoken=00000000-0000-4000-8000-000000000001');
    }

    public function test_when_authentik_refuses_the_email_still_goes_and_the_link_opens_the_ordinary_sign_up(): void
    {
        $this->authentik(['/stages/invitation/invitations/']);
        $this->invite($this->admin(), 'ana@example.org')->assertSessionHas('people_ok', 'Invited ana@example.org.');
        Mail::assertSent(InvitationMail::class, 1);
        $r = $this->rows()->first();
        $this->assertNull($r->ak_invitation);
        $this->assertStringContainsString('500', $r->ak_error);
        $token = $this->tokenOf($this->links()['ana@example.org']);
        $this->follow($token)->assertRedirect(self::SIGNUP);
    }

    public function test_resend_replaces_the_authentik_invitation_and_withdraw_deletes_it(): void
    {
        $admin = $this->admin();
        $this->invite($admin, 'ana@example.org');
        $id = $this->rows()->first()->id;
        $post = fn () => $this->as($admin)->withoutMiddleware(\App\Http\Middleware\VerifyCsrfToken::class);
        $post()->post("/admin/people/invitations/$id/resend");
        $this->assertSame(['/stages/invitation/invitations/00000000-0000-4000-8000-000000000001/'],
            array_column($this->akCalls('DELETE', '/stages/invitation/invitations/'), 'path'));
        $this->assertSame('00000000-0000-4000-8000-000000000002', $this->rows()->first()->ak_invitation);
        $post()->post("/admin/people/invitations/$id/revoke");
        $this->assertSame('/stages/invitation/invitations/00000000-0000-4000-8000-000000000002/',
            array_column($this->akCalls('DELETE', '/stages/invitation/invitations/'), 'path')[1]);
        $this->assertNull($this->rows()->first()->ak_invitation);
    }

    public function test_the_first_sign_in_deletes_the_spent_authentik_invitation(): void
    {
        $this->invite($this->admin(), 'ana@example.org');
        $this->firstSignIn('ana@example.org');
        $this->assertCount(1, $this->akCalls('DELETE', '/stages/invitation/invitations/00000000-0000-4000-8000-000000000001/'));
        $this->assertNull($this->rows()->first()->ak_invitation);
    }

    // ── invite to answer a project's questions (decision 46) ──────────────────

    private function project(int $waiting = 7): array
    {
        $qs = [];
        for ($n = 1; $n <= $waiting; $n++)
            $qs[] = ['number' => $n, 'text' => "Question <$n> & more?", 'url' => "https://databook.test/sites/undata/questions#q$n"];
        return ['project' => 'undata', 'site' => 'UN Data Commons', 'addressee' => 'the platform team',
                'waiting' => $waiting, 'questions' => $qs];
    }

    private function me(int $id): array
    {
        return ['id' => $id, 'name' => 'Ada Admin', 'email' => 'ada@databook.test'];
    }

    public function test_an_invitation_to_answer_names_the_project_and_lists_five_questions(): void
    {
        $admin = $this->admin();
        $r = app(Invitations::class)->inviteToAnswer(['ana@un.test'], $this->project(7), $this->me($admin));
        $this->assertSame(['ana@un.test'], $r['sent']);
        $row = $this->rows()->first();
        $this->assertSame('undata', $row->project);
        $this->assertNull($row->role, 'answering a public question needs no role');
        $this->assertCount(5, json_decode($row->project_context, true)['questions'], 'only the first five are listed');
        Mail::assertSent(InvitationMail::class, function (InvitationMail $m) {
            $this->assertSame('Questions are waiting for you on UN Data Commons', $m->envelope()->subject);
            $this->assertFalse($m->signedUp);
            $this->assertStringContainsString('/invite/', $m->link);
            $html = $m->render();
            $this->assertStringContainsString('asked the platform team 7 questions on <strong>UN Data Commons</strong>', $html);
            $this->assertStringContainsString('Question &lt;5&gt; &amp; more?', $html, 'question text is escaped');
            $this->assertStringNotContainsString('Question &lt;6&gt;', $html);
            $this->assertStringContainsString('and 2 more.', $html);
            $this->assertStringContainsString('>Answer</a>', $html);
            return true;
        });
    }

    public function test_someone_with_an_account_gets_a_sign_in_link_to_the_questions_at_most_daily(): void
    {
        $admin = $this->admin();
        $this->person('ben@un.test', 'Ben', '33333333-3333-4333-8333-333333333333');
        $inv = app(Invitations::class);
        $r = $inv->inviteToAnswer(['ben@un.test'], $this->project(1), $this->me($admin));
        $this->assertSame(['ben@un.test'], $r['notified']);
        $this->assertSame([], $r['sent']);
        $this->assertCount(0, $this->rows(), 'an invitation cannot reach an existing account, so none is made');
        Mail::assertSent(InvitationMail::class, function (InvitationMail $m) {
            $this->assertTrue($m->signedUp);
            $this->assertSame('A question is waiting for you on UN Data Commons', $m->envelope()->subject);
            $this->assertSame(route('identity.signin', ['return' => '/sites/undata/questions?waiting=1']), $m->link);
            $this->assertStringContainsString('Sign in to answer', $m->render());
            return true;
        });
        $again = $inv->inviteToAnswer(['ben@un.test'], $this->project(1), $this->me($admin));
        $this->assertSame(['ben@un.test'], $again['notified_recently']);
        Mail::assertSent(InvitationMail::class, 1);
    }

    public function test_the_first_sign_in_after_it_lands_on_the_questions_waiting_and_only_the_first(): void
    {
        $admin = $this->admin();
        app(Invitations::class)->inviteToAnswer(['cy@un.test'], $this->project(2), $this->me($admin));
        $id = $this->person('cy@un.test', 'Cy', '44444444-4444-4444-8444-444444444444');
        $person = DB::connection('accounts')->table('person')->where('id', $id)->first();
        $this->assertSame('/sites/undata/questions?waiting=1', app(Invitations::class)->landingOnSignIn($person));
        $this->assertSame($id, (int) $this->rows()->first()->applied_person_id);
        $this->assertNull(app(Invitations::class)->landingOnSignIn($person), 'later sign-ins go where they always did');
    }

    public function test_an_ordinary_invitation_has_no_landing(): void
    {
        $this->invite($this->admin(), 'dee@example.org', '', 'ai');
        [$id] = $this->firstSignIn('dee@example.org');
        $person = DB::connection('accounts')->table('person')->where('id', $id)->first();
        $this->assertNull(app(Invitations::class)->landingOnSignIn($person));
    }

    public function test_the_questions_tab_reads_each_addresss_state(): void
    {
        $admin = $this->admin();
        $this->person('joined@un.test', 'J', '66666666-6666-4666-8666-666666666666');
        app(Invitations::class)->inviteToAnswer(['new@un.test'], $this->project(1), $this->me($admin));
        $this->assertSame(['joined@un.test' => 'joined', 'new@un.test' => 'invited', 'none@un.test' => ''],
            app(Invitations::class)->statusFor(['Joined@un.test', 'new@un.test', 'none@un.test'], 'undata'));
        $this->assertSame(['new@un.test' => ''], app(Invitations::class)->statusFor(['new@un.test'], 'another'),
            'an invitation to one project is not one to another');
    }
}
