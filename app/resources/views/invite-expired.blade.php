@extends('layout')

@section('head')
	<meta name="robots" content="noindex" />
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
{{-- /invite/{token} for a link that is unknown or withdrawn (InviteLink). Sign-up is open
     to anyone, so the page still offers it. --}}
<div class="inner_container">
	<div class="container" style="padding-top: var(--db-space-5); padding-bottom: var(--db-space-5);">
		<div class="db-empty" style="max-width: 640px; margin: 0 auto;">
			<div class="db-empty-icon"><i class="bi bi-envelope-x"></i></div>
			<div class="db-empty-title" style="font-size: var(--db-text-xl);">This invitation link no longer works</div>
			<p class="db-empty-text" style="max-width: 46ch; margin: 0 auto var(--db-space-3);">
				It may have been sent again with a new link, or withdrawn. You can still create a
				Databook account: sign-up is open to anyone.
			</p>
			<x-db.button :href="$signupUrl">Create your account</x-db.button>
		</div>
	</div>
</div>
@endsection
