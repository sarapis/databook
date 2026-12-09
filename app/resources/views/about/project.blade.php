@extends('layout')
@php $pagetitle = 'About'; @endphp

@section('head')
	<meta name="description" content="About the Databook.NYC project - normalizing, joining and serving NYC government data since 2017." />
@endsection

@section('menubar')
	@include('sub.menubar', ['active' => 'about'])
@endsection

@section('content')
<div class="inner_container">
	<div class="container" style="padding-bottom: var(--db-space-5);">

		{{-- The menu's top-level pages lead the same way (owner, 2026-11-13): <x-db.page-head>,
		     then each band under an <x-db.section-head>. --}}
		<x-db.page-head title="About" description="What Databook is, where its data comes from, and who makes it." :trail="[]" />
		<p class="db-prose" style="max-width: 90ch;">
			New York City's government has released over 3,000 datasets in the NYC Open Data portal thanks to the work of the Mayor's Office of Data Analytics (MODA). Many of these datasets are updated at regular intervals ranging from once a day to once a year. The purpose of this project is to integrate these automatically updated datasets to create an understandable view inside city government.
		</p>

		{{-- The Blog first, its three newest posts as the home page shows them; then Explore's
		     three (owner, 2026-11-09: the Styleguide moved to the Ops site). Without the CMS the
		     heading still links the Blog. --}}
		<x-db.section-head title="Blog" icon="newspaper" :more="route('blog')" more-label="More posts" />
		@include('sub.article-cards', ['articles' => $articles ?? []])

		<x-db.section-head title="Explore" icon="compass" />
		@php
			$links = [
				['url' => route('about.tables'), 'icon' => 'database',      'title' => 'Database Tables', 'desc' => 'Browse all database tables with row counts, column details, and schema information.'],
				['url' => route('about.log'),    'icon' => 'clock-history', 'title' => 'Ingestion Log',   'desc' => 'View the history of data imports, updates, and pipeline activity.'],
				['url' => route('mcp'),          'icon' => 'plug',          'title' => 'MCP',             'desc' => 'Connect to Databook via the Model Context Protocol for AI-powered data access.'],
			];
		@endphp
		<div class="row">
			@foreach($links as $l)
				<div class="col-md-4 mb-3">
					<x-db.card hoverable :href="$l['url']" class="h-100">
						<div class="db-card-title"><x-db.icon name="{{ $l['icon'] }}" class="me-2" style="color: var(--db-accent);" /> {{ $l['title'] }}</div>
						<p class="mb-0" style="color: var(--db-text-muted); font-size: var(--db-text-sm);">{{ $l['desc'] }}</p>
					</x-db.card>
				</div>
			@endforeach
		</div>

		<p class="db-prose mt-5" style="color: var(--db-text-muted); max-width: none;">
			Databook is a nonprofit project of
			<a href="https://sarapis.org" target="_blank" rel="noopener">Sarapis</a> and is not affiliated with NYC government.
		</p>

	</div>
</div>
@endsection
