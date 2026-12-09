@extends('layouts.shared')
{{-- Every miss on a shared or preview link (stopped, taken down, expired, revoked, unknown):
     ONE plain page, so a link's existence is never told. $unavailable: the api could not answer. --}}
@section('content')
<article class="db-shared-artifact">
    @if ($unavailable ?? false)
        <h1>This page can't be shown right now</h1>
        <p>Try again in a few minutes.</p>
    @else
        <h1>This page isn't here</h1>
        <p>The link may have expired or been stopped, the page may have been taken down, or the link may be mistyped.
           If it was shared with a project's members, sign in with the address the project knows you by.</p>
    @endif
</article>
@endsection
