<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

/*
 * An invitation to ANSWER a project's questions (PROJECT-SITES-PLAN decision 46, owner
 * 2026-10-16: option A). Sent from a project's Questions tab to the people an addressee
 * is (decision 45); `project` is the site's slug, `project_context` what the email says
 * (the site's name, the addressee, the questions waiting at send time), kept so a resend
 * says the same. At the first sign-in the person lands on the questions waiting on them
 * (Invitations::landingOnSignIn). Run with:
 *     php artisan migrate --database=accounts --force --path=database/migrations/2026_10_16_200000_add_invitation_project.php
 */
return new class extends Migration
{
    protected $connection = 'accounts';

    public function up(): void
    {
        $schema = Schema::connection($this->connection);
        if (!$schema->hasTable('invitation') || $schema->hasColumn('invitation', 'project'))
            return;
        $schema->table('invitation', function (Blueprint $t) {
            $t->string('project', 64)->nullable()->index();
            $t->text('project_context')->nullable();        // json
        });
    }

    public function down(): void
    {
        $schema = Schema::connection($this->connection);
        if ($schema->hasColumn('invitation', 'project'))
            $schema->table('invitation', fn (Blueprint $t) => $t->dropColumn(['project', 'project_context']));
    }
};
