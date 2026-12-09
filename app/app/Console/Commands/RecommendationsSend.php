<?php

namespace App\Console\Commands;

use App\Custom\DatabookAPI;
use App\Custom\ProjectSites;
use App\Custom\SendRecord;
use App\Custom\SiteReminders;
use App\Identity\Invitations;
use App\Mail\RecommendationMail;
use Illuminate\Console\Command;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Log;
use Illuminate\Support\Facades\Mail;

/**
 * Email the people someone suggested to answer a question (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §5,
 * §6, §8). The api decides who is due and folds an address's suggestions into one email a week
 * (routers/site_questions.py, modules/siterecommend); this decides each one's BUTTON from the
 * accounts it alone can read, sends, and reports back, so nothing is sent twice:
 *   - no account: an invitation that opens a short sign-up and lands on the question
 *     (Invitations::linkToAnswer, §8 step 3a);
 *   - an account: the one-click link that signs them in to the question (§8.1, /a/{token},
 *     AnswerLink), or, for an admin, the ordinary sign-in back to it (their passkey).
 *
 *   docker compose exec -T -u www-data app php artisan recommendations:send [--dry-run] </dev/null
 *
 * From root's crontab through scripts/recommendations-send.sh, every 5 minutes. ⚠ A real send
 * goes to the suggested address: while testing, only to the owner's (§6 "Testing").
 */
class RecommendationsSend extends Command
{
    protected $signature = 'recommendations:send {--dry-run : list who is due, send nothing}';
    protected $description = 'Email the people suggested to answer a question';

    public function handle(Invitations $invitations, \App\Identity\SigninStrength $strength): int
    {
        // What an earlier run sent but could not record goes first: otherwise due() offers it again.
        if (!$this->option('dry-run') && !SendRecord::replay('recommendations')) {
            $this->error('An earlier run\'s sends are still not recorded by the api; nothing was sent.');
            return self::FAILURE;
        }
        [$status, $body] = DatabookAPI::adminReq('/project-sites/_recommendations/due', 'get', null, 120);
        if ($status !== 200 || !is_array($body['people'] ?? null)) {
            $this->error("The api did not answer who is due ($status); nothing was sent.");
            return self::FAILURE;
        }
        $sent = $failed = 0;
        foreach ($body['people'] as $p) {
            $email = mb_strtolower((string) ($p['email'] ?? ''));
            $items = array_values(array_filter($p['items'] ?? [], 'is_array'));
            if (!filter_var($email, FILTER_VALIDATE_EMAIL) || !$items)
                continue;
            if ($this->option('dry-run')) {
                $this->line(sprintf('due: one email, %d suggestion(s), on %s', count($items),
                                    implode(', ', array_unique(array_column($items, 'project')))));
                continue;
            }
            if ($sent + $failed > 0)
                usleep(FollowsSend::GAP_MS * 1000);    // Resend refuses a burst (as notices:send)
            // An account is a person with a sign-in: one made for a reply address (E1) has none yet.
            $account = DB::connection('accounts')->table('person')->whereRaw('lower(email) = ?', [$email])
                ->whereNull('disabled_at')->whereExists(fn ($q) => $q->select(DB::raw(1))->from('identity')
                    ->whereColumn('identity.person_id', 'person.id'))->first();
            $replyDomain = (string) config('services.resend.reply_domain');
            $ids = array_map(fn ($i) => (int) $i['id'], $items);
            $invitationId = null;
            $mailItems = [];
            // Several questions in one email (owner, 2026-11-16): no replying; everything leads to My
            // Questions. Without an account that is ONE invitation for the email, landing on the list.
            // ⚠ The list as a PATH (AnswerLink::listPath): the sign-in and the first landing each drop
            // an absolute URL (review 2026-11-20 L1).
            $several = count($items) > 1;
            $listLink = null;
            $listPath = \App\Http\Controllers\AnswerLink::listPath();
            if (!$account && $several) {
                $inv = $invitations->linkToAnswer($email, ['project' => $items[0]['project'], 'site' => $items[0]['question']['site'] ?? '',
                                                           'waiting' => 1, 'questions' => []], $listPath);
                $listLink = $inv['url'] ?? (string) config('identity.signup_url');
                $invitationId = $inv['id'] ?? null;
            } elseif ($account && $several) {
                $listLink = !empty($items[0]['link_token']) && !$strength->personIsStrong((int) $account->id)
                    ? route('answer.link', ['token' => $items[0]['link_token'], 'to' => 'questions'])
                    : route('identity.signin', ['return' => $listPath]);
            }
            foreach ($items as $i) {
                $q = $i['question'];
                $landing = ProjectSites::url(rawurlencode($i['project']), 'questions/' . (int) $q['number']);
                if (!$account && $several) {
                    $link = $listLink;
                } elseif ($account) {
                    // The one-click link (§8.1) for anyone who may sign in by an emailed link; an
                    // admin (a strong grant, #1190) gets the ordinary sign-in and their passkey.
                    $link = !empty($i['link_token']) && !$strength->personIsStrong((int) $account->id)
                        ? route('answer.link', ['token' => $i['link_token']])
                        : route('identity.signin', ['return' => $landing]);
                } else {
                    $inv = $invitations->linkToAnswer($email, ['project' => $i['project'], 'site' => $q['site'],
                                                              'waiting' => 1, 'questions' => []], $landing);
                    $link = $inv['url'] ?? (string) config('identity.signup_url');
                    $invitationId ??= $inv['id'] ?? null;
                }
                $mailItems[] = $i + ['link' => $link, 'signed_up' => (bool) $account, 'list_link' => $listLink,
                                     'not_me_url' => route('recommend.link', ['token' => $i['token']]),
                                     // Answer by replying (§10): the question's own reply address, when receiving is on.
                                     'reply_address' => !$several && $replyDomain !== '' && !empty($i['reply_token'])
                                         ? 'q' . (int) $q['number'] . '.' . $i['reply_token'] . '@' . $replyDomain : null];
            }
            $lead = $mailItems[0];
            try {
                Mail::to($email)->send(new RecommendationMail($mailItems, route('recommend.stop', ['token' => $lead['token']]),
                    SiteReminders::stopUrl($lead['project'], $email)));
                $ok = true;
                $sent++;
            } catch (\Throwable $e) {
                $ok = false;
                $failed++;
                // ⚠ The ids only: never the address.
                Log::error('[recommend] suggestion email ' . implode(',', $ids) . ' was not sent: ' . get_class($e));
            }
            // Tried SendRecord::TRIES times; if the api still does not take it, parked and replayed
            // before the next run asks who is due, so a failed record never re-sends the same email
            // every five minutes (review 2026-11-20 M8).
            $record = ['ids' => $ids, 'ok' => $ok, 'invitation_id' => $invitationId];
            if (!SendRecord::record('/project-sites/_recommendations/sent', $record)) {
                SendRecord::keep('recommendations', '/project-sites/_recommendations/sent', $record);
                $this->error("Sent suggestion(s) " . implode(',', $ids) . ' but the api did not record them: stopped here; '
                             . 'the next run records them before it sends anything.');
                return self::FAILURE;
            }
        }
        $this->info(sprintf('%d email(s) due, %d sent, %d failed%s.', count($body['people']), $sent, $failed,
                            $this->option('dry-run') ? ' (dry run)' : ''));
        return $failed === 0 ? self::SUCCESS : self::FAILURE;
    }
}
