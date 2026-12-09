@extends('layouts.workspace')

@section('content')
{{-- /my/following (FOLLOWING-PLAN §6a; Board 7, design review 2026-12-03 M8): two tabs beside the Feed.
     Following: a rail (From, by group and kind; How you hear), then every follow newest first, each card its
     kind, its latest change, what it hears about (· Change opens its choices), In my email | Feed only and
     Stop following, each saving on its own (POST /my/following, Notifications::following, the one write path;
     plain forms, so they work without JavaScript), and the one email's Daily / Weekly / Off at the foot.
     Find: "Follow something new" through the site search (MyFollowing::findFollowable), one click per result
     (POST /follow, back=following), and a solicitations alert by keywords. A place on a list needs its exam
     and list number, so it is followed from the title's Candidates tab.
     Notifications no longer lists follows (Board 7's footnote, M9).
     A project the person is a Member of comes first, "always in your Feed while you're a member", with no Stop
     following: that follow ends when they leave the project (owner, 2026-12-04; MyFollowing::membership). --}}
@php
    $fwFollowed = [];
    foreach ((is_array($following) ? $following['follows'] : []) as $fwF)
        $fwFollowed[$fwF['kind'] . '|' . ($fwF['target'] ?? '')] = true;
    $fwHearLabels = ['digest' => 'In my email', 'none' => 'Feed only'];
    foreach ((is_array($following) ? (array) ($following['deliveries'] ?? []) : []) as $d)
        if (isset($fwHearLabels[$d['delivery'] ?? '']))
            $fwHearLabels[$d['delivery']] = $d['label'];
    $fwRailUrl = fn (array $q) => route('my.following', array_filter($q + ['from' => $from ?? '', 'hear' => $hear ?? ''], fn ($v) => $v !== ''));
    $fwDate = fn (?string $d) => $d ? \App\Custom\DateText::date($d) : null;
@endphp
<x-db.workspace section="dashboard" width="1120px">
    <h1 class="db-my-welcome">Following</h1>
    <x-db.tabs :scroll="true" class="mb-3" aria-label="Your feed and what you follow">
        <x-db.tab :href="route('my.dashboard')">Feed</x-db.tab>
        <x-db.tab :href="route('my.following')" :active="$tab === 'following'" :aria-current="$tab === 'following' ? 'page' : null">Following</x-db.tab>
        <x-db.tab :href="route('my.following', ['tab' => 'find'])" :active="$tab === 'find'" :aria-current="$tab === 'find' ? 'page' : null">Find</x-db.tab>
    </x-db.tabs>
    @if (session('notifications_ok'))<x-db.alert tone="success" class="mb-3">{{ session('notifications_ok') }}</x-db.alert>@endif
    @if (session('notifications_error'))<x-db.alert tone="danger" class="mb-3">{{ session('notifications_error') }}</x-db.alert>@endif
    @if (session('follow_ok'))<x-db.alert tone="success" class="mb-3">{{ session('follow_ok') }}</x-db.alert>@endif
    @if (session('follow_error'))<x-db.alert tone="danger" class="mb-3">{{ session('follow_error') }}</x-db.alert>@endif

@if ($tab === 'find')
    <section class="db-my-card mb-4" id="follow-new" aria-labelledby="followNewTitle">
        <h2 class="db-my-card-title h6" id="followNewTitle">Follow something new</h2>
        <form method="get" action="{{ route('my.following') }}#follow-new" class="mb-2" role="search">
            <label for="followFind" class="form-label small fw-semibold mb-1">Find something to follow</label>
            <div class="d-flex gap-2">
                <input id="followFind" type="search" name="find" class="db-input" value="{{ $find }}" maxlength="120"
                       placeholder="Like Civil Engineer or Int 994-2024" aria-describedby="followFindHelp">
                <button type="submit" class="db-btn db-btn-primary">Find</button>
            </div>
            <p class="small db-my-muted mt-1 mb-0" id="followFindHelp">A civil service title, a contract, an agency or other organization, a vendor, a school, a capital project, a facility, or a Council bill or committee.</p>
        </form>
        @if ($find !== '')
            @if ($found === null)
                <p class="db-my-muted mb-2">The search could not be read just now. Please try again shortly.</p>
            @elseif (!$found)
                <p class="db-my-muted mb-2">No title, contract, organization, vendor, school, capital project, facility or Council bill matches "{{ $find }}".</p>
            @else
                <ul class="list-unstyled mb-2 db-follow-found">
                    @foreach ($found as $r)
                        <li class="d-flex justify-content-between align-items-center gap-3 py-2 border-bottom">
                            <span><a href="{{ $r['url'] }}">{{ $r['label'] }}</a><br><span class="small db-my-muted">{{ $r['meta'] }}</span></span>
                            @if ($r['target'] !== '' && isset($fwFollowed[$r['kind'] . '|' . $r['target']]))
                                <span class="small db-my-muted text-nowrap"><i class="bi bi-check2" aria-hidden="true"></i> Following</span>
                            @else
                                <form method="post" action="{{ route('follow.any') }}">
                                    @csrf
                                    <input type="hidden" name="kind" value="{{ $r['kind'] }}">
                                    <input type="hidden" name="target" value="{{ $r['target'] }}">
                                    @if (isset($r['q']))<input type="hidden" name="q" value="{{ $r['q'] }}">@endif
                                    @foreach ($r['fields'] ?? [] as $fn => $fv)<input type="hidden" name="{{ $fn }}" value="{{ $fv }}">@endforeach
                                    <input type="hidden" name="back" value="following">
                                    <button type="submit" class="db-btn db-btn-sm db-btn-outline text-nowrap" aria-label="Follow {{ $r['label'] }}"><i class="bi bi-plus-lg" aria-hidden="true"></i> Follow</button>
                                </form>
                            @endif
                        </li>
                    @endforeach
                </ul>
            @endif
        @endif
        <form method="post" action="{{ route('follow.any') }}" class="mt-3">
            @csrf
            <input type="hidden" name="kind" value="search">
            <input type="hidden" name="back" value="following">
            <label for="followSolQ" class="form-label small fw-semibold mb-1">Alert me to new City solicitations about</label>
            <div class="d-flex gap-2">
                <input id="followSolQ" type="text" name="q" class="db-input" maxlength="120" required placeholder="Like software">
                <button type="submit" class="db-btn db-btn-outline text-nowrap"><i class="bi bi-bell" aria-hidden="true"></i> Create alert</button>
            </div>
            <p class="small db-my-muted mt-1 mb-0">For a method or an industry too, set them on <a href="{{ route('procurement.solicitations') }}">the solicitations page</a> and follow from there.</p>
        </form>
        <p class="small db-my-muted mt-3 mb-0"><i class="bi bi-list-ol" aria-hidden="true"></i> To track your place on an eligible list, open your title and follow it from its Candidates tab, which knows the exam and list.</p>
    </section>
@elseif (!is_array($following))
    <p class="db-my-muted" id="following-list">What you follow could not be loaded just now. Please try again shortly.</p>
@else
    <div class="db-fw">
        <nav class="db-fw-rail" aria-label="Filter what you follow">
            <h2 class="db-feed-legend">From</h2>
            <ul class="db-fw-filters">
                <li><a href="{{ $fwRailUrl(['from' => '']) }}" @if ($from === '') aria-current="true" @endif>Everything <span class="db-fw-n">{{ $rail['all'] }}</span></a></li>
                @foreach ($rail['groups'] as $g => $grp)
                    <li><a href="{{ $fwRailUrl(['from' => $g]) }}" @if ($from === $g) aria-current="true" @endif>{{ $grp['label'] }} <span class="db-fw-n">{{ $grp['count'] }}</span></a>
                        @if (count($grp['kinds']) > 1)
                            <ul class="db-fw-subfilters">
                                @foreach ($grp['kinds'] as $k => $kd)
                                    <li><a href="{{ $fwRailUrl(['from' => $k]) }}" @if ($from === $k) aria-current="true" @endif>{{ $kd['label'] }} <span class="db-fw-n">{{ $kd['count'] }}</span></a></li>
                                @endforeach
                            </ul>
                        @endif
                    </li>
                @endforeach
            </ul>
            <h2 class="db-feed-legend mt-3">How you hear</h2>
            <ul class="db-fw-filters">
                @foreach (['digest', 'none'] as $h)
                    <li><a href="{{ $fwRailUrl(['hear' => $hear === $h ? '' : $h]) }}" @if ($hear === $h) aria-current="true" @endif>{{ $fwHearLabels[$h] }} <span class="db-fw-n">{{ $rail['hear'][$h] }}</span></a></li>
                @endforeach
            </ul>
        </nav>

        <div class="db-fw-main">
            <div class="db-fw-head" id="following-list">
                <p class="mb-0"><strong>{{ number_format(count($cards)) }} {{ count($cards) === 1 ? 'follow' : 'follows' }}</strong>@if ($from !== '' || $hear !== '') of {{ number_format($rail['all']) }} · <a href="{{ route('my.following') }}">show all</a>@endif <span class="db-my-muted">· newest first</span></p>
                <a class="db-btn db-btn-primary db-btn-sm" href="{{ route('my.following', ['tab' => 'find']) }}#follow-new"><i class="bi bi-plus-lg" aria-hidden="true"></i> Find more to follow</a>
            </div>

            @forelse ($cards as $f)
                @php
                    $fid = (int) $f['id'];
                    $noun = \App\Http\Controllers\MyFollowing::cardKind((string) $f['kind']);
                    $hears = \App\Http\Controllers\MyFollowing::hears($f, (array) ($following['options'][$f['kind']] ?? []));
                    $tabs = \App\Custom\FollowKinds::tabs((string) $f['kind']);
                    $last = is_array($latest) ? ($latest[$fid] ?? null) : null;
                    $hearNow = \App\Http\Controllers\MyFollowing::hearOf($f);
                @endphp
                <section class="db-card db-card-body db-fw-card mb-3" id="f{{ $fid }}" aria-labelledby="fl{{ $fid }}">
                    <div class="db-fw-meta">
                        <span class="db-fw-kind">{{ $noun }}</span>
                        @if (is_array($latest))
                            · <span>{{ $last && !empty($last['date']) ? 'Latest change ' . $fwDate($last['date']) : 'No change yet' }}</span>@if ($last && $last['count'] > 1) <span class="db-my-muted">({{ number_format($last['count']) }} in your Feed)</span>@endif
                        @endif
                    </div>
                    <h3 class="db-fw-title" id="fl{{ $fid }}"><a href="{{ $f['url'] }}">{{ $f['label'] }}</a></h3>
                    @if (!empty($f['membership']))
                        <p class="small mb-1 db-fw-membership"><i class="bi bi-people" aria-hidden="true"></i> {{ \App\Http\Controllers\MyFollowing::MEMBERSHIP_NOTE }}.</p>
                    @endif
                    @if ($f['kind'] === 'list_position' && isset($f['params']['list_no']))
                        <p class="small mb-1">Your list number {{ $f['params']['list_no'] }}, told when names are certified within {{ $f['params']['margin'] ?? 25 }} places of it.</p>
                    @endif
                    @if ($hears['summary'] !== null || $f['kind'] === 'list_position')
                        <details class="db-fw-change">
                            <summary><span>{{ $hears['summary'] ?? 'Your list number and margin' }}</span> <span class="db-fw-change-link">· Change</span></summary>
                            <form method="post" action="{{ route('my.following.save') }}" class="db-fw-change-form">
                                @csrf
                                <input type="hidden" name="back" value="following">
                                <input type="hidden" name="at" value="{{ $fid }}">
                                <input type="hidden" name="delivery[{{ $fid }}]" value="{{ $f['delivery'] }}">
                                <fieldset>
                                    <legend class="visually-hidden">What {{ $f['label'] }} tells you about</legend>
                                    @php $tabNow = null; @endphp
                                    @foreach ($hears['all'] as $key => $label)
                                        @if (($tabs[$key] ?? null) !== null && ($tabs[$key] ?? null) !== $tabNow)
                                            @php $tabNow = $tabs[$key]; @endphp
                                            <p class="db-fw-optgroup">{{ $tabNow }}</p>
                                        @endif
                                        <div class="form-check">
                                            <input type="hidden" name="opt[{{ $fid }}][{{ $key }}]" value="0">
                                            <input class="form-check-input" type="checkbox" name="opt[{{ $fid }}][{{ $key }}]" value="1" id="o{{ $fid }}-{{ $loop->index }}" @if (isset($hears['on'][$key])) checked @endif>
                                            <label class="form-check-label" for="o{{ $fid }}-{{ $loop->index }}">{{ $label }}</label>
                                        </div>
                                    @endforeach
                                </fieldset>
                                @if ($f['kind'] === 'list_position')
                                    <div class="d-flex flex-wrap gap-3 mt-2">
                                        <label class="small">Your list number <input type="text" inputmode="decimal" class="db-input" name="list_no[{{ $fid }}]" value="{{ $f['params']['list_no'] ?? '' }}" maxlength="12" pattern="[0-9]+([.][0-9]{1,3})?" title="A list number, like 142 or 142.5"></label>
                                        <label class="small">Within <select class="db-select" name="margin[{{ $fid }}]">@foreach ($following['margins'] as $m)<option value="{{ $m }}" @if (($f['params']['margin'] ?? 25) == $m) selected @endif>{{ $m }}</option>@endforeach</select> places</label>
                                    </div>
                                @endif
                                <button type="submit" class="db-btn db-btn-primary db-btn-sm mt-2">Save these</button>
                            </form>
                        </details>
                    @endif
                    <div class="db-fw-actions">
                        <form method="post" action="{{ route('my.following.save') }}">
                            @csrf
                            <input type="hidden" name="back" value="following">
                            <input type="hidden" name="at" value="{{ $fid }}">
                            <div class="db-segmented" role="group" aria-label="How you hear about {{ $f['label'] }}">
                                @foreach (['digest', 'none'] as $h)
                                    <button type="submit" name="delivery[{{ $fid }}]" value="{{ $h }}" class="db-segmented-item @if ($hearNow === $h) is-active @endif" aria-pressed="{{ $hearNow === $h ? 'true' : 'false' }}">{{ $fwHearLabels[$h] }}</button>
                                @endforeach
                            </div>
                        </form>
                        @if (!empty($f['membership']))
                            {{-- A Member's follow ends with their membership, not here (owner, 2026-12-04). --}}
                            <span class="small db-my-muted">{{ \App\Http\Controllers\MyFollowing::MEMBERSHIP_ENDS }}</span>
                        @else
                        <form method="post" action="{{ route('my.following.save') }}">
                            @csrf
                            <input type="hidden" name="back" value="following">
                            <input type="hidden" name="delivery[{{ $fid }}]" value="{{ $f['delivery'] }}">
                            <input type="hidden" name="stop[{{ $fid }}]" value="1">
                            <button type="submit" class="db-fw-stop" aria-label="Stop following {{ $f['label'] }}">Stop following</button>
                        </form>
                        @endif
                    </div>
                </section>
            @empty
                @if ($rail['all'] === 0)
                    <p class="db-my-muted">You follow nothing yet. <a href="{{ route('my.following', ['tab' => 'find']) }}#follow-new">Find something to follow</a>, or use the Follow button on a title, contract, agency or district page.</p>
                @else
                    <p class="db-my-muted">None of your follows match. <a href="{{ route('my.following') }}">Show them all</a>.</p>
                @endif
            @endforelse

            <section class="db-card db-card-body db-fw-email mt-4" id="your-email" aria-labelledby="yourEmailTitle">
                <h2 class="db-card-title h6" id="yourEmailTitle">Your email</h2>
                <p class="small db-my-muted mb-2">One email about everything marked In my email.</p>
                <form method="post" action="{{ route('my.following.save') }}">
                    @csrf
                    <input type="hidden" name="back" value="following">
                    <input type="hidden" name="at" value="email">
                    <div class="db-segmented" role="group" aria-label="How often Databook emails you about what you follow">
                        @foreach ((array) ($following['cadences'] ?? []) as $c)
                            @php $cw = \App\Http\Controllers\MyFollowing::CADENCES[$c['cadence']] ?? [$c['label'], null]; @endphp
                            <button type="submit" name="cadence" value="{{ $c['cadence'] }}" class="db-segmented-item @if ($following['cadence'] === $c['cadence']) is-active @endif" aria-pressed="{{ $following['cadence'] === $c['cadence'] ? 'true' : 'false' }}">{{ $cw[0] }}</button>
                        @endforeach
                    </div>
                </form>
                @php $cwNow = \App\Http\Controllers\MyFollowing::CADENCES[$following['cadence'] ?? ''] ?? null; @endphp
                @if ($cwNow && $cwNow[1])<p class="small mt-2 mb-0">{{ $cwNow[0] }}: {{ $cwNow[1] }}.</p>@endif
            </section>
        </div>
    </div>
@endif
    <p class="small db-my-muted mt-4">The Databook newsletter and emails about your projects and contributions are under <a href="{{ route('my.notifications') }}">Notification settings</a>.</p>
</x-db.workspace>
@endsection

@section('scripts')
{{-- An old "#follow-new" link (the Council page's) lands on Find. --}}
<script>if (location.hash === '#follow-new' && !document.getElementById('follow-new')) location.replace(@json(route('my.following', ['tab' => 'find'])) + '#follow-new');</script>
@endsection
