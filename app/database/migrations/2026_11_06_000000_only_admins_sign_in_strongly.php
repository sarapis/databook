<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Support\Facades\DB;

/*
 * Owner, 2026-11-06: "Only site admins should need a passkey." On the `accounts`
 * connection only. Run with:
 *     php artisan migrate --database=accounts --force --path=database/migrations/2026_11_06_000000_only_admins_sign_in_strongly.php
 *
 * Admin stays strong in code (App\Identity\SigninStrength::FIXED); reviewer and
 * project-admin left FIXED in the same change. This marks every role an admin or a
 * migration had made strong (trusted, by 2026_10_03) standard again. It changes only
 * the flag: `php artisan identity:signin-groups --apply` then takes holders out of the
 * Authentik groups (a flag that reads standard while someone is still in a group only
 * leaves them stricter than needed). An admin can mark a role strong again on
 * /admin/access, which moves its holders through the group first.
 */
return new class extends Migration
{
    protected $connection = 'accounts';

    public function up(): void
    {
        DB::connection($this->connection)->table('role_signin')->where('strong', true)
            ->update(['strong' => false, 'set_by' => null, 'set_at' => now()]);
    }

    public function down(): void
    {
        // Trusted's default from 2026_10_03; a role an admin had marked is not restored.
        DB::connection($this->connection)->table('role_signin')->updateOrInsert(
            ['role' => 'trusted'], ['strong' => true, 'set_by' => null, 'set_at' => now()]);
    }
};
