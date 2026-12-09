<?php

namespace App\Identity;

use Illuminate\Support\Facades\DB;
use Throwable;

/**
 * About Me (docs/WORKSPACE-PLAN.md §6, owner 2026-12-01): what a person says they know (topics and
 * languages, each a free choice from a short list) and whether Databook may use it to send them
 * questions they could help answer. Everything here is private: only the person's own /my/about reads
 * it (accounts DB `person_about`, never granted to the api), and a view-as never opens it.
 *
 * ⚠ The consent switch is OFF until the person turns it on, and without it nothing on About Me is used
 * to refer a question. No referral reads this yet (owner, 2026-12-01); the reader that comes must
 * filter on `refer_consent` first.
 */
class AboutMe
{
    /** Topics: the areas of City government Databook covers. Key => label: a key, once used, is never renamed. */
    public const TOPICS = [
        'budget' => 'Budget and finances',
        'contracts' => 'Contracts and procurement',
        'technology' => 'Technology and digital services',
        'civil-service' => 'Civil service, jobs and titles',
        'housing' => 'Housing and buildings',
        'land-use' => 'Land use and zoning',
        'capital' => 'Capital projects',
        'schools' => 'Schools and education',
        'transportation' => 'Transportation',
        'health' => 'Health and social services',
        'public-safety' => 'Public safety',
        'environment' => 'Environment and climate',
        'council' => 'City Council and legislation',
        'community-boards' => 'Community boards and neighborhoods',
    ];

    /** Languages: English and the ten City services must offer (Local Law 30 of 2017). Key => label. */
    public const LANGUAGES = [
        'en' => 'English',
        'es' => 'Spanish',
        'zh' => 'Chinese',
        'ru' => 'Russian',
        'bn' => 'Bengali',
        'ht' => 'Haitian Creole',
        'ko' => 'Korean',
        'ar' => 'Arabic',
        'ur' => 'Urdu',
        'fr' => 'French',
        'pl' => 'Polish',
    ];

    /** What the person has said, or the defaults (nothing chosen, consent off). Never an error. */
    public static function of(int $personId): array
    {
        try {
            $r = DB::connection('accounts')->table('person_about')->where('person_id', $personId)->first();
        } catch (Throwable $e) {
            $r = null;                         // the table is not there yet: an empty page, never an error
        }
        if (!$r)
            return ['topics' => [], 'languages' => [], 'refer_consent' => false, 'updated_at' => null];
        return self::clean(['topics' => self::list($r->topics), 'languages' => self::list($r->languages),
            'refer_consent' => (bool) $r->refer_consent]) + ['updated_at' => $r->updated_at];
    }

    /** The values as kept: only known keys, in the list's order; consent only when asked for. */
    public static function clean(array $in): array
    {
        $pick = fn ($given, $known) => array_values(array_intersect(array_keys($known),
            array_map('strval', array_filter((array) $given, 'is_scalar'))));
        return ['topics' => $pick($in['topics'] ?? [], self::TOPICS),
            'languages' => $pick($in['languages'] ?? [], self::LANGUAGES),
            'refer_consent' => filter_var($in['refer_consent'] ?? false, FILTER_VALIDATE_BOOLEAN)];
    }

    public static function save(int $personId, array $about): void
    {
        $about = self::clean($about);
        DB::connection('accounts')->table('person_about')->updateOrInsert(['person_id' => $personId], [
            'topics' => json_encode($about['topics']),
            'languages' => json_encode($about['languages']),
            'refer_consent' => $about['refer_consent'],
            'updated_at' => now(),
        ]);
    }

    /** Labels for keys, in the list's order. */
    public static function labels(array $keys, array $known): array
    {
        return array_values(array_map(fn ($k) => $known[$k], array_filter($keys, fn ($k) => isset($known[$k]))));
    }

    private static function list($stored): array
    {
        $v = is_string($stored) ? json_decode($stored, true) : $stored;
        return is_array($v) ? $v : [];
    }

    /** An account deleted (App\Identity\AccountDeletion). */
    public static function forget(int $personId): void
    {
        if (DB::connection('accounts')->getSchemaBuilder()->hasTable('person_about'))
            DB::connection('accounts')->table('person_about')->where('person_id', $personId)->delete();
    }
}
