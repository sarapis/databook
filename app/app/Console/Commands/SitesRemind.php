<?php

namespace App\Console\Commands;

use App\Custom\DatabookAPI;
use App\Identity\Invitations;
use Illuminate\Console\Command;

/**
 * "Still waiting for you" reminders (PROJECT-SITES-PLAN decision 48). The api decides who
 * is due (api/modules/sitereminders.py: listed under an addressee, an account or an
 * invitation to answer on that project, open public questions they have not answered,
 * not stopped, something new or a week since the last); this sends and reports back.
 *
 *   docker compose exec -T -u www-data app php artisan sites:remind [--dry-run] </dev/null
 *
 * Weekly from root's crontab through scripts/site-reminders.sh. A failed api call exits
 * non-zero; nobody due is a success that says so.
 */
class SitesRemind extends Command
{
    protected $signature = 'sites:remind {--dry-run : list who is due, send nothing}';
    protected $description = "Email each person the project-site questions still waiting on them (decision 48)";

    public function handle(Invitations $invitations): int
    {
        [$status, $body] = DatabookAPI::adminReq('/project-sites/_reminders', 'get', null, 120);
        if ($status !== 200 || !is_array($body['reminders'] ?? null)) {
            $this->error("The api did not answer who is due ($status); nothing was sent.");
            return self::FAILURE;
        }
        $due = $body['reminders'];
        $sent = [];
        foreach ($due as $r) {
            $project = ['project' => $r['project'], 'site' => $r['site'], 'addressee' => implode(', ', $r['as'] ?? []),
                        'waiting' => (int) $r['waiting'], 'questions' => $r['questions'] ?? [], 'reminder' => true];
            if ($this->option('dry-run')) {
                $this->line(sprintf('due: %s on %s, %d waiting (%s)', $r['email'], $r['project'], $r['waiting'],
                                    $r['has_account'] ? 'account' : 'invited'));
                continue;
            }
            $ok = $r['has_account']
                ? $invitations->remindMember($r['email'], $project)
                : $invitations->remindInvited($r['email'], $project, ['id' => null, 'name' => '', 'email' => '']);
            if ($ok)
                $sent[] = ['project' => $r['project'], 'email' => $r['email'], 'slugs' => $r['slugs'] ?? []];
            else
                $this->warn("not sent: {$r['email']} on {$r['project']}");
        }
        if ($sent) {
            [$status] = DatabookAPI::adminReq('/project-sites/_reminders/sent', 'post', ['items' => $sent], 30);
            if ($status !== 200) {
                $this->error('Sent ' . count($sent) . " but the api did not record them ($status): the next run may repeat them.");
                return self::FAILURE;
            }
        }
        $this->info(sprintf('%d due, %d sent%s.', count($due), count($sent), $this->option('dry-run') ? ' (dry run)' : ''));
        return count($sent) === count($due) || $this->option('dry-run') ? self::SUCCESS : self::FAILURE;
    }
}
