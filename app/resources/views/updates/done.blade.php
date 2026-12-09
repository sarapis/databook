@extends('layout')

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
{{-- The pages an update email's links open (App\Http\Controllers\ProjectUpdates): confirm,
     confirmed, expired, stop, stopped. A link's GET only shows a button, so a mail scanner
     that opens it changes nothing. --}}
<div class="container py-5" style="max-width: 640px">
    @if ($state === 'confirm')
        <h1 class="h3">Confirm your email</h1>
        <p>One click and you're subscribed.</p>
        <form method="post" action="{{ $action }}">@csrf<button type="submit" class="db-btn db-btn-primary">Confirm</button></form>
    @elseif ($state === 'confirmed')
        <h1 class="h3">You're subscribed</h1>
        <p>{{ $project ? 'You will get this project\'s updates by email.' : 'You will get Databook\'s occasional newsletter.' }}</p>
        <a href="{{ $site }}" class="db-btn db-btn-primary">{{ $project ? 'Back to the project' : 'Back to Databook' }}</a>
    @elseif ($state === 'expired')
        <h1 class="h3">This link has expired</h1>
        <p>Sign up again from the project's site, and use the new email's link within 7 days.</p>
    @elseif ($state === 'stop')
        <h1 class="h3">Stop these emails</h1>
        <p>You will no longer get {{ $list }}. Nothing else changes.</p>
        <form method="post" action="{{ $action }}">@csrf<button type="submit" class="db-btn db-btn-primary">Stop {{ $list }}</button></form>
    @else
        <h1 class="h3">Emails stopped</h1>
        <p>You will no longer get {{ $list }}. Your other Databook emails, if any, are in your <a href="{{ route('my.notifications') }}#lists">email settings</a>.</p>
    @endif
</div>
@endsection
