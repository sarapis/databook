@extends('layouts.workspace')

{{-- One "the API refused or was unreachable" page for every workspace section.

     ⚠ It used to live under admin/orgs and say "The register could not be read"
     — and /review borrowed it, so a review-queue failure told the reviewer the
     ORG REGISTER was broken and sent them back to it. Each caller now names its
     own section, surface and way back. --}}
@section('content')
<x-db.workspace :section="$section ?? ''">

        @php
            // ⚠ Precomputed, per the Blade directive-glued-to-a-word-char trap.
            $isAuth = in_array((int)$status, [401, 403], true);
            // The api refused this PERSON (identity on), not the app's credential.
            $isPersonal = !empty($personal);
            $unreachable = (int)$status === 0;
            $detailText = is_string($detail) ? $detail : json_encode($detail);
        @endphp
        <div class="db-eyebrow"><a href="{{ $backHref }}">{{ $surface }}</a></div>
        <h1>{{ $headline }}</h1>
        <x-db.alert tone="danger" class="mt-3">
            @if ($unreachable)
                The API could not be reached. If it is mid-deploy that lasts 15&ndash;30
                seconds, so retrying shortly is usually enough.
            @elseif ($isPersonal)
                Your account does not have the role this needs. An admin grants roles
                on the People page.
            @elseif ($isAuth)
                The API answered <code>{{ $status }}</code>, an authorization answer: this
                app&rsquo;s API credential is missing or not permitted here &mdash; not
                that anything is wrong with the data.
            @else
                The API answered <code>{{ $status }}</code>. This page is a consumer of
                <code>{{ $endpoint }}</code>; if the API is mid-deploy it will 502 for
                15&ndash;30 seconds, so retrying shortly is usually enough.
            @endif
            @if ($detailText)
                <div class="db-meta mt-2">{{ $detailText }}</div>
            @endif
        </x-db.alert>
        <a class="db-btn db-btn-secondary mt-3" href="{{ $backHref }}">{{ $backLabel }}</a>
</x-db.workspace>
@endsection
