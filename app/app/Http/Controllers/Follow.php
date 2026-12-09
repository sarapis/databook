<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Custom\FollowWording;
use App\Custom\MyFollows;
use App\Identity\People;
use App\Mail\FollowWelcomeMail;
use App\Mail\TitleFollowConfirmMail;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Mail;

/**
 * Following (docs/FOLLOWING-PLAN.md §5; api routers/follows.py holds every check and the store).
 *
 * "It should be as easy as possible to follow" (owner, 2026-11-08):
 *  - signed in: one click, with the account's address, no confirmation, no role;
 *  - signed out: an email address and Cloudflare Turnstile, then one confirmation button.
 * What can be followed: a civil-service title, a place on one of its eligible lists, a contract,
 * and a solicitations search (Phase 2).
 * Every email carries a one-click stop (RFC 8058) and a signed "change what you follow" link.
 * Confirming a follow by email sends one welcome email (2026-11-25); so does a signed-in follow that
 * sends email ("No email" gets none; owner, 2026-11-25).
 * Every follower has an account (docs/FOLLOW-ACCOUNTS-PLAN.md, owner 2026-11-25): the confirm makes
 * the address's Databook account (or finds it) and puts the follow on it; the page and the welcome
 * say so. Every emailed link still works without signing in.
 * Every link and sentence here sends a reader to /my/following, "Following" (2026-11-25).
 * Nothing here logs or flashes an address (flash holds strings only, L13).
 */
class Follow extends Controller
{
    /** The option keys a follow can ever hear, or null for all of its kind's. A borough, police precinct or ZIP code
     *  has no capital projects (the spine places none there, api modules/follows.COUNT_ONLY_DISTRICTS), so its
     *  district follow offers the weekly count line alone, on its page and on /my/following (fixed 2026-12-03: the
     *  list showed four capital options that could never fire). */
    public static function onlyOptions(string $kind, string $target): ?array
    {
        return $kind === 'place_district' && preg_match('/^(bb|pp|zipcode):/', $target) ? ['district_counts'] : null;
    }

    /** What the reader is told once the link is on its way (2026-11-08: say who it is from,
     *  what it is called, and where it may have gone). */
    public const SENT = 'Almost done: check your inbox for an email from Databook (accounts@databook.nyc) '
        . 'called "Confirm your Databook updates". Click the button in it to start. '
        . 'If it is not there in a few minutes, look in Spam or Promotions.';
    public const SENT_AGAIN = 'We sent your confirmation link a few minutes ago: look for an email from Databook '
        . '(accounts@databook.nyc) called "Confirm your Databook updates", and check Spam or Promotions. '
        . 'You can ask again in 15 minutes.';

    /** The title page's form (POST /t/{id}/follow), kept for links and pages already out. */
    public function title(Request $request, $id)
    {
        $request->merge(['kind' => 'title', 'target' => (string) $id]);
        return $this->store($request);
    }

