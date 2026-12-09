{{-- "Get updates on these lists" where the readers are (FOLLOWING-PLAN §4, 2026-11-08): the
     Candidates tab is 13% of all US reading time, the Exams tab is where an exam window shows.
     It opens the title's one follow form (sub/title-follow, in the header), so there is one
     form and one set of rules. Offered only when that form is (signed in, or a Turnstile site key).
     $promptSource: candidates | exams (an Analytics parameter). $promptText: the sentence.
     A reader who already follows the title is told so instead (2026-11-25), when $followCode is given. --}}
@if (isset($followCode) && \App\Custom\MyFollows::title(str_pad(strtoupper((string) $followCode), 5, '0', STR_PAD_LEFT)))
	<div class="db-alert db-alert-info db-follow-prompt mb-4" role="note">
		<div class="db-alert-body"><i class="bi bi-check-lg" aria-hidden="true"></i> You follow this title. Change what you hear, or stop, under
			<a href="{{ route('my.following') }}#following-list">Following</a>.</div>
	</div>
@elseif (\App\Custom\DatabookAPI::userToken() !== null || (string) config('services.turnstile.site_key') !== '')
	<div class="db-alert db-alert-info db-follow-prompt mb-4" role="note">
		<div class="db-alert-body d-flex flex-wrap align-items-center gap-2">
			<span class="flex-grow-1"><strong>Get an email when this changes.</strong> {{ $promptText }}</span>
			<button type="button" class="db-btn db-btn-primary db-btn-sm" data-bs-toggle="modal" data-bs-target="#followModal"
				data-follow-source="{{ $promptSource }}"><i class="bi bi-bell" aria-hidden="true"></i> Follow this title</button>
		</div>
	</div>
@endif
