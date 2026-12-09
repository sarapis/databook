{{-- What the school project tiles count and where it comes from: ONE owner for the
     /schools tiles, a school district's tiles and a school's profile. The figures are
     api modules/schoolfigures.projects_sql: every project, budget and spending figure is
     the SCA schedules file; only "under construction now" is the SCA's other list.
     Reviewer feedback (2026-10-22): define Projects and link the figures' sources. --}}
<p class="text-muted small mb-0 {{ $class ?? '' }}">
	<x-db.term slug="school-capital-project">Projects</x-db.term> are the School Construction Authority's, counted once each from its
	<a href="https://data.cityofnewyork.us/d/2xh6-psuq" target="_blank" rel="noopener">Capital Project Schedules and Budgets</a>,
	which every project, budget and spending figure here reads. Projects under construction now come from its
	<a href="https://data.cityofnewyork.us/d/8586-3zfm" target="_blank" rel="noopener">Active Projects Under Construction</a>.
</p>
