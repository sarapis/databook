@extends('layout')

@section('head')
<style>
    /* "Add to this entry" (docs/OPPORTUNITIES-PLAN.md §4.2, step 4). */
    .opp-add { max-width: 48rem; }
    .opp-add section { border-top: 1px solid var(--db-border); padding-top: var(--db-space-3); margin-top: var(--db-space-4); }
    .opp-add label { display: block; font-weight: 600; margin-top: var(--db-space-2); }
    .opp-add .db-input, .opp-add .db-select, .opp-add textarea { width: 100%; }
</style>
@include('procurement.partials.ds-styles')
@endsection

@section('menubar')
@include('sub.menubar')
@endsection

@section('content')
@php
    $entry = $opt['entry'] ?? [];
    $product = $entry['product'] ?? [];
    $trusted = $opt['trusted'] ?? [];
    $roleWord = ['vendor' => 'A vendor', 'agency' => 'Agency staff (unofficial)', 'researcher' => 'A researcher', 'other' => 'Someone else'];
    $fieldWord = ['current_contract' => 'The contract this solicitation replaces', 'successor' => 'The contract that replaced this one', 'category' => 'What this buys'];
    $publishes = function ($t) {
        return $t ? 'You are trusted here: it publishes at once, and a reviewer may spot-check it.'
                  : 'A reviewer checks it before it appears on the entry.';
    };
    $flashFor = session('add_action');
