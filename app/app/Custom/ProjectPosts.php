<?php

namespace App\Custom;

use App\Identity\Subscriptions;
use App\Mail\ProjectPostMail;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Mail;
use RuntimeException;
use Throwable;

/**
 * Sending a project's post to its followers (docs/PROJECT-UPDATES-PLAN.md §7, step 3; since Phase 4,
 * docs/TASKS-PLAN.md §4, as ONE follow event the daily follow email carries; `queue`).
 * the ONE place a post is sent. A post is sent ONCE: `email_send` holds a row per post
 * (UNIQUE list + item), taken at publish, so a double click, a retry or a later edit never
 * sends it again. Each subscriber gets their own email with their own stop link (never a list
 * in To or Bcc). Only from a Project admin's publish (ProjectSiteAdmin).
 *
 * One email a day (docs/FOLLOWING-EXPANSION-PLAN.md §3b; owner, 2026-12-01): publishing QUEUES
 * the post (`status` 'queued'); the daily run (follows:send digest, 13:20 UTC, 8:20 am in New
 * York) sends it, to the subscribers it has then. A manager cannot send a post at once. Until
 * project subscriptions become follows (plan §9, Phase 4) it is its own email at that hour.
 */
class ProjectPosts
{
    /** A post goes to at most this many in one request; a bigger list needs a queue first. */
    public const MAX_RECIPIENTS = 2000;

    public function __construct(private Subscriptions $subs)
    {
    }

    /** When and to how many a post was emailed, or null when it has not been. */
    public function sent(string $project, string $slug): ?array
    {
        if (!DB::connection('accounts')->getSchemaBuilder()->hasTable('email_send'))
            return null;
        $r = DB::connection('accounts')->table('email_send')->where('list', Subscriptions::projectList($project))->where('item', $slug)->first();
        return $r ? ['at' => $r->started_at, 'recipients' => (int) $r->recipients, 'failed' => (int) $r->failed, 'done' => (bool) $r->finished_at,
                      'followed' => ($r->status ?? '') === 'followed',
                      'status' => (string) ($r->status ?? 'sent'), 'queued' => ($r->status ?? 'sent') === 'queued',
                      // Still 'sending' an hour on: stopped part-way (some may have it); an admin looks.
                      'stuck' => ($r->status ?? '') === 'sending' && $r->started_at
                          && \Carbon\Carbon::parse($r->started_at)->lt(now()->subMinutes(self::STUCK_MINUTES))] : null;
    }

    /**
     * The post as the PUBLIC reads it on the live site, [title, html, url, project name]: the
     * subscriber list is open to anyone, so the mail is never the admin's own member view
     * (review 2026-11-22 S1: a members-only question in a post went to every subscriber). The
     * machine key alone, no person's token, so the api strips everything only members see. An
     * inline artifact goes as a link to its page (S13). A post that is not live is refused.
     */
    private function post(string $project, string $slug): array
    {
        $site = DatabookAPI::reqOCE('/project-sites/' . rawurlencode($project), 15);
        // Readable means the site's manifest came back: a timeout, a 503 or an error body is not "gone" (review 12-02).
        if (!is_array($site) || !is_array($site['manifest'] ?? null))
            throw new PostUnreadable('The site could not be read just now. Try again in a few minutes.');
        $doc = collect($site['manifest']['docs'] ?? [])->firstWhere('slug', $slug);
        $html = is_array($site) ? ($site['fragments'][$slug] ?? null) : null;
        if (!$doc || !is_string($html) || ($doc['type'] ?? '') !== 'update')
            throw new RuntimeException('That post is not on the public site yet: publish it to everyone first.');
        $html = \App\Http\Controllers\ProjectSite::fragmentAsLinks($html, $site + ['slug' => $project]);
        if (($doc['status'] ?? 'published') !== 'published')
            throw new RuntimeException('Only a post everyone can read is emailed: this one is ' . ($doc['status'] ?? '') . '.');
        return [(string) ($doc['title'] ?? $slug), $html, route('project-site.document', ['project' => $project, 'doc' => $slug]),
                (string) ($site['manifest']['project']['name'] ?? $project)];
    }

    /** "Send me a test": the post to the admin alone, marked as a test. */
    public function test(string $project, string $slug, array $me): void
    {
        [$title, $html, $url, $name] = $this->post($project, $slug);
        Mail::to((string) $me['email'])->send(new ProjectPostMail($name, $title, $html, $url, null, true));
    }

    /** The daily run (root's crontab: 20 13 * * * UTC, scripts/follows-send.sh digest). */
    public const DAILY_UTC = '13:20';
    /** A send still 'sending' after this long has stopped part-way (a crash mid-run). */
    public const STUCK_MINUTES = 60;

