<?php

namespace App\Console\Commands;

use App\Identity\Grants;
use Illuminate\Console\Command;
use Illuminate\Support\Facades\DB;
use Throwable;

/**
 * The first admin (decision 18: "granted once from the command line on the
 * box"), and a way back in if every admin is locked out. Runs the same
 * App\Identity\Grants as the admin page, so the Authentik group is set first
 * and a failure there leaves no grant.
 *
 *   docker compose exec -T -u www-data app php artisan identity:grant you@example.org admin
 *
 * The person must have signed in once: signing in is what creates them.
 */
class IdentityGrant extends Command
{
    protected $signature = 'identity:grant {email} {role : admin|moderator|ai|member|manager|project-admin|pro} {--scope= : project:<slug> (member, manager, project-admin)} {--note=} {--expires= : pro only: when the year ends (default: a year from now)} {--source= : pro only: gift|complimentary|enterprise (default: complimentary)}';
    protected $description = 'Grant a role to a person who has signed in (the first admin; decision 18)';

    public function handle(Grants $grants): int
    {
        $email = mb_strtolower(trim($this->argument('email')));
        $ids = DB::connection('accounts')->table('person')->whereRaw('lower(email) = ?', [$email])
            ->whereNull('disabled_at')->pluck('id');
        if ($ids->count() !== 1) {
            $this->error($ids->isEmpty()
                ? "No active person has the email $email. They must sign in once first."
                : "More than one person has the email $email; grant from /admin/people instead.");
            return self::FAILURE;
        }
        try {
            $pro = $this->argument('role') === 'pro';
            $id = $grants->grant($ids->first(), $this->argument('role'), $this->option('scope') ?: null,
                null, $this->option('note') ?: 'granted from the command line',
                $pro ? ($this->option('expires') ?: now()->addYear()->toIso8601String()) : ($this->option('expires') ?: null),
                $pro ? ($this->option('source') ?: 'complimentary') : ($this->option('source') ?: null));
        } catch (Throwable $e) {
            $this->error('Not granted: ' . $e->getMessage());
            return self::FAILURE;
        }
        $this->info("Granted {$this->argument('role')} to person:{$ids->first()} (grant $id).");
        return self::SUCCESS;
    }
}
