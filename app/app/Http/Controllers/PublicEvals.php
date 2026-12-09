<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Http\Middleware\SiteArtifact;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Str;

/**
 * The PUBLIC Ask Databook evals: the Databook Ops site's Evals and Test
 * questions artifacts (docs/PROJECT-SITE-DATABOOK-MAINTENANCE.md P2; owner M2, M6-M8).
 * Read-only and public. Every figure, and every rule about what may be shown (public
 * runs only, verdicts after review with no names), is the api's
 * (api/modules/evalpublic.py); nothing is computed here but the order of a table.
 *
 * ⚠ Cached 5 minutes, and only a payload the api actually served: reqOCE returns
 * false on a failed call, and a remembered false would blank the page for the TTL.
 */
class PublicEvals extends Controller
{
	public const TTL = 300;
	/** The Ops site, whose HOME this serves; the evals' pages are Improve Databook AI's site's (2026-11-25). */
	public const PROJECT = \App\Custom\ProjectSites::OPS;

	/** The api's payload, or null when it could not be read (MaintenanceCatalog uses it too). */
	public static function read(string $uri, string $key, string $must): ?array
	{
		$hit = Cache::get($key);
		if (is_array($hit))
			return $hit;
		$body = DatabookAPI::reqOCE($uri, 10);
		if (!is_array($body) || !array_key_exists($must, $body))
			return null;
		Cache::put($key, $body, self::TTL);
		return $body;
	}

	/**
	 * GET /sites/databook-ai/ask-feedback (docs/ASK-FEEDBACK-PLAN.md F5, owner decision 3): what people tell
	 * us about Ask Databook, as counts and ACCEPTED themes only (routers/ask_feedback.summary). Every
	 * figure is the api's; the shares are worded here, never computed in the view.
	 */
	public function feedback(Request $request)
	{
		$body = self::read('/oce/ask-feedback/summary', 'public_ask_feedback:summary', 'weeks');
		$pct = fn ($x) => is_numeric($x) ? number_format($x * 100) . '%' : null;
		$weeks = array_map(fn ($w) => $w + ['share_words' => $pct($w['share_up'] ?? null)], array_reverse($body['weeks'] ?? []));
		return view('maintenance.ask-feedback', [
			'available' => $body !== null,
			'total' => ($body['total'] ?? []) + ['share_words' => $pct($body['total']['share_up'] ?? null)],
			'weeks' => $weeks,
			'reasons' => $body['reasons'] ?? [],
			'themes' => $body['themes'] ?? [],
			'weeksShown' => (int) ($body['weeks_shown'] ?? 12),
			'pagetitle' => 'What people tell us about Ask Databook | Databook Ops',
		]);
	}

	/** GET /sites/databook-ai/evals : the scoreboard. */
	public function evals(Request $request)
	{
		$body = self::read('/oce/evals/public/questions', 'public_evals:questions', 'questions');
		$runs = $body['runs'] ?? [];
		[$latest, $previous] = self::latestAndPrevious($runs);
		$misses = [];
		if ($latest !== null)
			foreach ($body['questions'] ?? [] as $q) {
				$v = $q['verdicts'][$latest['id']] ?? null;
				if ($v !== null && $v['group'] !== 'right')
					$misses[] = $q + ['latest' => $v];
			}
		// Failed first, then not judged.
		usort($misses, fn ($a, $b) => [$a['latest']['group'] !== 'failed', $a['id']]
			<=> [$b['latest']['group'] !== 'failed', $b['id']]);
		return view('maintenance.evals', [
			'available' => $body !== null,
			'runs' => $runs,
			'latest' => $latest,
			'previous' => $previous,
			'delta' => self::change($latest, $previous),
			'misses' => $misses,
			'pagetitle' => 'Evals | Databook Ops',
			'metaDescription' => 'How often Ask Databook answers its weekly test questions about New York City government correctly, run by run.',
		]);
	}

