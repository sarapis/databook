{{-- <x-site.publish-box> (docs/MANAGE-SITE-REDESIGN-PLAN.md §3): the ONE publish box every Manage
     site editor has, on the right, as WordPress's: the status, what saving will do, View on
     site, who saved it last and when, History, and the item's own last actions (the slot:
     Delete a never-published draft, Retire a question).

     A draft (or a new item) offers "Save draft" and "Publish"; publishing asks who may read
     it when there is a choice ($publishAs, value => label). A live item offers its statuses
     ($statuses) and "Update". A fixed item (About, Get involved) is always published: only
     "Update". The buttons send `intent` (draft | publish | update); the controller turns it
     into the status the api is sent (ProjectSiteAdmin::intendedStatus). --}}
@props([
    'status' => 'draft',            // the item's status as saved; null for a new item
    'statuses' => [],               // a live item's choices, value => label
    'publishAs' => [],              // a draft's publish choices, value => label
    'fixed' => false,
    'viewUrl' => null,
    'row' => null,                  // the content row, for "last saved"
    'names' => [],
    'historyUrl' => null,
    'form' => null,                 // the form these buttons submit, when the box sits outside it
])
@php
    $isDraft = $status === null || $status === 'draft';
    $labels = ['draft' => 'Draft', 'published' => 'Published', 'public' => 'Published', 'members' => 'Members only',
               'archived' => 'Archived', 'open' => 'Open', 'resolved' => 'Resolved', 'hidden' => 'Hidden'];
    $attr = fn () => $form ? 'form=' . e($form) : '';
@endphp
<aside class="db-publish-box" aria-label="Publish">
    <div class="db-publish-box-head">Publish</div>
    <div class="db-publish-box-body">
        <p class="mb-2"><span class="ps-muted">Status:</span>
            <strong>{{ $status === null ? 'Not saved yet' : ($fixed ? 'Published (always)' : ($labels[$status] ?? $status)) }}</strong></p>
        @if ($row && !empty($row['updated_at']))
            <p class="mb-2 small"><span class="ps-muted">Last saved:</span>
                <span title="{{ \App\Custom\DateText::dateTime(\Illuminate\Support\Carbon::parse($row['updated_at'])) }}">{{ \Illuminate\Support\Carbon::parse($row['updated_at'])->diffForHumans() }}</span>@if (!empty($row['updated_by']) && isset($names[$row['updated_by']])) by {{ $names[$row['updated_by']] }}@endif
            </p>
        @endif
        @if ($fixed)
            <button type="submit" name="intent" value="update" class="db-btn db-btn-primary w-100" {!! $attr() !!}>Update</button>
        @elseif ($isDraft)
            @if (count($publishAs) > 1)
                <fieldset class="mb-2">
                    <legend class="small ps-muted mb-1">When published, who can read it</legend>
                    @foreach ($publishAs as $v => $l)
                        <div class="form-check">
                            <input class="form-check-input" type="radio" name="visibility" value="{{ $v }}" id="pb-vis-{{ $v }}" @checked($loop->first) {!! $attr() !!}>
                            <label class="form-check-label small" for="pb-vis-{{ $v }}">{{ $l }}</label>
                        </div>
                    @endforeach
                </fieldset>
            @endif
            <div class="d-flex gap-2">
                <button type="submit" name="intent" value="draft" class="db-btn db-btn-ghost flex-fill" {!! $attr() !!}>Save draft</button>
                <button type="submit" name="intent" value="publish" class="db-btn db-btn-primary flex-fill" {!! $attr() !!}>Publish</button>
            </div>
        @else
            <label for="pb-status" class="small ps-muted mb-1">Change the status</label>
            <select id="pb-status" name="status" class="form-select form-select-sm mb-2" {!! $attr() !!}>
                @foreach ($statuses as $v => $l)
                    <option value="{{ $v }}" @selected($status === $v)>{{ $l }}</option>
                @endforeach
            </select>
            <button type="submit" name="intent" value="update" class="db-btn db-btn-primary w-100" {!! $attr() !!}>Update</button>
        @endif
        <div class="db-publish-box-links">
            @if ($viewUrl && !$isDraft)<a href="{{ $viewUrl }}" target="_blank" rel="noopener"><x-db.icon name="box-arrow-up-right" /> View on site</a>@endif
            @if ($historyUrl)<a href="{{ $historyUrl }}"><x-db.icon name="clock-history" /> History</a>@endif
        </div>
        {{ $slot }}
    </div>
</aside>
