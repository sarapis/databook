@extends('layout')

@section('head')
<style>
    /* The Databook Ops site's Home tiles (PublicEvals::home). */
    .mh-tile .db-card-title { font-size: var(--db-text-sm); color: var(--db-text-muted); text-transform: uppercase; letter-spacing: .04em; }
    .mh-tile .mh-value { font-size: 2rem; font-weight: 700; line-height: 1.1; }
    .mh-tile .mh-sub { font-size: var(--db-text-sm); color: var(--db-text-muted); }
</style>
@endsection

@section('menubar')
@include('sub.menubar')
@endsection

@section('content')
{{-- Databook Ops › Home (docs/PROJECT-SITE-DATABOOK-MAINTENANCE.md P2, "Home
     tiles"; decision 25's pattern). The latest public run's figures, each tile linking
     the artifact that shows it; the frame then adds the site's own Home cards. Every
     figure is the api's (modules/evalpublic) except the change, which is
     PublicEvals::change (the difference of two shares the api gave). --}}
@php
    $s = $latest['summary'] ?? [];
    $judged = ($s['right'] ?? 0) + ($s['failed'] ?? 0);
    $share = $s['right_share'] ?? null;
    $evals = route('maintenance.evals');
    // One sentence composed here, echoed once (a Blade echo before a full stop rendered
    // with a line break between them).
    $routerLabel = ['on' => 'router on', 'shadow' => 'router in shadow', 'off' => 'router off'][$latest['router'] ?? ''] ?? 'router unknown';
    $runLine = $latest ? 'The latest public run, ' . (\App\Custom\DateText::date($latest['run_on'] ?? null) ?? 'undated') . ': ' . ($latest['agent_model'] ?? 'unknown model')
        . ' answering, judged by ' . ($latest['judge_model'] ?? 'an unknown model') . ', scope ' . ($latest['scope'] ?? 'unknown')
        . ', ' . $routerLabel . '. ' . number_format($publicRuns) . ' public ' . \Illuminate\Support\Str::plural('run', $publicRuns) . ' in all.' : '';
    $changeValue = $delta === null ? '—' : ($delta >= 0 ? '+' : '−') . number_format(abs($delta), 1) . ' pts';
    $changeSub = $previous ? 'right share vs ' . (\App\Custom\DateText::date($previous['run_on'] ?? null) ?? 'undated') . ', same scope' : 'no earlier public run in this scope';
    $tiles = $latest ? [
        ['Right', number_format($s['right'] ?? 0), $share === null ? 'none judged' : 'of ' . number_format($judged) . ' judged, ' . number_format($share * 100, 1) . '%', $evals],
        ['Failed', number_format($s['failed'] ?? 0), number_format($s['wrong'] ?? 0) . ' of them wrong', $evals . '#missed'],
        ['Not judged', number_format($s['not_judged'] ?? 0), 'counts neither way', $evals],
        ['Since the previous run', $changeValue, $changeSub, $evals],
        ['Test questions', $testQuestions === null ? '—' : number_format($testQuestions), 'each with its expected answer', route('maintenance.test-questions')],
    ] : [];
@endphp
<div class="container" style="padding-top: var(--db-space-3);">
    <h2 class="h4 mb-1">How Ask Databook is doing</h2>
    @if (!$available)
        <x-db.alert tone="warning">The eval results could not be read just now. <a href="{{ $evals }}">Evals</a> has every run.</x-db.alert>
    @elseif (!$latest)
        <p class="ps-muted">No public eval run yet: the first Monday run will appear on <a href="{{ $evals }}">Evals</a>.</p>
    @else
        <p class="db-meta mb-3">{{ $runLine }}</p>
        <div class="row">
            @foreach ($tiles as [$label, $value, $sub, $href])
                <div class="col-6 col-lg mb-3">
                    <x-db.card hoverable :href="$href" class="h-100 mh-tile">
                        <div class="db-card-title">{{ $label }}</div>
                        <div class="mh-value">{{ $value }}</div>
                        <div class="mh-sub">{{ $sub }}</div>
                    </x-db.card>
                </div>
            @endforeach
        </div>
        <p class="db-meta">The chat answers every test question each Monday and a second model grades each answer;
            where a person checked the judge and overrode it, the verdict counts as reviewed.
            <a href="{{ $evals }}">Every run, and what the latest one missed</a>.</p>
    @endif
</div>
@endsection
