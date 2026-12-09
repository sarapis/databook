@extends('layouts.workspace')

@section('head')
<style>
    /* One Opportunities entry's Workspace dossier (docs/OPPORTUNITIES-PLAN.md §4.4, step 6). */
    .od-facts { display: grid; grid-template-columns: minmax(9rem, 13rem) 1fr; gap: 4px var(--db-space-3); margin: 0 0 var(--db-space-3); }
    .od-facts dt { font-weight: 600; }
    .od-facts dd { margin: 0; }
    @media (max-width: 640px) { .od-facts { grid-template-columns: 1fr; } }
    .od-flags { display: flex; flex-wrap: wrap; gap: 6px; margin: 0 0 var(--db-space-3); padding: 0; list-style: none; }
    .od-group { margin-top: var(--db-space-3); }
    .od-group h3 { font-size: var(--db-text-xs); letter-spacing: .06em; text-transform: uppercase; color: var(--db-text-muted); margin: 0 0 var(--db-space-2); }
    .od-questions { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--db-space-2); }
    .od-q { border: 1px solid var(--db-border); border-radius: var(--db-radius); background: var(--db-bg); padding: var(--db-space-2) var(--db-space-3);
            display: flex; flex-wrap: wrap; gap: var(--db-space-2) var(--db-space-3); align-items: flex-start; }
    .od-q-body { flex: 1 1 420px; min-width: 0; }
    .od-q-text { font-weight: var(--db-weight-semibold); margin: 0 0 4px; }
    .od-q-why { font-size: var(--db-text-xs); color: var(--db-text-muted); margin: 0; }
    .rc-evidence { list-style: none; margin: var(--db-space-2) 0 0; padding: 0; display: grid; gap: 4px; }
    .rc-evidence li { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; font-size: var(--db-text-xs);
                      background: var(--db-volunteer-bg); border: 1px solid var(--db-volunteer-border);
                      border-radius: var(--db-radius-sm); padding: 4px 8px; }
    .rc-evidence form { margin: 0; }
    .rc-evidence button { background: none; border: 0; padding: 0; color: var(--db-info); text-decoration: underline; cursor: pointer; font-size: inherit; }
    .od-snapshot { border: 1px solid var(--db-reviewed-border); background: var(--db-reviewed-bg); color: var(--db-reviewed-fg);
                   border-radius: var(--db-radius); padding: var(--db-space-2) var(--db-space-3); font-size: var(--db-text-xs); }
    .od-snapshot code { color: inherit; }
    .od-credit { font-size: var(--db-text-sm); color: var(--db-text-muted); }
</style>
@endsection

