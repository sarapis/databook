<?php

namespace App\Console\Commands;

use App\Custom\DatabookAPI;
use App\Custom\NoticeLinks;
use App\Custom\SendRecord;
use App\Custom\SiteReminders;
use App\Mail\ContributionNoticesMail;
use Illuminate\Console\Command;
use Illuminate\Support\Facades\Log;
use Illuminate\Support\Facades\Mail;

/**
 * What happened with people's contributions, by email (docs/CONTRIBUTION-LOOP-PLAN.md §5.5).
 * The api decides (routers/person_notices.py: each person's waiting notices for this
 * delivery, re-checked against the read rule as them); this sends one email per person and
 * reports each back as soon as it is sent (App\Custom\SendRecord), so nothing is sent twice.
 * Withheld notices (a task they may no longer read) are marked too, and never sent.
 *
 *   docker compose exec -T -u www-data app php artisan notices:send digest [--dry-run] </dev/null
 *   docker compose exec -T -u www-data app php artisan notices:send immediate </dev/null
 *
 * From root's crontab through scripts/notices-send.sh: the digest daily, immediate every
 * 15 minutes. A failed api call exits non-zero; nobody due is a success that says so.
 *
 * The digest also carries the "still waiting on you" reminders due that day for the people
 * it goes to (owner, 2026-11-03: one email, not two). The reminder job's api decides who is
 * due and which questions (routers/site_reminders.py), exactly as for its own weekly email;
 * a reminder sent here is recorded there, so the weekly run does not repeat it. If the
 * reminder call fails the digest still goes, without that section.
 */
class NoticesSend extends Command
{
    protected $signature = 'notices:send {mode : digest or immediate} {--dry-run : list who is due, send nothing}';
    protected $description = 'Email people what happened with their contributions (digest or immediate)';

