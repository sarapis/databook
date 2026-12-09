<?php

namespace App\Custom;

/**
 * Where an evals page that moved from the Databook Ops site to Improve Databook AI's lives now
 * (owner, 2026-11-25; docs/WORKSPACE-REGROUP-PLAN.md Q1): /sites/ops/{evals,ask-feedback,
 * test-questions[/{qid}]} 301 to /sites/databook-ai/…, query string kept. ONE owner, for the
 * old Ops addresses and for /sites/databook-maintenance/… (which sends them straight here).
 */
class AiSiteMoves
{
    public const PAGES = ['evals', 'ask-feedback', 'test-questions'];

    public static function to(string $page, ?string $rest = null): string
    {
        $qs = request()->getQueryString();
        return ProjectSites::url(ProjectSites::AI, $page . ($rest !== null && $rest !== '' ? '/' . $rest : ''))
            . ($qs ? '?' . $qs : '');
    }
}
