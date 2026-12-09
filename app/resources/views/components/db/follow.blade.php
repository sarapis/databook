{{--
  The one Follow button and panel (docs/FOLLOWING-EXPANSION-PLAN.md §3 G4, §8.1), for every kind:
    <x-db.follow kind="contract" :target="$id" :feed="route('feed.contract', ['id' => $id])" />
  Its button, lead, how-often line and options come from the kinds file (App\Custom\FollowKinds,
  api/seed/follow_kinds.json), so a new kind needs no new view.
  - Signed in: one click with the account's address, no confirmation (owner 2026-11-08, "as easy as
    possible"); a reader who already follows it sees "Following ✓", a link to /my/following
    (App\Custom\MyFollows), never the form again.
  - Signed out: an email address and Cloudflare Turnstile (shown only when Cloudflare needs a click),
    then one confirmation button. Offered only when that can work (signed in, or a site key).
  - It posts to POST /follow (Follow::store), which calls the api's /follows/mine or /follows/email;
    the api holds every check (routers/follows.py, modules/follows.clean).
  One per page: its modal is #followModal, which other buttons on the page may open
  (sub/title-follow-prompt, with data-follow-source), and it announces Turnstile to the page's other
  follow forms (the event `db-turnstile-ready`, sub/list-track).
  Props: kind; target (as the api stores it; '' for a search); params (hidden fields: a search's
  words); feed (an Atom URL, or null); title and lead (override the file's words); source (the
  button's Analytics label, default "header"); class (the wrapper's extra classes); only (the option keys this
  page offers, when a kind's options do not all apply here: a police precinct has no capital projects; the
  others are sent off, so the follow and its confirmation never list them).
--}}
@props(['kind', 'target' => '', 'params' => [], 'feed' => null, 'title' => null, 'lead' => null, 'source' => 'header', 'class' => '', 'only' => null])
@php
	$fSpec = \App\Custom\FollowKinds::get($kind) ?? [];
	$fKey = (string) config('services.turnstile.site_key');
	$fSignedIn = \App\Custom\DatabookAPI::userToken() !== null;
	// A signed-in-only kind (a saved posting) offers no email form signed out.
	$fOn = $fSpec !== [] && ($fSignedIn || ($fKey !== '' && empty($fSpec['signed_in_only'])));
	$fMine = $fSignedIn ? \App\Custom\MyFollows::of($kind, (string) $target) : null;
	$fThis = session('follow_kind', 'title') === $kind;
	$fReopen = $fOn && $fThis && session('follow_error') && old('email') !== null;
	$fTitle = $title ?? ($fSpec['button'] ?? 'Follow');
	$fLead = $lead ?? ($fSpec['lead'] ?? '');
	$fOptions = \App\Custom\FollowKinds::options($kind);
	$fOff = is_array($only) ? array_diff_key($fOptions, array_flip($only)) : [];
	$fOptions = array_diff_key($fOptions, $fOff);
@endphp
@if ($fSpec !== [])
<div id="follow" class="db-follow {{ $class }}" data-follow-kind="{{ $kind }}">
	@if (session('follow_ok') && $fThis)
		<div class="db-alert db-alert-success mt-2 mb-2" role="status"><div class="db-alert-body">{{ session('follow_ok') }}
			@if (session('follow_signed_in')) Change how you hear, or stop, under <a href="{{ route('my.following') }}#following-list">Following</a>.@endif</div></div>
	@endif
	@if (session('follow_error') && $fThis && !$fReopen)
		<div class="db-alert db-alert-danger mt-2 mb-2" role="alert"><div class="db-alert-body">{{ session('follow_error') }}</div></div>
	@endif
	@if ($fMine)
		<a class="db-btn db-btn-outline db-btn-sm db-following" href="{{ route('my.following') }}#following-list"
			title="You follow this {{ $fSpec['noun'] ?? '' }}. Change what you hear, or stop, under Following.">
			Following <i class="bi bi-check-lg" aria-hidden="true"></i><span class="visually-hidden">: change or stop under Following</span>
		</a>
	@elseif ($fOn)
		<button type="button" class="db-btn db-btn-outline db-btn-sm" data-bs-toggle="modal" data-bs-target="#followModal" data-follow-source="{{ $source }}">
			<i class="bi bi-bell" aria-hidden="true"></i> {{ $fTitle }}
		</button>
	@endif
	{{-- The Atom feed is public: offered whenever the page has one, even where following is not (review 12-02). --}}
	@if (!empty($feed))
		<a class="db-btn db-btn-ghost db-btn-sm" href="{{ $feed }}" title="These updates as an Atom feed, for a feed reader">
			<i class="bi bi-rss" aria-hidden="true"></i> Feed
		</a>
	@endif
