@extends('layout')

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
{{-- The end of a follow link (App\Http\Controllers\Follow): confirmed, stopped, the
     unsubscribe button (a mail scanner opening the GET must not unsubscribe anyone), or expired. --}}
<div class="inner_container">
	<div class="container" style="padding-top: var(--db-space-4); padding-bottom: var(--db-space-6); max-width: 640px;">
		@if (!empty($confirmStart))
			<h1>Confirm your updates</h1>
			<p>One click and Databook will start emailing you the updates you asked for.</p>
			<form method="post" action="{{ $confirmStart }}">
				@csrf
				<button type="submit" class="db-btn db-btn-primary">Confirm my updates</button>
			</form>
		@elseif (!empty($confirmStop))
			{{-- Name what stops (2026-11-25): the follow's own name, or every follow of the address. --}}
			@if (!empty($stopAll))
				<h1>Stop every Databook update to this address?</h1>
				<p>Everything this address follows on Databook stops, and no more updates are sent to it.</p>
			@elseif (!empty($title))
				<h1>Stop following {{ $title }}?</h1>
				<p>You will get no more updates about {{ $title }}. Anything else you follow is not changed.</p>
			@else
				<h1>Stop these emails?</h1>
			@endif
			<form method="post" action="{{ $confirmStop }}">
				<button type="submit" class="db-btn db-btn-primary">Stop the emails</button>
			</form>
			@if (!empty($pageUrl))<p class="mt-3"><a href="{{ $pageUrl }}">Back to the page</a></p>@endif
		@elseif (!$ok)
			<h1>This link is not valid any more</h1>
			<p>It may have been used already, or it is more than 7 days old.
				@if (!empty($pageUrl))<a href="{{ $pageUrl }}">Follow again from the page</a>.@else You can follow again from the page you followed it on.@endif</p>
		@elseif ($stopped)
			<h1>Emails stopped</h1>
			<p>You will not get any more updates about {{ $title ?: 'this' }}.@if (!empty($pageUrl)) <a href="{{ $pageUrl }}">Back to the page</a>.@elseif ($code) <a href="{{ url('/t/' . $code) }}">Back to the title</a>.@endif</p>
		@else
			<h1>You are following {{ $title ?: 'this' }}</h1>
			{{-- What THEY chose and how they will hear (2026-11-25: it said "weekly digest" to a
			     Right-away follower). --}}
			@if (!empty($chosen))
				<p class="mb-1">You will hear when:</p>
				<ul>
					@foreach ($chosen as $c)<li>{{ $c }}</li>@endforeach
				</ul>
			@endif
			@if (!empty($how))<p><strong>How:</strong> {{ $how }}</p>@endif
			{{-- Every follower has an account (docs/FOLLOW-ACCOUNTS-PLAN.md): said only when one was made or found. --}}
			@if (!empty($account))
				<p>{{ $account }} <a href="{{ route('identity.signin', ['return' => '/my/following']) }}">Sign in to Databook</a></p>
			@endif
			<p>Every email has a link to stop them and a link to change what you hear, and neither needs you to sign in.</p>
			<p>
				@if (!empty($pageUrl))<a href="{{ $pageUrl }}">Back to the page</a>@elseif ($code)<a href="{{ url('/t/' . $code) }}">Back to the title</a>@endif
				@if (!empty($manageUrl)) · <a href="{{ $manageUrl }}">Change how often, or what you follow</a>@endif
			</p>
		@endif
	</div>
</div>
@endsection

@section('scripts')
	{{-- Analytics (FOLLOWING-PLAN §4): the last step of a follow, or of stopping one. --}}
	@if (empty($confirmStop) && empty($confirmStart) && $ok)
		<script>if (window.gtag) gtag('event', @json($stopped ? 'follow_stopped' : 'follow_confirmed'), {follow_kind: @json($kind ?? 'title')});</script>
	@endif
@endsection
