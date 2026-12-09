@extends('layouts.workspace')
{{-- The tab names the page as the Workspace does (design review 2026-12-03, m3; TabTitle adds the site). --}}
@php $pagetitle = 'About Me'; @endphp

@section('content')
{{-- /my/about, About Me (docs/WORKSPACE-PLAN.md §6, owner 2026-12-01): the person's own details, all
     private. MyAbout passes Public credit (posted to identity.credit, moved here from /my/account), the
     saved place (App\Identity\YourPlace: a one-line summary, edited on Places, never here), a line on Work
     and What you know (App\Identity\AboutMe). Email and sign-in stay on Account. --}}
@php
    $topics = \App\Identity\AboutMe::TOPICS;
    $languages = \App\Identity\AboutMe::LANGUAGES;
    $chosenTopics = $about['topics'] ?? [];
    $chosenLanguages = $about['languages'] ?? [];
    $consent = (bool) ($about['refer_consent'] ?? false);
    $homeDistricts = [];
    if ($place) {
        foreach ([['cd', 'Community District'], ['cc', 'Council District'], ['sd', 'School District']] as [$k, $name])
            if (!empty($place[$k]))
                $homeDistricts[] = $k === 'cd' ? \App\Custom\DistrictName::name('cd', $place[$k]) : $name . ' ' . $place[$k];
    }
    $homeLine = $homeDistricts ? ' · ' . implode(' · ', $homeDistricts) : '';
    // Work, in one line from what the person ticked on Work (Board 3; design review 2026-12-03, M14), naming
    // the job, the wanted title and the company when MyAbout::workNames could read them (re-review
    // 2026-12-04, N13); a part it could not read keeps the plain wording.
    $wn = $workNames ?? [];
    $aAn = fn ($w) => (preg_match('/^[AEIOU]/i', $w) ? 'an ' : 'a ') . $w;
    // "at the Department of …", "at the Police Department"; a name that is already its own noun ("NYC
    // Health + Hospitals") takes no article.
    $atOrg = fn ($o) => ' at ' . (preg_match('/^(NYC|CUNY)\b/', $o) ? '' : 'the ') . $o;
    $workParts = [];
    if ($situation['staff'] ?? false) {
        if (!empty($wn['job_title']))
            $workParts[] = !empty($wn['job_org']) ? $wn['job_title'] . $atOrg($wn['job_org']) : 'Works for the City as ' . $aAn($wn['job_title']);
        else
            $workParts[] = !empty($situation['job']) ? 'Works for the City; your job is saved' : 'Works for the City';
    }
    if ($situation['prospective'] ?? false) {
        $n = count($situation['wanted_titles'] ?? []);
        $workParts[] = !empty($wn['wanted']) ? 'Wants to join as ' . $aAn($wn['wanted']) . ($n > 1 ? ' (+' . ($n - 1) . ' more)' : '')
            : 'Wants to join' . ($n ? ' (' . $n . ' ' . \Illuminate\Support\Str::plural('title', $n) . ')' : '');
    }
    if ($situation['vendor'] ?? false)
        $workParts[] = !empty($wn['vendor']) ? 'Does business as ' . $wn['vendor'] : 'Does business with the City';
