{{-- "Track my place on this list" (FOLLOWING-PLAN §5.3, board 8): on the Candidates tab, a reader
     picks one of the title's active lists (and, for a list certified to several agencies, the
     agency: each agency is certified to separately, to its own depth), gives their list number,
     and hears when a certification comes close to it or goes past it, and 90 days before the list
     expires. ⚠ Worded as how far a certification went, never "you were reached": certifications
     skip people. The number is private (the api keeps it on the follow only); no name is asked.
     $cShown: the list cards (sub/title-candidates); $listAgencies: /oce/follows/list-agencies, or
     false/null when the call failed (the form still works, with "any agency" only);
     $followCode: the title code. Offered when following can work (signed in, or a site key). --}}
@php
	$ltKey = (string) config('services.turnstile.site_key');
	$ltSignedIn = \App\Custom\DatabookAPI::userToken() !== null;
	$ltOn = ($ltSignedIn || $ltKey !== '') && !empty($cShown);
	$ltAgencies = is_array($listAgencies ?? null) ? ($listAgencies['lists'] ?? []) : [];
	$ltExam = fn ($n) => ctype_digit((string) $n) ? str_pad((string) $n, 4, '0', STR_PAD_LEFT) : strtoupper((string) $n);
	$ltListForm = session('follow_kind') === 'list_position';
	$ltReopen = $ltOn && $ltListForm && session('follow_error') && old('list_no') !== null;
	$ltLists = [];
	foreach ($cShown ?: [] as $l)
		$ltLists[$ltExam($l['exam_no'] ?? '')] = ['label' => 'Exam ' . ($l['exam_no'] ?? ''), 'expiry' => $l['latest_expiry'] ?? null];
	$ltAgencyMap = $ltAgencies ?: new \stdClass();
	$ltListMap = $ltLists ?: new \stdClass();
