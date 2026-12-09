<?php

namespace App\Custom;

use App\Http\Controllers\VolunteerApply;
use App\Http\Middleware\RequireWorkspaceRole;

/**
 * The research records behind one Opportunities entry's Workspace dossier
 * (docs/OPPORTUNITIES-PLAN.md §4.4, step 6): what the four old tasks stored, kept
 * READABLE through the one new task. Nothing is migrated: each store is read through the
 * api endpoint that owns it, and only here.
 *
 *  - a renewal (`renewal`, a contract id): the queue's questions and signed snapshot
 *    (/oce/digital-reform/review), the AI-suggested questions (review_question_ai, made
 *    on a volunteer's first open, as before), the person's saved evidence
 *    (review_evidence) and the structured reviews (contract_review: the person's own, and
 *    others' once they have submitted theirs, the api's rule, owner decision 3);
 *  - an upcoming solicitation (`upcoming`, an EPIN): the brief's facts and AI draft
 *    (solicitation_brief, made on a volunteer's first open, as before), the person's
 *    saved evidence (solicitation_evidence), and the corrections and notes on it
 *    (annotation_*: what reviewers accepted, and the person's own with their status).
 *
 * ⚠ ONE READER: no other Workspace controller calls these endpoints
 * (test_opportunities_workspace.py, test_nothing_in_the_workspace_reads_a_superseded_store_directly).
 * Every part degrades on its own: an unreadable part is null and the page says so, never
 * an empty list that reads as "nothing here".
 */
class OpportunityDossier
{
    public const TIMEOUT = 20;

    /** @return array{kind: string, questions: list<array>, ...} */
    public static function records(string $kind, string $id, ?array $me): array
    {
        return $kind === 'renewal' ? self::renewal($id, $me) : self::upcoming($id, $me);
    }

    /** Opportunities is Digital Services' task, and a brief costs a model call: its Members work it
     *  (docs/ACCESS-MODEL-PLAN.md §4.2); the api checks the same (solicitation_briefs, contract_review). */
    private static function volunteer(?array $me): bool
    {
        return $me && \App\Custom\WorkspaceProjects::member($me, \App\Custom\WorkspaceNav::DS_PROJECT);
    }

    private static function askOn(?array $me): bool
    {
        return config('identity.enabled') && config('ask.enabled') && self::volunteer($me);
    }

    private static function renewal(string $cid, ?array $me): array
    {
        $out = ['kind' => 'renewal', 'available' => false, 'questions' => [], 'groups' => [], 'snapshot' => null,
                'aiState' => null, 'orphanEvidence' => [], 'evidence' => null, 'review' => null,
                'annotations' => null, 'mine' => null, 'draftState' => null];
        if (!preg_match('/^[A-Za-z0-9]{2,8}-[A-Za-z0-9-]{3,40}$/', $cid))
            return $out;
        $data = DatabookAPI::reqOCE('/oce/digital-reform/review/' . rawurlencode($cid), 30);
        if (!is_array($data) || !is_array($data['contract'] ?? null))
            return $out;
        $out['available'] = true;
        $row = $data['contract'];
        $evidence = [];
        $volunteer = self::volunteer($me);
        if ($volunteer) {
            // AI-suggested questions: made by the api on the first open of this version of
            // the facts, then cached (review_question_ai). A failure says so on the page.
            [$s, $b] = DatabookAPI::adminReq('/contract-review/' . rawurlencode($cid) . '/ai-questions', 'post', null, 25);
            if ($s === 200 && is_array($b['questions'] ?? null)) {
                foreach ($b['questions'] as $aq)
                    $data['questions'][] = $aq + ['prompt' => 'About contract ' . $cid
                        . (!empty($row['contract_title']) ? ' (' . $row['contract_title'] . ')' : '') . ': ' . $aq['text']];
                $out['aiState'] = !empty($b['unavailable']) ? 'unavailable' : 'ok';
            } elseif ($s !== 403) {
                $out['aiState'] = 'unavailable';
            }
            [$s, $b] = DatabookAPI::adminReq('/contract-review/' . rawurlencode($cid) . '/evidence', 'get', null, 5);
            if ($s === 200 && is_array($b['evidence'] ?? null)) {
                $out['evidence'] = $b['evidence'];
                foreach ($b['evidence'] as $e)
                    $evidence[$e['question_id']][] = $e;
            }
            [$s, $b] = DatabookAPI::adminReq('/contract-review/' . rawurlencode($cid) . '/review', 'get', null, 5);
            $out['review'] = $s === 200 && is_array($b) ? $b : null;
        }
        $askOn = self::askOn($me);
        foreach (($data['questions'] ?? []) as $q) {
            $q['research_href'] = $askOn
                ? route('ask', ['contract' => $cid, 'qid' => $q['id'], 'q' => $q['prompt'] ?? $q['text']]) : null;
            $q['evidence'] = $evidence[$q['id']] ?? [];
            unset($evidence[$q['id']]);
            $out['questions'][] = $q;
        }
        // Evidence saved against a question this version of the facts no longer asks.
        $out['orphanEvidence'] = array_merge([], ...array_values($evidence));
        $out['groups'] = is_array($data['groups'] ?? null) ? $data['groups'] : [];
        $out['snapshot'] = is_array($data['snapshot'] ?? null) ? $data['snapshot'] : null;
        $out['contract'] = $row;
        return $out;
    }

