@extends('layout')

@section('menubar')
    @include('sub.menubar')
@endsection

@section('content')
{{-- /sites/{project}/reminders/stop (decision 48; SiteReminderStop): no sign-in, the link is signed. --}}
<div class="container py-5" style="max-width: 640px">
    @if ($stopped)
        <h1 class="h3">Emails stopped</h1>
        <p>{{ $email }} will get no more emails about the project <a href="{{ route('project-site', ['project' => $project]) }}">{{ $project }}</a>:
            no reminders, and no invitations to answer.</p>
    @else
        <h1 class="h3">Stop emails about this project?</h1>
        <p>{{ $email }} will get no more emails about the project <a href="{{ route('project-site', ['project' => $project]) }}">{{ $project }}</a>.
            Its questions stay on the site.</p>
        <form method="post" action="{{ route('project-site.reminders.stop.post', ['project' => $project]) }}">
            <input type="hidden" name="e" value="{{ $email }}">
            <input type="hidden" name="s" value="{{ $sig }}">
            <button type="submit" class="db-btn db-btn-primary">Stop these emails</button>
        </form>
    @endif
</div>
@endsection
