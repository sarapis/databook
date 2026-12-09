@extends('layouts.workspace')

@section('content')
{{-- /connect/authorize refused before anything was shared (decision 47). --}}
<x-db.workspace section="ai-tools" width="640px">
    <h1 class="h3">This connection was refused</h1>
    <x-db.alert tone="warning">{{ $why }}</x-db.alert>
    <p><a href="{{ route('my.ai-tools') }}">How to connect your own AI tool</a></p>
</x-db.workspace>
@endsection
