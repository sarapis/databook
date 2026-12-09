@extends('layout')

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
{{-- /a/{token} that no longer signs anyone in (expired after 14 days, replaced, declined or revoked):
     mockup 12 of docs/QUESTIONS-ANSWER-FLOW-PLAN.md §8. --}}
<div class="container py-5" style="max-width: 640px">
    <h1 class="h3">This link has expired</h1>
    <p>A sign-in link in a suggestion email works for 14 days. <a href="{{ route('identity.signin') }}">Sign in</a>
        and the question is still there to answer.</p>
</div>
@endsection
