<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Support\Facades\DB;

/*
 * Databook Maintenance is Databook Ops (docs/ONE-MENU-PLAN.md §5, N7): its slug is a grant
 * SCOPE too, so every grant and pending invitation naming it moves with it. On the
 * `accounts` connection only. Run with:
 *     php artisan migrate --database=accounts --force --path=database/migrations/2026_10_29_000000_rename_ops_project.php
 *
 * In the same deploy as the content rename (api/rename_site_project.py) and the code that
 * reads `project:ops` (workspace_projects.json): a grant still naming the old slug would
 * scope its holder to a project that no longer exists. Revoked grants move too, so the
 * record reads one name. Both directions, so down() undoes it exactly.
 *   - grants.scope: `project:<slug>`, and a by-project queue's unit `site-comments#<slug>`;
 *   - invitation.scope (granted at first sign-in) and invitation.project (the site the
 *     invitation answers on).
 */
return new class extends Migration
{
    protected $connection = 'accounts';

    private const OLD = 'databook-maintenance';
    private const NEW = 'ops';

    public function up(): void
    {
        $this->move(self::OLD, self::NEW);
    }

    public function down(): void
    {
        $this->move(self::NEW, self::OLD);
    }

    private function move(string $from, string $to): void
    {
        $db = DB::connection($this->connection);
        $schema = $db->getSchemaBuilder();
        $db->transaction(function () use ($db, $schema, $from, $to) {
            foreach (['project:', 'site-comments#'] as $prefix) {
                $db->table('grants')->where('scope', $prefix . $from)->update(['scope' => $prefix . $to]);
                if ($schema->hasTable('invitation') && $schema->hasColumn('invitation', 'scope'))
                    $db->table('invitation')->where('scope', $prefix . $from)->update(['scope' => $prefix . $to]);
            }
            if ($schema->hasTable('invitation') && $schema->hasColumn('invitation', 'project'))
                $db->table('invitation')->where('project', $from)->update(['project' => $to]);
        });
    }
};