@section('content')
{{-- OpportunitiesWorkspace::show. ONE dossier for both kinds of entry, in this order:
     the entry (as the public list serves it), the one form ("Add to this entry"), the
     Opportunity summary, the research (the questions or the AI brief, with the person's
     saved evidence), and what people added (accepted contributions, the person's own, and
     the structured reviews the old Renewal review task stored). The research records are
     OpportunityDossier's, the one reader of the stores the four old tasks kept. --}}
@php
    $kindWord = ['renewal' => 'Contract up for renewal', 'upcoming' => 'Upcoming solicitation'];
    $ag = $entry['agency'] ?? [];
    $product = $entry['product'] ?? [];
    $oss = $entry['oss'] ?? [];
    $cands = $oss['candidates'] ?? [];
    $link = $entry['link'] ?? null;
    $famHref = \App\Custom\FamilyLink::href($product['slug'] ?? '');
    $c = $rec['contract'] ?? [];
    $sol = $rec['solicitation'] ?? [];
    $money = fn ($v) => is_numeric($v) ? '$' . number_format((float) $v) : null;
    $isLimit = ($c['amount_kind'] ?? '') === 'ceiling';
    $pClass = $c['purchase_class'] ?? '';
    // "Could the City build this?" is asked of software licences and unclassified purchases only.
    $showBvb = ($c['build_vs_buy'] ?? '') !== '' && ($pClass === '' || $pClass === 'software-licence');
    $byGroup = [];
    foreach ($rec['questions'] as $q)
        $byGroup[$q['group'] ?? ($q['kind'] ?? 'question')][] = $q;
    $evidence = $contrib['evidence'] ?? [];
    $corrections = $contrib['corrections'] ?? [];
    $reviews = $contrib['reviews'] ?? [];
    $context = $contrib['context'] ?? [];
    $dated = fn ($x) => !empty($x['reviewed_at']) ? 'reviewed ' . $x['reviewed_at'] : 'published ' . ($x['published_at'] ?? '') . ' by a trusted contributor';
    $statusText = ['pending' => 'Waiting for a reviewer', 'accepted' => 'Accepted and shown', 'rejected' => 'Not accepted',
                   'dismissed' => 'Dismissed', 'superseded' => 'Replaced by your newer one'];
    $review = $rec['review'];
    $recs = $review['recommendations'] ?? [];
    $draft = $rec['draft'] ?? null;
    $removedCount = is_array($draft['removed'] ?? null) ? count($draft['removed']) : 0;
    $ctx = $rec['ctx'] ?? [];
    $returnPath = '/review/opportunities/' . $kind . '/' . $id;
@endphp
<x-db.workspace section="opportunities" width="1040px">
    <a href="{{ route('review.opportunities') }}" class="db-btn db-btn-ghost db-btn-sm mb-2"><i class="bi bi-arrow-left" aria-hidden="true"></i> Opportunities</a>
    <p class="mb-1"><span class="db-badge db-badge-neutral">{{ $kindWord[$kind] ?? $kind }}</span> <span class="small text-muted">{{ $id }}</span></p>
    <h1>{{ $entry['title'] ?: $id }}</h1>
    @include('sub.analysis-tag', ['tagBody' => 'This dossier brings together City records with analysis. Everything marked AI was produced by a model or matched automatically and has not been checked by a person; everything marked Reviewed was. Contributions are marked Volunteer.'])

    @if (session('volunteer_ok')) <p class="db-badge db-badge-success">{{ session('volunteer_ok') }}</p> @endif
    @if (session('review_ok')) <p class="db-badge db-badge-success">{{ session('review_ok') }}</p> @endif
    @if (session('review_error')) <p class="db-badge db-badge-danger">{{ session('review_error') }}</p> @endif

    <dl class="od-facts">
        <dt>Agency</dt><dd>{{ $ag['name'] ?? '' }}</dd>
        <dt>Value</dt><dd>{{ \App\Custom\OpportunityPage::value($entry['value'] ?? []) }}</dd>
        <dt>Decision</dt><dd>{{ \App\Custom\OpportunityPage::decision($entry['decision'] ?? []) }}</dd>
        <dt>Procurement method</dt><dd>{{ $entry['method'] ?: 'Not recorded' }}</dd>
        <dt>Product line</dt>
        <dd>@if ($famHref)<a href="{{ $famHref }}">{{ \App\Custom\OpportunityPage::product($product) }}</a>@else{{ \App\Custom\OpportunityPage::product($product) }}@endif</dd>
        @if ($kind === 'renewal')
            <dt>Vendor</dt><dd>{{ ($entry['vendor'] ?? [])['name'] ?? '' }}</dd>
            <dt>Contract</dt><dd><a href="{{ route('procurement.contract', ['id' => $id]) }}">{{ $id }}</a></dd>
            @foreach ($entry['replaced_by'] ?? [] as $r)
                <dt>Replacement solicitation</dt>
                <dd><a href="{{ route('review.opportunity', ['kind' => 'upcoming', 'id' => $r['epin']]) }}">{{ $r['title'] ?: $r['epin'] }}</a>
                    <span class="small text-muted">({{ !empty($r['reviewed']) ? 'reviewed link' : 'suggested match' }})</span></dd>
            @endforeach
        @else
            <dt>Current contract</dt>
            <dd>
                @if ($link)
                    <a href="{{ route('review.opportunity', ['kind' => 'renewal', 'id' => $link['contract_id']]) }}">{{ $link['contract_id'] }}</a>
                    @if (!empty($link['title'])) {{ $link['title'] }}@endif
                    @if (!empty($link['reviewed']))<x-db.provenance-mark tier="reviewed" compact />@else<span class="small text-muted">(a suggested match, not yet reviewed)</span>@endif
                @elseif (!empty($entry['link_reviewed_none']))
                    A new purchase: a reviewer found it replaces no contract.
                @else
                    <span class="text-muted">No current contract is linked with enough confidence.</span>
                @endif
            </dd>
        @endif
    </dl>

    @if ($kind === 'renewal' && $rec['available'])
        @if (!empty($c['flags']))
            <ul class="od-flags" aria-label="Why it is in the queue">
                @foreach ($c['flags'] as $f)
                    <li><span class="db-badge db-badge-neutral"><i class="bi bi-flag" aria-hidden="true"></i> {{ $f['label'] }}</span></li>
                @endforeach
            </ul>
        @endif
        <p class="small">
            {{ $isLimit ? 'Registered amount' : 'Committed' }}: {{ $money($c['value'] ?? null) ?? 'not recorded' }}
            @if ($money($c['award_amount'] ?? null)) &middot; original award {{ $money($c['award_amount']) }}@endif
            &middot; paid (Checkbook): {{ is_numeric($c['spent'] ?? null) ? $money($c['spent']) : 'not tracked here' }}
            &middot; ends {{ \App\Custom\DateText::date($c['end_date'] ?? null) ?? 'not recorded' }}
        </p>
        @if ($showBvb)
            <p class="small"><x-db.provenance-mark tier="ai" compact /> <strong>Build-vs-buy: {{ $c['build_vs_buy'] }}.</strong>
                @if (!empty($c['ai_rationale'])) <span class="text-muted">{{ $c['ai_rationale'] }}</span>@endif</p>
        @endif
        @if ($rec['snapshot'])
            <p class="od-snapshot">
                <i class="bi bi-shield-check" aria-hidden="true"></i>
                <strong>Signed snapshot</strong> <code>{{ substr($rec['snapshot']['hash'], 0, 8) }}&hellip;{{ substr($rec['snapshot']['hash'], -6) }}</code>
                &middot; {{ $rec['snapshot']['signed_at'] }}.
                Databook signed these facts as a Typed Standards record; reviews point at it.
                @if (!empty($rec['snapshot']['bundle_url']))
                    <a href="https://typedstandards.org/verify?url={{ rawurlencode($rec['snapshot']['bundle_url']) }}" rel="noopener">Verify</a>
                @endif
            </p>
        @endif
    @endif

    {{-- THE ONE FORM (owner, plan §4.4): every contribution goes through the entry's
         "Add to this entry", moderated unless its author is trusted. --}}
    <section class="db-card mt-3 mb-3" id="add" style="padding: var(--db-space-25);">
        <div class="db-card-title">Add to this entry</div>
        <p class="ps-muted mb-2">Save evidence, suggest an open-source replacement, give an AI-coding assessment, correct a fact,
            write a short review or add context. A reviewer checks each before it appears on the public entry, unless you are trusted.</p>
        <a class="db-btn db-btn-primary" href="{{ route('research.digital-reform.opportunity.add', ['kind' => $kind, 'id' => $id]) }}"><i class="bi bi-plus-lg" aria-hidden="true"></i> Add to this entry</a>
        <a class="db-btn db-btn-ghost" href="{{ \App\Custom\OpportunityPage::href($kind, $id) }}">The public entry</a>
    </section>

    @if ($volunteerState === 'invite')
        <div class="db-card mb-3" style="border-color: var(--db-volunteer-border); background: var(--db-volunteer-bg);"><div class="db-card-body">
            <strong>Volunteer to research with Ask Databook.</strong>
            Volunteers research these questions with Ask Databook and save the answers that matter as evidence.
            <a class="db-btn db-btn-sm db-btn-primary ms-1" href="{{ route('my.project', ['project' => \App\Custom\WorkspaceNav::DS_PROJECT]) }}">Apply to volunteer</a>
        </div></div>
    @elseif ($volunteerState === 'pending')
        <p class="db-badge db-badge-neutral">Your volunteer application is waiting for an admin. Research with Ask Databook opens once it is approved.</p>
    @endif

    <h2 class="h4 mt-4" id="opportunity">Opportunity</h2>
    <h3 class="h6">Open-source candidates</h3>
    @if (!($oss['line_known'] ?? true) && ($product['status'] ?? '') === 'publisher_only')
        <p class="small">{{ $product['publisher'] ?? '' }} has several product lines and this entry's line is unknown, so no assessment is shown.</p>
    @endif
    @if (count($cands))
        <ul>
            @foreach ($cands as $cand)
                <li>@if (!empty($cand['url']))<a href="{{ $cand['url'] }}" rel="noopener">{{ $cand['candidate'] }}</a>@else{{ $cand['candidate'] }}@endif
                    <x-db.provenance-mark :tier="($cand['provenance'] ?? 'ai') === 'reviewed' ? 'reviewed' : 'ai'" compact />
                    <span class="small text-muted">{{ ucfirst($cand['confidence'] ?? '') }}@if (!empty($cand['why'])): {{ $cand['why'] }}@endif</span></li>
            @endforeach
        </ul>
        <p class="small">Assessed at the {{ ($oss['unit'] ?? '') === 'line' ? 'product line' : 'publisher' }}: it applies to every entry for {{ \App\Custom\OpportunityPage::product($product) }}.
            Judge it in <a href="{{ route('review.assessments') }}">Open-source and AI-coding assessments</a>.</p>
    @else
        <p class="text-muted small">None on record for this product.</p>
    @endif
    <h3 class="h6">AI coding</h3>
    @include('procurement.partials.ai-coding-assessment', ['assessments' => array_values(array_filter([$entry['ai_coding'] ?? null])), 'publisher' => $product['publisher'] ?? '', 'customise' => $entry['customise'] ?? null, 'emptyText' => 'Not assessed yet for this product.'])

    <h2 class="h4 mt-4" id="research">Research</h2>
    @if (!$rec['available'])
        <x-db.alert tone="warning">The research on this entry could not be read just now. The entry above is complete; reload to try again.</x-db.alert>
    @elseif ($kind === 'renewal')
        <p class="text-muted small">
            Raised by this contract's review flags, the questions every contract gets, and a few suggested by AI.
            @if ($askOn) "Research this" opens Ask Databook with the question, naming this contract; save the answers that matter as evidence from there. @endif
            @if ($rec['aiState'] === 'unavailable') AI-suggested questions could not be made just now; they will be tried again on your next visit. @endif
        </p>
        @foreach ($rec['groups'] as $g => $label)
            @if (!empty($byGroup[$g]))
                <section class="od-group" aria-labelledby="od-group-{{ $g }}">
                    <h3 id="od-group-{{ $g }}">{{ $label }}</h3>
                    <ol class="od-questions">
                        @foreach ($byGroup[$g] as $q)
                            <li class="od-q">
                                <div class="od-q-body">
                                    <p class="od-q-text">{{ $q['text'] }}</p>
                                    <p class="od-q-why">@if (($q['source'] ?? '') === 'ai')<x-db.provenance-mark tier="ai" compact /> @endif{{ $q['why'] ?? '' }}</p>
                                    @if (!empty($q['evidence']))
                                        <ul class="rc-evidence" aria-label="Your evidence for this question">
                                            @foreach ($q['evidence'] as $e)
                                                @include('procurement.partials.review-evidence-item', ['e' => $e, 'cid' => $id])
                                            @endforeach
                                        </ul>
                                    @endif
                                </div>
                                @if ($q['research_href'])<a class="db-btn db-btn-outline db-btn-sm" href="{{ $q['research_href'] }}">Research this</a>@endif
                            </li>
                        @endforeach
                    </ol>
                </section>
            @endif
        @endforeach
        @if (!empty($rec['orphanEvidence']))
            <section class="od-group" aria-labelledby="od-group-earlier">
                <h3 id="od-group-earlier">Evidence for earlier questions</h3>
                <ul class="rc-evidence">
                    @foreach ($rec['orphanEvidence'] as $e)
                        @include('procurement.partials.review-evidence-item', ['e' => $e, 'cid' => $id, 'withQuestion' => true])
                    @endforeach
                </ul>
            </section>
        @endif
    @else
        <h3 class="h6">AI brief
            <x-db.provenance-mark tier="ai">
                <dl><dt>Model</dt><dd>{{ $draft['model'] ?? 'gemini-3.1-flash-lite' }}@if (!empty($draft['made_at'])), {{ \App\Custom\DateText::date($draft['made_at']) }}@endif</dd>
                    <dt>Made from</dt><dd>only the City's records; a figure not among them is removed</dd></dl>
            </x-db.provenance-mark>
        </h3>
        @if ($draft)
            <p>{{ $draft['summary'] ?? '' }}</p>
            @foreach (['check' => 'What to check', 'question' => 'Questions worth asking'] as $qk => $heading)
                @if (!empty($byGroup[$qk]))
                    <p class="mb-1"><strong>{{ $heading }}</strong></p>
                    <ul>
                        @foreach ($byGroup[$qk] as $q)
                            <li>{{ $q['text'] }}
                                @if ($q['research_href'])<a class="db-btn db-btn-outline db-btn-sm ms-1" href="{{ $q['research_href'] }}">Research this</a>@endif
                                @if (!empty($q['evidence']))
                                    <ul class="rc-evidence" aria-label="Your evidence for this">
                                        @foreach ($q['evidence'] as $e)
                                            <li><i class="bi bi-bookmark-check" aria-hidden="true"></i>
                                                Evidence: <a href="{{ url('/answers/' . (int) $e['record_id']) }}">{{ \Illuminate\Support\Str::limit($e['answer_question'] ?? ('Answer #' . (int) $e['record_id']), 110) }}</a>
                                                <form method="post" class="d-inline" action="{{ route('review.solicitations.evidence.remove', ['epin' => $id, 'evidence' => (int) $e['id']]) }}">
                                                    @csrf <button type="submit">Remove</button>
                                                </form>
                                            </li>
                                        @endforeach
                                    </ul>
                                @endif
                            </li>
                        @endforeach
                    </ul>
                @endif
            @endforeach
            @if ($removedCount > 0)
                <p class="db-meta">{{ $removedCount }} {{ $removedCount === 1 ? 'sentence was' : 'sentences were' }} removed because {{ $removedCount === 1 ? 'it' : 'they' }} carried a figure not in the City's records.</p>
            @endif
        @elseif ($rec['draftState'] === 'unavailable')
            <x-db.alert tone="warning">The AI brief could not be made just now; reload to try again.</x-db.alert>
        @else
            <p class="db-meta">No brief yet: one is made the first time a volunteer opens this page.</p>
        @endif
        @if (!empty($ctx['contracts']))
            <p class="mb-1 mt-3"><strong>Possible current contracts</strong> <span class="db-meta">(matched on words or the software product, never confirmed)</span></p>
            <ul>
                @foreach ($ctx['contracts'] as $k)
                    <li><a href="{{ route('procurement.contract', ['id' => $k['contract_id']]) }}">{{ $k['contract_id'] }}</a>
                        {{ $k['contract_title'] ?? '' }} &middot; {{ $k['vendor_name'] ?? '' }}
                        <span class="db-meta">&middot; matched on {{ implode(', ', (array) ($k['matched_on'] ?? [])) }}</span></li>
                @endforeach
            </ul>
        @endif
        @if (!empty($ctx['notices']))
            <p class="mb-1 mt-3"><strong>City Record notices</strong></p>
            <ul>
                @foreach ($ctx['notices'] as $n)
                    <li><a href="{{ $n['url'] }}" target="_blank" rel="noopener">{{ $n['title'] }}</a> <span class="db-meta">{{ $n['type'] ?? '' }} &middot; {{ \App\Custom\DateText::date($n['date'] ?? null) ?? '' }}</span></li>
                @endforeach
            </ul>
        @endif
    @endif

    <h2 class="h4 mt-4" id="added">What people added</h2>
    <p class="small text-muted">What reviewers accepted, or a trusted contributor published, as the public entry shows it.</p>
    @if (!($contrib['available'] ?? false))
        <p class="text-muted small">Contributions are not available right now.</p>
    @else
        @forelse ($evidence as $n)
            {{-- A source that is not http(s) is never a link. --}}
            <div class="mb-2"><strong>Evidence:</strong> {{ $n['body'] }} @if (preg_match('#^https?://#i', (string) ($n['source_url'] ?? '')))<a href="{{ $n['source_url'] }}" rel="noopener nofollow">Source</a>@endif
                <x-db.provenance-mark tier="volunteer" compact /> <span class="od-credit">{{ $n['credit'] }}, {{ $dated($n) }}</span></div>
        @empty
            <p class="text-muted small mb-1">No evidence accepted yet.</p>
        @endforelse
        @foreach ($corrections as $cr)
            <div class="mb-2"><strong>{{ $cr['label'] }}:</strong> {{ $cr['value'] }}
                <x-db.provenance-mark tier="volunteer" compact /> <span class="od-credit">{{ $cr['credit'] }}, {{ $dated($cr) }}</span></div>
        @endforeach
        @foreach ($reviews as $r)
            <div class="mb-2"><strong>Review:</strong> {{ $r['body'] }}
                <x-db.provenance-mark tier="volunteer" compact /> <span class="od-credit">{{ $r['credit'] }}, {{ $dated($r) }}</span></div>
        @endforeach
        @foreach ($context as $cx)
            <div class="mb-2"><strong>Context from {{ $cx['role_label'] }}:</strong> {{ $cx['body'] }}</div>
        @endforeach
    @endif

    @if ($kind === 'upcoming' && !empty($rec['mine']))
        <h3 class="h6 mt-3">What you sent about this solicitation</h3>
        <ul>
            @foreach ($rec['mine'] as $m)
                @php
                    $mv = is_array($m['value'] ?? null) ? $m['value'] : [];
                    $what = !empty($mv['contract_id']) ? $mv['contract_id']
                        : (!empty($mv['new_purchase']) ? 'none, a new purchase'
                        : (($mv['tech_relevant'] ?? null) === false ? 'not a technology purchase' : ($mv['function_category'] ?? '')));
                @endphp
                <li>{{ $m['label'] }}{{ $what !== '' ? ': ' . $what : '' }}
                    <span class="db-meta">&middot; {{ (!empty($m['trusted']) && $m['status'] === 'accepted') ? 'Published (trusted)' : ($statusText[$m['status']] ?? $m['status']) }} &middot; {{ \App\Custom\DateText::date($m['created_at']) }}</span></li>
            @endforeach
        </ul>
    @endif

    @if ($kind === 'renewal' && $review)
        {{-- The structured reviews the old Renewal review task stored (contract_review): kept
             readable here. New reviews are written through "Add to this entry". --}}
        <h3 class="h6 mt-3" id="reviews">Renewal reviews</h3>
        @if (!empty($review['mine']))
            @php $mine = $review['mine']; @endphp
            <p class="mb-1"><span class="db-badge db-badge-neutral">Your review, {{ substr((string) $mine['created_at'], 0, 10) }}</span>
                {{ $statusText[$mine['status']] ?? $mine['status'] }}.</p>
            <p class="small">{{ $recs[$mine['recommendation']] ?? $mine['recommendation'] }}; value for money {{ $mine['value_for_money'] }}/5;
                open-source opportunity {{ $mine['oss_opportunity'] }}/5. {{ $mine['rationale'] }}</p>
        @endif
        @if (is_array($review['others'] ?? null))
            @php $sm = $review['others']['summary'] ?? null; @endphp
            @if ($sm)
                <p class="small">{{ $sm['reviews'] }} reviews count. Median value for money {{ $sm['value_for_money']['median'] }} of 5 &middot;
                    median open-source opportunity {{ $sm['oss_opportunity']['median'] }} of 5.</p>
            @endif
            @foreach ($review['others']['published'] ?? [] as $p)
                <div class="mb-2"><x-db.provenance-mark tier="volunteer" compact /> <strong>{{ $p['credit'] }}</strong>:
                    {{ $recs[$p['recommendation']] ?? $p['recommendation'] }}; value for money {{ $p['value_for_money'] }}/5;
                    open-source opportunity {{ $p['oss_opportunity'] }}/5. <span class="small">{{ $p['rationale'] }}</span></div>
            @endforeach
        @elseif (empty($review['mine']))
            <p class="small text-muted">No renewal review of yours on this contract. Others' reviews show to those who reviewed it.</p>
        @endif
    @endif

    <p class="db-meta mt-4">Everything you sent, with its status: <a href="{{ route('my.contributions') }}">My contributions</a>. Data as of {{ \App\Custom\DateText::date($asOf) }}.</p>
</x-db.workspace>
@endsection