    /** POST /follow: kind, target (or exam + agency for a list), opt[...], delivery, list_no, margin,
     *  and, signed out, email + the Turnstile token. */
    public function store(Request $request)
    {
        $kind = $request->textInput('kind', 'title');
        $options = array_map(fn ($v) => (string) $v === '1', (array) $request->input('opt', []));
        $payload = ['kind' => $kind, 'params' => [], 'options' => $options, 'delivery' => $request->textInput('delivery', 'digest')];
        // A kind's other questions (the kinds file's `choices`, e.g. a title's "Job postings: each
        // one or a weekly summary"): passed as params; the api's target rule checks the value.
        foreach (\App\Custom\FollowKinds::choices($kind) as $ch) {
            $key = (string) $ch['key'];
            if (!empty($ch['multiple'])) {
                // Checkboxes (a job search's boroughs): a list of short strings; the api checks each.
                $vals = array_values(array_unique(array_filter(array_map(
                    fn ($v) => is_string($v) ? mb_substr(trim($v), 0, 20) : '', (array) $request->input($key, [])), 'strlen')));
                if ($vals)
                    $payload['params'][$key] = array_slice($vals, 0, count((array) $ch['values']));
            } elseif (($v = trim($request->textInput($key, ''))) !== '')
                $payload['params'][$key] = mb_substr($v, 0, 20);
        }
        if ($kind === 'title' || $kind === 'list_position') {
            $code = strtoupper(preg_replace('/[^0-9A-Za-z]/', '', $request->textInput('target', '')));
            if ($code === '' || strlen($code) > 5)
                return redirect()->to(url('/'))->with('follow_error', 'That cannot be followed.');
            $code = str_pad($code, 5, '0', STR_PAD_LEFT);
            $payload['target'] = $code;
            $back = redirect()->to(url('/t/' . $code . ($kind === 'list_position' ? '/candidates#active-lists' : '#follow')));
            if ($kind === 'list_position') {
                $exam = preg_replace('/[^0-9A-Za-z]/', '', $request->textInput('exam', ''));
                $agency = preg_replace('/[^0-9*]/', '', $request->textInput('agency', '*')) ?: '*';
                $payload['target'] = $exam . '|' . $code . '|' . $agency;
                $payload['params'] = ['list_no' => $request->textInput('list_no', ''), 'margin' => (int) $request->input('margin', 25)];
            }
        } elseif ($kind === 'contract') {
            $id = strtoupper(preg_replace('/[^0-9A-Za-z-]/', '', $request->textInput('target', '')));
            if ($id === '' || strlen($id) > 40)
                return redirect()->to(url('/'))->with('follow_error', 'That cannot be followed.');
            $payload['target'] = $id;
            $back = redirect()->to(route('procurement.contract', ['id' => $id]) . '#follow');
        } elseif ($kind === 'org') {
            $id = preg_replace('/[^0-9]/', '', $request->textInput('target', ''));
            if ($id === '' || strlen($id) > 12)
                return redirect()->to(url('/'))->with('follow_error', 'That cannot be followed.');
            $payload['target'] = $id;
            // The org routes answer only /o/{id}-{slug} (review 12-02): the header sends the slug.
            $slug = \Illuminate\Support\Str::slug($request->textInput('slug', '')) ?: 'organization';
            $payload['params'] = ['slug' => $slug];
            $back = redirect()->to(url('/o/' . $id . '-' . $slug) . '#follow');
        } elseif ($kind === 'vendor') {
            $id = preg_replace('/[^0-9]/', '', $request->textInput('target', ''));
            if ($id === '' || strlen($id) > 12)
                return redirect()->to(url('/'))->with('follow_error', 'That cannot be followed.');
            $payload['target'] = $id;
            $back = redirect()->to(route('procurement.vendor', ['id' => $id]) . '#follow');
        } elseif ($kind === 'capital_project') {
            // agency_key|fms_id, the capital spine's key (docs/FOLLOWING-EXPANSION-PLAN.md §4).
            $t = strtoupper(preg_replace('/[^0-9A-Za-z &.\/|-]/', '', $request->textInput('target', '')));
            [$ak, $fid] = array_pad(explode('|', $t, 2), 2, '');
            if ($ak === '' || $fid === '' || strlen($t) > 30)
                return redirect()->to(url('/'))->with('follow_error', 'That cannot be followed.');
            $payload['target'] = $ak . '|' . $fid;
            $back = redirect()->to(url('/p/' . rawurlencode($ak . $fid)) . '#follow');
        } elseif ($kind === 'place_district') {
            // cc:22, cd:302, sd:15: a district's capital projects (§4); and its weekly count line, which bb:3, pp:61 and
            // zipcode:11385 hear alone (§6a).
            $t = strtolower(preg_replace('/[^0-9A-Za-z:]/', '', $request->textInput('target', '')));
            if (!preg_match('/^(cc|cd|sd|pp):([0-9]{1,3})$|^(bb):([1-5])$|^(zipcode):([0-9]{5})$/', $t)
                || !preg_match('/^([a-z]+):([0-9]+)$/', $t, $m))
                return redirect()->to(url('/'))->with('follow_error', 'That cannot be followed.');
            $payload['target'] = $t;
            $back = redirect()->to(\App\Http\Controllers\MyPlace::districtUrl($m[1], $m[2]) . '#follow');
        } elseif ($kind === 'facility') {
            // A facility by its Facilities Database uid (Following plan §6d); its point and lot, public, from its page.
            $uid = preg_replace('/[^0-9A-Za-z_-]/', '', $request->textInput('target', ''));
            if (!preg_match('/^[0-9A-Za-z_-]{6,64}$/', $uid))
                return redirect()->to(url('/'))->with('follow_error', 'That cannot be followed.');
            $payload['target'] = $uid;
            $payload['params'] = array_filter(['lat' => is_numeric($request->input('lat')) ? (float) $request->input('lat') : null,
                'lng' => is_numeric($request->input('lng')) ? (float) $request->input('lng') : null,
                'bbl' => preg_match('/^[1-5][0-9]{9}$/', $request->textInput('bbl', '')) ? $request->textInput('bbl', '') : null],
                fn ($v) => $v !== null);
            $back = redirect()->to(route('facility', ['uid' => $uid]) . '#follow');
        } elseif ($kind === 'council_bill' || $kind === 'council_committee') {
            // A Council bill by its file ("Int 0994-2024") or a committee by its name (Following plan §7). Databook has
            // no bill page yet: both go back to "What you follow" (signed in) or the Council's hearings page.
            $t = trim(preg_replace('/\s+/', ' ', preg_replace('/[^0-9A-Za-z ,.&\'-]/', '', $request->textInput('target', ''))));
            $ok = $kind === 'council_bill' ? preg_match('/^[A-Za-z]{1,6}\.? ?[0-9]{1,5}-[0-9]{4}$/', $t)
                : preg_match('/^(Committee|Subcommittee) on [A-Za-z ,.&\'-]{2,120}$/', $t);
            if (!$ok)
                return redirect()->to(url('/'))->with('follow_error', 'That cannot be followed.');
            $payload['target'] = $t;
            $back = redirect()->to(DatabookAPI::userToken() ? route('my.following') . '#following-list' : url('/council'));
        } elseif ($kind === 'council_member') {
            // A sitting Council member by the legislation mirror's people slug ("julie-menin"): the bills they lead and
            // their committees' hearings. Databook has no member page: back to "What you follow" or the Council page.
            $t = strtolower(trim($request->textInput('target', '')));
            if (!preg_match('/^[a-z0-9]+(-[a-z0-9]+){1,6}$/', $t))
                return redirect()->to(url('/'))->with('follow_error', 'That cannot be followed.');
            $payload['target'] = $t;
            $back = redirect()->to(DatabookAPI::userToken() ? route('my.following') . '#following-list' : url('/council'));
        } elseif ($kind === 'school') {
            // A school by its DBN (Following plan §6c); its location code and slug link back to its page.
            $dbn = strtoupper(preg_replace('/[^0-9A-Za-z]/', '', $request->textInput('target', '')));
            $code = strtoupper(preg_replace('/[^0-9A-Za-z]/', '', $request->textInput('code', '')));
            $slug = \Illuminate\Support\Str::slug($request->textInput('slug', ''));
            if (!preg_match('/^[0-9]{2}[A-Z][0-9]{3}$/', $dbn) || !preg_match('/^[KMXQR][0-9]{3}$/', $code))
                return redirect()->to(url('/'))->with('follow_error', 'That cannot be followed.');
            $payload['target'] = $dbn;
            $payload['params'] = ['code' => $code, 'slug' => $slug];
            $back = redirect()->to(route('school', ['code' => $code, 'slug' => $slug ?: 'school']) . '#follow');
        } elseif ($kind === 'place_building') {
            // A building, by its lot (Following plan §6); its BIN links back to its page.
            $bbl = preg_replace('/[^0-9]/', '', $request->textInput('target', ''));
            $bin = preg_replace('/[^0-9]/', '', $request->textInput('bin', ''));
            if (!preg_match('/^[1-5][0-9]{9}$/', $bbl))
                return redirect()->to(url('/'))->with('follow_error', 'That cannot be followed.');
            $payload['target'] = $bbl;
            $payload['params'] = preg_match('/^[1-5][0-9]{6}$/', $bin) ? ['bin' => $bin] : [];
            $back = redirect()->to(($payload['params'] ? route('building', ['bin' => $bin]) : route('owner', ['bbl' => $bbl])) . '#follow');
        } elseif ($kind === 'job_search') {
            // A job search (docs/FOLLOWING-EXPANSION-PLAN.md §3a J3): the jobs page's filters, the
            // agency by its org id. The api checks each and refuses an empty search.
            // The boroughs (any number) came in with the kind's choices, above.
            $params = array_intersect_key($payload['params'], ['borough' => 1]);
            foreach (['q' => 80, 'org' => 12, 'min_salary' => 9, 'ft' => 1] as $k => $max)
                if (trim($request->textInput($k, '')) !== '')
                    $params[$k] = mb_substr(trim($request->textInput($k)), 0, $max);
            $payload['target'] = '';
            $payload['params'] = $params;
            $back = redirect()->to(route('jobs') . '#follow');
        } elseif ($kind === 'council_topic' || $kind === 'notices') {
            // Words matched against Council bills' names and titles, or City Record notices' titles and agencies
            // (Following plan §7). The words are the follow; the api refuses none. Back to "What you follow".
            $q = mb_substr(trim(preg_replace('/\s+/', ' ', $request->textInput('q', ''))), 0, 120);
            if ($q === '')
                return redirect()->to(url('/'))->with('follow_error', 'Choose some words to follow.');
            $payload['target'] = '';
            $payload['params'] = ['q' => $q];
            $back = redirect()->to(DatabookAPI::userToken() ? route('my.following') . '#following-list'
                : ($kind === 'notices' ? route('noticesSection', ['section' => 'all']) : url('/council')));
        } elseif ($kind === 'search') {
            $params = [];
            foreach (['q', 'method', 'industry'] as $k)
                if (trim($request->textInput($k, '')) !== '')
                    $params[$k] = mb_substr(trim($request->textInput($k)), 0, 120);
            $payload['target'] = '';
            $payload['params'] = $params;
            $back = redirect()->to(route('procurement.solicitations', $params) . '#follow');
        } else {
            return redirect()->to(url('/'))->with('follow_error', 'That cannot be followed.');
        }
        // ⚠ The api takes `params` and `options` as JSON OBJECTS, and PHP encodes an EMPTY array as a
        // list, `[]`, which it refuses (422) before storing anything. A title follow has no params, so
        // every one failed, signed in or out (owner, 2026-11-09: a follow that never appeared).
        // From /my/following's "Follow something new" (owner, 2026-11-21): back to that page.
        if ($request->textInput('back', '') === 'following' && DatabookAPI::userToken())
            $back = redirect()->to(route('my.following') . '#following-list');
        // From the Work tab's Following section: back to it.
        if ($request->textInput('back', '') === 'work' && DatabookAPI::userToken())
            $back = redirect()->to(route('my.work') . '#following');
        $payload['params'] = (object) $payload['params'];
        $payload['options'] = (object) $payload['options'];
        $event = ['follow_event' => 'follow_submit', 'follow_kind' => $kind];

        if (DatabookAPI::userToken()) {
            [$status, $body] = DatabookAPI::adminReq('/follows/mine', 'post', $payload, 15);
            if ($status !== 200 || ($body['ok'] ?? false) !== true)
                return $back->with('follow_error', self::detail($body))->with('follow_kind', $kind);
            $label = (string) ($body['follow']['label'] ?? 'this');
            // The welcome, signed in too, when the follow sends email (the api sends its payload
            // only then): what they chose, how they hear, lately, and change on /my/following.
            if (is_array($body['welcome'] ?? null))
                $this->welcome($body['welcome'], array_values(array_filter((array) ($body['welcome']['chosen'] ?? []), 'is_string')),
                    route('my.following'), 'signed_in');
            // The title page and the follow panel add "…under Following." with its link (one name
            // for where follows live: /my/following, never Notifications; 2026-11-25).
            return $back->with('follow_ok', "You follow {$label}." . ($request->textInput('back', '') === 'following' ? ' Change how you hear, or stop, below.' : ''))
                ->with($event)->with('follow_signed_in', '1');
        }

        $email = trim($request->textInput('email', ''));
        if ($email === '' || strlen($email) > 508)
            return $back->with('follow_error', 'Please give your email address.')->with('follow_kind', $kind);
        [$status, $body] = DatabookAPI::adminReq('/follows/email', 'post', $payload + [
            'email' => $email,
            'ip' => (string) $request->ip(),
            'turnstile' => $request->textInput('cf-turnstile-response', '') ?: null,
        ], 15);
        if ($status === 200 && ($body['ok'] ?? false) === true && ($body['already_sent'] ?? false) === true)
            return $back->with('follow_ok', self::SENT_AGAIN)->with($event);
        if ($status !== 200 || ($body['ok'] ?? false) !== true || !is_string($body['token'] ?? null))
            return $back->withInput($request->only(['email', 'list_no']))->with('follow_error', self::detail($body))->with('follow_kind', $kind);
        try {
            // ?from= is the page to come back to, should the link have expired by the time it is used.
            $from = FollowWording::backPath(parse_url($back->getTargetUrl(), PHP_URL_PATH));
            Mail::to($email)->send(new TitleFollowConfirmMail(route('follow.confirm', ['token' => $body['token']] + ($from ? ['from' => $from] : [])),
                (string) ($body['label'] ?? 'this'), (string) $payload['target'], $kind, array_values(array_filter((array) ($body['chosen'] ?? []), 'is_string')),
                (string) ($body['delivery'] ?? 'digest'), (string) ($body['cadence'] ?? 'weekly')));
        } catch (\Throwable $e) {
            report(new \RuntimeException('follow: the confirmation email failed (' . get_class($e) . ')'));   // never the address
            return $back->with('follow_error', 'We could not send the confirmation email. Please try again later.')->with('follow_kind', $kind);
        }
        return $back->with('follow_ok', self::SENT)->with($event);
    }

