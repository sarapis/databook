<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Custom\WorkspaceNav;
use App\Identity\People;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Log;
use Throwable;

/**
 * The curation review app — Phase 1 of docs/REVIEW-APP-SCOPE.md.
 *
 * A PURE CONSUMER of /review/*, on the /admin/orgs precedent: no invariant is
 * re-implemented here. Which verbs a queue accepts, whether a decision may be
 * recorded, what counts as already-decided — all of that is the API's, so it
 * holds for a curl and a bulk script too, not only for this screen.
 *
 * ⚠⚠ THE ACTOR IS SENT, NOT JUST DISPLAYED. The app calls the API
 * server-to-server with ONE service token, so without forwarding, two reviewers
 * would be recorded as the same string, permanently. OrgAdmin once recorded
 * exactly that (every edit read as the token's user) and now forwards too; the
 * API-side rule has one owner, `org_admin.forwarded_actor`.
 *
 * ⚠ The value comes from the server var nginx sets from the VERIFIED basic-auth
 * credential — never from a form field, which a reviewer could edit to claim to
 * be the other reviewer.
 *
 * ⚠ WITH IDENTITY ON, NO NAME IS SENT AT ALL. The api acts as the person whose
 * token DatabookAPI::adminReq forwards, and records `person:<id>`; a decision
 * without that token is refused ("no actor"), never recorded under a name. The
 * route middleware (`workspace:reviewer`) decides who reaches these pages; the
 * api decides again, per queue, on every call.
 */
class Review extends Controller
{
	public function __construct(private People $people)
	{
	}

	public function index(Request $request)
	{
		list($status, $body) = DatabookAPI::adminReq('/review/queues');
		if ($status !== 200)
			return $this->unavailable($status, $body);
		return view('review.index', [
			'pagetitle' => 'Review queues',
			'queues'    => $body['queues'] ?? [],
			'editor'    => $this->editor($request),
		]);
	}

	public function queue(Request $request, $queue)
	{
		// One project's items (its Moderation task, docs/WORKSPACE-REGROUP-PLAN.md §2): the api
		// filters by the item's project after its own gate, so this only ever narrows.
		$project = $request->textQuery('project', '');
		$project = \App\Custom\WorkspaceProjects::isProject($project) ? $project : null;
		list($status, $body) = DatabookAPI::adminReq(
			'/review/queues/' . rawurlencode($queue) . '/items?limit=500' . ($project ? '&project=' . rawurlencode($project) : ''));
		if ($status !== 200)
			return $this->unavailable($status, $body);
		// Where each decision is on its way into git (applied live, in a seed PR,
		// in main, deployed). Reviewers only, and optional: a failure here must
		// never cost the queue page, so it renders without the band.
		$exportStatus = null;
		if (($body['mode'] ?? 'decide') === 'decide') {
			list($sStatus, $sBody) = DatabookAPI::adminReq(
				'/review/queues/' . rawurlencode($queue) . '/export-status');
			if ($sStatus === 200 && !empty($sBody['seed_backed']))
				$exportStatus = $sBody;
		}
		return view('review.queue', [
			'pagetitle' => WorkspaceNav::queueLabel((string) ($body['queue'] ?? $queue)),
			'queue'     => $this->withNames($body),
			'editor'    => $this->editor($request),
			'exportStatus' => $exportStatus,
			'project'   => $project,
		]);
	}

	public function item(Request $request, $queue, $item)
	{
		list($status, $body) = DatabookAPI::adminReq(
			'/review/queues/' . rawurlencode($queue) . '/items?limit=2000');
		if ($status !== 200)
			return $this->unavailable($status, $body);

		$body = $this->withNames($body);
		$items = $body['items'] ?? [];
		// ⚠ Position is computed from the SAME list the queue page shows, so
		// "3 of 132" and the order you move through cannot disagree with it.
		$idx = null;
		foreach ($items as $i => $row) {
			if (($row['item_id'] ?? null) === $item) { $idx = $i; break; }
		}
		if ($idx === null)
			abort(404);

		// ⚠ What an amend may carry is the QUEUE's (served as amend_values with
		// amend_label). This used to read program-names' kinds from the glossary
		// for every queue, so a licence replacement's amend offered "program"
		// (owner audit, 2026-10-05).
		$kinds = array_values(array_filter((array) ($body['amend_values'] ?? []), 'is_string'));

		// Still open: what a reviewer has left (the sidebar counts the same), so
		// "Item 2 of 132" is never read against the sidebar's 122 unexplained.
		$open = 0;
		foreach ($items as $row)
			if (empty($row['decision']) && empty($row['in_seed']) && empty($row['my_answer']))
				$open++;

		return view('review.item', [
			'pagetitle' => ($items[$idx]['subject'] ?? $item) . ' · ' . WorkspaceNav::queueLabel((string) $queue),
			'queue'     => $body,
			'item'      => $items[$idx],
			'position'  => $idx + 1,
			'total'     => count($items),
			'openCount' => $open,
			'prevId'    => $idx > 0 ? ($items[$idx - 1]['item_id'] ?? null) : null,
			'nextItemId'=> $items[$idx + 1]['item_id'] ?? null,
			'nextId'    => $this->nextUndecided($items, $idx),
			'kinds'     => $kinds,
			'editor'    => $this->editor($request),
		]);
	}

