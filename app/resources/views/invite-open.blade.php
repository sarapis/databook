@extends('layout')

@section('head')
	<meta name="robots" content="noindex" />
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
{{-- /invite/{token} (InviteLink::show): the GET records nothing, so a mail scanner fetching
     the link does not mark it opened (review 2026-11-14 L31). The form posts at once. --}}
<div class="inner_container">
	<div class="container" style="padding-top: var(--db-space-5); padding-bottom: var(--db-space-5);">
		<div class="db-empty" style="max-width: 640px; margin: 0 auto;">
			<div class="db-empty-icon"><i class="bi bi-envelope-open"></i></div>
			<div class="db-empty-title" style="font-size: var(--db-text-xl);">Your invitation to Databook</div>
			<form method="POST" action="{{ route('invite.open.go', ['token' => $token]) }}" id="inviteOpen">
				@csrf
				<button type="submit" class="db-btn db-btn-primary">Create your account</button>
			</form>
		</div>
	</div>
</div>
<script>document.getElementById('inviteOpen').submit();</script>
@endsection
