@extends('layout')

@section('menubar')
    @include('sub.menubar', ['active' => 'about'])
@endsection

@section('content')
{{-- A failed or expired sign-in. The reason goes to the log, never to the page:
     it can name token details a visitor has no use for. --}}
<div class="inner_container">
    <div class="container" style="padding-top: var(--db-space-5); padding-bottom: var(--db-space-5); max-width: 560px;">
        <div class="db-card">
            <div class="db-annotate-state">
                <i class="bi bi-exclamation-circle"></i>
                {{ $message }}
                <div class="mt-3"><a class="db-btn db-btn-primary db-btn-sm" href="{{ route('identity.signin') }}">Sign in</a></div>
            </div>
        </div>
    </div>
</div>
@endsection