@endphp
<x-db.workspace section="about-me" width="720px">
    {{-- Board 3 (design review 2026-12-03, M14): one form and one Save. my.about.save writes the display
         name, Public credit and What you know together; identity.credit stays for old links. --}}
    <h1 class="db-my-welcome">About Me</h1>
    <p class="db-my-muted">Only you see this page. Nothing on it is public unless the switch under Public credit is on.</p>
    @if (session('about_ok'))
        <x-db.alert tone="success" class="mt-3">{{ session('about_ok') }}</x-db.alert>
    @endif
    @if (session('about_error'))
        <x-db.alert tone="warning" class="mt-3">{{ session('about_error') }}</x-db.alert>
    @endif

    <form method="post" action="{{ route('my.about.save') }}" id="about-form">
    @csrf
    <div class="db-my-card mt-3">
        <h2 class="db-my-card-title">Your name</h2>
        <label class="form-label mt-1" for="display-name">Display name</label>
        <input class="form-control" id="display-name" name="display_name" maxlength="80" required autocomplete="name"
               value="{{ old('display_name', $me['name']) }}" aria-describedby="display-name-hint">
        <p class="db-my-muted mb-0" id="display-name-hint">The name shown when Public credit is on. It starts as the name your sign-in gave us; changing it here changes it everywhere on Databook.</p>
    </div>

    {{-- Public credit (decision 10; on by default for accounts made since 2026-11-16): it names them on
         the work they contributed and on the leaderboard. --}}
    <div class="db-my-card mt-3" id="public-credit">
        <h2 class="db-my-card-title">Public credit</h2>
        <div class="form-check form-switch mt-1">
            <input class="form-check-input" type="checkbox" role="switch" name="public" value="1" id="public-credit-switch" @checked($publicCredit)>
            <label class="form-check-label" for="public-credit-switch">Show my display name on what I contribute</label>
        </div>
        <p class="db-my-muted mb-0">Answers, notes and corrections that reviewers publish. While it&rsquo;s off, your work is credited to
            &ldquo;a Databook User&rdquo; and you are left off the leaderboard.</p>
    </div>

    @if ($hidden)
        <div class="db-my-card mt-3"><p class="mb-0 db-my-muted"><i class="bi bi-eye-slash" aria-hidden="true"></i>
            Where you live and work, and What you know, are not shown while you view as someone: they are private to the person.</p></div>
    @else
        {{-- Where you live and work: one line each, edited on their own tabs. --}}
        <div class="db-my-card mt-3" id="home">
            <h2 class="db-my-card-title">Where you live and work</h2>
            <div class="db-my-list mt-1">
                <div class="db-my-row"><div class="db-my-row-main"><span class="db-my-row-title">Home</span>
                    @if ($place)
                        <span><i class="bi bi-house" aria-hidden="true"></i> <strong>{{ $place['label'] }}</strong><span class="db-my-muted">{{ $homeLine }}</span>@if ($otherPlaces) <span class="db-my-muted">and {{ $otherPlaces }} other {{ \Illuminate\Support\Str::plural('place', $otherPlaces) }}</span>@endif</span>
                    @else
                        <span class="db-my-muted">No address saved.</span>
                    @endif
                    </div><a href="{{ route('my.places') }}">{{ $place ? 'Edit on Places' : 'Add your home under Places' }}</a></div>
                <div class="db-my-row"><div class="db-my-row-main"><span class="db-my-row-title">Work</span>
                    <span class="{{ $workParts ? '' : 'db-my-muted' }}">{{ $workParts ? implode(' · ', $workParts) : 'Nothing added.' }}</span>
                    </div><a href="{{ route('my.work') }}">{{ $workParts ? 'Edit on Work' : 'Add it on Work' }}</a></div>
            </div>
        </div>

        {{-- What you know: a free choice from two short lists, kept privately (App\Identity\AboutMe). The
             consent switch comes first (Board 3, m12) and is OFF until the person turns it on. --}}
        <div class="db-my-card mt-3" id="what-you-know">
            <input type="hidden" name="about_present" value="1">
            <h2 class="db-my-card-title">What you know</h2>
            <div class="form-check form-switch mb-1 mt-1">
                <input class="form-check-input" type="checkbox" role="switch" name="refer_consent" value="1" id="refer-consent" @checked($consent)>
                <label class="form-check-label" for="refer-consent">Send me questions I could help answer</label>
            </div>
            <p class="db-my-muted mb-3">Based on the topics and languages below, and your work if you&rsquo;ve added it. Off until you turn it on.
                Questions arrive in <a href="{{ route('my.tasks') }}">Tasks</a>; you can ignore any of them.</p>
            <fieldset class="mb-3">
                <legend class="fs-6 fw-semibold">Topics</legend>
                <div class="row row-cols-1 row-cols-sm-2">
                    @foreach ($topics as $tKey => $tLabel)
                        <div class="col form-check ps-5">
                            <input class="form-check-input" type="checkbox" name="topics[]" value="{{ $tKey }}" id="topic-{{ $tKey }}" @checked(in_array($tKey, $chosenTopics, true))>
                            <label class="form-check-label" for="topic-{{ $tKey }}">{{ $tLabel }}</label>
                        </div>
                    @endforeach
                </div>
            </fieldset>
            <fieldset class="mb-0">
                <legend class="fs-6 fw-semibold">Languages</legend>
                <div class="row row-cols-2 row-cols-sm-3">
                    @foreach ($languages as $lKey => $lLabel)
                        <div class="col form-check ps-5">
                            <input class="form-check-input" type="checkbox" name="languages[]" value="{{ $lKey }}" id="language-{{ $lKey }}" @checked(in_array($lKey, $chosenLanguages, true))>
                            <label class="form-check-label" for="language-{{ $lKey }}">{{ $lLabel }}</label>
                        </div>
                    @endforeach
                </div>
            </fieldset>
        </div>
    @endif
    <div class="d-flex gap-2 align-items-center mt-3">
        <button type="submit" class="db-btn db-btn-primary">Save</button>
        <a href="{{ route('my.about') }}" class="db-btn db-btn-outline">Cancel</a>
    </div>
    </form>
    {{-- What Account actually holds (M14: it has no download or delete; the page no longer says so). --}}
    <p class="db-my-muted mt-3 mb-0">Your email and how you sign in are in <a href="{{ route('identity.account') }}">Account settings</a>.</p>
</x-db.workspace>
@endsection