    private static function upcoming(string $epin, ?array $me): array
    {
        $out = ['kind' => 'upcoming', 'available' => false, 'questions' => [], 'groups' => [], 'snapshot' => null,
                'aiState' => null, 'orphanEvidence' => [], 'evidence' => null, 'review' => null,
                'annotations' => null, 'mine' => null, 'draftState' => null, 'draft' => null];
        if (!preg_match('/^[0-9A-Za-z]{6,20}$/', $epin))
            return $out;
        $path = '/solicitation-briefs/' . rawurlencode($epin);
        [$status, $body] = DatabookAPI::adminReq($path, 'get', null, self::TIMEOUT);
        if ($status !== 200 || !is_array($body))
            return $out;
        $out['available'] = true;
        $volunteer = self::volunteer($me);
        $questions = is_array($body['questions'] ?? null) ? $body['questions'] : [];
        $out['draftState'] = !empty($body['draft']) ? 'ok' : 'none';
        if (empty($body['draft']) && $volunteer) {
            // The AI draft: made on a volunteer's first open of this version of the facts.
            [$s, $b] = DatabookAPI::adminReq($path . '/draft', 'post', null, 30);
            if ($s === 200 && is_array($b['draft'] ?? null)) {
                $body['draft'] = $b['draft'];
                $questions = is_array($b['questions'] ?? null) ? $b['questions'] : [];
                $out['draftState'] = 'ok';
            } else {
                $out['draftState'] = 'unavailable';
            }
        }
        $evidence = [];
        if ($volunteer) {
            [$s, $b] = DatabookAPI::adminReq($path . '/evidence', 'get', null, 5);
            if ($s === 200 && is_array($b['evidence'] ?? null)) {
                $out['evidence'] = $b['evidence'];
                foreach ($b['evidence'] as $e)
                    $evidence[$e['question_id']][] = $e;
            }
        }
        $sol = is_array($body['solicitation'] ?? null) ? $body['solicitation'] : ['epin' => $epin, 'name' => $epin, 'agency' => ''];
        $askOn = self::askOn($me);
        foreach ($questions as $q) {
            $q['research_href'] = $askOn ? route('ask', ['solicitation' => $sol['epin'], 'qid' => $q['id'],
                'q' => 'About solicitation ' . $sol['epin'] . ' (' . ($sol['name'] ?? '') . ', ' . ($sol['agency'] ?? '') . '): ' . $q['text']]) : null;
            $q['evidence'] = $evidence[$q['id']] ?? [];
            unset($evidence[$q['id']]);
            $out['questions'][] = $q;
        }
        $out['orphanEvidence'] = array_merge([], ...array_values($evidence));
        $out['draft'] = is_array($body['draft'] ?? null) ? $body['draft'] : null;
        // null = the api could not read them (said on the page); [] = none yet.
        $out['annotations'] = array_key_exists('annotations', $body) ? $body['annotations'] : [];
        $out['mine'] = is_array($body['mine'] ?? null) ? $body['mine'] : [];
        $out['solicitation'] = $sol;
        // The facts the brief was made from: possible current contracts (a match on words,
        // never confirmed) and the City Record notices.
        $out['ctx'] = is_array($body['context'] ?? null) ? $body['context'] : [];
        return $out;
    }

    /** Signed in but not a volunteer: invite them, or say their application waits. */
    public static function volunteerState(?array $me): ?string
    {
        if (!$me || self::volunteer($me))
            return null;
        return VolunteerApply::forPerson((int) $me['id']) ? 'pending' : 'invite';
    }
}
