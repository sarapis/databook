@extends('layout')
{{-- Viewing a PRIVATE site as the public (D1): the public is told the site is not found. --}}
@section('menubar')
    @include('sub.menubar', ['active' => 'projects'])
@endsection

@section('content')
<div class="container py-5">
    <h1 class="h3">Viewing as the public</h1>
    <p>This site is private, so the public sees a "not found" page here.</p>
    <form method="post" action="{{ route('project-site.view-as', ['project' => $project]) }}">
        @csrf
        <input type="hidden" name="as" value="manager">
        <button type="submit" class="db-btn db-btn-primary db-btn-sm">Back to your own view</button>
    </form>
</div>
@endsection
