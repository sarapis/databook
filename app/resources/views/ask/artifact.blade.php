@extends('layouts.workspace')

@section('content')
{{-- One saved artifact (design study 2026-11-21, A4; mockup screen 3 without its chat
     column, which is step B2b). Its tables can be shown another way from plain controls
     (B1, ask/partials/artifact-view-controls); an old version can be restored. A table is drawn by js/db-artifact.js from its DATA
     (<x-db.artifact>); a document is the chat's answer, its HTML escaped
     (AskArtifacts::markdown), with the tables and numbered sources it was given.
     Only its owner reaches this page (the api's 404 otherwise); nothing here shares it. --}}
@php
    $isDoc = ($artifact['kind'] ?? '') === 'doc';
    $head = (int) ($artifact['head_version'] ?? 1);
    $n = (int) ($version['n'] ?? $head);
    $old = $n !== $head;
    $from = $artifact['origin_conversation'] ?? null;
    $chatGone = !$from && !empty($artifact['origin_item']);
    // U19: what each version is, in plain words.
    $made = ['save' => 'Saved from the chat', 'copy' => 'Copied', 'restore' => 'Restored', 'view' => 'Shown another way',
             'chat' => 'Changed in its chat', 'manual' => 'Edited by you', 'rerun' => "Today's data"];
    try {
        $asOfLabel = $asOf ? \App\Custom\DateText::date($asOf) : null;
    } catch (\Exception $e) {
        $asOfLabel = null;
    }
@endphp
@php
    $withChat = ($chatOn ?? false) && !$old;
    // Sharing (C2): who can open its link, and which version they see.
    $share = $artifact['share'] ?? 'private';
    $sharedV = (int) ($artifact['shared_version'] ?? 0);
    $shareLabel = ['private' => 'Private to you', 'link' => 'Shared with signed-in users who have the link',
                   'public' => 'Shared with anyone who has the link'][$share] ?? 'Private to you';
    $shareIcon = $share === 'private' ? 'lock' : 'link-45deg';
    $shareLatest = ($artifact['share_latest'] ?? false) === true;
    $restricted = !empty($artifact['restricted']);
    // Preview links (C3): an open artifact's are anyone's who holds them; a restricted one's need
    // its project's members; one restricted with no project gets none.
    $previewable = !$restricted || !empty($artifact['restricted_to']);
    $previewList = $previews ?? null;
    // U7: what goes with it, from its state.
    $livePreviews = count(array_filter($previewList ?? [], fn ($p) => empty($p['revoked']) && empty($p['expired'])));
    $vCount = count($versions);                  // U9: the versions kept, not the head number (C6 prunes)
    // ‹ › beside the version menu (claude.ai's arrows, owner 2026-11-23): the kept versions only.
    $kept = collect($versions)->map(fn ($v) => (int) ($v['n'] ?? 0))->filter()->sort()->values();
    $prevN = $kept->filter(fn ($k) => $k < $n)->last();
    $nextN = $kept->first(fn ($k) => $k > $n);
    $versionHref = fn ($k) => route('ask.artifact', $k === $head ? ['artifact' => $artifact['id']] : ['artifact' => $artifact['id'], 'version' => $k]);
    $deleteConfirm = 'Delete “' . $artifact['title'] . '”, its ' . $vCount . ' ' . ($vCount === 1 ? 'version' : 'versions')
        . ' and its own chat of changes? This cannot be undone.'
        . ($share !== 'private' ? ' Its link stops working' . (!empty($artifact['embed_origins']) ? ', and so do its embeds on ' . implode(', ', $artifact['embed_origins']) : '') . '.' : '')
        . ($livePreviews ? ' ' . $livePreviews . ' preview ' . ($livePreviews === 1 ? 'link stops' : 'links stop') . ' working.' : '')
        . ($from ? ' The chat you saved it from is kept.' : '');
@endphp
{{-- With its chat (owner, 2026-11-23: "copy the claude.ai design approach"): two panes, the
     chat full height on the left with its composer at the bottom, a divider to drag, the
     artifact on the right. Without it (an old version, or chat off): one column. --}}
<x-db.workspace section="chat" :width="$withChat ? null : '1040px'" :flush="$withChat" :rail="$withChat ? 'icons' : null">
@if ($withChat)
<div class="db-art-app" id="artApp">
    @include('ask.partials.artifact-chat', ['head' => $head])
    <div class="db-art-main" id="artMain">
@endif
    <a href="{{ route('ask.artifacts') }}" class="db-btn db-btn-ghost db-btn-sm mb-2"><i class="bi bi-arrow-left" aria-hidden="true"></i> Artifacts</a>
    <div class="db-art-head">
        <div class="db-art-name">
            <h1 class="mb-1"><i class="bi bi-{{ $isDoc ? 'file-earmark-text' : 'table' }}" aria-hidden="true"></i> {{ $artifact['title'] }}</h1>
            <p class="db-art-from">
                @if ($from)
                    From the chat <a href="{{ route('ask.conversation', ['conversation' => $from]) }}">{{ $chatTitle ?? 'Open the chat' }}</a>
                @elseif ($chatGone)
                    Its chat was deleted; the artifact stays.
                @else
                    A copy, not tied to a chat.
                @endif
                <span class="db-art-private"><i class="bi bi-{{ $shareIcon }}" aria-hidden="true"></i> {{ $shareLabel }}</span>
            </p>
        </div>
        <div class="db-art-actions">
            {{-- Versions (each change is a new one; Restore comes with the controls, B1). --}}
            <div class="db-art-versions">
            @if ($kept->count() > 1)
                @if ($prevN)
                    <a class="db-btn db-btn-sm db-btn-ghost db-art-vstep" href="{{ $versionHref($prevN) }}" aria-label="Version {{ $prevN }}, the one before" title="Version {{ $prevN }}"><i class="bi bi-chevron-left" aria-hidden="true"></i></a>
                @else
                    <span class="db-btn db-btn-sm db-btn-ghost db-art-vstep is-off" aria-hidden="true"><i class="bi bi-chevron-left"></i></span>
                @endif
            @endif
            <details class="db-chat-menu db-art-menu">
                <summary class="db-btn db-btn-sm db-btn-ghost"><i class="bi bi-clock-history" aria-hidden="true"></i> Version {{ $n }} of {{ $head }}</summary>
                <div class="db-chat-menu-panel">
                    @foreach ($versions as $ver)
                        @php $vn = (int) ($ver['n'] ?? 0); @endphp
                        <a class="db-chat-menu-item{{ $vn === $n ? ' is-on' : '' }}" href="{{ route('ask.artifact', $vn === $head ? ['artifact' => $artifact['id']] : ['artifact' => $artifact['id'], 'version' => $vn]) }}">
                            Version {{ $vn }} · {{ $made[$ver['made_by'] ?? ''] ?? 'Changed' }}</a>
                    @endforeach
                </div>
            </details>
            @if ($kept->count() > 1)
                @if ($nextN)
                    <a class="db-btn db-btn-sm db-btn-ghost db-art-vstep" href="{{ $versionHref($nextN) }}" aria-label="Version {{ $nextN }}, the one after" title="Version {{ $nextN }}"><i class="bi bi-chevron-right" aria-hidden="true"></i></a>
                @else
                    <span class="db-btn db-btn-sm db-btn-ghost db-art-vstep is-off" aria-hidden="true"><i class="bi bi-chevron-right"></i></span>
                @endif
            @endif
            </div>
            {{-- C2: Share. Viewers see one pinned version; edits stay private until Update. --}}
            <details class="db-chat-menu db-art-menu db-art-share"@if (session('shareLink') || session('previewLink') || session('embedError')) open data-keep-open @endif>
                <summary class="db-btn db-btn-sm db-btn-primary"><i class="bi bi-share" aria-hidden="true"></i> Share</summary>
                <div class="db-chat-menu-panel db-art-share-panel">
                    {{-- U4: a link shown ONCE sits inside the panel that opens over the page, never under it. --}}
                @if (session('shareLink'))
                    {{-- Shown ONCE: the api keeps only the link's hash. --}}
                    <div class="db-alert db-alert-info db-art-share-link" role="status"><i class="bi bi-link-45deg" aria-hidden="true"></i>
                        <div class="db-alert-body">
                            <label for="artShareLink">The link (shown only once)</label>
                            <input id="artShareLink" type="text" readonly data-fresh-link value="{{ session('shareLink') }}" onfocus="this.select()">
                            <button type="button" class="db-btn db-btn-sm db-btn-outline" data-copy="#artShareLink"
                                    onclick="var i=document.querySelector(this.dataset.copy);i.select();navigator.clipboard&&navigator.clipboard.writeText(i.value);this.textContent='Copied';">Copy</button>
                        </div></div>
                @endif
                @if (session('previewLink'))
                    <div class="db-alert db-alert-info db-art-share-link" role="status"><i class="bi bi-eye" aria-hidden="true"></i>
                        <div class="db-alert-body">
                            <label for="artPreviewLink">The preview link (shown only once)</label>
                            <input id="artPreviewLink" type="text" readonly data-fresh-link value="{{ session('previewLink') }}" onfocus="this.select()">
                            <button type="button" class="db-btn db-btn-sm db-btn-outline" data-copy="#artPreviewLink"
                                    onclick="var i=document.querySelector(this.dataset.copy);i.select();navigator.clipboard&&navigator.clipboard.writeText(i.value);this.textContent='Copied';">Copy</button>
                        </div></div>
                @endif
                    @if ($restricted)
                        <p class="db-art-hint">It uses a project's members-only material or data that is not public, so it can't be shared by link.{{ $previewable ? ' A preview link for its project\'s members still works.' : '' }}</p>
                    @else
                        {{-- U7 (re-review 2026-11-23): narrowing to signed-in users drops the embeds: asked first. --}}
                        <form method="post" action="{{ route('ask.artifact.share', ['artifact' => $artifact['id']]) }}" class="db-art-share-form"
                              @if (!empty($artifact['embed_origins'])) data-embeds="{{ implode(', ', $artifact['embed_origins']) }}"
                              onsubmit="return this.level.value !== 'link' || confirm('Only a link for anyone can be embedded, so ' + this.dataset.embeds + ' will stop showing it. Continue?');" @endif>
                            @csrf
                            <fieldset>
                                <legend class="db-chat-menu-label">Who can open it</legend>
                                <label><input type="radio" name="level" value="link" @checked($share === 'link' || $share === 'private')> Signed-in Databook users with the link</label>
                                <label><input type="radio" name="level" value="public" @checked($share === 'public')> Anyone with the link</label>
                            </fieldset>
                            {{-- E5: viewers see the newest version at once, instead of the one shared. --}}
                            <input type="hidden" name="latest_set" value="1">
                            @if (!empty($artifact['embed_origins']))<input type="hidden" name="had_embeds" value="1">@endif
                            <label><input type="checkbox" name="latest" value="1" @checked($shareLatest)> Always show the newest version (each change is shared at once)</label>
                            @if ($share === 'private')
                                <p class="db-art-hint">It shows version {{ $head }} as it is now. Later edits stay private until you update it, unless the newest is always shown. Search engines are asked not to list it.</p>
                                <button type="submit" class="db-btn db-btn-primary db-btn-sm">Create link</button>
                            @else
                                <button type="submit" class="db-btn db-btn-outline db-btn-sm">Save who can open it</button>
                            @endif
                        </form>
                        @if ($share !== 'private')
                            <div class="db-chat-menu-sep" role="separator"></div>
                            <p class="db-art-hint">{{ $shareLatest ? 'Viewers always see the newest version, ' . $head . '.' : 'Viewers see version ' . $sharedV . '. You are on version ' . $head . '.' }}</p>
                            @if ($sharedV !== $head && !$shareLatest)
                                <form method="post" action="{{ route('ask.artifact.share.update', ['artifact' => $artifact['id']]) }}">
                                    @csrf
                                    <button type="submit" class="db-btn db-btn-primary db-btn-sm">Update shared version</button>
                                </form>
                            @endif
                            <form method="post" action="{{ route('ask.artifact.share', ['artifact' => $artifact['id']]) }}"
                                  data-confirm="Make a new link? The old link stops working at once{{ !empty($artifact['embed_origins']) ? ', and so does every embed of it on other sites' : '' }}. The new one shows {{ $shareLatest ? 'the newest version' : 'version ' . $sharedV }}, as the old one did."
                                  onsubmit="return confirm(this.dataset.confirm);">
                                @csrf
                                <input type="hidden" name="level" value="{{ $share }}">
                                <input type="hidden" name="new_link" value="1">
                                <button type="submit" class="db-chat-menu-item"><i class="bi bi-arrow-repeat" aria-hidden="true"></i> Make a new link (lost it?)</button>
                            </form>
                            @if ($share === 'public')
                                {{-- E2: other sites that may show it, in an <iframe> (cookie-less, framed only by these). --}}
                                <form method="post" action="{{ route('ask.artifact.share.embed', ['artifact' => $artifact['id']]) }}" class="db-art-share-form">
                                    @csrf
                                    @if (session('shareLink'))<input type="hidden" name="link" value="{{ session('shareLink') }}">@endif
                                    <label for="artEmbed">Let these sites embed it</label>
                                    <textarea id="artEmbed" name="origins" rows="2" class="form-control form-control-sm" aria-describedby="artEmbedHint{{ session('embedError') ? ' artEmbedError' : '' }}"@if (session('embedError')) aria-invalid="true" @endif>{{ session('embedOrigins', implode("\n", $artifact['embed_origins'] ?? [])) }}</textarea>
                                    <p class="db-art-hint" id="artEmbedHint">One site per line, like https://example.org.</p>
                                    @if (session('embedError'))<p class="db-art-hint is-error" id="artEmbedError" role="alert">{{ session('embedError') }}</p>@endif
                                    <button type="submit" class="db-btn db-btn-outline db-btn-sm">Save sites</button>
                                </form>
                                @if (!empty($artifact['embed_origins']))
                                    @php $embedSrc = session('shareLink') ? session('shareLink') . '/embed' : 'YOUR-LINK/embed'; @endphp
                                    <label for="artEmbedCode" class="db-art-hint">{{ session('shareLink') ? 'Embed code' : 'Embed code (put your link where it says YOUR-LINK)' }}</label>
                                    <input id="artEmbedCode" type="text" readonly class="form-control form-control-sm font-monospace" onfocus="this.select()"
                                           value="{{ '<iframe src="' . $embedSrc . '" title="' . e($artifact['title']) . ' (Databook)" width="100%" height="600" style="border:0" loading="lazy" referrerpolicy="no-referrer"></iframe>' }}">
                                @endif
                            @endif
                            <form method="post" action="{{ route('ask.artifact.share.stop', ['artifact' => $artifact['id']]) }}"
                                  data-confirm="Stop sharing? The link stops working at once and never works again."
                                  onsubmit="return confirm(this.dataset.confirm);">
                                @csrf
                                <button type="submit" class="db-chat-menu-item is-danger"><i class="bi bi-x-circle" aria-hidden="true"></i> Stop sharing</button>
                            </form>
                        @endif
                    @endif
                    @if ($previewable)
                        <div class="db-chat-menu-sep" role="separator"></div>
                        <p class="db-chat-menu-label">Preview links</p>
                        <p class="db-art-hint">A frozen copy of version {{ $head }} for a reviewer: not published, and it expires.{{ $restricted ? ' Only members of its project can open it.' : '' }}</p>
                        <form method="post" action="{{ route('ask.artifact.previews', ['artifact' => $artifact['id']]) }}" class="db-art-share-form">
                            @csrf
                            <label for="pvLabel">Label (optional)</label>
                            <input id="pvLabel" name="label" type="text" maxlength="120" placeholder="For the editor">
                            <label for="pvDays">Expires after</label>
                            <select id="pvDays" name="days">
                                <option value="1">1 day</option>
                                <option value="7" selected>7 days</option>
                                <option value="30">30 days</option>
                            </select>
                            <button type="submit" class="db-btn db-btn-outline db-btn-sm">Create preview link</button>
                        </form>
                        @if ($previewList)
                            <ul class="db-art-previews">
                                @foreach ($previewList as $pv)
                                    @php
                                        $pvState = !empty($pv['revoked']) ? 'Revoked' : (!empty($pv['expired']) ? 'Expired'
                                            : 'Expires ' . (\App\Custom\SharedPage::date($pv['expires_at'] ?? null) ?? ''));
                                        $pvOpened = !empty($pv['last_opened_at']) ? 'opened ' . (int) ($pv['opens'] ?? 0) . '×, last ' . \App\Custom\SharedPage::date($pv['last_opened_at']) : 'not opened yet';
                                        $pvLive = empty($pv['revoked']) && empty($pv['expired']);
                                    @endphp
                                    <li>
                                        <span>{{ $pv['label'] ?: 'Preview of version ' . (int) ($pv['version'] ?? 0) }} · {{ $pvState }} · {{ $pvOpened }}</span>
                                        @if ($pvLive)
                                            <form method="post" action="{{ route('ask.artifact.preview.revoke', ['artifact' => $artifact['id'], 'preview' => (int) $pv['id']]) }}"
                                                  data-confirm="Revoke {{ $pv['label'] ? '“' . $pv['label'] . '”' : 'this preview link' }}? Whoever has it can no longer open it." onsubmit="return confirm(this.dataset.confirm);">
                                                @csrf
                                                <button type="submit" class="db-btn db-btn-ghost db-btn-sm">Revoke</button>
                                            </form>
                                        @endif
                                    </li>
                                @endforeach
                            </ul>
                        @endif
                    @endif
                </div>
            </details>
            {{-- C1: the shared page's exact template, for its owner only; nothing is shared. --}}
            <a class="db-btn db-btn-sm db-btn-outline" href="{{ route('ask.artifact.preview', $old ? ['artifact' => $artifact['id'], 'version' => $n] : ['artifact' => $artifact['id']]) }}"><i class="bi bi-eye" aria-hidden="true"></i> Preview</a>
            @if ($isDoc)
                <a class="db-btn db-btn-sm db-btn-outline" href="{{ route('ask.artifact.download', ['artifact' => $artifact['id']]) }}"><i class="bi bi-download" aria-hidden="true"></i> Download</a>
            @endif
            <details class="db-chat-menu db-art-menu">
                <summary class="db-btn db-btn-sm db-btn-ghost" aria-label="More for {{ $artifact['title'] }}"><i class="bi bi-three-dots" aria-hidden="true"></i></summary>
                <div class="db-chat-menu-panel">
                    <form method="post" action="{{ route('ask.artifact.rename', ['artifact' => $artifact['id']]) }}" class="db-art-rename">
                        @csrf
                        <label for="artTitle" class="db-chat-menu-label">Rename</label>
                        <input id="artTitle" name="title" type="text" maxlength="200" required value="{{ $artifact['title'] }}">
                        <button type="submit" class="db-btn db-btn-primary db-btn-sm">Save name</button>
                    </form>
                    <div class="db-chat-menu-sep" role="separator"></div>
                    <form method="post" action="{{ route('ask.artifact.copy', ['artifact' => $artifact['id']]) }}">
                        @csrf
                        <button type="submit" class="db-chat-menu-item"><i class="bi bi-copy" aria-hidden="true"></i> Make a copy</button>
                    </form>
                    <form method="post" action="{{ route('ask.artifact.delete', ['artifact' => $artifact['id']]) }}"
                          data-confirm="{{ $deleteConfirm }}"
                          onsubmit="return confirm(this.dataset.confirm);">
                        @csrf
                        <button type="submit" class="db-chat-menu-item is-danger"><i class="bi bi-trash" aria-hidden="true"></i> Delete</button>
                    </form>
                </div>
            </details>
        </div>
    </div>

    @if (session('askStatus'))
        <div class="db-alert db-alert-success" role="status"><i class="bi bi-check-circle" aria-hidden="true"></i>
            <div class="db-alert-body">{{ session('askStatus') }}</div></div>
    @endif
    @if (session('askError'))
        <div class="db-alert db-alert-danger" role="alert"><i class="bi bi-exclamation-circle" aria-hidden="true"></i>
            <div class="db-alert-body">{{ session('askError') }}</div></div>
    @endif
    @if ($old)
        <div class="db-alert db-alert-info" role="status"><i class="bi bi-clock-history" aria-hidden="true"></i>
            <div class="db-alert-body">You are looking at version {{ $n }}. <a href="{{ route('ask.artifact', ['artifact' => $artifact['id']]) }}">See the newest, version {{ $head }}</a>,
                or bring this one back as the newest:
                <form method="post" action="{{ route('ask.artifact.restore', ['artifact' => $artifact['id'], 'n' => $n]) }}" class="d-inline">
                    @csrf
                    <button type="submit" class="db-btn db-btn-outline db-btn-sm"><i class="bi bi-arrow-counterclockwise" aria-hidden="true"></i> Restore version {{ $n }}</button>
                </form></div></div>
    @endif
    @if (!empty($artifact['link_stopped_at']) && $share === 'private')
        {{-- U8 (re-review 2026-11-23): Databook stopped its link; the owner is told, and may share it again. --}}
        <div class="db-alert db-alert-info" role="note"><i class="bi bi-info-circle" aria-hidden="true"></i>
            <div class="db-alert-body">Databook stopped this artifact's link on {{ \App\Custom\SharedPage::date($artifact['link_stopped_at']) }},
                usually after a report. It is private now; you may share it again with a new link.</div></div>
    @endif
    @if (!empty($artifact['restricted']))
        <p class="db-art-note"><i class="bi bi-kanban" aria-hidden="true"></i> This holds a project's members-only material, so it can never get a public link.</p>
    @endif

    @if ($share !== 'private' && $shareLatest && !$old)
        {{-- U6: while the newest is always shown, every change here is public at once. --}}
        <div class="db-alert db-alert-warning" role="note"><i class="bi bi-broadcast" aria-hidden="true"></i>
            <div class="db-alert-body">{{ $share === 'public' ? 'Anyone with its link' : 'Signed-in users with its link' }}{{ !empty($artifact['embed_origins']) ? ', and the sites that embed it,' : '' }}
                always see the newest version: every change you make here is shared at once.</div></div>
    @endif
    <div class="db-art-layout">
    <div class="db-art-body">
        @if ($isDoc)
            {{-- The chat's written answer: an AI's words, checked against its sources. --}}
            <div class="db-art-tag">@include('sub.analysis-tag', ['tagBody' => 'Written by Ask Databook, an AI model, from the lookups listed under Sources' . ((($version['made_by'] ?? '') === 'chat') ? ' and those made while changing it in its chat' : '') . '. A sentence carrying a figure no source returned was removed, and is listed below.'])</div>
            @if ($draft ?? null)
                <div class="db-alert db-alert-info" role="status"><i class="bi bi-eye" aria-hidden="true"></i>
                    <div class="db-alert-body">Preview of your text: nothing is saved yet. Save it below, or leave the page to drop it.</div></div>
            @elseif ($humanEdited ?? false)
                <p class="db-art-edited"><i class="bi bi-pencil" aria-hidden="true"></i> Edited by its author: figures typed in by hand are not checked against a source.</p>
            @endif
            <div class="db-art-doc">{!! $body !!}</div>
            @unless ($old)
                {{-- B5: the owner types into the text (owner decision 5). Stored as Markdown and rendered
                     with its HTML escaped, like the model's; the version says it was edited by hand. --}}
                <details class="db-art-controls db-art-edit"@if ($draft ?? null) open @endif>
                    <summary><i class="bi bi-pencil-square" aria-hidden="true"></i> Edit the text yourself</summary>
                    <form method="post" action="{{ route('ask.artifact.text', ['artifact' => $artifact['id']]) }}" class="db-art-controls-form">
                        @csrf
                        <input type="hidden" name="base_version" value="{{ $draft ?? $head }}">
                        <label for="artText" class="visually-hidden">The text, in Markdown</label>
                        <textarea id="artText" name="body_md" rows="14" maxlength="60000" required aria-describedby="artTextHint">{{ $bodyMd }}</textarea>
                        <p class="db-art-hint" id="artTextHint">Markdown: **bold**, - a list item, [a link](https://…). Saving makes a new version marked "Edited by its author"; figures you type are not checked.</p>
                        <div class="db-art-edit-actions">
                            <button type="submit" name="action" value="preview" class="db-btn db-btn-outline db-btn-sm">Preview</button>
                            <button type="submit" name="action" value="save" class="db-btn db-btn-primary db-btn-sm">Save as a new version</button>
                        </div>
                    </form>
                </details>
            @endunless
            @if ($removed)
                <details class="db-ask-removed">
                    <summary>{{ count($removed) }} {{ count($removed) === 1 ? 'sentence' : 'sentences' }} removed: a figure no source returned</summary>
                    <ul>@foreach ($removed as $r)<li>{{ $r }}</li>@endforeach</ul>
                </details>
            @endif
            @foreach ($docTables as $t)
                @include('ask.partials.artifact-shown', ['shown' => $t['table'], 'info' => $t['info'], 'tableId' => $t['info']['id'], 'old' => $old, 'head' => $head])
            @endforeach
            @if ($sources)
                <h2 class="h5 mt-4">Sources</h2>
                <ol class="db-art-sources">
                    @foreach ($sources as $s)
                        <li id="src-{{ $s['n'] }}" value="{{ $s['n'] }}">
                            @if ($s['link'])<a href="{{ $s['link'] }}" rel="noopener nofollow">{{ $s['title'] }}</a>@else{{ $s['title'] }}@endif
                        </li>
                    @endforeach
                </ol>
            @endif
        @elseif ($table)
            @include('ask.partials.artifact-shown', ['shown' => $table, 'info' => $tableView, 'tableId' => null, 'old' => $old, 'head' => $head])
            <div class="db-art-asof-row">
                @if ($asOfLabel)
                    <p class="db-art-asof">Data as of {{ $asOfLabel }}.</p>
                @endif
                @if (($rerunnable ?? false) && !$old)
                    {{-- B3: the same lookup again, for today's data (a new version; no model). --}}
                    <form method="post" action="{{ route('ask.artifact.rerun', ['artifact' => $artifact['id']]) }}">
                        @csrf
                        <input type="hidden" name="base_version" value="{{ $head }}">
                        <button type="submit" class="db-btn db-btn-outline db-btn-sm"><i class="bi bi-arrow-repeat" aria-hidden="true"></i> Run again for today's data</button>
                    </form>
                @endif
            </div>
        @else
            <div class="db-ask-notice" role="alert"><p>This version can't be shown.</p></div>
        @endif
        {{-- Ratings (docs/ASK-FEEDBACK-PLAN.md F2): of THIS version; sending shares it with the reviewers. --}}
        <details class="db-art-controls db-art-rate mt-3"@if (old('rating')) open @endif>
            <summary><i class="bi bi-hand-thumbs-up" aria-hidden="true"></i> Rate this version</summary>
            <form method="post" action="{{ route('ask.artifact.rate', ['artifact' => $artifact['id']]) }}" class="db-art-controls-form">
                @csrf
                <input type="hidden" name="version" value="{{ $n }}">
                <fieldset><legend class="small mb-1">Was it useful?</legend>
                    <label class="me-3"><input type="radio" name="rating" value="up" required @checked(old('rating') === 'up')> 👍 Yes</label>
                    <label><input type="radio" name="rating" value="down" @checked(old('rating') === 'down')> 👎 No</label>
                </fieldset>
                <fieldset><legend class="small mb-1">If not, what went wrong?</legend>
                    @foreach (\App\Http\Controllers\AskFeedback::REASONS as $rk => $rl)
                        <label class="me-3 small"><input type="checkbox" name="reasons[]" value="{{ $rk }}" @checked(in_array($rk, (array) old('reasons', []), true))> {{ $rl }}</label>
                    @endforeach
                </fieldset>
                <label for="artRateComment" class="small">A comment (optional)</label>
                <textarea id="artRateComment" name="comment" rows="2" maxlength="2000" aria-describedby="artRateNote">{{ old('comment') }}</textarea>
                <p class="db-art-hint" id="artRateNote">Sending shares this version with Databook's reviewers, who read every rating.
                    <a href="{{ route('my.feedback') }}">My feedback</a> shows what comes of it.</p>
                <button type="submit" class="db-btn db-btn-primary db-btn-sm">Send rating</button>
            </form>
        </details>
    </div>
    </div>
@if ($withChat)
    </div>{{-- .db-art-main --}}
</div>{{-- .db-art-app --}}
@endif
</x-db.workspace>
@endsection

@section('scripts')
{{-- A2: Esc, a click outside, or focus leaving closes the Versions, Share and More menus. --}}
<script src="{{ asset('js/ask-list.js') }}?v={{ filemtime(public_path('js/ask-list.js')) }}" defer></script>
<script src="{{ asset('js/db-split.js') }}?v={{ filemtime(public_path('js/db-split.js')) }}" defer></script>
@endsection
