@extends('layouts.shared')
{{-- A link that needs a signed-in viewer (review 2026-11-22 U9): one line saying why, before the
     identity provider, instead of a silent redirect. $signin: the sign-in URL, or null while an
     admin views as someone (Databook cannot open the link as that person). $members: a
     project-members preview. --}}
@section('content')
<article class="db-shared-artifact">
    <h1>Sign in to see this page</h1>
    @if ($members ?? false)
        <p>This preview is for members of the project. Sign in with the address the project knows you by.</p>
    @else
        <p>The person who shared this link chose to show it only to people signed in to Databook.</p>
    @endif
    @if ($signin)
        <p><a class="db-btn db-btn-primary" href="{{ $signin }}">Sign in to Databook</a></p>
    @else
        <p>You are viewing Databook as someone else, so this link cannot be opened as them here.</p>
    @endif
</article>
@endsection