    public function handle(): int
    {
        $mode = (string) $this->argument('mode');
        if (!in_array($mode, ['digest', 'immediate'], true)) {
            $this->error('mode is digest or immediate');
            return self::FAILURE;
        }
        // What an earlier run sent but could not record goes first, or it would be sent again.
        if (!$this->option('dry-run') && !SendRecord::replay('notices')) {
            $this->error('An earlier run\'s sends are still not recorded by the api; nothing was sent.');
            return self::FAILURE;
        }
        [$status, $body] = DatabookAPI::adminReq('/notices/due?mode=' . $mode, 'get', null, 120);
        if ($status !== 200 || !is_array($body['people'] ?? null)) {
            $this->error("The api did not answer who is due ($status); nothing was sent.");
            return self::FAILURE;
        }
        $people = $body['people'];
        $waiting = $mode === 'digest' ? $this->remindersByEmail() : [];
        $reminded = [];
        $withheld = array_values(array_filter($body['withheld'] ?? [], 'is_int'));
        // Withheld notices are never sent: marking them can wait for the next run if it fails.
        if (!$this->option('dry-run') && $withheld && !SendRecord::record('/notices/sent', ['ids' => $withheld]))
            $this->warn(count($withheld) . ' withheld notice(s) were not marked: the next run withholds them again.');
        $failed = 0;
        $sentPeople = 0;
        foreach ($people as $p) {
            $n = array_sum(array_map(fn ($x) => count($x['made'] ?? []) + count($x['done'] ?? []) + count($x['moved'] ?? []) + count($x['resolved'] ?? []) + count($x['suggested'] ?? []), $p['projects']));
            $theirs = $waiting[mb_strtolower((string) ($p['email'] ?? ''))] ?? [];
            if ($this->option('dry-run')) {
                $this->line(sprintf('due: person %d, %d notice(s) on %s, %d site(s) with questions waiting', $p['person_id'], $n,
                                    implode(', ', array_column($p['projects'], 'project')), count($theirs)));
                continue;
            }
            // ⚠ Resend refuses a burst (2026-11-08: 3 of 13 emails sent in 0.7s answered 429): the
            // same spacing as follows:send, about 4 a second.
            if ($sentPeople++ > 0)
                usleep(FollowsSend::GAP_MS * 1000);
            try {
                Mail::to($p['email'])->send(new ContributionNoticesMail((string) ($p['name'] ?? ''), $p['projects'],
                    route('my.notifications'), NoticeLinks::stopUrl((int) $p['person_id']), $mode === 'digest', $theirs,
                    route('my.contributions')));
            } catch (\Throwable $e) {
                $failed++;
                // ⚠ The person's id only: never the address.
                Log::error('[notices] the ' . $mode . ' email for person ' . (int) $p['person_id'] . ' was not sent: ' . get_class($e));
                $this->warn('not sent: person ' . (int) $p['person_id']);
                continue;
            }
            // Recorded as soon as THEIR email went, never once at the end: a run that dies part-way
            // (a deploy recreates this container) repeats nobody it already mailed (review 2026-11-20 M8).
            $ids = array_values(array_filter($p['ids'] ?? [], 'is_int'));
            $theirReminders = array_map(fn ($r) => ['project' => $r['project'], 'email' => $r['email'], 'slugs' => $r['slugs']], $theirs);
            array_push($reminded, ...$theirReminders);
            $unrecorded = [];
            if ($ids && !SendRecord::record('/notices/sent', ['ids' => $ids]))
                $unrecorded[] = ['/notices/sent', ['ids' => $ids]];
            if ($theirReminders && !SendRecord::record('/project-sites/_reminders/sent', ['items' => $theirReminders]))
                $unrecorded[] = ['/project-sites/_reminders/sent', ['items' => $theirReminders]];
            if ($unrecorded) {
                foreach ($unrecorded as [$uri, $payload])
                    SendRecord::keep('notices', $uri, $payload);
                $this->error('Sent person ' . (int) $p['person_id'] . "'s email but the api did not record it: stopped here; "
                             . 'the next run records it before it sends anything.');
                return self::FAILURE;
            }
        }
        $this->info(sprintf('%s: %d person(s) due, %d emailed, %d withheld notice(s), %d reminder(s) carried%s.', $mode, count($people),
                            $this->option('dry-run') ? 0 : count($people) - $failed, count($withheld), count($reminded),
                            $this->option('dry-run') ? ' (dry run)' : ''));
        return $failed === 0 ? self::SUCCESS : self::FAILURE;
    }

    /**
     * lowercase email => the reminders due for that address, as the reminder job would send
     * them: [{project, site, email, waiting, slugs, questions, stop}]. People with an account
     * only (a digest goes to an account). Empty when the api cannot say: the digest goes anyway.
     */
    private function remindersByEmail(): array
    {
        [$status, $body] = DatabookAPI::adminReq('/project-sites/_reminders', 'get', null, 120);
        if ($status !== 200 || !is_array($body['reminders'] ?? null)) {
            Log::warning("[notices] the digest could not ask which questions are waiting ($status); sent without them");
            $this->warn("Reminders unavailable ($status): the digest goes without them.");
            return [];
        }
        $out = [];
        foreach ($body['reminders'] as $r) {
            if (empty($r['has_account']) || empty($r['email']) || empty($r['project']))
                continue;
            $email = mb_strtolower((string) $r['email']);
            $out[$email][] = ['project' => $r['project'], 'site' => (string) ($r['site'] ?? $r['project']), 'email' => $email,
                              'waiting' => (int) ($r['waiting'] ?? 0), 'slugs' => array_values($r['slugs'] ?? []),
                              'questions' => array_slice(array_values($r['questions'] ?? []), 0, \App\Identity\Invitations::MAX_LISTED),
                              // ⚠ Absolute: landing() is a path, and a mail client has no base to resolve it against.
                              'url' => url(\App\Identity\Invitations::landing($r['project'])),
                              'stop' => SiteReminders::stopUrl($r['project'], $email)];
        }
        return $out;
    }
}
