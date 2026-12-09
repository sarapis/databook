<?php

namespace App\Console\Commands;

use App\Identity\Places;
use Illuminate\Console\Command;

/**
 * Recase the address labels of places saved before #1622 (2026-12-04, once): the address search wrote its own title
 * case ("1185 Avenue Of The Americas, Manhattan", "433 Mcguinness Boulevard, Brooklyn"); the one rule
 * (App\Custom\DisplayCase::address) reads "1185 Avenue of the Americas, Manhattan". Through App\Identity\Places, the
 * owner of `person_places`. Only a label the search wrote is touched (Places::recasedLabel); a place's NAME, which
 * the person typed ("Home", "Parents"), is never read or written.
 *
 * A DRY RUN by default: it prints the counts and up to 20 samples (place id, before -> after; never who saved it)
 * and writes nothing. With --apply it writes, and a run that found candidates but changed none exits non-zero.
 *
 *   docker compose run --rm --no-deps -u www-data app php artisan places:recase-labels
 *   docker compose run --rm --no-deps -u www-data app php artisan places:recase-labels --apply
 */
class PlacesRecaseLabels extends Command
{
    protected $signature = 'places:recase-labels {--apply : write; without it nothing is written}';
    protected $description = 'Recase the address labels of places saved before #1622 (dry run by default)';

    public const SAMPLES = 20;

    public function handle(): int
    {
        $apply = (bool) $this->option('apply');
        $this->line($apply ? 'APPLYING.' : 'DRY RUN: nothing is written (add --apply).');
        $todo = Places::recaseCandidates();
        $this->line('places_to_recase      : ' . count($todo));
        $this->line('samples               : ' . min(self::SAMPLES, count($todo)) . ' (before -> after)');
        foreach (array_slice($todo, 0, self::SAMPLES) as [$id, $from, $to])
            $this->line("  place $id: " . json_encode($from, JSON_UNESCAPED_UNICODE) . ' -> ' . json_encode($to, JSON_UNESCAPED_UNICODE));
        if (!$apply)
            return self::SUCCESS;
        $written = 0;
        foreach ($todo as [$id, $from, $to])
            $written += Places::recaseLabel($id, $from, $to) ? 1 : 0;
        $this->line('rows_written          : ' . $written);
        if ($todo && $written === 0) {
            $this->error('found places to recase but changed none');
            return self::FAILURE;
        }
        return self::SUCCESS;
    }
}
