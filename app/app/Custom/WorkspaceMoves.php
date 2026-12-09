<?php

namespace App\Custom;

/**
 * Where the Workspace's old addresses go. First the Digital Services tasks
 * (docs/OPPORTUNITIES-PLAN.md §4.4, step 6): the four tasks became two: Opportunities (it replaced Renewal review and
 * Upcoming solicitations) and the Open-source and AI-coding assessments (it replaced
 * Open-source alternatives and License replacements). Every old page 301s to the page of
 * the new task that shows the same item, with the filters the new queue has. Then the one
 * menu (docs/ONE-MENU-PLAN.md §3), which retired the Workspace's Resources section.
 *
 * ONE owner of the map: app/routes/web.php redirects through it, and both guards read it
 * (test_opportunities_workspace.py over the routes; site_consistency's
 * every_old_workspace_address_301s_to_a_live_new_one on the live site). A new move goes
 * here, or the guards fail.
 */
class WorkspaceMoves
{
    /**
     * Old path => the new route it 301s to, and what it carries. The two public paths at
     * the end already pointed at the old queue; they now go straight to the new one.
     */
    public const MAP = [
        '/review/renewals'             => ['review.opportunities', 'renewals only, and the old queue filters the new queue has'],
        '/review/renewals/export'      => ['review.opportunities.export', 'every filter: the same CSV of the renewal entries'],
        '/review/renewals/{contract}'  => ['review.opportunity', 'the contract, as its renewal entry'],
        '/review/solicitations'        => ['review.opportunities', 'upcoming solicitations only'],
        '/review/solicitations/{epin}' => ['review.opportunity', 'the solicitation, as its upcoming entry'],
        '/review/open-source'          => ['review.assessments', 'nothing to carry'],
        '/sites/digital-services/contracts/review'        => ['review.opportunities', 'as /review/renewals'],
        '/sites/digital-services/contracts/review/export' => ['review.opportunities.export', 'as /review/renewals/export'],
        // One menu (docs/ONE-MENU-PLAN.md §3): the Resources section is gone; its first page.
        '/my/resources'                => ['glossary', 'its first page, the glossary, now About\'s'],
        // One glossary (step 3): the review terms are a section of /glossary.
        '/review/glossary'             => ['glossary', 'to its review terms (#reviewing)'],
        // Tasks (docs/TASKS-PLAN.md §3; owner, 2026-12-03): My Projects and My Questions are one page.
        '/my/projects'                 => ['my.tasks', 'everything; its project cards are under "Your projects"'],
        '/my/questions'                => ['my.tasks', 'the questions referred to you (?show=referred)'],
    ];

    /**
     * The old Renewal Review Queue's filters the Opportunities queue keeps, old name => new.
     * Its `expiring_*` links are printed on public pages (RenewalQueue::href) and shared in
     * email. The others (method, minimum, sort, category, build-vs-buy) have no equivalent
     * in the new queue and are dropped; the entry still carries every flag.
     */
    public const RENEWAL_FILTERS = [
        'expiring_flag' => 'flag', 'expiring_year' => 'year', 'expiring_agency' => 'agency',
        'expiring_product' => 'product', 'expiring_license' => 'license',
    ];

    public static function renewals(array $query): string
    {
        $out = ['kind' => 'renewal'];
        foreach (self::RENEWAL_FILTERS as $old => $new)
            if (isset($query[$old]) && is_scalar($query[$old]) && (string) $query[$old] !== '')
                $out[$new] = (string) $query[$old];
        return route('review.opportunities', $out);
    }

    public static function solicitations(): string
    {
        return route('review.opportunities', ['kind' => 'upcoming']);
    }

    public static function renewal(string $contract): string
    {
        return route('review.opportunity', ['kind' => 'renewal', 'id' => $contract]);
    }

    public static function solicitation(string $epin): string
    {
        return route('review.opportunity', ['kind' => 'upcoming', 'id' => $epin]);
    }

    /** The renewal queue's CSV keeps every filter: the export reads the queue itself. */
    public static function export(array $query): string
    {
        return route('review.opportunities.export', $query);
    }

    public static function assessments(): string
    {
        return route('review.assessments');
    }

    /** Resources' pages are About's now (the glossary, Data health) and the account menu's. */
    public static function resources(): string
    {
        return self::glossary();
    }

    /** The one glossary (docs/ONE-MENU-PLAN.md step 3), at its review terms. */
    public static function glossary(): string
    {
        return route('glossary') . '#reviewing';
    }

    public static function projects(): string
    {
        return route('my.tasks');
    }

    public static function questions(): string
    {
        return route('my.tasks', ['show' => 'referred']);
    }
}