    /** GET shows a button and confirms nothing (2026-11-08): mail scanners open every link in an
     *  email, and a GET that confirmed would start updates nobody asked for. */
    public function confirm(Request $request, string $token)
    {
        $from = FollowWording::backPath($request->textQuery('from', ''));
        return response()->view('follow_done', ['pagetitle' => 'Confirm your updates', 'ok' => true, 'stopped' => false,
            'confirmStart' => route('follow.confirm.post', ['token' => $token] + ($from ? ['from' => $from] : [])),
            'title' => null, 'code' => null, 'noindex' => true])
            ->header('Cache-Control', 'private, no-store');
    }

    public function confirmPost(Request $request, string $token)
    {
        [$status, $body] = DatabookAPI::adminReq('/follows/confirm', 'post', ['token' => $token], 10);
        $ok = $status === 200 && ($body['ok'] ?? false) === true;
        $m = $body['manage'] ?? [];
        $manageUrl = $ok && !empty($m['h']) ? route('follow.manage', ['h' => $m['h'], 'sig' => $m['sig']]) : null;
        $chosen = array_values(array_filter((array) ($body['chosen'] ?? []), 'is_string'));
        $account = null;
        if ($ok && ($body['first'] ?? false) === true) {
            $account = $this->account((string) ($body['email'] ?? ''));
            $this->welcome($body, $chosen, $manageUrl, $account);
        }
        // An expired link still names its page: the api's (a stopped follow), else the confirm link's ?from=.
        $from = FollowWording::backPath($request->textInput('from', $request->textQuery('from', '')));
        $pageUrl = is_string($body['url'] ?? null) ? $body['url'] : ($from ? url($from) : null);
        return response()->view('follow_done', [
            'pagetitle' => $ok ? 'Following ' . ($body['label'] ?? 'this') : 'This link has expired',
            'ok' => $ok, 'stopped' => false, 'title' => $body['label'] ?? null, 'pageUrl' => $pageUrl,
            'code' => null, 'kind' => $body['kind'] ?? null, 'manageUrl' => $manageUrl, 'chosen' => $chosen,
            'how' => $ok ? FollowWording::delivery($body['delivery'] ?? 'digest', $body['cadence'] ?? 'weekly') : null,
            'account' => FollowWording::account($account),
            'noindex' => true,
        ], $ok ? 200 : 404)->header('Cache-Control', 'private, no-store');
    }

