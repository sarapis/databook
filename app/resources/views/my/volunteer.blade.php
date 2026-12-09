@extends('layouts.workspace')

@section('content')
{{-- /my/volunteer — apply to volunteer (owner, 2026-10-07): first and last name, why,
     and the contributor release (App\Identity\VolunteerRelease, one owner of its words).
     Everything the person typed renders escaped. --}}
@php
    // Flashed by VolunteerApply::store as plain arrays (the session is JSON).
    $err = is_array(session('volunteer_errors')) ? session('volunteer_errors') : [];
    $old = is_array(session('volunteer_old')) ? session('volunteer_old') : [];
    $val = fn ($k) => $old[$k] ?? ($application->{$k} ?? '');
@endphp
<x-db.workspace section="account" width="760px">
    <h1>Volunteer to review contracts</h1>
    <p class="db-page-lead">
        Volunteers research the City's technology contracts that are ending or up for renewal, and say whether each
        should be renewed, is good value for money, and has an open-source or better alternative. An admin reads each
        application and turns on volunteer access.
    </p>

    @if (session('volunteer_ok'))
        <x-db.alert tone="success" class="mb-3">{{ session('volunteer_ok') }}</x-db.alert>
    @endif

    {{-- Someone who already has access is not asked to apply again (design review 2026-12-03, M20). --}}
    @if ($isVolunteer)
        <x-db.alert tone="success" class="mb-3">You can already review contracts.
            <a href="{{ route('review.opportunities') }}">Go to Opportunities</a>, or see what is waiting on you in
            <a href="{{ route('my.tasks') }}">Tasks</a>.</x-db.alert>
    @else
    @if ($application)
        <x-db.alert tone="info" class="mb-3">Your application from {{ \App\Custom\DateText::date((string) $application->updated_at) }}
            is waiting for an admin. You can update it below.</x-db.alert>
    @endif

    @if ($err)
        <x-db.alert tone="danger" class="mb-3">Please fix what is marked below.</x-db.alert>
    @endif

    <form method="post" action="{{ route('my.volunteer.store') }}" class="db-card"><div class="db-card-body">
        @csrf
        <input type="hidden" name="return" value="{{ $return }}">
        <input type="hidden" name="release_version" value="{{ $releaseVersion }}">

        <div class="row g-3">
            <div class="col-sm-6">
                <label for="first_name" class="form-label">First name</label>
                <input id="first_name" name="first_name" class="form-control" required maxlength="100" autocomplete="given-name"
                       value="{{ $val('first_name') }}"
                       @if (isset($err['first_name'])) aria-invalid="true" aria-describedby="first_name_err" @endif>
                @if (isset($err['first_name'])) <div id="first_name_err" class="text-danger small">{{ $err['first_name'] }}</div> @endif
            </div>
            <div class="col-sm-6">
                <label for="last_name" class="form-label">Last name</label>
                <input id="last_name" name="last_name" class="form-control" required maxlength="100" autocomplete="family-name"
                       value="{{ $val('last_name') }}"
                       @if (isset($err['last_name'])) aria-invalid="true" aria-describedby="last_name_err" @endif>
                @if (isset($err['last_name'])) <div id="last_name_err" class="text-danger small">{{ $err['last_name'] }}</div> @endif
            </div>
            <div class="col-12">
                <label for="reason" class="form-label">Why do you want to volunteer?</label>
                <textarea id="reason" name="reason" class="form-control" rows="4" required minlength="20" maxlength="2000"
                          @if (isset($err['reason'])) aria-invalid="true" aria-describedby="reason_err" @endif>{{ $val('reason') }}</textarea>
                <div class="form-text">For example: what you know about technology, procurement or a City agency, and what you hope to find.</div>
                @if (isset($err['reason'])) <div id="reason_err" class="text-danger small">{{ $err['reason'] }}</div> @endif
            </div>
        </div>

        <fieldset class="mt-4">
            <legend class="h6">Contributor release</legend>
            <div class="border rounded p-3 small" style="background: var(--db-gray-050);">
                @foreach ($release as $para)
                    <p class="{{ $loop->last ? 'mb-0' : 'mb-2' }}">{{ $para }}</p>
                @endforeach
                <p class="mt-2 mb-0 text-muted">The full terms: <a href="{{ url('/about/terms') }}">user terms</a> &middot;
                    <a href="https://creativecommons.org/licenses/by/4.0/legalcode" rel="noopener">CC BY 4.0</a>. Version {{ $releaseVersion }}.</p>
            </div>
            <label class="d-flex gap-2 mt-2 align-items-start">
                <input type="checkbox" name="release" value="accept" required style="margin-top: 4px;"
                       @if (isset($err['release'])) aria-invalid="true" aria-describedby="release_err" @endif>
                <span>I agree to the contributor release above.</span>
            </label>
            @if (isset($err['release'])) <div id="release_err" class="text-danger small">{{ $err['release'] }}</div> @endif
        </fieldset>

        <p class="small text-muted mt-3 mb-2">Your name and answers are seen only by Databook's admins. Your contributions are
            credited to "a Databook User" unless you choose your name in <a href="{{ route('identity.account') }}">your account</a>.
            <a href="{{ url('/about/privacy') }}">Privacy</a></p>
        <button type="submit" class="db-btn db-btn-primary">{{ $application ? 'Update my application' : 'Apply to volunteer' }}</button>
    </div></form>
    @endif
</x-db.workspace>
@endsection
