<?php

namespace App\Console\Commands;

use App\Custom\DatabookAPI;
use App\Mail\FollowUpdateMail;
use Illuminate\Console\Command;
use Illuminate\Support\Facades\Mail;

/**
 * Email followers what changed (docs/FOLLOWING-PLAN.md §5.5): the api says what is due
 * (routers/follows.py: each address's follows and their events not yet sent, a list position's
 * own line included), this sends one email per address and reports back, so a failed send is
 * tried again next run and one that went out is never repeated (follow_delivery).
 *
 *   docker compose exec -T -u www-data app php artisan follows:send immediate|digest [--dry-run] </dev/null
 *
 * From root's crontab through scripts/follows-send.sh: `immediate` every 15 minutes, `digest`
 * daily (the api sends a weekly reader's digest on Mondays only). Never prints an address.
 */
class FollowsSend extends Command
{
    protected $signature = 'follows:send {mode : immediate or digest} {--dry-run : count who is due, send nothing}';
    protected $description = 'Email followers what changed on what they follow (one email a day at most; `immediate` sends nothing since §3b)';
    public const GAP_MS = 250;

    public function handle(): int
    {
        $mode = (string) $this->argument('mode');
        if (!in_array($mode, ['immediate', 'digest'], true)) {
            $this->error('mode is immediate or digest');
            return self::FAILURE;
        }
        [$status, $body] = DatabookAPI::adminReq('/restricted/follows/due?mode=' . $mode, 'get', null, 120);
        if ($status !== 200 || !is_array($body['readers'] ?? null)) {
            $this->error("The api did not answer who is due ($status); no follow email was sent.");
            if ($mode === 'digest')
                $this->sendPosts();          // project posts do not depend on the follow store (review 12-02)
            return self::FAILURE;
        }
        $readers = $body['readers'];
        if ($this->option('dry-run')) {
            $this->line(count($readers) . " reader(s) due ($mode); nothing sent (dry run).");
            return self::SUCCESS;
        }
        $done = [];
        $failed = 0;
        foreach ($readers as $i => $r) {
            // ⚠ Resend refuses a burst (2026-11-08: 13 confirmation emails in 0.7s, the 8th, 10th
            // and 12th answered 429): at most about 4 a second.
            if ($i > 0)
                usleep(self::GAP_MS * 1000);
            $signed = !empty($r['manage']['h']) ? ['h' => $r['manage']['h'], 'sig' => $r['manage']['sig']] : null;
            $manage = $signed ? route('follow.manage', $signed) : route('my.following');
            $follows = array_map(fn ($f) => [
                'label' => (string) $f['label'], 'url' => (string) $f['url'], 'group' => (string) ($f['group'] ?? 'more'),
                'events' => array_map(fn ($e) => self::withLinks((array) $e, (int) $f['id'], $manage), (array) $f['events']),
                'stop_url' => route('follow.off', ['id' => (int) $f['id'], 'sig' => (string) $f['unsub_sig']]),
            ], (array) $r['follows']);
            try {
                Mail::to($r['email'])->send(new FollowUpdateMail($mode, $follows, $manage, (string) ($r['cadence'] ?? 'daily'),
                    $signed ? route('follow.stopall', $signed) : $manage, is_string($r['notice'] ?? null) ? $r['notice'] : null));
            } catch (\Throwable $e) {
                $failed++;
                // The exception's class only: a transport error can quote the recipient's address.
                report(new \RuntimeException('follows:send: a send failed (' . get_class($e) . ')'));
                continue;
            }
            // ⚠ Recorded right after EACH send (review): one record after the loop let a crash, or a
            // run that outlasted 15 minutes, send everything again.
            $items = [];
            // A weekly postings summary is one line for many events: each is recorded as sent.
            foreach ($r['follows'] as $f)
                foreach ($f['events'] as $e)
                    foreach ((array) ($e['event_ids'] ?? [$e['id']]) as $eid)
                        $items[] = [(int) $f['id'], (int) $eid];
            [$st] = DatabookAPI::adminReq('/restricted/follows/sent', 'post',
                ['mode' => $mode, 'items' => $items, 'readers' => $mode === 'digest' ? [(string) $r['email_hash']] : []], 30);
            if ($st !== 200) {
                $this->error('A send went out but the api did not record it (' . $st . '); stopping so nothing is sent twice.');
                if ($mode === 'digest')
                    $this->sendPosts();      // their own once-only record, in the accounts database
                return self::FAILURE;
            }
            $done[] = (string) $r['email_hash'];
        }
        $this->line(count($done) . " sent, $failed failed, of " . count($readers) . " due ($mode).");
        // Project posts queued since the last run go now, with the daily email (FOLLOWING-EXPANSION-PLAN
        // §3b): their own email until project subscriptions become follows (plan §9, Phase 4).
        if ($mode === 'digest')
            $failed += $this->sendPosts();
        // How following is going, from the store (FOLLOWING-PLAN §5 Measures). Counts only, into the
        // cron log, on the digest run; a failure here fails nothing.
        if ($mode === 'digest') {
            [$ss, $s] = DatabookAPI::adminReq('/restricted/follows/stats', 'get', null, 30);
            if ($ss === 200 && is_array($s))
                $this->line(sprintf('follows: %d requested, %d confirmed, %d stopped in 7 days; %d active (%d list positions, %d signed in); %d events in 7 days, newest %s.',
                    $s['requested_7d'] ?? 0, $s['confirmed_7d'] ?? 0, $s['stopped_7d'] ?? 0, $s['active'] ?? 0,
                    $s['list_positions'] ?? 0, $s['signed_in'] ?? 0, $s['events_7d'] ?? 0, $s['newest_event'] ?? 'none'));
        }
        return $failed ? self::FAILURE : self::SUCCESS;
    }

    /** A weekly postings summary's three links (J-migrate, canvas board 0d): stop job postings, get
     *  them daily (both signed one-click pages), and change what I follow. Other lines unchanged. */
    public static function withLinks(array $e, int $followId, string $manage): array
    {
        if (($e['event'] ?? null) !== 'postings_summary')
            return $e;
        $sigs = (array) ($e['actions'] ?? []);
        $e['links'] = array_filter([
            'stop' => isset($sigs['stop']) ? route('follow.postings.form', ['id' => $followId, 'action' => 'stop', 'sig' => $sigs['stop']]) : null,
            'daily' => isset($sigs['daily']) ? route('follow.postings.form', ['id' => $followId, 'action' => 'daily', 'sig' => $sigs['daily']]) : null,
            'change' => $manage,
        ]);
        return $e;
    }

    /** Project posts queued since the last run (FOLLOWING-EXPANSION-PLAN §3b): their own email at the
     *  daily hour until project subscriptions become follows (plan §9). Run even when the follow email
     *  failed. Returns how many failed (a failure fails the run, so its healthcheck pages someone). */
    private function sendPosts(): int
    {
        if (!config('identity.enabled'))                  // posts live in the accounts database
            return 0;
        try {
            [$p, $e, $pf] = app(\App\Custom\ProjectPosts::class)->sendQueued();
            $this->line("project posts: {$p} sent to {$e} subscriber email(s), {$pf} failed.");
            return $pf;
        } catch (\Throwable $ex) {
            report($ex);
            $this->error('Project posts could not be sent (' . get_class($ex) . ').');
            return 1;
        }
    }
}
