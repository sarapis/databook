<?php

namespace App\Http\Controllers;

use Illuminate\Support\Str;

/**
 * /about/privacy and /about/terms, rendered from resources/legal/*.md
 * (one source of truth: the owner edits prose, not a template).
 *
 * ⚠ FAILS CLOSED on an unfinished draft. A page 404s unless ALL of:
 *   - config('identity.terms_published') (TERMS_PUBLISHED=true, the approval);
 *   - a contact address (PRIVACY_CONTACT_EMAIL), which the text promises;
 *   - no "[[OWNER:" marker left in the text: the draft marks every fact that
 *     could not be verified that way, and none may reach the public.
 */
class Legal extends Controller
{
    private const PAGES = [
        'privacy' => ['file' => 'privacy.md', 'title' => 'Privacy note'],
        'terms' => ['file' => 'user-terms.md', 'title' => 'User terms'],
    ];

    // Named actions, because routes use the array action form (test_route_action_form.py).
    public function privacy()
    {
        return $this->show('privacy');
    }

    public function terms()
    {
        return $this->show('terms');
    }

    private function show(string $page)
    {
        $meta = self::PAGES[$page] ?? abort(404);
        $text = self::publishable($page);
        abort_if($text === null, 404);
        return view('about.legal', [
            'pagetitle' => $meta['title'],
            'metaDescription' => "Databook's " . strtolower($meta['title']) . ': what it covers and how it applies to people who use Databook.',
            // The author is the owner, not a visitor, but render escaped anyway:
            // Markdown only, no raw HTML reaches the page.
            'html' => Str::markdown($text, ['html_input' => 'escape', 'allow_unsafe_links' => false]),
        ]);
    }

    /** The page's text with the contact filled in, or null if it may not be served. */
    public static function publishable(string $page): ?string
    {
        $meta = self::PAGES[$page] ?? null;
        $email = trim((string) config('identity.contact_email'));
        if (!$meta || !config('identity.terms_published') || !filter_var($email, FILTER_VALIDATE_EMAIL))
            return null;
        $dir = config('identity.legal_dir') ?: resource_path('legal');
        $text = (string) file_get_contents($dir . '/' . $meta['file']);
        if (str_contains($text, '[[OWNER:'))
            return null;
        return str_replace('{{contact_email}}', $email, $text);
    }
}