@endphp
<div class="inner_container">
    <div class="container opp-add" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">
        <a href="{{ \App\Custom\OpportunityPage::href($kind, $id) }}" class="db-btn db-btn-ghost db-btn-sm mb-2"><i class="bi bi-arrow-left"></i> Back to the entry</a>
        <h1>Add to this entry</h1>
        @if (!$available)
            <div class="db-alert db-alert-warning" role="alert">
                <i class="bi bi-exclamation-triangle"></i>
                <div class="db-alert-body">Contributions cannot be taken right now. Please try again shortly.</div>
            </div>
        @else
        <p class="db-page-lead"><strong>{{ $entry['title'] ?? $id }}</strong>. Anyone signed in can add to an entry.
            Every contribution keeps its source, its date and you as its author; your name is shown only if you
            chose public credit in <a href="{{ url('/my/account') }}">your account</a>, otherwise it reads
            "a Databook User".</p>

        @if (session('add_ok'))
            <div class="db-alert db-alert-success" role="status"><div class="db-alert-body">{{ session('add_ok') }}</div></div>
        @endif
        @if (session('add_error'))
            <div class="db-alert db-alert-danger" role="alert"><div class="db-alert-body">{{ session('add_error') }}</div></div>
        @endif

        <section id="add-evidence">
            <h2 class="h5">Save evidence</h2>
            <p class="small">A source that tells us something about this purchase, with the passage that matters. {{ $publishes($trusted['facts'] ?? false) }}</p>
            <form method="post" action="{{ route('research.digital-reform.opportunity.add.store', ['kind' => $kind, 'id' => $id]) }}">
                @csrf
                <input type="hidden" name="action" value="evidence">
                <label for="ev-source">Source link (required)</label>
                <input id="ev-source" class="db-input" type="url" name="source_url" required value="{{ $flashFor === 'evidence' ? old('source_url') : '' }}">
                <label for="ev-body">The quote or what it shows</label>
                <textarea id="ev-body" class="db-input" name="body" rows="3" required minlength="10">{{ $flashFor === 'evidence' ? old('body') : '' }}</textarea>
                <button class="db-btn db-btn-primary db-btn-sm mt-2" type="submit">Save evidence</button>
            </form>
        </section>

        <section id="add-suggest">
            <h2 class="h5">Suggest an open-source replacement</h2>
            @if (!empty($opt['can_suggest']))
            <p class="small">It is filed for <strong>{{ \App\Custom\OpportunityPage::product($product) }}</strong>, so once accepted it shows on every entry for that product. {{ $publishes($trusted['suggest'] ?? false) }}</p>
            <form method="post" action="{{ route('research.digital-reform.opportunity.add.store', ['kind' => $kind, 'id' => $id]) }}">
                @csrf
                <input type="hidden" name="action" value="suggest">
                <label for="sg-name">Open-source product</label>
                <input id="sg-name" class="db-input" name="candidate" required maxlength="120">
                <label for="sg-url">Its link (required)</label>
                <input id="sg-url" class="db-input" type="url" name="url" required>
                <label for="sg-fit">How well it could replace this</label>
                <select id="sg-fit" class="db-select" name="confidence">
                    <option value="strong">Strong: does the same job</option>
                    <option value="partial" selected>Partial: does most of it</option>
                    <option value="adjacent">Adjacent: a related tool</option>
                </select>
                <label for="sg-lic">Licence (optional)</label>
                <input id="sg-lic" class="db-input" name="licence" maxlength="60">
                <label for="sg-why">Why</label>
                <textarea id="sg-why" class="db-input" name="why" rows="2"></textarea>
                <button class="db-btn db-btn-primary db-btn-sm mt-2" type="submit">Suggest it</button>
            </form>
            @else
            <p class="small text-muted">This entry's product line is not known, so a suggestion has nowhere to be filed. Correct the facts below, or suggest one from the product's page.</p>
            @endif
        </section>

        <section id="add-assess">
            <h2 class="h5">Give an AI-coding assessment</h2>
            <p class="small">Could a small City team build and maintain this with AI coding tools (forms, case tracking, dashboards, simple workflows; not a platform or a regulated system of record), including by customising an open-source alternative?</p>
            @if (!empty($opt['can_assess']))
            <p class="small">Our classifier's proposal for this product:
                @include('procurement.partials.ai-coding-assessment', ['assessments' => array_values(array_filter([$entry['ai_proposal'] ?? null])), 'publisher' => $product['publisher'] ?? '', 'compact' => true])
                {{ $publishes($trusted['assess'] ?? false) }}</p>
            <form method="post" action="{{ route('research.digital-reform.opportunity.add.store', ['kind' => $kind, 'id' => $id]) }}">
                @csrf
                <input type="hidden" name="action" value="assess">
                <label for="as-choice">Your assessment</label>
                <select id="as-choice" class="db-select" name="assessment">
                    <option value="accept">The proposal is right</option>
                    @foreach ($opt['assessments'] ?? [] as $a)
                        <option value="{{ $a }}">{{ ucfirst($a) }}</option>
                    @endforeach
                </select>
                <label for="as-note">Why (optional)</label>
                <textarea id="as-note" class="db-input" name="note" rows="2"></textarea>
                <label for="as-src">Source link (optional)</label>
                <input id="as-src" class="db-input" type="url" name="source_url">
                <button class="db-btn db-btn-primary db-btn-sm mt-2" type="submit">Send</button>
            </form>
            @else
            <p class="small text-muted">There is no AI-coding proposal for this product to confirm or correct yet.</p>
            @endif
        </section>

        <section id="add-correct">
            <h2 class="h5">Correct a fact</h2>
            <p class="small">{{ $publishes($trusted['facts'] ?? false) }}</p>
            <form method="post" action="{{ route('research.digital-reform.opportunity.add.store', ['kind' => $kind, 'id' => $id]) }}">
                @csrf
                <input type="hidden" name="action" value="correct">
                <label for="co-field">What is wrong</label>
                <select id="co-field" class="db-select" name="field">
                    @foreach ($opt['fields'] ?? [] as $f)
                        <option value="{{ $f }}">{{ $fieldWord[$f] ?? $f }}</option>
                    @endforeach
                </select>
                <label for="co-value">The right value</label>
                <input id="co-value" class="db-input" name="value" list="co-categories" required maxlength="64"
                       placeholder="A contract id (e.g. CT1-856-20251234567), {{ $opt['new_purchase'] ?? 'none' }} for a new purchase, or a category">
                <datalist id="co-categories">
                    @foreach ($opt['categories'] ?? [] as $c)<option value="{{ $c }}"></option>@endforeach
                    <option value="{{ $opt['not_digital'] ?? 'not-digital' }}"></option>
                </datalist>
                <label for="co-src">Source link (required)</label>
                <input id="co-src" class="db-input" type="url" name="source_url" required>
                <label for="co-body">Note (optional)</label>
                <textarea id="co-body" class="db-input" name="body" rows="2"></textarea>
                <button class="db-btn db-btn-primary db-btn-sm mt-2" type="submit">Send the correction</button>
            </form>
        </section>

        <section id="add-review">
            <h2 class="h5">Write a short review</h2>
            <p class="small">What should the City weigh before this decision? {{ $publishes($trusted['review'] ?? false) }}</p>
            <form method="post" action="{{ route('research.digital-reform.opportunity.add.store', ['kind' => $kind, 'id' => $id]) }}">
                @csrf
                <input type="hidden" name="action" value="review">
                <label for="rv-body">Your review</label>
                <textarea id="rv-body" class="db-input" name="body" rows="4" required minlength="20" maxlength="2000"></textarea>
                <label for="rv-src">Source link (optional)</label>
                <input id="rv-src" class="db-input" type="url" name="source_url">
                <button class="db-btn db-btn-primary db-btn-sm mt-2" type="submit">Send the review</button>
            </form>
        </section>

        <section id="add-context">
            <h2 class="h5">Add context</h2>
            <p class="small">If you know this purchase as a vendor, as agency staff, as a researcher or otherwise, say what the records leave out.
                A reviewer reads every one before it appears, and it is shown with the role you choose and never your name.
                Agency staff write unofficially: the entry never presents context as an agency's position.</p>
            <form method="post" action="{{ route('research.digital-reform.opportunity.add.store', ['kind' => $kind, 'id' => $id]) }}">
                @csrf
                <input type="hidden" name="action" value="context">
                <label for="cx-role">You write as</label>
                <select id="cx-role" class="db-select" name="role">
                    @foreach ($opt['roles'] ?? [] as $r)
                        <option value="{{ $r }}">{{ $roleWord[$r] ?? $r }}</option>
                    @endforeach
                </select>
                <label for="cx-body">Context</label>
                <textarea id="cx-body" class="db-input" name="body" rows="4" required minlength="20" maxlength="2000"></textarea>
                <label for="cx-src">Source link (optional)</label>
                <input id="cx-src" class="db-input" type="url" name="source_url">
                <button class="db-btn db-btn-primary db-btn-sm mt-2" type="submit">Send the context</button>
            </form>
        </section>
        @endif
    </div>
</div>
@endsection
