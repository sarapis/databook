<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

/*
 * Invitations to create a Databook account (owner, 2026-10-16): an admin enters one or
 * more email addresses and a message on /admin/people; each address gets an email with
 * a link to /invite/{token}, which records the click and opens the ordinary sign-up
 * (App\Identity\Invitations). On the `accounts` connection only. Run with:
 *     php artisan migrate --database=accounts --force --path=database/migrations/2026_10_16_000000_create_invitation.php
 *
 * ⚠ The token is stored HASHED (sha256 of the random token in the link), so the table
 *   never holds a working link.
 * ⚠ "Joined" is not stored: it is read from person.email at display time, so an invite
 *   counts as accepted however the person signed up (the link, or Google directly).
 * ⚠ Deleting the inviting person keeps the invitation (invited_by SET NULL).
 * ⚠ role/scope (owner, 2026-10-16): granted at the invited person's FIRST sign-in, through
 *   App\Identity\Grants like any grant; applied_at / grant_error record the outcome.
 */
return new class extends Migration
{
    protected $connection = 'accounts';

    public function up(): void
    {
        $schema = Schema::connection($this->connection);
        if ($schema->hasTable('invitation'))
            return;
        $schema->create('invitation', function (Blueprint $t) {
            $t->id();
            $t->string('email', 320);                       // lower-cased
            $t->text('message')->nullable();
            $t->char('token_hash', 64)->unique();
            $t->foreignId('invited_by')->nullable()->constrained('person')->nullOnDelete();
            $t->timestampTz('created_at')->useCurrent();
            $t->timestampTz('sent_at')->nullable();
            $t->text('send_error')->nullable();
            $t->unsignedInteger('send_count')->default(0);
            $t->timestampTz('clicked_at')->nullable();
            $t->timestampTz('revoked_at')->nullable();
            // A role to grant when the person first signs in (never admin), and its scope.
            $t->string('role', 40)->nullable();
            $t->string('scope', 200)->nullable();
            $t->timestampTz('applied_at')->nullable();
            $t->foreignId('applied_person_id')->nullable()->constrained('person')->nullOnDelete();
            $t->text('grant_error')->nullable();
            $t->index('email');
        });
    }

    public function down(): void
    {
        Schema::connection($this->connection)->dropIfExists('invitation');
    }
};
