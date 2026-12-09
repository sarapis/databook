@extends('layout')
{{-- /workspace (App\Http\Controllers\WorkspaceLanding): the Databook Workspace for someone
     not signed in. ⚠ Each promise here is true today (see the controller); a feature that
     needs approval says so. Every value from the api renders escaped. --}}
@section('head')
    <meta name="description" content="Databook Workspace: do real research on how New York City government works, from its own records. Free to join." />
@endsection

@section('menubar')
    @include('sub.menubar')
@endsection

@section('content')
<div class="inner_container">
<div class="container wsl">
    <section class="wsl-hero">
        <div class="db-eyebrow">Databook Workspace</div>
        <h1 class="wsl-title">Do real research on how New York City works.</h1>
        <p class="db-page-lead wsl-lead">The City publishes its contracts, its spending and its agencies' records. Databook Workspace is where people
            look closely at them, ask what they show, and turn what they find into work everyone can use. It's free.</p>
        @if ($identity)
        <div class="wsl-cta">
            <a class="db-btn db-btn-primary db-btn-lg" href="{{ $signupUrl }}">Create your account</a>
            <a class="db-btn db-btn-outline db-btn-lg" href="{{ route('identity.signin', ['return' => '/my/projects']) }}">Sign in</a>
        </div>
        <p class="wsl-fine">No password: you confirm your email with a link, or sign in with Google.</p>
        @endif
    </section>

    <section class="wsl-section">
        <h2 class="wsl-h2">What you can do</h2>
        <div class="row">
            @foreach ([
                ['calendar-check', 'Review contracts before they renew', "Technology contracts the City is about to renew, with what each has cost and what it was for. Research one, judge whether it's still worth the money, and once three people have reviewed it, a public summary shows where they agree."],
                ['chat-dots', 'Ask questions of the City\'s data', 'Ask Databook answers from the records Databook holds and names the City files behind every figure, so you can check it.'],
                ['plug', 'Bring your own AI', 'Connect Claude or another assistant to Databook and work with the data in your own tools, as yourself.'],
                ['award', 'Get credit for your work', "What you contribute is kept with your account, and it's credited to you by name on the site if you choose."],
            ] as [$icon, $title, $body])
                <div class="col-md-6 mb-3">
                    <div class="db-card h-100 wsl-card">
                        <div class="wsl-icon"><i class="bi bi-{{ $icon }}" aria-hidden="true"></i></div>
                        <div class="db-card-title">{{ $title }}</div>
                        <p class="mb-0 ps-muted">{{ $body }}</p>
                    </div>
                </div>
            @endforeach
        </div>
    </section>

    <section class="wsl-section">
        <h2 class="wsl-h2">Projects</h2>
        <p class="ps-muted">Each project has its own site: what it made, its documents, the questions it's asking and what it decided. Anyone can read them.</p>
        @if ($projects === null)
            <x-db.alert tone="warning" icon="exclamation-triangle">The projects could not be loaded just now. Please try again shortly.</x-db.alert>
        @elseif (!$projects)
            <x-db.empty>No project has published a site yet.</x-db.empty>
        @else
            <div class="row">
                @foreach ($projects as $p)
                    <div class="col-md-6 col-lg-4 mb-3">
                        <x-db.card hoverable :href="route('project-site', ['project' => $p['project']])" class="h-100">
                            <div class="db-card-title">{{ $p['name'] }}</div>
                            @if (!empty($p['tagline']))<p class="mb-0 ps-muted">{{ $p['tagline'] }}</p>@endif
                        </x-db.card>
                    </div>
                @endforeach
            </div>
        @endif
    </section>

    <section class="wsl-section">
        <h2 class="wsl-h2">How it works</h2>
        <ol class="wsl-steps">
            <li><strong>Create your account.</strong> Your name and email, confirmed with a link. Nothing to install.</li>
            <li><strong>Start right away.</strong> Answer a project's open questions and comment on its documents. What you write shows at once.</li>
            <li><strong>Get approved for more.</strong> A project's reviewers open its research tasks, Ask Databook and your own AI key to you.</li>
        </ol>
    </section>

    @if ($identity)
    <section class="wsl-section wsl-join" id="join">
        <div class="row g-3">
            <div class="col-md-6">
                <div class="db-card h-100 wsl-card">
                    <div class="db-card-title">New here?</div>
                    <p class="ps-muted">It takes a minute, and you can start on a project the same day.</p>
                    <a class="db-btn db-btn-primary" href="{{ $signupUrl }}">Create your account</a>
                </div>
            </div>
            <div class="col-md-6">
                <div class="db-card h-100 wsl-card">
                    <div class="db-card-title">Already have an account?</div>
                    <p class="ps-muted">Sign in and go straight to your projects.</p>
                    <a class="db-btn db-btn-outline" href="{{ route('identity.signin', ['return' => '/my/projects']) }}">Sign in</a>
                </div>
            </div>
        </div>
    </section>
    @endif
</div>
</div>
@endsection