    /**
     * The confirmed address's Databook account (docs/FOLLOW-ACCOUNTS-PLAN.md): made now ('new') or
     * the one it already has ('existing'), with the address's follows put on it. Null when identity
     * is off, or the account could not be made (a disabled one, an address two people hold, a
     * database failure): the page and the welcome then say nothing about an account, and the
     * follow stands, by address, either way.
     */
    private function account(string $email): ?string
    {
        if ($email === '' || !config('identity.enabled'))
            return null;
        try {
            $found = app(People::class)->forFollowAddress($email);
        } catch (\Throwable $e) {
            report(new \RuntimeException('follow: making the account for a confirmed follow failed (' . get_class($e) . ')'));   // never the address
            return null;
        }
        if ($found === null)
            return null;
        [$person, $made] = $found;
        // GA's sign_up, method follow, when this confirm MADE the account (App\Custom\AccountEvent):
        // the page this POST renders loads GA and sends it; a second press makes nobody.
        if ($made)
            \App\Custom\AccountEvent::queue('follow');
        MyFollows::attach((int) $person->id, $email);
        // Databook Updates, marked as a follower (owner, 2026-11-25). Once per address; never throws.
        app(\App\Identity\Subscriptions::class)->onFollowAccount($person);
        return $made || $person->last_sign_in_at === null ? 'new' : 'existing';
    }

