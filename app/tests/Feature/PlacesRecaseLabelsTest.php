<?php

namespace Tests\Feature;

use App\Identity\Places;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * places:recase-labels (2026-12-04, once; #1622): the address labels the search saved in its old title case are
 * recased by the one rule; a dry run writes nothing; a place's name the person typed is never touched; a second
 * run has nothing left; an apply that changes none of what it found fails.
 */
class PlacesRecaseLabelsTest extends TestCase
{
    protected function setUp(): void
    {
        parent::setUp();
        config(['database.connections.accounts' => self::accountsConnection()]);
        DB::purge('accounts');
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_11_09_000000_create_person_place_and_volunteer_interest.php',
                  '2026_12_03_000000_create_person_places.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
    }

    private function place(int $person, string $name, string $label, ?string $bin = '1028637', bool $home = false): int
    {
        return DB::connection('accounts')->table('person_places')->insertGetId(['person_id' => $person, 'name' => $name,
            'label' => $label, 'bin' => $bin, 'bbl' => null, 'is_home' => $home, 'created_at' => now(), 'updated_at' => now()]);
    }

    private function rows(): array
    {
        return DB::connection('accounts')->table('person_places')->orderBy('id')->get(['name', 'label'])
            ->map(fn ($r) => [$r->name, $r->label])->all();
    }

    private function seedPlaces(): void
    {
        $p = DB::connection('accounts')->table('person')->insertGetId(['email' => 'pat@example.org', 'display_name' => 'Pat', 'created_at' => now()]);
        $this->place($p, 'Home', '1185 Avenue Of The Americas, Manhattan', '1083717', true);
        $this->place($p, 'Mcdonald Office', '433 Mcguinness Boulevard, Brooklyn', '3412926');       // a typed name, odd case kept
        $this->place($p, 'Parents', '509 Pacific Street, Brooklyn', '3425041');                       // already right
        $this->place($p, 'Gym', 'Mcdonald Avenue, Brooklyn', '3000001');                               // not an address the search wrote
        $this->place($p, 'Studio', '12 West 72Nd Street, Manhattan', null);                            // no BIN or BBL: not touched
    }

    public function test_the_rule_recases_only_an_address_the_search_wrote(): void
    {
        $this->assertSame('1 W 72nd St, Manhattan', Places::recasedLabel('1 W 72Nd St, Manhattan'));
        $this->assertSame('65-15 McIntosh Street, Queens', Places::recasedLabel('65-15 Mcintosh Street, Queens'), 'a Queens hyphenated number is an address');
        $this->assertNull(Places::recasedLabel('509 Pacific Street, Brooklyn'), 'already right');
        foreach (['Home', 'Parents', "Mom's Place", 'Mcdonald Avenue, Brooklyn', '12 Main St', ''] as $typed)
            $this->assertNull(Places::recasedLabel($typed), $typed);
    }

    public function test_a_dry_run_prints_counts_and_samples_and_writes_nothing(): void
    {
        $this->seedPlaces();
        $before = $this->rows();
        $this->artisan('places:recase-labels')
            ->expectsOutputToContain('DRY RUN')
            ->expectsOutputToContain('places_to_recase      : 2')
            ->expectsOutputToContain('"1185 Avenue Of The Americas, Manhattan" -> "1185 Avenue of the Americas, Manhattan"')
            ->expectsOutputToContain('"433 Mcguinness Boulevard, Brooklyn" -> "433 McGuinness Boulevard, Brooklyn"')
            ->assertSuccessful();
        $this->assertSame($before, $this->rows(), 'a dry run writes nothing');
    }

    public function test_apply_recases_the_labels_and_never_a_typed_name_and_a_second_run_has_nothing_left(): void
    {
        $this->seedPlaces();
        $this->artisan('places:recase-labels', ['--apply' => true])->expectsOutputToContain('rows_written          : 2')->assertSuccessful();
        $this->assertSame([['Home', '1185 Avenue of the Americas, Manhattan'], ['Mcdonald Office', '433 McGuinness Boulevard, Brooklyn'],
                           ['Parents', '509 Pacific Street, Brooklyn'], ['Gym', 'Mcdonald Avenue, Brooklyn'],
                           ['Studio', '12 West 72Nd Street, Manhattan']], $this->rows());
        $this->artisan('places:recase-labels', ['--apply' => true])->expectsOutputToContain('places_to_recase      : 0')->assertSuccessful();
    }

    public function test_an_apply_that_changes_none_of_what_it_found_fails(): void
    {
        $this->seedPlaces();
        // a write that finds its row no longer holds the label read changes nothing
        $this->assertFalse(Places::recaseLabel(1, 'not the label it holds', 'x'));
        // every write now changes nothing, as if each row had been edited since it was read
        $db = DB::connection('accounts');
        $db->statement($db->getDriverName() === 'pgsql'
            ? 'CREATE RULE no_write AS ON UPDATE TO person_places DO INSTEAD NOTHING'
            : 'CREATE TRIGGER no_write BEFORE UPDATE ON person_places BEGIN SELECT RAISE(IGNORE); END');
        $this->artisan('places:recase-labels', ['--apply' => true])->expectsOutputToContain('changed none')->assertFailed();
    }
}