	/** Volunteer opinions, with who gave them, for moderation (plan §5.3). */
	public function opinions(Request $request)
	{
		list($status, $body) = DatabookAPI::adminReq('/annotate/opinions');
		if ($status !== 200)
			return $this->unavailable($status, $body);
		$opinions = $body['opinions'] ?? [];
		// Who voided, as a name rather than `person:<id>` (same rule as decisions).
		if (config('identity.enabled') && $opinions) {
			try {
				$names = $this->people->actorNames(array_values(array_filter(array_column($opinions, 'voided_by'), 'is_string')));
				foreach ($opinions as &$o)
					if (is_string($o['voided_by'] ?? null))
						$o['voided_by'] = $names[$o['voided_by']] ?? $o['voided_by'];
				unset($o);
			} catch (Throwable $e) {
				Log::warning('[identity] reviewer names unavailable: ' . $e->getMessage());
			}
		}
		return view('review.opinions', [
			'pagetitle' => 'Opinions',
			'opinions'  => $opinions,
			'people'    => $body['people'] ?? [],
			'editor'    => $this->editor($request),
		]);
	}

	/** Void or restore one person's opinions, everywhere or on one contract. */
	public function moderateOpinions(Request $request, $action)
	{
		list($status, $body) = DatabookAPI::adminReq('/annotate/opinions/' . $action, 'post', [
			'person_id'   => (int) $request->input('person_id'),
			'contract_id' => $request->textInput('contract_id', ''),
			'actor'       => $this->actor($request),
		]);
		if ($status !== 200)
			return redirect()->route('review.opinions')
				->with('error', $body['detail'] ?? 'nothing was changed');
		$n = (int) ($body['changed'] ?? 0);
		return redirect()->route('review.opinions')->with('recorded',
			($action === 'void' ? 'Voided ' : 'Restored ') . $n . ' opinion' . ($n === 1 ? '' : 's') . '.');
	}

	public function addLink(Request $request, $queue, $item)
	{
		list($status, $body) = DatabookAPI::adminReq(
			'/review/queues/' . rawurlencode($queue) . '/links', 'post', [
				'item_id'   => $item,
				'url'       => $request->textInput('url'),
				'note'      => $request->textInput('note', ''),
				// ⚠ The reviewer may flag it as a source when adding, or later.
				// Nothing promotes a link automatically.
				'is_source' => (bool)$request->input('is_source', false),
				'actor'     => $this->actor($request),
			]);
		// ⚠ The API's refusal is passed through, never replaced. It names WHY a
		// URL was rejected, which is what lets a reviewer fix a typo instead of
		// retyping the same unusable link.
		$back = redirect()->route('review.item', [$queue, $item]);
		return $status === 200 ? $back
			: $back->with('error', $body['detail'] ?? 'the link was not saved');
	}

	public function deleteLink(Request $request, $queue, $item, $link)
	{
		list($status, $body) = DatabookAPI::adminReq(
			'/review/queues/' . rawurlencode($queue) . '/links/'
			. (int)$link . '/delete', 'post', []);
		$back = redirect()->route('review.item', [$queue, $item]);
		return $status === 200 ? $back
			: $back->with('error', $body['detail'] ?? 'the link was not removed');
	}

	public function flagLink(Request $request, $queue, $item, $link)
	{
		list($status, $body) = DatabookAPI::adminReq(
			'/review/queues/' . rawurlencode($queue) . '/links/'
			. (int)$link . '/source', 'post',
			['is_source' => (bool)$request->input('is_source', true)]);
		$back = redirect()->route('review.item', [$queue, $item]);
		return $status === 200 ? $back
			: $back->with('error', $body['detail'] ?? 'the link was not updated');
	}