    /** The welcome email, once, on the confirm that started the follow (the api says `first` and
     *  sends the address only then), or on a signed-in follow that sends email. A failure is
     *  reported and never fails the page: the follow is confirmed either way. */
    private function welcome(array $body, array $chosen, ?string $manageUrl, ?string $account = null): void
    {
        $email = (string) ($body['email'] ?? '');
        $stop = $body['stop'] ?? null;
        if ($email === '' || !is_array($stop) || empty($stop['id']) || empty($stop['sig']) || $manageUrl === null)
            return;
        $lately = array_values(array_filter((array) ($body['lately'] ?? []), fn ($e) => is_array($e) && is_string($e['sentence'] ?? null)));
        try {
            Mail::to($email)->send(new FollowWelcomeMail((string) ($body['label'] ?? 'this'), (string) ($body['url'] ?? url('/')),
                (string) ($body['kind'] ?? 'title'), $chosen, (string) ($body['delivery'] ?? 'digest'), (string) ($body['cadence'] ?? 'weekly'),
                $lately, $manageUrl, route('follow.off', ['id' => (int) $stop['id'], 'sig' => (string) $stop['sig']]),
                (string) $account, $account === 'signed_in' ? null : route('identity.signin', ['return' => '/my/following'])));
        } catch (\Throwable $e) {
            report(new \RuntimeException('follow: the welcome email failed (' . get_class($e) . ')'));   // never the address
        }
    }

