<?php

namespace App\Custom;

/**
 * What can be followed (docs/FOLLOWING-EXPANSION-PLAN.md §3, G1): the app's byte copy of
 * api/seed/follow_kinds.json, which the api's store reads too (test_follow_kinds.py pins the copy).
 * The Follow component (<x-db.follow>) takes each kind's button, lead, how-often sentence and
 * options from here, so a new kind needs no new view.
 */
class FollowKinds
{
    private static ?array $data = null;

    public static function data(): array
    {
        if (self::$data === null) {
            $raw = @file_get_contents(resource_path('data/follow_kinds.json'));
            $json = is_string($raw) ? json_decode($raw, true) : null;
            self::$data = is_array($json) ? $json : ['kinds' => [], 'groups' => []];
        }
        return self::$data;
    }

    /** One kind's entry, or null for a kind the file does not list. */
    public static function get(string $kind): ?array
    {
        foreach ((array) (self::data()['kinds'] ?? []) as $k)
            if (is_array($k) && ($k['kind'] ?? null) === $kind)
                return $k;
        return null;
    }

    /** [key => label] of a kind's options, in the panel's order. */
    public static function options(string $kind): array
    {
        $out = [];
        foreach ((array) (self::get($kind)['options'] ?? []) as $o)
            $out[(string) $o['key']] = (string) $o['label'];
        return $out;
    }

    /** [option key => its tab] for a kind whose options are grouped by tab (an organization). */
    public static function tabs(string $kind): array
    {
        $out = [];
        foreach ((array) (self::get($kind)['options'] ?? []) as $o)
            if (!empty($o['tab']))
                $out[(string) $o['key']] = (string) $o['tab'];
        return $out;
    }

    /** Whether an option is ticked unless the reader unticks it. */
    public static function on(string $kind, string $option): bool
    {
        foreach ((array) (self::get($kind)['options'] ?? []) as $o)
            if (($o['key'] ?? null) === $option)
                return (bool) ($o['on'] ?? true);
        return true;
    }

    /** A kind's other questions (radio groups stored in params): [['key', 'label', 'default', 'values' => [[value, label]]]]. */
    public static function choices(string $kind): array
    {
        return array_values(array_filter((array) (self::get($kind)['choices'] ?? []), 'is_array'));
    }

    /** The Feed's From groups, [key => label] (Work, Places, More follows). */
    public static function groups(): array
    {
        $out = [];
        foreach ((array) (self::data()['groups'] ?? []) as $g)
            $out[(string) $g['key']] = (string) $g['label'];
        return $out;
    }
}
