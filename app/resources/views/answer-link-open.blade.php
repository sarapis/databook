@extends('layout')

@section('head')
	<meta name="robots" content="noindex" />
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
{{-- /a/{token} (AnswerLink::show; docs/QUESTIONS-ANSWER-FLOW-PLAN.md §8.1): the GET mints nothing,
     so a mail scanner fetching the link signs no one in. The form posts at once. --}}
<div class="inner_container">
	<div class="container" style="padding-top: var(--db-space-5); padding-bottom: var(--db-space-5);">
		<div class="db-empty" style="max-width: 640px; margin: 0 auto;">
			<div class="db-empty-icon"><i class="bi bi-box-arrow-in-right"></i></div>
			<div class="db-empty-title" style="font-size: var(--db-text-xl);">Signing you in to answer</div>
			<form method="POST" action="{{ route('answer.link.go', ['token' => $token] + (!empty($toList) ? ['to' => 'questions'] : [])) }}" id="answerOpen">
				@csrf
				<button type="submit" class="db-btn db-btn-primary">{{ !empty($toList) ? 'Open your questions' : 'Open the question' }}</button>
			</form>
		</div>
	</div>
</div>
<script>document.getElementById('answerOpen').submit();</script>
@endsection