    /** GET shows a button (a mail scanner opening the link must not unsubscribe anyone); the
     *  POST, from that button or a mail client's one-click (RFC 8058), stops the emails.
     *  /follow/off/* is a follow's stop link; /follow/stop/* the one in title emails sent
     *  before the follow store (2026-10-27 to 11-09), which the api still honours. */
    public function stopForm(int $id, string $sig)
    {
        return $this->stopPage(route('follow.stop', ['id' => $id, 'sig' => $sig]));
    }

    /** The page names what it stops (2026-11-25): the api's /follows/peek READS the follow's name
     *  and changes nothing, so a mail scanner opening the link still stops nothing. */
    public function offForm(int $id, string $sig)
    {
        [$status, $body] = DatabookAPI::adminReq('/follows/peek', 'post', ['id' => $id, 'sig' => $sig], 5);
        $label = $status === 200 && is_string($body['label'] ?? null) && $body['label'] !== '' ? $body['label'] : null;
        return $this->stopPage(route('follow.off', ['id' => $id, 'sig' => $sig]), $label, $label ? ($body['url'] ?? null) : null);
    }

    /** A weekly postings summary's link (J-migrate): GET names the change and shows one button. */
    public function postingsForm(int $id, string $action, string $sig)
    {
        return $this->postingsPage($id, $action, $sig, false);
    }

    public function postings(int $id, string $action, string $sig)
    {
        return $this->postingsPage($id, $action, $sig, true);
    }

    private function postingsPage(int $id, string $action, string $sig, bool $apply)
    {
        [$status, $body] = DatabookAPI::adminReq('/follows/postings', 'post',
            ['id' => $id, 'action' => $action, 'sig' => $sig, 'apply' => $apply], 10);
        $ok = $status === 200 && ($body['ok'] ?? false) === true;
        $manage = !empty($body['manage']['h']) ? route('follow.manage', ['h' => $body['manage']['h'], 'sig' => $body['manage']['sig']]) : null;
        return response()->view('follow_postings', ['pagetitle' => $ok ? 'Job postings' : 'This link is not valid', 'ok' => $ok,
            'action' => $action, 'applied' => $ok && ($body['applied'] ?? false) === true, 'title' => $body['label'] ?? null,
            'pageUrl' => $body['url'] ?? null, 'manageUrl' => $manage,
            'post' => route('follow.postings', ['id' => $id, 'action' => $action, 'sig' => $sig]), 'noindex' => true], $ok ? 200 : 404)
            ->header('Cache-Control', 'private, no-store');
    }

    private function stopPage(string $action, ?string $label = null, ?string $pageUrl = null, bool $all = false)
    {
        return response()->view('follow_done', ['pagetitle' => $label ? 'Stop following ' . $label : 'Stop these emails', 'ok' => true,
            'stopped' => false, 'confirmStop' => $action, 'stopAll' => $all, 'title' => $label, 'pageUrl' => $pageUrl, 'code' => null,
            'noindex' => true])
            ->header('Cache-Control', 'private, no-store');
    }

