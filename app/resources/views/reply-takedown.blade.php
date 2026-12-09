@extends('layout')

@section('menubar')
    @include('sub.menubar')
@endsection

@section('content')
{{-- /reply/takedown/{token} (ReplyTakedown; QUESTIONS-ANSWER-FLOW-PLAN §10.1): no sign-in; the GET only asks. --}}
<div class="container py-5" style="max-width: 640px">
    @if ($done)
        <h1 class="h3">Your answer is down</h1>
        <p>It no longer shows on the project. Thanks for writing.</p>
    @else
        <h1 class="h3">Take your answer down?</h1>
        <p>The answer you sent by email will no longer show on the project.</p>
        <form method="post" action="{{ route('reply.takedown.go', ['token' => $token]) }}">@csrf
            <button type="submit" class="db-btn db-btn-primary">Take it down</button></form>
    @endif
</div>
@endsection
