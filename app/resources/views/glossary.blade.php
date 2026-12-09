@extends('layout')

@section('menubar')
@include('sub.menubar')
@endsection

@section('content')
<div class="inner_container">
    <div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">
        <h1>Glossary</h1>
        <p class="db-page-lead">
            What the terms on Databook mean. Where a figure is easy to misread, its definition says what it is not.
        </p>
        <nav aria-label="Terms" class="mb-4">
            @foreach ($topics as $topic => $group)
                <div class="mb-1">
                    <a href="#topic-{{ $topic }}" class="small text-muted me-1">{{ $topicNames[$topic] }}:</a>
                    @foreach ($group as $slug => $t)
                        <a href="#{{ $slug }}" class="db-btn db-btn-ghost db-btn-sm mb-1">{{ $t['term'] }}</a>
                    @endforeach
                </div>
            @endforeach
            <div class="mb-1">
                <a href="#reviewing" class="small text-muted me-1">Reviewing in the Workspace</a>
            </div>
        </nav>
        @foreach ($topics as $topic => $group)
        <h2 class="mt-4 mb-2" style="font-size: var(--db-text-lg);" id="topic-{{ $topic }}">{{ $topicNames[$topic] }}</h2>
        <dl class="db-glossary">
            @foreach ($group as $slug => $t)
            <div class="db-glossary-entry" id="{{ $slug }}">
                <dt><h3 class="h5 mb-1">{{ $t['term'] }}</h3></dt>
                <dd>
                    {{-- The one-sentence definition, the same words a term's hover shows. --}}
                    <p class="mb-2"><strong>{{ $t['short'] }}</strong></p>
                    @foreach ($t['body'] as $para)
                        <p class="mb-2">{{ $para }}</p>
                    @endforeach
                    @if (!empty($t['legend']))
                        <div class="mb-2">@include($t['legend'])</div>
                    @endif
                    @if (!empty($t['aka']))
                        <p class="small text-muted mb-1">Also: {{ implode(', ', $t['aka']) }}.</p>
                    @endif
                    @if (!empty($t['see']))
                        <p class="small mb-0">See also:
                            @foreach ($t['see'] as $i => $s)
                                @if ($st = \App\Custom\Glossary::get($s))<a href="#{{ $s }}">{{ $st['term'] }}</a>{{ $i < count($t['see']) - 1 ? ',' : '' }}@endif
                            @endforeach
                        </p>
                    @endif
                </dd>
            </div>
            @endforeach
        </dl>
        @endforeach

        {{-- The Workspace's review terms (the one glossary, docs/ONE-MENU-PLAN.md step 3; the
             old /review/glossary 301s here). Served by the api from where each is owned, so
             the kind definitions are the classifier's own words; none is typed here. --}}
        <h2 class="mt-4 mb-2" style="font-size: var(--db-text-lg);" id="reviewing">Reviewing in the Workspace</h2>
        <p class="text-muted">
            The words on the Workspace's review pages, where volunteers and reviewers check what Databook proposes.
            The kind definitions are the ones the classifier itself was given, word for word.
        </p>
        @if (empty($review))
            <p>These terms are not available right now.</p>
        @else
            @foreach ($review as $groupName => $rterms)
                <h3 class="h5 mt-3 mb-2">{{ $groupName }}</h3>
                <dl class="db-glossary">
                    @foreach ($rterms as $t)
                        <div class="db-glossary-entry">
                            <dt><span class="fw-semibold">{{ $t['term'] }}</span></dt>
                            <dd><p class="mb-2">{{ $t['definition'] }}</p></dd>
                        </div>
                    @endforeach
                </dl>
            @endforeach
        @endif
    </div>
</div>
@endsection
