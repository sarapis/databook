<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use Illuminate\Http\Request;

/**
 * Ask Databook eval runs (owner, 2026-10-09): Workspace › Databook Ops ›
 * Ask Databook evals. Read-only: runs are uploaded by agent/upload_eval.py, and
 * every figure and every "regression / drift" call is the api's
 * (api/modules/evalruns.py), never computed here.
 *
 * Gate: workspace:person here (a signed-in person); the api allows only reviewers
 * of the `evals` unit (Databook Ops) and admins, and says 403 otherwise,
 * which renders the shared "unavailable" page with the reason.
 */
class EvalRuns extends Controller
{
	/** GET /review/evals */
	public function index(Request $request)
	{
		list($status, $body) = DatabookAPI::adminReq('/review/evals/runs');
		if ($status !== 200)
			return $this->unavailable($status, $body, 'The eval runs could not be read', '/review/evals/runs', route('review.evals'));

		$runs = $body['runs'] ?? [];

		// The release check (phase 4): the api picks the newest full run and its series'
		// previous run unless the reader picked. A failure here costs the panel, never the list.
		$q = array_filter(['run' => (int) $request->query('run'), 'baseline' => (int) $request->query('baseline')]);
		list($rs, $release) = DatabookAPI::adminReq('/review/evals/release' . ($q ? '?' . http_build_query($q) : ''));
		$releaseError = $rs === 200 ? null : $this->reason($rs, $release, 'The release check could not be computed');

		return view('review.evals', [
			'runs' => $runs,
			'release' => $rs === 200 ? $release : null,
			'releaseError' => $releaseError,
			'pagetitle' => 'Ask Databook evals | Workspace',
		]);
	}

	/** GET /review/evals/compare?a=&b= */
	public function compare(Request $request)
	{
		$a = (int) $request->query('a');
		$b = (int) $request->query('b');
		if ($a <= 0 || $b <= 0 || $a === $b)
			return redirect()->route('review.evals')->with('evalsInfo', 'Pick two different runs to compare.');

		list($status, $body) = DatabookAPI::adminReq('/review/evals/compare?a=' . $a . '&b=' . $b);
		if ($status !== 200)
			return $this->unavailable($status, $body, 'The two runs could not be compared',
				'/review/evals/compare', route('review.evals'), $status === 404 ? 404 : null);

		return view('review.evals-compare', [
			'a' => $body['a'] ?? [],
			'b' => $body['b'] ?? [],
			'counts' => $body['counts'] ?? [],
			'rows' => $body['rows'] ?? [],
			'show' => in_array($request->query('show'), ['all', 'changed'], true) ? $request->query('show') : 'changed',
			'pagetitle' => 'Compare eval runs | Workspace',
		]);
	}

	/** GET /review/evals/judge?run= : Check the judge (phase 2). */
	public function judge(Request $request)
	{
		$run = (int) $request->query('run');
		list($status, $body) = DatabookAPI::adminReq('/review/evals/judge' . ($run > 0 ? '?run=' . $run : ''));
		if ($status !== 200)
			return $this->unavailable($status, $body, 'The answers to check could not be read', '/review/evals/judge',
				route('review.evals'), $status === 404 ? 404 : null);

		$items = $body['items'] ?? [];
		$pick = $request->textQuery('q', '');
		$current = null;
		foreach ($items as $it)
			if ($it['qid'] === $pick) $current = $it;
		if ($current === null) {
			// Open on the first answer nobody has checked yet, else the first in the list.
			foreach ($items as $it)
				if (empty($it['decision'])) { $current = $it; break; }
			$current = $current ?? ($items[0] ?? null);
		}
		return view('review.evals-judge', [
			'run' => $body['run'] ?? null,
			'runs' => $body['runs'] ?? [],
			'items' => $items,
			'toCheck' => (int) ($body['to_check'] ?? 0),
			'current' => $current,
			'toolReports' => $body['tool_reports'] ?? [],
			'pagetitle' => 'Check the judge | Ask Databook evals',
		]);
	}

	/** POST /review/evals/judge/{run}/{qid} */
	public function judgeCheck(Request $request, $run, $qid)
	{
		$run = (int) $run;
		$fields = array_filter((array) $request->input('f', []), 'is_string');
		list($status, $body) = DatabookAPI::adminReq('/review/evals/judge/' . $run . '/' . rawurlencode((string) $qid), 'post', [
			'decision' => $request->textInput('decision', ''),
			'reason' => $request->textInput('reason', ''),
			'fields' => $request->input('decision') === 'question_wrong' ? $fields : null,
		]);
		$back = redirect()->route('review.evals.judge', ['run' => $run, 'q' => $qid]);
		if ($status !== 200)
			return $back->withInput()->with('evalsError', $this->reason($status, $body, 'The decision was not recorded'));
		$note = 'Recorded for ' . $qid . '.';
		if (!empty($body['proposal_id']))
			$note .= ' Proposal #' . (int) $body['proposal_id'] . ' is open on Test questions: another reviewer must approve it.';
		return $back->with('evalsNotice', $note);
	}

