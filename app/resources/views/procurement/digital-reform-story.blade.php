@extends('layout')

{{-- The Digital Services story (owner, 2026-10-12): the storyboard that opened Home,
     on a page of its own and listed in the site's top menu. ProcurementController::
     digitalReformStory hands it the SAME view data as Home, so its figures and Home's
     bands cannot disagree. --}}

@section('menubar')
@include('sub.menubar')
@endsection

@section('content')
<h1 class="visually-hidden">The story</h1>
@include('project-site._citing')
@include('procurement.partials.digital-services-storyboard')
<script src="{{ asset('js/digital-services-storyboard.js') }}?v={{ filemtime(public_path('js/digital-services-storyboard.js')) }}"></script>
@endsection
