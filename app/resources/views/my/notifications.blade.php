@extends('layouts.workspace')

@section('content')
{{-- /my/notifications (App\Http\Controllers\Notifications; docs/CONTRIBUTION-LOOP-PLAN.md §5.5):
     every email Databook sends this person, each with its switch. The api holds the choices
     (routers/person_notices.py) and checks every save. "Default" means the wider choice
     applies: a project follows the kinds above it, a kind follows "Everything", and
     "Everything" follows Databook's default, a daily digest. --}}
@php
    $s = $settings ?? null;
    $deliveries = $s['deliveries'] ?? [];
    $defaultLabel = collect($deliveries)->firstWhere('delivery', $s['default'] ?? 'digest')['label'] ?? 'Daily digest';
@endphp
<x-db.workspace section="notifications" width="720px">
    <div class="db-eyebrow">Your account</div>
    {{-- Named as the account menu names it (design review 2026-12-03 m2). --}}
    <h1 class="mb-1">Notification settings</h1>
    <p class="db-page-lead">The emails Databook sends you about your contributions, your projects and its newsletter. What you follow is on <a href="{{ route('my.following') }}">Following</a>.</p>
    @if (session('notifications_ok'))
        <x-db.alert tone="success" class="mt-3">{{ session('notifications_ok') }}</x-db.alert>
    @endif
    @if (session('notifications_error'))
        <x-db.alert tone="danger" class="mt-3">{{ session('notifications_error') }}</x-db.alert>
    @endif

    @if ($s === null)
        <x-db.alert tone="warning" class="mt-3">Your choices could not be loaded just now. Please try again shortly.</x-db.alert>
    @else
        {{-- Resend reported this address undeliverable or marked our mail as spam: no email
             goes out whatever the choices below say (siterecommend.stops; review 2026-11-22 C10). --}}
        @if (in_array($s['address_stopped'] ?? null, ['bounce', 'complaint'], true))
            <x-db.alert tone="warning" class="mt-3" data-testid="address-stopped">
                We have stopped emailing your address:
                {{ ($s['address_stopped'] ?? '') === 'complaint' ? 'an email from us to it was marked as spam.' : 'emails to it were returned as undeliverable.' }}
                Nothing below is sent while this lasts. If that was a mistake, tell us with "How can we improve this page?" below.
            </x-db.alert>
        @endif
        <form method="post" action="{{ route('my.notifications.save') }}" class="db-card db-card-body mt-4">
            @csrf
            <div class="db-card-title">What happened with your contributions</div>
            <p class="text-muted small">When a task is made from your answer on a project, and when that task is finished.</p>
            <div class="row g-2 mx-0 align-items-center">
                <div class="col-sm-6"><label class="form-label mb-0" for="n-everything"><strong>Everything</strong></label></div>
                <div class="col-sm-6">
                    <select class="form-select form-select-sm" id="n-everything" name="everything">
                        <option value="default" @selected(($s['everything'] ?? null) === null)>Default ({{ $defaultLabel }})</option>
                        @foreach ($deliveries as $d)
                            <option value="{{ $d['delivery'] }}" @selected(($s['everything'] ?? null) === $d['delivery'])>{{ $d['label'] }}</option>
                        @endforeach
                    </select>
                </div>
                @foreach ($s['kinds'] ?? [] as $k)
                    @php $chosen = $s['kind_choices'][$k['kind']] ?? null; @endphp
                    <div class="col-sm-6"><label class="form-label mb-0 small" for="n-kind-{{ $k['kind'] }}">{{ $k['label'] }}</label></div>
                    <div class="col-sm-6">
                        <select class="form-select form-select-sm" id="n-kind-{{ $k['kind'] }}" name="kind[{{ $k['kind'] }}]">
                            <option value="default" @selected($chosen === null)>As for everything</option>
                            @foreach ($deliveries as $d)
                                <option value="{{ $d['delivery'] }}" @selected($chosen === $d['delivery'])>{{ $d['label'] }}</option>
                            @endforeach
                        </select>
                    </div>
                @endforeach
            </div>
            @if (!empty($s['projects']))
                <div class="db-card-title mt-4">By project</div>
                <p class="text-muted small">A project's own choice wins over the ones above.</p>
                <div class="row g-2 mx-0 align-items-center">
                    @foreach ($s['projects'] as $p)
                        <div class="col-sm-6"><label class="form-label mb-0 small" for="n-project-{{ $p['project'] }}"><a href="{{ route('project-site', ['project' => $p['project']]) }}">{{ $p['name'] }}</a></label></div>
                        <div class="col-sm-6">
                            <select class="form-select form-select-sm" id="n-project-{{ $p['project'] }}" name="project[{{ $p['project'] }}]">
                                <option value="default" @selected(($p['choice'] ?? null) === null)>As above</option>
                                @foreach ($deliveries as $d)
                                    <option value="{{ $d['delivery'] }}" @selected(($p['choice'] ?? null) === $d['delivery'])>{{ $d['label'] }}</option>
                                @endforeach
                            </select>
                        </div>
                    @endforeach
                </div>
            @endif
            <p class="text-muted small mt-3 mb-2">A daily digest is one email a day at most, and only when something happened.</p>
            <button type="submit" class="db-btn db-btn-primary db-btn-sm">Save</button>
        </form>

        <div class="db-card db-card-body mt-4">
            <div class="db-card-title">Questions waiting on you</div>
            {{-- Re-review N14: "No project asks you questions by email" read as "no questions" beside Tasks' three. Where
                 they go comes first; the reminders are the only email about them. --}}
            <p class="small mb-2">Questions referred to you arrive in <a href="{{ route('my.tasks', ['show' => 'referred']) }}">Tasks</a>.</p>
            @forelse ($s['reminders'] ?? [] as $r)
                <form method="post" action="{{ route('my.notifications.reminders') }}" class="d-flex flex-wrap gap-2 align-items-center mb-2">
                    @csrf
                    <input type="hidden" name="project" value="{{ $r['project'] }}">
                    <input type="hidden" name="stopped" value="{{ $r['stopped'] ? '0' : '1' }}">
                    <span><a href="{{ route('project-site.questions', ['project' => $r['project']]) }}">{{ $r['name'] }}</a>:
                        {{ $r['stopped'] ? 'off' : 'a reminder when a question is waiting on you, weekly at most' }}</span>
                    <button type="submit" class="db-btn db-btn-ghost db-btn-sm ms-auto">{{ $r['stopped'] ? 'Turn on' : 'Turn off' }}</button>
                </form>
            @empty
                <p class="text-muted small mb-0">No project emails you reminders about them.</p>
            @endforelse
        </div>

        @include('partials.email-lists')
    @endif

    {{-- What you follow is Following's alone (Board 7's footnote; design review 2026-12-03 M9): every follow, In my
         email or Feed only, and the one email's Daily / Weekly / Off are set there, once. --}}
    <div class="db-card db-card-body mt-4" id="following">
        <div class="db-card-title">What you follow</div>
        <p class="mb-0">Your follows, and the email about them, are on <a href="{{ route('my.following') }}">Following</a>.</p>
    </div>
</x-db.workspace>
@endsection