	public function decide(Request $request, $queue, $item)
	{
		// A queue that serves `amend_text` (publisher-cases) takes a TYPED value beside
		// its list: filled in, it is the value sent; the api validates it either way.
		$typed = trim($request->textInput('value_text', ''));
		$payload = [
			'item_id' => $item,
			'verb'    => $request->textInput('verb'),
			'value'   => $typed !== '' ? $typed : $request->input('value'),
			'note'    => $request->textInput('note', ''),
			// ⚠ THE LINE THAT MAKES ATTRIBUTION TRUE. See the class docstring.
			'actor'   => $this->actor($request),
			// The proposal this page showed (the api's proposal_sig): the api refuses the
			// decision with a 409 if the item proposes something else now (review
			// 2026-11-14 M8), and its reason is shown on the item page like any refusal.
			'proposal_sig' => $request->textInput('proposal_sig', ''),
		];
		list($status, $body) = DatabookAPI::adminReq(
			'/review/queues/' . rawurlencode($queue) . '/decisions', 'post', $payload);
		// The sidebar's "awaiting" counts are cached per person (60 s): this
		// decision changed them, so the next page reads them afresh.
		if ($status === 200)
			\App\Custom\WorkspaceNav::forget($request->attributes->get('me'));

		if ($status !== 200) {
			// ⚠ The API's own refusal is shown, never a generic failure — it
			// names the verb a queue accepts, which is the useful half.
			return redirect()->route('review.item', [$queue, $item])
				->with('error', $body['detail'] ?? 'the decision was not recorded');
		}
		// Recorded, but its effect is unconfirmed (org-names: the normalizer did not
		// answer; review 2026-11-14 L22): the reviewer is told on the item, not sent on.
		if (is_array($body['applied'] ?? null) && !empty($body['applied']['warning']))
			return redirect()->route('review.item', [$queue, $item])
				->with('error', (string) $body['applied']['warning']);
		// A report marked Fixed: its signed-in reporter is told (PageReport::notifyFixed).
		if ($queue === 'page-reports')
			\App\Http\Controllers\PageReport::notifyFixed($body['effect'] ?? null);
		// A decision on a volunteer contribution can change what the Digital
		// Services pages show (an accepted category moves scope and totals): their
		// cached payloads move to a fresh key. The api re-warms its own cache.
		if ($queue === 'contract-annotations' || $queue === 'tech-scope-cases') {
			if (!\Illuminate\Support\Facades\Cache::has('digital_reform_generation'))
				\Illuminate\Support\Facades\Cache::forever('digital_reform_generation', 0);
			\Illuminate\Support\Facades\Cache::increment('digital_reform_generation');
		}
		$next = $request->textInput('next', '');
		if ($next !== '')
			return redirect()->route('review.item', [$queue, $next]);
		return redirect()->route('review.queue', [$queue])
			->with('recorded', $item);
	}

	/** The next item with no decision and not already settled by the seed. */
	/** The next item still open to THIS person: undecided and not in the seed;
	 *  for a volunteer answering, one they have not answered yet. */
	private function nextUndecided(array $items, int $from)
	{
		for ($i = $from + 1; $i < count($items); $i++) {
			$row = $items[$i];
			if (empty($row['decision']) && empty($row['in_seed']) && empty($row['my_answer']))
				return $row['item_id'];
		}
		return null;
	}

	/**
	 * POST /review/{queue}/{item}/answer: a volunteer's answer to a data task
	 * (docs/VOLUNTEER-TRUST-TIERS-PLAN.md §3.2). The api decides whether this
	 * person may answer this queue and validates the answer; this only relays it.
	 */
	public function answer(Request $request, $queue, $item)
	{
		list($status, $body) = DatabookAPI::adminReq(
			'/review/queues/' . rawurlencode($queue) . '/answers', 'post', [
				'item_id'    => $item,
				'verb'       => $request->textInput('verb'),
				'value'      => trim($request->textInput('value_text', '')) !== ''
					? trim($request->textInput('value_text')) : $request->input('value'),
				'note'       => $request->textInput('note', ''),
				'source_url' => $request->textInput('source_url', ''),
				// The proposal this page showed (review 2026-11-14 M8), as for a decision.
				'proposal_sig' => $request->textInput('proposal_sig', ''),
			]);
		if ($status !== 200)
			return redirect()->route('review.item', [$queue, $item])
				->with('error', $body['detail'] ?? 'your answer was not recorded');
		\App\Custom\WorkspaceNav::forget($request->attributes->get('me'));
		$next = $request->textInput('next', '');
		// A trusted volunteer's answer IS the decision (docs/VOLUNTEER-TRUST-TIERS-PLAN.md §3.3).
		$flash = !empty($body['counted']) ? 'counted' : 'answered';
		return ($next !== ''
			? redirect()->route('review.item', [$queue, $next])
			: redirect()->route('review.queue', [$queue]))
			->with($flash, $item);
	}

