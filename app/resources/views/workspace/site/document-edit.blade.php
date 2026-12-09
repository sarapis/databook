@extends('layouts.workspace')

@section('content')
{{-- One page's editor (docs/MANAGE-SITE-REDESIGN-PLAN.md §3): its title, its Markdown with a
     small toolbar, a preview built by the site's own compiler (POST .../site/preview) that
     follows the typing, the questions placed in it, and the one publish box on the right. --}}
@php
    $fixed = in_array($d['slug'], ['start', 'get-involved'], true);
    $statuses = ['published' => 'Published', 'members' => 'Members only', 'archived' => 'Archived', 'draft' => 'Back to draft'];
    $docUrl = $d['slug'] === 'start' ? route('project-site.about', ['project' => $project])
            : ($d['slug'] === 'get-involved' ? route('project-site.get-involved', ['project' => $project])
            : route('project-site.document', ['project' => $project, 'doc' => $d['slug']]));
    $heading = $fixed ? ($d['slug'] === 'start' ? 'About' : 'Get involved') : (['decision' => 'Decision', 'update' => 'Post'][$d['kind']] ?? 'Page');
    $isPost = ($d['kind'] ?? '') === 'update';
@endphp
<x-db.workspace :section="$project" width="1280px">
    @include('workspace.site._head')
    <form method="post" action="{{ route('my.project.site.document.save', ['project' => $project]) }}" id="docForm">
        @csrf
        <input type="hidden" name="doc" value="{{ $d['slug'] }}">
        <input type="hidden" name="if_updated_at" value="{{ $d['updated_at'] ?? '' }}">
        <div class="db-editor-layout">
            <div class="db-editor-main">
                <p class="db-eyebrow mb-1">Edit {{ strtolower($heading) }}</p>
                <label for="title" class="visually-hidden">Title</label>
                <input id="title" name="title" class="form-control form-control-lg mb-1" required value="{{ old('title', $d['title']) }}" placeholder="Title">
                <p class="ps-muted small mb-3">Address: <a href="{{ $docUrl }}" target="_blank" rel="noopener">{{ preg_replace('#^https?://#', '', $docUrl) }}</a></p>

                <div class="db-editor-panes">
                    <div>
                        <div class="db-md-toolbar" role="toolbar" aria-label="Formatting" aria-controls="body_md">
                            @foreach ([['bold', 'type-bold', 'Bold'], ['italic', 'type-italic', 'Italic'], ['link', 'link-45deg', 'Link'],
                                       ['h2', 'type-h2', 'Section heading'], ['h3', 'type-h3', 'Subheading'], ['ul', 'list-ul', 'Bulleted list'],
                                       ['ol', 'list-ol', 'Numbered list'], ['quote', 'quote', 'Quote']] as [$cmd, $icon, $label])
                                <button type="button" class="db-btn db-btn-ghost db-btn-sm db-btn-icon" data-md="{{ $cmd }}" title="{{ $label }}" aria-label="{{ $label }}"><x-db.icon :name="$icon" /></button>
                            @endforeach
                        </div>
                        <label for="body_md" class="visually-hidden">Text (Markdown)</label>
                        <textarea id="body_md" name="body_md" rows="28" class="form-control font-monospace db-md-text" aria-describedby="body-help">{{ old('body_md', $d['body_md']) }}</textarea>
                        <div id="body-help" class="form-text">A line like <code>@{{question:who-for}}</code> is where that question shows: move the line to move it.</div>
                        <details class="db-learn-more mt-2">
                            <summary>Markdown help</summary>
                            <dl class="db-settings-dl small mt-2">
                                <dt><code>**bold**</code></dt><dd><strong>bold</strong></dd>
                                <dt><code>*italic*</code></dt><dd><em>italic</em></dd>
                                <dt><code>[words](https://…)</code></dt><dd>a link</dd>
                                <dt><code>## Heading {#its-id}</code></dt><dd>a section; questions are placed by section, so give it an id</dd>
                                <dt><code>- item</code> or <code>1. item</code></dt><dd>a list</dd>
                                <dt><code>&gt; text</code></dt><dd>a quote</dd>
                                <dt><code>&lt;i data-figure="key"&gt;689&lt;/i&gt;</code></dt><dd>a measured number (Settings › Data figures)</dd>
                            </dl>
                        </details>
                    </div>
                    <div>
                        <div class="d-flex align-items-center gap-2 mb-2">
                            <span class="fw-semibold">Preview</span>
                            <span class="ps-muted small" id="previewState" role="status"></span>
                        </div>
                        <div id="preview" class="db-card p-3 db-prose ps-prose db-md-preview"><p class="ps-muted">The preview appears here as you type.</p></div>
                    </div>
                </div>

                <div class="mt-3">
                    <label for="reason" class="form-label">What changed <span class="ps-muted">(optional, for the history)</span></label>
                    <input id="reason" name="reason" class="form-control" value="{{ old('reason') }}">
                </div>

                @if ($placed->isNotEmpty())
                    <h2 class="h5 mt-4">Questions on this page</h2>
                    <ul class="ps-list">
                        @foreach ($placed->sortBy('number') as $q)
                            <li><a href="{{ route('my.project.site.question', ['project' => $project, 'slug' => $q['slug']]) }}">Q{{ $q['number'] }}</a>
                                {{ \Illuminate\Support\Str::limit($q['body_md'] ?? '', 110) }} @include('workspace.site._status', ['s' => $q['status']])</li>
                        @endforeach
                    </ul>
                @endif
            </div>

            <x-site.publish-box :status="$fixed ? 'published' : $d['status']" :statuses="$statuses" :fixed="$fixed"
                                :publish-as="['published' => 'Everyone who can read the site', 'members' => 'The project\'s members only']"
                                :view-url="$docUrl" :row="$d" :names="$c['names'] ?? []"
                                :history-url="route('my.project.site.history', ['project' => $project, 'kind' => 'document', 'key' => $d['slug']])">
                @if ($isPost)
                    {{-- A post (docs/PROJECT-UPDATES-PLAN.md §7): emailed ONCE, when published with this ticked. --}}
                    <div class="db-publish-box-email">
                        @if (!empty($sent) && ($sent['status'] ?? '') === 'sending')
                            <p class="small mb-1"><x-db.icon name="envelope" /> Being emailed now. @if (!empty($sent['stuck'])) <strong>It stopped part-way more than an hour ago: ask a Databook admin.</strong>@endif</p>
                        @elseif (!empty($sent) && !empty($sent['queued']))
                            <p class="small mb-1"><x-db.icon name="envelope" /> Goes out in the next daily email ({{ \App\Custom\ProjectPosts::dailyAt() }} New York time). A post is emailed once.</p>
                        @elseif (!empty($sent))
                            <p class="small mb-1"><x-db.icon name="envelope-check" /> Emailed to {{ $sent['recipients'] }} {{ \Illuminate\Support\Str::plural('subscriber', $sent['recipients']) }}
                                {{ \Illuminate\Support\Carbon::parse($sent['at'])->diffForHumans() }}. A post is emailed once.</p>
                        @elseif (!empty($mayEmail))
                            <div class="form-check small">
                                <input class="form-check-input" type="checkbox" name="email_post" value="1" id="pb-email" @checked(old('email_post'))>
                                <label class="form-check-label" for="pb-email">Also send it to {{ $subscribers ?? 0 }} {{ \Illuminate\Support\Str::plural('follower', $subscribers ?? 0) }} in the next daily email when it is published</label>
                            </div>
                        @endif
                        <button type="submit" name="intent" value="test" class="db-btn db-btn-ghost db-btn-sm mt-1" formnovalidate><x-db.icon name="send" /> Send me a test</button>
                    </div>
                @endif
                @if ($d['status'] === 'draft' && !$fixed)
                    <button type="submit" name="action" value="delete" class="db-btn db-btn-ghost db-btn-sm db-publish-box-danger" formnovalidate
                            onclick="return confirm('Delete this draft? It was never published.');">Delete draft</button>
                @endif
            </x-site.publish-box>
        </div>
    </form>

    @include('workspace.site._editor-js', ['previewDoc' => $d['slug']])
</x-db.workspace>
@endsection
