@extends('layouts.workspace')

@section('head')
{{-- /review/assessments (AssessmentsWorkspace::index; docs/OPPORTUNITIES-PLAN.md §4.4, step 6):
     the Open-source and AI-coding assessments task. It replaced Open-source alternatives
     (/review/open-source) and License replacements: each judgement is made per product
     line, or per publisher when it has one line or none (owner ruling 5), and applies live.
     Its queues are the data queues the task governs in workspace_projects.json. The
     open-source bands below are the public Products page's computation (/oce/licenses):
     what is public stays on Products and each publisher page, which name only a candidate
     a reviewer decided (tier `curated`). --}}
@include('procurement.partials.lic-styles')
@include('procurement.partials.ds-styles')
@endsection

@section('content')
@php
    $available = (bool) ($lic['available'] ?? false);
    $sum = $lic['summary'] ?? [];
    $reviewed = $sum['reviewed'] ?? ['families' => 0, 'share' => 0];
    $modelNote = implode(' + ', $sum['ai_models'] ?? []);
@endphp
<x-db.workspace section="assessments">
    <div class="db-eyebrow"><a href="{{ route('my.project', ['project' => \App\Custom\WorkspaceNav::DS_PROJECT]) }}">Digital Services</a></div>
    <h1 style="margin-bottom: var(--db-space-1);">Open-source and AI-coding assessments</h1>
    @include('sub.analysis-tag', ['reviewed' => $reviewed, 'modelNote' => $modelNote])
    <p class="db-page-lead">
        What could replace the software the City licenses: an open-source project, or software a small City team could
        build and maintain with AI coding tools, including by customising an open-source base. Each judgement is made
        for a <strong>product line</strong>, or for its publisher when the publisher has one line or none, and applies at
        once to every renewal and solicitation for that product, in Opportunities and on the public pages.
    </p>

    <div class="row g-3 mt-1 mb-4">
        @foreach ($queues as $q)
            <div class="col-md-4">
                <div class="db-card h-100" style="padding: var(--db-space-25);">
                    <div class="db-card-title">{{ $q['label'] }}
                        @if (is_int($q['awaiting']))<span class="db-badge db-badge-neutral ms-1">{{ number_format($q['awaiting']) }} waiting</span>@endif
                    </div>
                    <p class="ps-muted mb-2">{{ $q['blurb'] }}</p>
                    @if ($q['open'])
                        <a class="db-btn db-btn-primary db-btn-sm" href="{{ route('review.queue', ['queue' => $q['queue']]) }}"><i class="bi bi-check2-square" aria-hidden="true"></i> Open the queue</a>
                    @elseif (!$volunteer)
                        <a class="db-btn db-btn-outline db-btn-sm" href="{{ route('my.project', ['project' => \App\Custom\WorkspaceNav::DS_PROJECT]) }}">Volunteer to judge</a>
                    @elseif ($queuesRead)
                        <span class="ps-muted small">Not open to you.</span>
                    @endif
                </div>
            </div>
        @endforeach
    </div>
    @if ($volunteer && !$queuesRead && config('identity.enabled'))
        <x-db.alert tone="warning">How many items wait in each queue could not be read just now.</x-db.alert>
    @endif

    @include('sub.digital-scope-note', ['scope' => ['mode' => 'derived', 'positive' => true]])

    @if (!$available)
        <div class="db-alert db-alert-warning mt-3">
            <i class="bi bi-exclamation-triangle"></i>
            License analysis is not available right now.
            @if (!empty($lic['reason']))<span class="lic-sub">Reason: {{ $lic['reason'] }}</span>@endif
        </div>
    @else
        <div class="mt-3">
            @include('procurement.partials.open-source-alternatives')
        </div>
    @endif
</x-db.workspace>
@endsection
