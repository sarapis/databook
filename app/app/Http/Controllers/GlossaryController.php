<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Custom\Glossary;
use Illuminate\Support\Facades\Cache;

/**
 * The site's glossary (/glossary, 2026-10-18): every term from App\Custom\Glossary, and
 * since the one glossary (docs/ONE-MENU-PLAN.md step 3) the Workspace's review terms too.
 */
class GlossaryController extends Controller
{
    public function index()
    {
        return view('glossary', [
            'pagetitle' => 'Glossary', 'metaDescription' => 'What the terms on Databook mean: contracts, master agreements, registered amounts, civil service titles, budgets and more.', 
            'terms'     => Glossary::sorted(),
            // Grouped by subject (2026-10-18): procurement, budget, capital, civil service, places.
            'topics'    => Glossary::byTopic(),
            'topicNames' => Glossary::TOPICS,
            'review'    => self::reviewTerms(),
        ]);
    }

    /**
     * The glossary as markdown, for AI agents (the MCP's resource://databook/glossary reads it):
     * Glossary::markdown(), the same wording as the page. The review terms are not in it: they
     * are the api's (/get/glossary/review), and an agent reads them there.
     */
    public function markdown()
    {
        return response(Glossary::markdown(route('glossary')), 200, [
            'Content-Type'  => 'text/markdown; charset=utf-8',
            'Cache-Control' => 'public, max-age=3600',
        ]);
    }

    /**
     * The review terms by group, or null while the api cannot serve them. ⚠ Served, never
     * written here: the kind definitions are the classifier's own words (reviewqueue.glossary),
     * and a paraphrase would describe a different classifier than the one that ran. A failed
     * call is never cached, so the section comes back on the next request that reaches the api.
     */
    private static function reviewTerms(): ?array
    {
        $groups = Cache::get('glossary.review');
        if (is_array($groups))
            return $groups;
        $body = DatabookAPI::reqOCE('/get/glossary/review', 3);
        if (!is_array($body) || empty($body['terms']) || !is_array($body['terms']))
            return null;
        $groups = [];
        foreach ($body['terms'] as $t)
            if (is_array($t) && isset($t['term'], $t['definition']))
                $groups[$t['group'] ?? 'Terms'][] = ['term' => (string) $t['term'], 'definition' => (string) $t['definition']];
        if (!$groups)
            return null;
        Cache::put('glossary.review', $groups, 3600);
        return $groups;
    }
}