	private function unavailable($status, $body)
	{
		// The api answers 404 only for a queue (or item) it does not know: an address that
		// does not exist, never an outage (live check 2026-11-23: /review/queues/… read 502).
		if ($status === 404)
			abort(404);
		// The api refusing THIS person (a reviewer limited to another queue) is
		// not an outage: say so, with the api's own reason, as a 403.
		if ($status === 403 && config('identity.enabled'))
			return response()->view('workspace.unavailable', [
				'pagetitle' => 'Not your queue',
				'section'   => 'review',
				'surface'   => 'Review queues',
				'headline'  => 'You do not review this queue',
				'endpoint'  => '/review',
				'backHref'  => route('review'),
				'backLabel' => 'Back to your queues',
				'status'    => $status,
				'detail'    => $body['detail'] ?? 'this needs a reviewer grant for this queue',
				'personal'  => true,
			], 403);
		return response()->view('workspace.unavailable', [
			'pagetitle' => 'Review unavailable',
			'section'   => 'review',
			'surface'   => 'Review queues',
			'headline'  => 'The review queues could not be read',
			'endpoint'  => '/review',
			'backHref'  => route('review'),
			'backLabel' => 'Back to the queues',
			'status'    => $status,
			'detail'    => $body['detail'] ?? $body,
		], $status === 0 ? 503 : 502);
	}

	/**
	 * Who is reviewing, per the origin's basic-auth gate.
	 *
	 * ⚠ Unlike OrgAdmin::actor(), this value is SENT to the API and becomes the
	 * durable record. It must therefore come from the server var nginx sets
	 * from the verified credential — never from anything the browser supplies.
	 */
	private function actor(Request $request)
	{
		// Identity on: the api takes the person from the forwarded token, and a
		// name sent alongside could only ever be a second, weaker claim.
		if (config('identity.enabled'))
			return null;
		return $request->server('PHP_AUTH_USER')
			?: $request->server('REMOTE_USER')
			?: null;
	}

	/** Who the page says is reviewing: the signed-in person, else the basic-auth user. */
	private function editor(Request $request)
	{
		$me = $request->attributes->get('me');
		return $me['name'] ?? $this->actor($request);
	}

	/**
	 * The api records `person:<id>`; a reviewer reads a name. Rewrites every actor
	 * in a queue payload (current decision, history, links) to its display name.
	 * ⚠ Display only: nothing rewritten here is ever sent back to the api.
	 */
	private function withNames(array $body): array
	{
		if (!config('identity.enabled') || empty($body['items']))
			return $body;
		$actors = [];
		foreach ($body['items'] as $it) {
			$actors[] = $it['decision']['actor'] ?? null;
			foreach (($it['history'] ?? []) as $h) $actors[] = $h['actor'] ?? null;
			foreach (($it['links'] ?? []) as $l) $actors[] = $l['actor'] ?? null;
		}
		try {
			$names = $this->people->actorNames(array_values(array_filter($actors, 'is_string')));
		} catch (Throwable $e) {
			Log::warning('[identity] reviewer names unavailable: ' . $e->getMessage());
			return $body;          // ids still render; nothing is hidden
		}
		foreach ($body['items'] as &$it) {
			if (isset($it['decision']['actor']))
				$it['decision']['actor'] = $names[$it['decision']['actor']] ?? $it['decision']['actor'];
			foreach (($it['history'] ?? []) as $k => $h)
				if (isset($h['actor'])) $it['history'][$k]['actor'] = $names[$h['actor']] ?? $h['actor'];
			foreach (($it['links'] ?? []) as $k => $l)
				if (isset($l['actor'])) $it['links'][$k]['actor'] = $names[$l['actor']] ?? $l['actor'];
		}
		unset($it);
		return $body;
	}
}
