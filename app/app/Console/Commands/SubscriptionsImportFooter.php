<?php

namespace App\Console\Commands;

use App\Identity\Subscriptions;
use Illuminate\Console\Command;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;

/**
 * Move the old footer list into Databook's subscriptions, ONCE (docs/PROJECT-UPDATES-PLAN.md,
 * D10, Q2, Q3): the JSON file in the app's storage and the Airtable table the footer pushed
 * to. Each address becomes a `databook` row, SUBSCRIBED from the day it joined and NEVER
 * confirmed (they asked once; nobody is emailed), with source `import:footer-json` or
 * `import:footer-airtable`. An address already on the list is left as it is.
 *
 *   docker compose exec -T -u www-data app php artisan subscriptions:import-footer [--airtable] [--apply] </dev/null
 *
 * A dry run by default: it counts, writes nothing. Never prints an address.
 */
class SubscriptionsImportFooter extends Command
{
    protected $signature = 'subscriptions:import-footer {--file= : the JSON file (default: storage/app/newsletter_subscribers.json)}
                            {--airtable : also read the Airtable table (AIRTABLE_KEY)} {--apply : write the rows}';
    protected $description = 'Import the old footer newsletter list (JSON file, Airtable) into email subscriptions, once';

    public const AIRTABLE = 'https://api.airtable.com/v0/appqM0y7hc7IMfnAa/tblXGW9D9GdSLKWrp';

    public function handle(Subscriptions $subs): int
    {
        $found = [];       // email => [joined, source]
        $file = $this->option('file') ?: storage_path('app/newsletter_subscribers.json');
        if (is_readable($file)) {
            foreach ((array) json_decode((string) file_get_contents($file), true) as $row) {
                $e = Subscriptions::clean(is_array($row) ? ($row['email'] ?? null) : null);
                if ($e)
                    $found[$e] ??= [$row['subscribed_at'] ?? null, 'import:footer-json'];
            }
            $this->line(count($found) . ' address(es) in the JSON file.');
        } else {
            $this->line('No JSON file at the path given.');
        }
        if ($this->option('airtable')) {
            $key = (string) env('AIRTABLE_KEY', '');
            if ($key === '') {
                $this->error('AIRTABLE_KEY is not set: the Airtable table was not read.');
                return self::FAILURE;
            }
            $offset = null;
            $n = 0;
            do {
                $r = Http::withToken($key)->timeout(20)->get(self::AIRTABLE, array_filter(['pageSize' => 100, 'offset' => $offset]));
                if (!$r->successful()) {
                    $this->error('Airtable answered ' . $r->status() . ': nothing was written.');
                    return self::FAILURE;
                }
                foreach ((array) $r->json('records') as $rec) {
                    $e = Subscriptions::clean($rec['fields']['Email'] ?? null);
                    if ($e) {
                        $n++;
                        $found[$e] ??= [$rec['createdTime'] ?? null, 'import:footer-airtable'];
                    }
                }
                $offset = $r->json('offset');
            } while ($offset);
            $this->line("$n address(es) in Airtable.");
        }
        $db = DB::connection('accounts');
        $have = $db->table('email_subscription')->where('list', Subscriptions::DATABOOK)->pluck('email')->flip();
        $new = array_diff_key($found, $have->all());
        $this->line(count($found) . ' address(es) in all, ' . count($new) . ' not yet on the Databook list.');
        if (!$this->option('apply')) {
            $this->line('Dry run: nothing written. Add --apply.');
            return self::SUCCESS;
        }
        $ids = [];
        foreach ($new as $email => [$joined, $source]) {
            $at = $joined ? \Illuminate\Support\Carbon::parse($joined) : now();
            $ids[] = $db->table('email_subscription')->insertGetId(['list' => Subscriptions::DATABOOK, 'email' => $email,
                'source' => $source, 'created_at' => $at, 'subscribed_at' => $at,
                'person_id' => $db->table('person')->whereRaw('lower(email) = ?', [$email])->value('id')]);
        }
        $subs->push($ids);
        $this->line(count($ids) . ' row(s) written' . (app(\App\Custom\ResendContacts::class)->enabled() ? ' and pushed to Resend.' : ' (Resend is off: the reconcile pushes them once it is on).'));
        return self::SUCCESS;
    }
}
