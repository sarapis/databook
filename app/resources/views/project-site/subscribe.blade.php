@extends('project-site.layout')
@section('ps-content')
{{-- The Tools column's "Keep me updated" (docs/PROJECT-UPDATES-PLAN.md §6), as its own page. --}}
<h1>Follow this project</h1>
@include('project-site._keep-updated', ['slug' => $site['slug'], 'name' => $site['name']])
@endsection
