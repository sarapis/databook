<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

/*
 * The Authentik invitation behind each Databook invitation (owner, 2026-10-16;
 * App\Identity\AuthentikInvitations): its uuid is the ?itoken= that prefills the
 * sign-up and lets the invited address skip the confirmation email. Null when Authentik
 * could not make one: the link then opens the ordinary sign-up. Run with:
 *     php artisan migrate --database=accounts --force --path=database/migrations/2026_10_16_100000_add_invitation_authentik.php
 */
return new class extends Migration
{
    protected $connection = 'accounts';

    public function up(): void
    {
        $schema = Schema::connection($this->connection);
        if (!$schema->hasTable('invitation') || $schema->hasColumn('invitation', 'ak_invitation'))
            return;
        $schema->table('invitation', function (Blueprint $t) {
            $t->string('ak_invitation', 36)->nullable();
            $t->text('ak_error')->nullable();
        });
    }

    public function down(): void
    {
        $schema = Schema::connection($this->connection);
        if ($schema->hasColumn('invitation', 'ak_invitation'))
            $schema->table('invitation', fn (Blueprint $t) => $t->dropColumn(['ak_invitation', 'ak_error']));
    }
};
