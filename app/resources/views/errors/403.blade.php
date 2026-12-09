@extends('layout')

{{-- Every 403 the workspace raises: RequireWorkspaceRole (a signed-in person
     without the section's role, e.g. a new sign-up opening /review
     before approval) and PeopleAdmin::refuse. It used to be Laravel's bare
     "403 | Forbidden" page, with no header and no way on. --}}

@php $pagetitle = 'No access'; @endphp

@section('head')
	<meta name="description" content="This page is open only to people with access to it on Databook." />
	<meta name="robots" content="noindex" />
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
@php
	// A refusal under /my/projects/{project}/… names the project (docs/ACCESS-MODEL-PLAN.md):
	// [slug, label, the level the person holds there: manager, member or null].
	$deniedSlug = (string) (request()->route()?->parameter('project') ?? '');
	$deniedProject = null;
	if ($deniedSlug !== '' && config('identity.enabled') && \App\Custom\WorkspaceProjects::isProject($deniedSlug))
		$deniedProject = [$deniedSlug, \App\Custom\WorkspaceProjects::labels()[$deniedSlug] ?? $deniedSlug,
			\App\Custom\WorkspaceProjects::manager(request()->attributes->get('me'), $deniedSlug) ? 'manager'
				: (\App\Custom\WorkspaceProjects::member(request()->attributes->get('me'), $deniedSlug) ? 'member' : null)];
@endphp
<div class="inner_container">
	<div class="container" style="padding-top: var(--db-space-5); padding-bottom: var(--db-space-5);">

		<div class="db-empty" style="max-width: 640px; margin: 0 auto;">
			<div class="db-empty-icon"><i class="bi bi-lock"></i></div>
			{{-- View as (App\Identity\ViewAs): a write refused because the view is read-only says
			     so. A role refusal is drawn exactly as the viewed person would get it. --}}
			@if (!empty($me['viewing_as']) && isset($exception) && str_contains($exception->getMessage(), 'viewing as'))
				<div class="db-empty-title" style="font-size: var(--db-text-xl);">Nothing can be changed while viewing as {{ $me['name'] }}</div>
				<p class="db-empty-text" style="max-width: 50ch; margin: 0 auto var(--db-space-3);">
					View as is read-only. Stop viewing (the bar along the bottom) to make changes as yourself.
				</p>
			@elseif ($deniedProject)
				{{-- A project's own page (its site, members, moderation): the access model's words
				     (docs/ACCESS-MODEL-PLAN.md): the project's Managers decide, and the way on is the
				     project itself, where a person can ask to join. --}}
				<div class="db-empty-title" style="font-size: var(--db-text-xl);">This page of {{ $deniedProject[1] }} is for its {{ $deniedProject[2] === 'manager' ? 'Project admins' : 'Managers' }}</div>
				<p class="db-empty-text" style="max-width: 50ch; margin: 0 auto var(--db-space-3);">
					@if ($deniedProject[2] === 'manager')
						You are a Manager of {{ $deniedProject[1] }}. Its people and settings are for its Project admins, who can change your level.
					@elseif ($deniedProject[2] === 'member')
						You are a Member of {{ $deniedProject[1] }}. Editing its site and deciding its queues is for its Managers;
						a Project admin can make you one.
					@else
						Editing its site and deciding its queues is for its Managers. Open the project to ask to join it.
					@endif
				</p>
			@else
				<div class="db-empty-title" style="font-size: var(--db-text-xl);">This page needs a role your account doesn't have</div>
				<p class="db-empty-text" style="max-width: 50ch; margin: 0 auto var(--db-space-3);">
					A site admin or a project's Managers open these pages by giving your account access.
					If you've just signed up, join a project from its page, or ask the person who invited you.
				</p>
			@endif
			<div class="d-flex flex-wrap justify-content-center gap-2">
				@if ($deniedProject)
					<a href="{{ route('my.project', ['project' => $deniedProject[0]]) }}" class="db-btn db-btn-primary"><i class="bi bi-people me-1"></i>Open {{ $deniedProject[1] }}</a>
				@endif
				{{-- /my 404s while identity is off --}}
				@if (config('identity.enabled'))
					<a href="{{ route('my.dashboard') }}" class="db-btn {{ $deniedProject ? 'db-btn-outline' : 'db-btn-primary' }}"><i class="bi bi-person-circle me-1"></i>Your feed</a>
				@endif
				<a href="{{ route('root') }}" class="db-btn db-btn-outline"><i class="bi bi-house-door me-1"></i>Go home</a>
			</div>
		</div>

	</div>
</div>
@endsection
