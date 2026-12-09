@extends('layout')

@section('menubar')
    @include('sub.menubar')
@endsection

@section('content')
{{-- /notifications/stop/{person}/{sig} (Notifications::stopForm): no sign-in, the link is signed. --}}
<div class="container py-5" style="max-width: 640px">
    @if ($stopped)
        <h1 class="h3">Emails stopped</h1>
        <p>You will get no more emails about what happened with your contributions. Notices still show on the projects,
            and you can turn emails back on, or choose a daily digest, on <a href="{{ route('my.notifications') }}">your Notifications page</a>.</p>
    @else
        <h1 class="h3">Stop these emails?</h1>
        <p>You will get no more emails about tasks made from your answers, or about those tasks being finished.
            Reminders of questions waiting on you, and title updates, have their own links.</p>
        <form method="post" action="{{ route('notifications.stop.post', ['person' => $person, 'sig' => $sig]) }}">
            <button type="submit" class="db-btn db-btn-primary">Stop these emails</button>
        </form>
    @endif
</div>
@endsection
