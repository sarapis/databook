<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

/*
 * Email subscriptions (docs/PROJECT-UPDATES-PLAN.md §4, owner 2026-11-01/02): the Databook
 * newsletter (`databook`) and each project's updates (`project:<slug>`), one row per list and
 * address. App\Identity\Subscriptions is its one owner. On the `accounts` connection only:
 *     php artisan migrate --database=accounts --force --path=database/migrations/2026_11_02_000000_email_subscription.php
 *
 * ⚠ A subscription is NOT a grant: it gives no access to anything (D1). Nothing reads this
 *   table to decide access.
 * ⚠ The address is private: never on a page but its owner's, never in a log line (row ids
 *   only), never exported unless a Databook admin turns a project's export on (D5).
 * ⚠ The confirm token is stored HASHED; the unsubscribe link carries an HMAC of the row id,
 *   so no working link is stored at all.
 * ⚠ `subscribed_at` is whether the address gets the list; `confirmed_at` whether its owner
 *   proved the inbox (a click, or signing in). An imported footer address is subscribed and
 *   never confirmed (Q2, Q3). `source` is where the person came from, kept on the
 *   `databook` row from the first signup on (D6).
 */
return new class extends Migration
{
    protected $connection = 'accounts';

    public function up(): void
    {
        $schema = Schema::connection($this->connection);
        if (!$schema->hasTable('email_subscription')) {
            $schema->create('email_subscription', function (Blueprint $t) {
                $t->id();
                $t->string('list', 120);                   // 'databook' | 'project:<slug>'
                $t->string('email', 320);                  // lower-cased
                $t->foreignId('person_id')->nullable()->constrained('person')->nullOnDelete();
                $t->string('source', 200);                 // 'footer' | 'project:<slug>' | 'member' | 'import:…'
                $t->text('source_detail')->nullable();     // JSON: the page the form was on
                $t->char('confirm_hash', 64)->nullable()->unique();
                $t->timestampTz('created_at')->useCurrent();
                $t->timestampTz('requested_at')->nullable();     // a form signup waiting for its click
                $t->timestampTz('confirmed_at')->nullable();
                $t->timestampTz('subscribed_at')->nullable();
                $t->timestampTz('unsubscribed_at')->nullable();
                $t->string('unsubscribe_via', 20)->nullable();   // link | settings | resend | bounce
                $t->timestampTz('synced_at')->nullable();        // last pushed to Resend
                $t->text('sync_error')->nullable();
                $t->unique(['list', 'email']);
                $t->index('email');
                $t->index('person_id');
            });
        }
        // Each list's Resend topic (made on first use), and a project's switches that are not
        // content: whether a Databook admin turned its export on (D5).
        if (!$schema->hasTable('email_list')) {
            $schema->create('email_list', function (Blueprint $t) {
                $t->string('list', 120)->primary();
                $t->string('resend_topic_id', 64)->nullable();
                $t->boolean('export_allowed')->default(false);
                $t->timestampTz('updated_at')->useCurrent();
            });
        }
        // What a project emailed (step 3 of PROJECT-UPDATES-PLAN §8): one row per post sent,
        // so a post is emailed ONCE, however often it is edited afterwards.
        if (!$schema->hasTable('email_send')) {
            $schema->create('email_send', function (Blueprint $t) {
                $t->id();
                $t->string('list', 120);
                $t->string('item', 200);                   // the post's slug
                $t->foreignId('sent_by')->nullable()->constrained('person')->nullOnDelete();
                $t->timestampTz('started_at')->useCurrent();
                $t->timestampTz('finished_at')->nullable();
                $t->unsignedInteger('recipients')->default(0);
                $t->unsignedInteger('failed')->default(0);
                $t->unique(['list', 'item']);
            });
        }
    }

    public function down(): void
    {
        $schema = Schema::connection($this->connection);
        $schema->dropIfExists('email_send');
        $schema->dropIfExists('email_list');
        $schema->dropIfExists('email_subscription');
    }
};