	/**
	 * GET /sites/ops : the Databook Ops site's HOME. Once the live site names this route its
	 * `project.home` (decision 25: `maintenance.home`; `about` was its name while Ops ran
	 * About, 2026-10-29 to 10-30), the latest public run's figures as tiles, each linking its
	 * artifact, then the site's own Home cards (the frame adds them). With no live site, or
	 * one that names no such home, the platform's own project Home.
	 */
	public function home(Request $request)
	{
		$site = SiteArtifact::live(self::PROJECT);
		if ($site === null || !in_array($site['manifest']['project']['home'] ?? null, ['maintenance.home', 'about'], true))
			return app(ProjectSite::class)->home(self::PROJECT);
		$body = self::read('/oce/evals/public', 'public_evals:runs', 'runs');
		$runs = $body['runs'] ?? [];
		[$latest, $previous] = self::latestAndPrevious($runs);
		return view('maintenance.home', [
			'available' => $body !== null,
			'latest' => $latest,
			'previous' => $previous,
			'delta' => self::change($latest, $previous),
			'publicRuns' => count($runs),
			'testQuestions' => $body['test_questions'] ?? null,
			'pagetitle' => 'Databook Ops',
		]);
	}

	/**
	 * [the latest public run, the previous public run IN THE SAME SCOPE]: a change
	 * across scopes compares answers to two different question sets, so it is no change.
	 */
	private static function latestAndPrevious(array $runs): array
	{
		$latest = $runs[0] ?? null;
		$previous = null;
		foreach (array_slice($runs, 1) as $r)
			if ($latest !== null && ($r['scope'] ?? null) === ($latest['scope'] ?? null)) { $previous = $r; break; }
		return [$latest, $previous];
	}

	/** The change in the right share, in percentage points, or null: the difference of
	 *  two shares the api computed, nothing counted here. */
	private static function change(?array $latest, ?array $previous): ?float
	{
		$a = $latest['summary']['right_share'] ?? null;
		$b = $previous['summary']['right_share'] ?? null;
		return ($a === null || $b === null) ? null : ($a - $b) * 100;
	}

	/** GET /sites/databook-ai/test-questions */
	public function questions(Request $request)
	{
		$body = self::read('/oce/evals/public/questions', 'public_evals:questions', 'questions');
		return view('maintenance.test-questions', [
			'available' => $body !== null,
			'runs' => $body['runs'] ?? [],
			'questions' => $body['questions'] ?? [],
			'pagetitle' => 'Test questions | Databook Ops',
		]);
	}

	/** GET /sites/databook-ai/test-questions/{qid} */
	public function question(Request $request, string $qid)
	{
		$body = self::read('/oce/evals/public/questions/' . rawurlencode($qid), 'public_evals:q:' . $qid, 'question');
		if ($body === null) {
			// A question the test set does not hold is a 404; an api that did not answer is not.
			$all = self::read('/oce/evals/public/questions', 'public_evals:questions', 'questions');
			if ($all !== null && !in_array($qid, array_column($all['questions'] ?? [], 'id'), true))
				abort(404);
		}
		$runs = [];
		foreach ($body['runs'] ?? [] as $r)
			$runs[$r['id']] = $r;
		// The chat writes Markdown (owner, 2026-10-13: render it). As on the Answers page:
		// raw HTML is escaped and unsafe links are dropped, because the text is model output.
		$answers = [];
		foreach ($body['answers'] ?? [] as $a)
			$answers[] = $a + ['answer_html' => isset($a['answer']) && $a['answer'] !== ''
				? Str::markdown((string) $a['answer'], ['html_input' => 'escape', 'allow_unsafe_links' => false]) : null];
		return view('maintenance.test-question', [
			'available' => $body !== null,
			'qid' => $qid,
			'q' => $body['question'] ?? null,
			'runs' => $runs,
			'answers' => $answers,
			'pagetitle' => $qid . ' | Test questions | Databook Ops',
		]);
	}
}