	/** GET /review/evals/questions?q=&show= : Test questions (phase 3). */
	public function questions(Request $request)
	{
		list($status, $body) = DatabookAPI::adminReq('/review/evals/questions');
		if ($status !== 200)
			return $this->unavailable($status, $body, 'The test questions could not be read', '/review/evals/questions', route('review.evals'));

		$show = in_array($request->query('show'), ['all', 'proposals', 'signoff', 'nolive'], true) ? $request->query('show') : 'proposals';
		$questions = $body['questions'] ?? [];
		$proposals = $body['proposals'] ?? [];
		$pick = $request->textQuery('q', '');
		$selected = null;
		foreach ($questions as $q)
			if ($q['id'] === $pick) $selected = $q;
		return view('review.evals-questions', [
			'questions' => $questions,
			'proposals' => $proposals,
			'columns' => $body['columns'] ?? [],
			'selected' => $selected,
			'creating' => $request->query('new') === '1',
			'show' => $show,
			'pagetitle' => 'Test questions | Ask Databook evals',
		]);
	}

	/** POST /review/evals/proposals */
	public function propose(Request $request)
	{
		$isNew = $request->input('is_new') === '1';
		$qid = strtoupper(trim($request->textInput('qid', '')));
		$fields = array_filter((array) $request->input('f', []), 'is_string');
		if ($isNew)
			$fields = array_filter($fields, fn ($v) => trim($v) !== '');
		list($status, $body) = DatabookAPI::adminReq('/review/evals/proposals', 'post', [
			'qid' => $qid, 'is_new' => $isNew, 'fields' => (object) $fields, 'reason' => $request->textInput('reason', ''),
		]);
		$back = redirect()->route('review.evals.questions', $isNew ? ['new' => 1] : ['q' => $qid]);
		if ($status !== 200)
			return $back->withInput()->with('evalsError', $this->reason($status, $body, 'The proposal was not opened'));
		return redirect()->route('review.evals.questions', ['show' => 'signoff'])
			->with('evalsNotice', 'Proposal #' . (int) ($body['id'] ?? 0) . ' for ' . $qid . ' is open. Another Databook Ops reviewer must approve it.');
	}

	/** POST /review/evals/proposals/{id}/{action} */
	public function decideProposal(Request $request, $id, $action)
	{
		abort_unless(in_array($action, ['approve', 'reject', 'withdraw'], true), 404);
		list($status, $body) = DatabookAPI::adminReq('/review/evals/proposals/' . (int) $id . '/' . $action, 'post', [
			'note' => $request->textInput('note', ''),
		]);
		$back = redirect()->route('review.evals.questions', ['show' => 'proposals']);
		if ($status !== 200)
			return $back->with('evalsError', $this->reason($status, $body, 'Proposal #' . (int) $id . ' was not ' . ['approve' => 'approved', 'reject' => 'rejected', 'withdraw' => 'withdrawn'][$action]));
		$done = ['approve' => 'approved: the next daily seed PR carries it to the test set', 'reject' => 'rejected', 'withdraw' => 'withdrawn'][$action];
		return $back->with('evalsNotice', 'Proposal #' . (int) $id . ' ' . $done . '.');
	}

	/**
	 * "Approve every retirement" on the sign-off page (owner, 2026-12-04). The ids are the ones the
	 * page showed this reviewer; the api checks each against the second sign-off rule
	 * (evalreview.approve_error) and approves the rest of a batch when one is refused.
	 */
	public function approveBatch(Request $request)
	{
		$ids = array_values(array_unique(array_filter(array_map('intval', (array) $request->input('ids', [])), fn ($i) => $i > 0)));
		$back = redirect()->route('review.evals.questions', ['show' => 'signoff']);
		if (!$ids || count($ids) > 200)
			return $back->with('evalsError', 'Nothing was approved: choose between 1 and 200 proposals.');
		list($status, $body) = DatabookAPI::adminReq('/review/evals/proposals/approve-batch', 'post', ['ids' => $ids]);
		if ($status !== 200)
			return $back->with('evalsError', $this->reason($status, $body, 'Nothing was approved'));
		$approved = count($body['approved'] ?? []);
		$refused = $body['refused'] ?? [];
		$msg = $approved . ' proposal' . ($approved === 1 ? '' : 's') . ' approved: the next daily seed PR carries them to the test set.';
		if ($refused)
			$msg .= ' ' . count($refused) . ' not approved: ' . implode('; ', array_map(fn ($id, $why) => '#' . $id . ' ' . $why, array_keys($refused), $refused)) . '.';
		return $back->with($refused && !$approved ? 'evalsError' : 'evalsNotice', $msg);
	}

	/** The api's own reason when it gives one (a 403/409/422 says what to do). */
	private function reason(int $status, $body, string $headline): string
	{
		$detail = is_array($body) ? ($body['detail'] ?? null) : null;
		if (is_array($detail))
			$detail = $detail[0]['msg'] ?? null;
		return $headline . ($detail ? ': ' . $detail : ($status ? ' (the api said ' . $status . ').' : ' (the api did not answer).'));
	}

	private function unavailable(int $status, $body, string $headline, string $endpoint, string $back, ?int $code = null)
	{
		return response()->view('workspace.unavailable', [
			'status' => $status,
			'detail' => is_array($body) ? ($body['detail'] ?? null) : null,
			'personal' => $status === 403 && config('identity.enabled'),
			'pagetitle' => 'Ask Databook evals | Workspace',
			'section' => 'evals',
			'surface' => 'Ask Databook evals',
			'headline' => $headline,
			'endpoint' => $endpoint,
			'backHref' => $back,
			'backLabel' => 'Back to the runs',
		], $code ?? ($status === 403 ? 403 : 503));
	}
}