    public function stop(int $id, string $sig)
    {
        return $this->stopped(DatabookAPI::adminReq('/follows/unsubscribe-legacy', 'post', ['id' => $id, 'sig' => $sig], 10));
    }

    public function off(int $id, string $sig)
    {
        return $this->stopped(DatabookAPI::adminReq('/follows/unsubscribe', 'post', ['id' => $id, 'sig' => $sig], 10));
    }

    private function stopped(array $res)
    {
        [$status, $body] = $res;
        $ok = $status === 200 && ($body['ok'] ?? false) === true;
        return response()->view('follow_done', ['pagetitle' => $ok ? 'Emails stopped' : 'This link is not valid',
            'ok' => $ok, 'stopped' => $ok, 'title' => $body['label'] ?? null, 'pageUrl' => $body['url'] ?? null, 'code' => null,
            'noindex' => true], $ok ? 200 : 404)->header('Cache-Control', 'private, no-store');
    }

    /** "Stop all of these": every follow of one address, from a digest (a button page on GET; the
     *  POST, from it or a mail client's one-click, RFC 8058). The api checks the signature. */
    public function stopAllForm(string $h, string $sig)
    {
        return $this->stopPage(route('follow.stopall', ['h' => $h, 'sig' => $sig]), null, null, true);
    }

    public function stopAll(string $h, string $sig)
    {
        [$status] = DatabookAPI::adminReq('/follows/stop-all', 'post', ['h' => $h, 'sig' => $sig], 10);
        $ok = $status === 200;
        return response()->view('follow_done', ['pagetitle' => $ok ? 'Emails stopped' : 'This link is not valid',
            'ok' => $ok, 'stopped' => $ok, 'title' => $ok ? 'anything you followed' : null, 'code' => null, 'noindex' => true], $ok ? 200 : 404)
            ->header('Cache-Control', 'private, no-store');
    }

    /** "Change what you follow" from any email: the link names the address's hash (never the
     *  address) and the api checks its signature. GET shows the list; POST changes it. */
    public function manage(string $h, string $sig)
    {
        $res = DatabookAPI::adminReq('/follows/manage', 'post', ['h' => $h, 'sig' => $sig], 10);
        // Opened by its own reader, signed in (docs/FOLLOW-ACCOUNTS-PLAN.md §5, owner 2026-11-25): the
        // one place for everything they follow. The api says `yours` only when the signed-in
        // person's address is the link's; anyone else uses this page, which needs no sign-in.
        if ($res[0] === 200 && (($res[1]['yours'] ?? false) === true))
            return redirect()->route('my.following')->header('Cache-Control', 'private, no-store');
        return $this->managePage($h, $sig, $res);
    }

    public function manageSave(Request $request, string $h, string $sig)
    {
        $changes = [];
        foreach ((array) $request->input('delivery', []) as $id => $d)
            if (ctype_digit((string) $id))
                $changes[] = ['id' => (int) $id, 'delivery' => (string) $d];
        foreach ((array) $request->input('stop', []) as $id => $v)
            if (ctype_digit((string) $id) && (string) $v === '1')
                $changes[] = ['id' => (int) $id, 'stop' => true];
        $payload = ['h' => $h, 'sig' => $sig, 'changes' => $changes];
        if ($request->filled('cadence'))
            $payload['cadence'] = $request->textInput('cadence');
        $res = DatabookAPI::adminReq('/follows/manage', 'post', $payload, 10);
        return $this->managePage($h, $sig, $res, $res[0] === 200 ? 'Saved.' : null);
    }

    private function managePage(string $h, string $sig, array $res, ?string $saved = null)
    {
        [$status, $body] = $res;
        $ok = $status === 200 && is_array($body['follows'] ?? null);
        return response()->view('follow_manage', ['pagetitle' => 'What you follow', 'ok' => $ok, 'data' => $ok ? $body : null,
            'action' => route('follow.manage.save', ['h' => $h, 'sig' => $sig]), 'saved' => $saved,
            'error' => $ok ? null : self::detail($body), 'noindex' => true,
            // Every follower has an account (docs/FOLLOW-ACCOUNTS-PLAN.md): say where else this lives.
            'accountLine' => $ok && config('identity.enabled') && !DatabookAPI::userToken()], $ok ? 200 : 404)
            ->header('Cache-Control', 'private, no-store');
    }

