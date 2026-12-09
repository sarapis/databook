@extends('layout')

@section('menubar')
    @include('sub.menubar')
@endsection

@section('content')
{{-- Ask Databook, signed out (owner, 2026-10-05): the squirrel's link explains
     what the chat is before it sends anyone to sign in, and signing in comes
     back here. Signed in, the chat is a page of the Workspace (ask/show). --}}
<div class="inner_container">
<div class="container db-ask-page">
    <header class="db-ask-head">
        <img src="{{ asset('img/ask-squirrel-128.png') }}" alt="" width="64" height="64" class="db-ask-squirrel">
        <div>
            <h1 class="h3">Ask Databook</h1>
            <p class="db-ask-lede">{{ \App\Http\Controllers\Ask::lede() }}</p>
        </div>
    </header>
    @include('sub.analysis-tag')
    <div class="db-ask-notice">
        <p><strong>Sign in to ask.</strong> Ask Databook is for signed-in readers: each person can ask
            {{ $daily }} questions a day, and your questions and answers stay private to you unless you publish one.
            Questions are answered by an AI model (DeepSeek V4 Flash, reached through OpenRouter).</p>
        <a class="btn btn-primary" href="{{ $signInHref }}">Sign in to ask</a>
    </div>
</div>
</div>
@endsection
