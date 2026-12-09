@extends('layout')

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
{{-- A weekly postings summary's one-click link (Follow::postingsForm, J-migrate): name the change, one
     button, then say what changed. Nothing changes on the GET (mail scanners open every link). --}}
<div class="inner_container">
	<div class="container" style="padding-top: var(--db-space-4); padding-bottom: var(--db-space-6); max-width: 640px;">
		@if (!$ok)
			<h1>This link is not valid any more</h1>
			<p>The follow may have stopped. You can change what you follow from any Databook email, or under Following when you sign in.</p>
		@elseif (!$applied)
			@if ($action === 'stop')
				<h1>Stop job postings in {{ $title }}?</h1>
				<p>You will get no more job postings for {{ $title }}. Its exams, lists and certifications still come, if you chose them.</p>
			@else
				<h1>Get job postings in {{ $title }} daily?</h1>
				<p>Each new posting will be in your Databook email, and your email becomes daily: one a day at most, and none on a day with nothing new.</p>
			@endif
			<form method="post" action="{{ $post }}">
				@csrf
				<button type="submit" class="db-btn db-btn-primary">{{ $action === 'stop' ? 'Stop job postings' : 'Get them daily' }}</button>
			</form>
		@elseif ($action === 'stop')
			<h1>Job postings stopped</h1>
			<p>You will get no more job postings for {{ $title }}. Anything else you follow is not changed.</p>
		@else
			<h1>Job postings, daily</h1>
			<p>Each new posting in {{ $title }} will be in your daily Databook email. The City publishes postings once a week, on Tuesdays.</p>
		@endif
		@if ($ok)
			<p class="mt-3">@if (!empty($pageUrl))<a href="{{ $pageUrl }}">Back to the title</a>@endif
				@if (!empty($manageUrl)) · <a href="{{ $manageUrl }}">Change what you follow</a>@endif</p>
		@endif
	</div>
</div>
@endsection
