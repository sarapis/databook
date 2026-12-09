@extends('layout')

@section('menubar')
	@include('sub.menubar', ['active' => 'about'])
@endsection

@section('content')
{{-- The privacy note and user terms, rendered from resources/legal/*.md by
     App\Http\Controllers\Legal (which also decides whether they may be served). --}}
<div class="inner_container">
	<div class="container db-prose" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5); max-width: 760px;">
		<x-db.eyebrow>About</x-db.eyebrow>
		{!! $html !!}
	</div>
</div>
@endsection
