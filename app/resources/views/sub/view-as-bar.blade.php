{{-- View as (App\Identity\ViewAs): while an admin sees Databook as one person sees it, a
     bar along the bottom of EVERY page says whose view this is and ends it in one click.
     Included first thing in every <body> (test_view_as_bar.py checks each layout). The
     class on <html> makes room for it (databook-components.css, "View as"). --}}
@if (!empty($me['viewing_as']))
@php
    $vaGrants = array_map(fn ($g) => $g['role'] . (($p = \App\Custom\WorkspaceProjects::scopeProject($g['scope'] ?? null)) ? " on $p" : ''),
                          (array) ($me['grants'] ?? []));
    $vaWhat = $vaGrants ? 'grants: ' . implode(', ', $vaGrants) : 'registered, no grant';
    $vaUntil = \Illuminate\Support\Carbon::createFromTimestamp($me['viewing_as']['expires_at'])
        ->timezone('America/New_York')->format('g:i a');
@endphp
{{-- A lean page under a strict CSP (layouts/shared, $leanPage) sets the class on <html> itself. --}}
@unless ($leanPage ?? false)
<script>document.documentElement.classList.add('db-viewing-as');</script>
@endunless
<div class="db-viewas" role="status" aria-live="polite" data-viewing-as="{{ $me['id'] }}">
	<span class="db-viewas-text"><i class="bi bi-eye-fill" aria-hidden="true"></i>
		<span>Viewing as <strong>{{ $me['name'] }}</strong> ({{ $vaWhat }}). Read-only: nothing you do here changes anything. Ends at {{ $vaUntil }}.</span></span>
	<form method="post" action="{{ route('view-as.stop') }}">
		@csrf
		<button type="submit" class="db-btn db-btn-sm db-btn-primary"><i class="bi bi-x-circle me-1"></i>Stop viewing</button>
	</form>
</div>
@endif