@endphp
@if ($ltOn)
	@if (session('follow_ok') && $ltListForm)
		<div class="db-alert db-alert-success mb-3" role="status"><div class="db-alert-body">{{ session('follow_ok') }}
			@if (session('follow_signed_in')) <a href="{{ url('/my/notifications') }}">Notifications</a>@endif</div></div>
	@endif
	@if (session('follow_error') && $ltListForm && !$ltReopen)
		<div class="db-alert db-alert-danger mb-3" role="alert"><div class="db-alert-body">{{ session('follow_error') }}</div></div>
	@endif
	<div class="modal fade" id="listTrackModal" tabindex="-1" aria-labelledby="listTrackTitle" aria-hidden="true" @if ($ltReopen) data-follow-reopen @endif>
		<div class="modal-dialog modal-dialog-centered">
			<div class="modal-content">
				<div class="modal-header">
					<h2 class="modal-title h5 mb-0" id="listTrackTitle"><i class="bi bi-crosshair" aria-hidden="true"></i> Track my place on this list</h2>
					<button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button>
				</div>
				<form method="post" action="{{ route('follow.any') }}" id="listTrackForm">
					<div class="modal-body">
						@if ($ltReopen)
							<div class="db-alert db-alert-danger mb-2" role="alert"><div class="db-alert-body">{{ session('follow_error') }}</div></div>
						@endif
						@csrf
						<input type="hidden" name="kind" value="list_position">
						<input type="hidden" name="target" value="{{ $followCode }}">
						<input type="hidden" name="exam" id="listTrackExam" value="{{ old('exam') }}">
						<p class="mb-3" id="listTrackLead">We will tell you when the City certifies names from this list close to your list number.</p>
						<label for="listTrackAgency" class="form-label d-block">Agency</label>
						<select id="listTrackAgency" name="agency" class="db-select d-block w-100"></select>
						<p class="small mb-3">A list used by several agencies is certified to each separately. "Any agency" tells you about every one.</p>
						<label for="listTrackNo" class="form-label">Your list number</label>
						<input id="listTrackNo" name="list_no" type="text" inputmode="decimal" class="db-input mb-3" maxlength="12" required
							placeholder="e.g. 142" value="{{ old('list_no') }}" pattern="[0-9]+([.][0-9]{1,3})?">
						<fieldset class="mb-3">
							<legend class="form-label fs-6 fw-semibold mb-1">Tell me when</legend>
							<div class="form-check">
								<input type="hidden" name="opt[near]" value="0">
								<input class="form-check-input" type="checkbox" name="opt[near]" value="1" id="listTrackNear" checked>
								<label class="form-check-label" for="listTrackNear">A certification goes to within
									<select name="margin" class="db-select d-inline-block w-auto py-0" aria-label="How close">
										@foreach ([10, 25, 50, 100] as $m)<option value="{{ $m }}" @if ($m == 25) selected @endif>{{ $m }}</option>@endforeach
									</select> places of my number</label>
							</div>
							<div class="form-check">
								<input type="hidden" name="opt[past]" value="0">
								<input class="form-check-input" type="checkbox" name="opt[past]" value="1" id="listTrackPast" checked>
								<label class="form-check-label" for="listTrackPast">A certification goes past my number</label>
							</div>
							<div class="form-check">
								<input type="hidden" name="opt[expiring]" value="0">
								<input class="form-check-input" type="checkbox" name="opt[expiring]" value="1" id="listTrackExpiring" checked>
								<label class="form-check-label" for="listTrackExpiring">90 days before the list expires</label>
							</div>
						</fieldset>
						{{-- One email a day at most (FOLLOWING-EXPANSION-PLAN §3b): no "right away". --}}
						<input type="hidden" name="delivery" value="digest">
						<div class="db-alert db-alert-info mb-3" role="note"><div class="db-alert-body" id="listTrackToday"></div></div>
						<p class="small">The City publishes certifications about once a week, so updates come weekly at most. A certification can skip people, so this tells you how far it went, not whether you were called. Your number stays private: we never ask for your name and never show it.</p>
						@if (!$ltSignedIn)
							<label for="listTrackEmail" class="form-label">Your email</label>
							<input id="listTrackEmail" name="email" type="email" class="db-input" maxlength="254" autocomplete="email" required value="{{ old('email') }}">
							<p class="small mt-2 mb-0">We will send one email to check it is yours.</p>
							<div id="listTrackTurnstile" class="mt-2" data-sitekey="{{ $ltKey }}" data-action="follow"></div>
							<p id="listTrackCheckFailed" class="small text-danger mt-2 mb-0" role="alert" hidden>We could not check that you are a person. Reload the page and try again, or try another browser.</p>
						@else
							<p class="small mb-0">We will use your account's email address.</p>
						@endif
					</div>
					<div class="modal-footer">
						<button type="button" class="db-btn db-btn-outline db-btn-sm" data-bs-dismiss="modal">Cancel</button>
						<button type="submit" id="listTrackSend" class="db-btn db-btn-primary db-btn-sm" @if (!$ltSignedIn) disabled @endif>Start tracking</button>
					</div>
				</form>
			</div>
		</div>
	</div>
	<script>
		(function () {
			var modal = document.getElementById('listTrackModal');
			document.body.appendChild(modal);
			var agencies = @json($ltAgencyMap);
			var lists = @json($ltListMap);
			var exam = document.getElementById('listTrackExam'), sel = document.getElementById('listTrackAgency');
			var today = document.getElementById('listTrackToday'), send = document.getElementById('listTrackSend');
			var keep = @json(old('agency'));
			function fmtNo(n) { return Number.isInteger(n) ? n.toLocaleString() : String(n); }
			function fmtDay(d) { return d ? DBDate.date(d) : ''; }
			function standing() {
				var rows = agencies[exam.value] || [], a = sel.value, hits = rows.filter(function (r) { return a === '*' || r.agency === a; });
				if (!hits.length) { today.textContent = 'Where it stands today: no names certified from this list' + (a === '*' ? '' : ' to this agency') + ' yet.'; return; }
				var far = Math.max.apply(null, hits.map(function (r) { return r.reached || 0; }));
				var last = hits.map(function (r) { return r.last_certified; }).sort().pop();
				today.textContent = 'Where it stands today: certifications from this list' + (a === '*' ? '' : ' to this agency') +
					' have gone up to list number ' + fmtNo(far) + (last ? ', most recently on ' + fmtDay(last) : '') + '.';
			}
			function fill(key) {
				exam.value = key;
				document.getElementById('listTrackLead').textContent = 'We will tell you when the City certifies names from the ' +
					((lists[key] || {}).label || 'exam ' + key) + ' list close to your list number.';
				sel.innerHTML = '';
				[{agency: '*', name: 'Any agency'}].concat(agencies[key] || []).forEach(function (r) {
					var o = document.createElement('option'); o.value = r.agency; o.textContent = r.name; sel.appendChild(o);
				});
				if (keep && sel.querySelector('option[value="' + keep + '"]')) sel.value = keep;
				standing();
			}
			sel.addEventListener('change', standing);
			document.addEventListener('click', function (e) {
				var b = e.target.closest && e.target.closest('[data-bs-target="#listTrackModal"]');
				if (b) fill(b.getAttribute('data-exam'));
			});
			var rendered = false;
			function render() {
				var el = document.getElementById('listTrackTurnstile');
				if (rendered || !el || !window.turnstile) return;
				rendered = true;
				window.turnstile.render(el, {sitekey: el.dataset.sitekey, action: el.dataset.action, theme: 'light',
					size: 'flexible', appearance: 'interaction-only',
					callback: function () { send.disabled = false; document.getElementById('listTrackCheckFailed').hidden = true; },
					'expired-callback': function () { send.disabled = true; },
					'error-callback': function () { send.disabled = true; document.getElementById('listTrackCheckFailed').hidden = false; }});
			}
			document.addEventListener('db-turnstile-ready', function () { if (modal.classList.contains('show')) render(); });
			modal.addEventListener('shown.bs.modal', function () {
				if (window.dbTurnstileReady) render();
				document.getElementById('listTrackNo').focus();
				if (window.gtag) gtag('event', 'follow_open', {follow_kind: 'list_position', follow_source: 'candidates'});
			});
			document.getElementById('listTrackForm').addEventListener('submit', function () {
				send.disabled = true; send.textContent = 'Sending…';
			});
			if (modal.hasAttribute('data-follow-reopen'))
				document.addEventListener('DOMContentLoaded', function () {
					fill(exam.value); bootstrap.Modal.getOrCreateInstance(modal).show();
				});
		})();
	</script>
@endif