    /** The daily run's time in New York for today: 8:20 am in winter, 9:20 am in daylight time. */
    public static function dailyAt(): string
    {
        return \Carbon\Carbon::createFromFormat('H:i', self::DAILY_UTC, 'UTC')->setTimezone('America/New_York')->format('g:i a');
    }

    /**
     * Queue the post for the next daily email, once. Returns how many subscribers it will go to
     * as of now (it goes to those it has at the daily run). Throws if it is not public, or queued
     * or emailed already.
     */
    public function queue(string $project, string $slug, array $me): int
    {
        [$title, , $url] = $this->post($project, $slug);    // refuses a post the public cannot read
        $list = Subscriptions::projectList($project);
        // Phase 4 (docs/TASKS-PLAN.md §4): the post becomes ONE follow event, in the Feed at once and in
        // each follower's next daily email; ProjectPostMail is no longer sent. The `email_send` row stays
        // the once-only guard (status 'followed'), so a post is never sent twice.
        $followers = self::followers($project);
        if ($followers !== null && $followers['by_email'] > self::MAX_RECIPIENTS)
            throw new RuntimeException('This project has too many followers to send from here (' . $followers['by_email'] . '): ask a Databook admin.');
        try {
            $id = DB::connection('accounts')->table('email_send')->insertGetId(['list' => $list, 'item' => $slug, 'sent_by' => $me['id'] ?? null,
                'started_at' => now(), 'recipients' => 0, 'status' => 'followed']);
        } catch (Throwable) {
            throw new RuntimeException('This post was already sent to followers.');
        }
        [$st, $body] = DatabookAPI::adminReq('/restricted/follows/project-post', 'post',
            ['project' => $project, 'slug' => $slug, 'title' => $title, 'url' => $url], 15);
        if ($st !== 200 || empty($body['ok'])) {
            DB::connection('accounts')->table('email_send')->where('id', $id)->delete();   // not sent: may be tried again
            throw new RuntimeException('The post could not be sent to followers just now. Try again in a few minutes.');
        }
        $n = (int) ($followers['by_email'] ?? 0);
        DB::connection('accounts')->table('email_send')->where('id', $id)->update(['recipients' => $n, 'finished_at' => now()]);
        return $n;
    }

    /** A project's followers as counts, never an address: {following, by_email, waiting, stopped}; null when unreadable. */
    public static function followers(string $project): ?array
    {
        [$st, $body] = DatabookAPI::adminReq('/restricted/follows/project-followers?project=' . rawurlencode($project), 'get', null, 10);
        return $st === 200 && is_array($body) && isset($body['following']) ? array_map('intval', $body) : null;
    }

    /** The daily run: send every post queued BEFORE Phase 4, each to its subscribers then (a post queued since
     *  is a follow event, status 'followed', and is not here). Returns [posts, emails, failed]. */
    public function sendQueued(): array
    {
        $db = DB::connection('accounts');
        if (!$db->getSchemaBuilder()->hasColumn('email_send', 'status'))
            return [0, 0, 0];
        $posts = $emails = $failedAll = 0;
        foreach ($db->table('email_send')->where('status', 'queued')->orderBy('id')->get() as $row) {
            // Taken once: a second run at the same time finds it no longer queued.
            if (!$db->table('email_send')->where('id', $row->id)->where('status', 'queued')->update(['status' => 'sending', 'started_at' => now()]))
                continue;
            $project = substr((string) $row->list, strlen(Subscriptions::projectList('')));
            try {
                [$title, $html, $url, $name] = $this->post($project, (string) $row->item);
            } catch (PostUnreadable $e) {
                // The site could not be read: back in the queue for the next run, never withdrawn (a
                // withdrawn post can never be emailed again: one row per post; review 12-02).
                $db->table('email_send')->where('id', $row->id)->update(['status' => 'queued']);
                continue;
            } catch (Throwable $e) {
                // The site was read and the post is not there, or not public: withdrawn.
                $db->table('email_send')->where('id', $row->id)->update(['status' => 'withdrawn', 'finished_at' => now()]);
                continue;
            }
            $to = $this->subs->recipients((string) $row->list);
            $failed = 0;
            foreach ($to as $r) {
                try {
                    Mail::to($r->email)->send(new ProjectPostMail($name, $title, $html, $url, Subscriptions::stopUrl((int) $r->id)));
                } catch (Throwable $e) {
                    report($e);
                    $failed++;
                }
            }
            $db->table('email_send')->where('id', $row->id)->update(['status' => 'sent', 'finished_at' => now(),
                'recipients' => count($to), 'failed' => $failed]);
            $posts++;
            $emails += count($to);
            $failedAll += $failed;
        }
        return [$posts, $emails, $failedAll];
    }
}

/** The project site could not be read (not the same as "the post is gone"). */
class PostUnreadable extends RuntimeException
{
}
