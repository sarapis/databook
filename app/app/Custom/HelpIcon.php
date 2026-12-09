<?php

namespace App\Custom;

/**
 * Help text behind an icon — ONE owner (owner, 2026-09-30).
 *
 * ⚠ OWNER RULE: help text is not printed under a figure; it sits behind an icon
 * that shows it on hover, focus AND click/tap (a native `title` does not open on
 * a click or a touch). Two kinds:
 * - warn(): the yellow triangle, for a figure known or suspected to be incomplete;
 * - info(): the grey ⓘ, for what a figure means or what else it carries.
 * The popover is wired once, site-wide, by public/js/db-help.js (`.db-help`).
 * Both return escaped HTML (views echo it raw, `{!! !!}`), or '' for no text.
 */
class HelpIcon
{
    public static function warn(?string $text): string
    {
        return self::icon('bi-exclamation-triangle-fill text-warning', 'Warning', $text);
    }

    public static function info(?string $text): string
    {
        return self::icon('bi-info-circle text-muted', 'About this figure', $text);
    }

    private static function icon(string $classes, string $label, ?string $text): string
    {
        $text = trim((string) $text);
        if ($text === '') {
            return '';
        }
        $t = htmlspecialchars($text, ENT_QUOTES, 'UTF-8');
        return '<i class="bi ' . $classes . ' ms-1 db-help" role="button" tabindex="0"'
             . ' aria-label="' . htmlspecialchars($label, ENT_QUOTES, 'UTF-8') . ': ' . $t . '"'
             . ' data-bs-content="' . $t . '"></i>';
    }
}
