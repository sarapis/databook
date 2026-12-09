{{-- A manager's "View as" (design study 2026-11-21, D1): see this site's pages as a member or
     as the public sees them. The api only ever narrows; the choice lasts for this site until
     changed (ProjectSite::viewAs). Needs: $va = ['as' => null|'member'|'public', 'project' => slug]. --}}
@php
    $vaNow = $va['as'] ?? null;
    $vaNote = ['member' => 'You are seeing this site as a member sees it: no manager tools, no drafts.',
               'public' => 'You are seeing this site as the public sees it: signed out, no members-only pages.'][$vaNow] ?? null;
    $vaBack = request()->getRequestUri();
@endphp
<div class="ps-viewas{{ $vaNow ? ' is-narrowed' : '' }}" role="region" aria-label="View as">
    <span class="ps-viewas-label"><i class="bi bi-eye" aria-hidden="true"></i> View as</span>
    @foreach (['manager' => 'Manager', 'member' => 'Member', 'public' => 'Public'] as $key => $label)
        @php $on = ($vaNow ?? 'manager') === $key; @endphp
        <form method="post" action="{{ route('project-site.view-as', ['project' => $va['project']]) }}">
            @csrf
            <input type="hidden" name="as" value="{{ $key }}">
            <input type="hidden" name="back" value="{{ $vaBack }}">
            <button type="submit" class="ps-viewas-btn{{ $on ? ' is-on' : '' }}"@if ($on) aria-pressed="true"@else aria-pressed="false"@endif>{{ $label }}</button>
        </form>
    @endforeach
    @if ($vaNote)
        <span class="ps-viewas-note">{{ $vaNote }}</span>
    @endif
</div>
