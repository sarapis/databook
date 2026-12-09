@extends('layout')

@section('head')
    <meta name="robots" content="noindex" />
@endsection

@section('menubar')
    @include('sub.menubar')
@endsection

@section('content')
{{-- Where signing out ends: Authentik's databook-sign-out flow redirects here
     after ending the IdP session (databook-branding.yaml). --}}
<div class="inner_container">
    <div class="container" style="padding-top: var(--db-space-5); padding-bottom: var(--db-space-5);">
        <div class="db-empty" style="max-width: 560px; margin: 0 auto;">
            <div class="db-empty-icon"><i class="bi bi-box-arrow-right"></i></div>
            <div class="db-empty-title" style="font-size: var(--db-text-xl);">You're signed out</div>
            <p class="db-empty-text" style="max-width: 46ch; margin: 0 auto var(--db-space-3);">
                You're signed out of every Databook site on this browser.
            </p>
            <div class="d-flex flex-wrap justify-content-center gap-2">
                <a href="{{ route('identity.signin') }}" class="db-btn db-btn-primary">Sign in again</a>
                <a href="{{ route('root') }}" class="db-btn db-btn-outline"><i class="bi bi-house-door me-1"></i>Go home</a>
            </div>
        </div>
    </div>
</div>
@endsection