    /** A title's (or one of its lists') news as an Atom feed: public facts only, no email, no
     *  confirmation (FOLLOWING-PLAN §5.4a). */
    public function feed(string $code, ?string $exam = null)
    {
        $code = str_pad(strtoupper($code), 5, '0', STR_PAD_LEFT);
        $key = $exam !== null ? 'list:' . $exam . '|' . $code : 'title:' . $code;
        $data = DatabookAPI::reqOCE('/oce/follows/feed?' . http_build_query(['key' => $key]), 5);
        if (!is_array($data) || !is_array($data['events'] ?? null))
            abort(is_array($data) ? 404 : 503);
        return response()->view('feeds.follow', ['feed' => $data, 'self' => request()->url(),
            'page' => url('/t/' . $code . ($exam !== null ? '/candidates' : '')),
            'name' => $exam !== null ? $data['title'] . ', exam ' . ltrim($exam, '0') . ' list' : $data['title']])
            ->header('Content-Type', 'application/atom+xml; charset=utf-8');
    }

    /** A followed contract's news as Atom (amendments, extensions, six months ahead). */
    public function contractFeed(string $id)
    {
        $id = strtoupper($id);
        $data = DatabookAPI::reqOCE('/oce/follows/feed?' . http_build_query(['key' => 'contract:' . $id]), 5);
        if (!is_array($data) || !is_array($data['events'] ?? null))
            abort(is_array($data) ? 404 : 503);
        return response()->view('feeds.follow', ['feed' => $data, 'self' => request()->fullUrl(),
            'page' => route('procurement.contract', ['id' => $id]), 'name' => (string) $data['title']])
            ->header('Content-Type', 'application/atom+xml; charset=utf-8');
    }

    /** A capital project's news as Atom (phase, forecast completion, budget; §4). */
    public function capitalFeed(string $agency, string $fms)
    {
        $key = strtoupper($agency) . '|' . strtoupper($fms);
        $data = DatabookAPI::reqOCE('/oce/follows/feed?' . http_build_query(['key' => 'capital:' . $key]), 5);
        if (!is_array($data) || !is_array($data['events'] ?? null))
            abort(is_array($data) ? 404 : 503);
        return response()->view('feeds.follow', ['feed' => $data, 'self' => request()->url(),
            'page' => url('/p/' . rawurlencode(strtoupper($agency . $fms))), 'name' => (string) $data['title']])
            ->header('Content-Type', 'application/atom+xml; charset=utf-8');
    }

    /** A district's news as Atom: its capital projects, one line per kind of change per City update. */
    public function districtFeed(string $type, string $id)
    {
        $data = DatabookAPI::reqOCE('/oce/follows/feed?' . http_build_query(['key' => 'district:' . $type . ':' . (int) $id]), 5);
        if (!is_array($data) || !is_array($data['events'] ?? null))
            abort(is_array($data) ? 404 : 503);
        return response()->view('feeds.follow', ['feed' => $data, 'self' => request()->url(),
            'page' => \App\Http\Controllers\MyPlace::districtUrl($type, (string) (int) $id), 'name' => (string) $data['title']])
            ->header('Content-Type', 'application/atom+xml; charset=utf-8');
    }

    /** New and released solicitations, all or matching the list page's filters (q, method, industry). */
    public function solicitationsFeed(Request $request)
    {
        $params = array_filter(['q' => $request->textQuery('q', ''), 'method' => $request->textQuery('method', ''),
            'industry' => $request->textQuery('industry', '')], fn ($v) => trim($v) !== '');
        $data = DatabookAPI::reqOCE('/oce/follows/solicitations-feed?' . http_build_query($params), 5);
        if (!is_array($data) || !is_array($data['events'] ?? null))
            abort(503);
        return response()->view('feeds.follow', ['feed' => $data, 'self' => request()->fullUrl(),
            'page' => route('procurement.solicitations', $params), 'name' => (string) $data['title']])
            ->header('Content-Type', 'application/atom+xml; charset=utf-8');
    }

    public static function detail($body): string
    {
        if (is_array($body) && is_string($body['code'] ?? null) && is_string($body['detail'] ?? null) && $body['detail'] !== '')
            return $body['detail'];
        return 'Following is temporarily unavailable. Please try again later.';
    }
}