</div>
@endif
@if ($fOn && !$fMine)
	<div class="modal fade" id="followModal" tabindex="-1" aria-labelledby="followModalTitle" aria-hidden="true" @if ($fReopen) data-follow-reopen @endif>
		<div class="modal-dialog modal-dialog-centered">
			<div class="modal-content">
				<div class="modal-header">
					<h2 class="modal-title h5 mb-0" id="followModalTitle"><i class="bi bi-bell" aria-hidden="true"></i> {{ $fTitle }}</h2>
					<button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button>
				</div>
				<form method="post" action="{{ route('follow.any') }}" id="followForm">
					<div class="modal-body">
						@if ($fReopen)
							<div class="db-alert db-alert-danger mb-2" role="alert"><div class="db-alert-body">{{ session('follow_error') }}</div></div>
						@endif
						@csrf
						<input type="hidden" name="kind" value="{{ $kind }}">
						<input type="hidden" name="target" value="{{ $target }}">
						@foreach ((array) $params as $pk => $pv)
							<input type="hidden" name="{{ $pk }}" value="{{ $pv }}">
						@endforeach
						@if ($fLead !== '')<p class="mb-1">{{ $fLead }}</p>@endif
						@if (!empty($fSpec['how_often']))<p class="small db-text-muted">{{ $fSpec['how_often'] }}</p>@endif
						<fieldset class="mb-3">
							<legend class="form-label fs-6 fw-semibold mb-1">Tell me when</legend>
							@php $fTabs = \App\Custom\FollowKinds::tabs($kind); $fTab = null; @endphp
							@foreach (array_keys($fOff) as $opt)<input type="hidden" name="opt[{{ $opt }}]" value="0">@endforeach
							@foreach ($fOptions as $opt => $optLabel)
								@if (($fTabs[$opt] ?? null) !== null && $fTabs[$opt] !== $fTab)
									@php $fTab = $fTabs[$opt]; @endphp
									<div class="small fw-semibold db-text-muted mt-2">{{ $fTab }}</div>
								@endif
								<div class="form-check">
									<input type="hidden" name="opt[{{ $opt }}]" value="0">
									<input class="form-check-input" type="checkbox" name="opt[{{ $opt }}]" value="1" id="followOpt{{ $loop->index }}"
										@if (\App\Custom\FollowKinds::on($kind, $opt)) checked @endif>
									<label class="form-check-label" for="followOpt{{ $loop->index }}">{{ $optLabel }}</label>
								</div>
							@endforeach
						</fieldset>
						@foreach (\App\Custom\FollowKinds::choices($kind) as $ch)
							<fieldset class="mb-3">
								<legend class="form-label fs-6 fw-semibold mb-1">{{ $ch['label'] }}</legend>
								@if (!empty($ch['hint']))<p class="small db-text-muted mb-1">{{ $ch['hint'] }}</p>@endif
								{{-- `multiple` (a job search's boroughs, owner 2026-12-02): checkboxes, any number; none is "any". --}}
								@foreach ((array) $ch['values'] as $v)
									@if (!empty($ch['multiple']))
										<div class="form-check"><input class="form-check-input" type="checkbox" name="{{ $ch['key'] }}[]" value="{{ $v['value'] }}"
											id="followCh{{ $ch['key'] }}{{ $loop->index }}">
											<label class="form-check-label" for="followCh{{ $ch['key'] }}{{ $loop->index }}">{{ $v['label'] }}</label></div>
									@else
										<div class="form-check"><input class="form-check-input" type="radio" name="{{ $ch['key'] }}" value="{{ $v['value'] }}"
											id="followCh{{ $ch['key'] }}{{ $loop->index }}" @if ($v['value'] === ($ch['default'] ?? null)) checked @endif>
											<label class="form-check-label" for="followCh{{ $ch['key'] }}{{ $loop->index }}">{{ $v['label'] }}</label></div>
									@endif
								@endforeach
							</fieldset>
						@endforeach
						{{-- One email a day at most (FOLLOWING-EXPANSION-PLAN §3b): in my email, or feed only. --}}
						@if ($fSignedIn)
							<fieldset class="mb-3">
								<legend class="form-label fs-6 fw-semibold mb-1">How you hear</legend>
								<div class="form-check"><input class="form-check-input" type="radio" name="delivery" value="digest" id="followDelDigest" checked><label class="form-check-label" for="followDelDigest">In my email (one a day at most)</label></div>
								<div class="form-check"><input class="form-check-input" type="radio" name="delivery" value="none" id="followDelNone"><label class="form-check-label" for="followDelNone">Feed only</label></div>
							</fieldset>
						@else
							<input type="hidden" name="delivery" value="digest">
							<p class="small">One email a day at most, only on a day with something new.</p>
						@endif
						@if ($fSignedIn)
							<p class="small mb-0">We will use your account's email address. Change or stop any follow under <a href="{{ route('my.following') }}">Following</a>.</p>
						@else
							<label for="followEmail" class="form-label d-block">Your email</label>
							<input id="followEmail" name="email" type="email" class="db-input" maxlength="254" autocomplete="email" required value="{{ old('email') }}">
							<p class="small mt-2 mb-0">We will send one email to check it is yours. Your address stays private and is used only for these updates; every email has a link to stop them.</p>
							<div id="followTurnstile" class="mt-2" data-sitekey="{{ $fKey }}" data-action="follow"></div>
							{{-- The check can fail or be blocked (an extension, a strict browser): say so, never a
							     Follow button that stays grey with no reason (review, 2026-11-08). --}}
							<p id="followCheckFailed" class="small text-danger mt-2 mb-0" role="alert" hidden>We could not check that you are a person. Reload the page and try again, or try another browser.</p>
						@endif
					</div>
					<div class="modal-footer">
						<button type="button" class="db-btn db-btn-outline db-btn-sm" data-bs-dismiss="modal">Cancel</button>
						<button type="submit" id="followSend" class="db-btn db-btn-primary db-btn-sm" @if (!$fSignedIn) disabled @endif>Follow</button>
					</div>
				</form>
			</div>
		</div>
	</div>
	<script>
		(function () {
			var modal = document.getElementById('followModal');
			document.body.appendChild(modal);
			var send = document.getElementById('followSend'), rendered = false;
			function render() {
				var el = document.getElementById('followTurnstile');
				if (rendered || !el || !window.turnstile) return;
				rendered = true;
				window.turnstile.render(el, {sitekey: el.dataset.sitekey, action: el.dataset.action, theme: 'light',
					size: 'flexible', appearance: 'interaction-only',
					callback: function () { send.disabled = false; document.getElementById('followCheckFailed').hidden = true; },
					'expired-callback': function () { send.disabled = true; },
					'error-callback': function () { send.disabled = true; document.getElementById('followCheckFailed').hidden = false; }});
			}
			window.dbFollowTurnstileLoaded = function () {
				window.dbTurnstileReady = true;
				document.dispatchEvent(new Event('db-turnstile-ready'));
				if (modal.classList.contains('show')) render();
			};
			// Analytics (FOLLOWING-PLAN §4): each step of following is an event, with the button it came from.
			var source = @json($source);
			document.addEventListener('click', function (e) {
				var b = e.target.closest && e.target.closest('[data-bs-target="#followModal"]');
				if (b) source = b.getAttribute('data-follow-source') || @json($source);
			});
			modal.addEventListener('shown.bs.modal', function () {
				render();
				var em = document.getElementById('followEmail');
				if (em) em.focus();
				if (window.gtag) gtag('event', 'follow_open', {follow_kind: @json($kind), follow_source: source});
			});
			// One request per click: a second submit while the first is on its way sent a second email.
			document.getElementById('followForm').addEventListener('submit', function () {
				send.disabled = true; send.textContent = 'Sending…';
			});
			if (modal.hasAttribute('data-follow-reopen'))
				document.addEventListener('DOMContentLoaded', function () { bootstrap.Modal.getOrCreateInstance(modal).show(); });
		})();
	</script>
	@if (session('follow_event') && $fThis)
		<script>if (window.gtag) gtag('event', @json(session('follow_event')), {follow_kind: @json($kind)});</script>
	@endif
	@if (!$fSignedIn)
		<script src="https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit&onload=dbFollowTurnstileLoaded" async defer></script>
	@endif
@endif
