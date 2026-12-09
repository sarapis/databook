<?php

namespace App\Custom;

/**
 * Text from the api inside an email (owner, 2026-11-03). A mail client has no base URL, so a
 * Databook path in prose ("/glossary#pay-class") is dead text there: html() escapes the text
 * and links each path absolutely, plain() writes it out as an absolute URL.
 */
class MailText
{
    // A path in prose, never part of a word or of "and/or": /t/56058/overview, /finances/…?tab=funding#x
    private const PATH = '@(?<![\w/.:])(/[a-z0-9][\w\-.~%]*(?:/[\w\-.~%]+)*/?(?:\?[\w\-.~%=&+]*)?(?:#[\w\-]+)?)@';

    public static function absolute(?string $url): ?string
    {
        if ($url === null || $url === '')
            return null;
        return preg_match('~^https?://~', $url) ? $url : url($url);
    }

    /** Escaped HTML, each Databook path a link to its absolute address. */
    public static function html(?string $text): string
    {
        $out = '';
        $at = 0;
        $text = (string) $text;
        if (preg_match_all(self::PATH, $text, $m, PREG_OFFSET_CAPTURE)) {
            foreach ($m[1] as [$path, $pos]) {
                $path = rtrim($path, '.,;:');
                $out .= e(substr($text, $at, $pos - $at))
                      . '<a href="' . e(url($path)) . '" style="color:#1f5fa8">' . e($path) . '</a>';
                $at = $pos + strlen($path);
            }
        }
        return $out . e(substr($text, $at));
    }

    /** Plain text, each Databook path written as its absolute address. Never HTML-escaped. */
    public static function plain(?string $text): string
    {
        return preg_replace_callback(self::PATH, function ($m) {
            $path = rtrim($m[1], '.,;:');
            return url($path) . substr($m[1], strlen($path));
        }, (string) $text);
    }
}
