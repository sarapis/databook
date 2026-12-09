{{-- The capital storyscroller's teaser at the top of /projects: its opening words
     (App\Custom\CapitalStoryOpening, shared with the full story) and the way into the
     full story on /projects/about. Owner, 2026-10-23: a reviewer wanted the story back
     at the top of /projects, collapsible; the full story is ten screens of pinned
     scenes ahead of the page's filters, map and table, so /projects carries a short,
     collapsible opening that opens it instead.
     ⚠ "Hide" is remembered per browser (localStorage, wrapped: a private window or
     blocked storage just shows the teaser). The state is applied by the script right
     after the markup, before paint, so a hidden teaser never flashes open. --}}
<section class="db-card cs-teaser mb-4" id="capitalTeaser" aria-labelledby="capitalTeaserTitle">
	<div class="cs-teaser-open" id="capitalTeaserOpen">
		<div class="cs-teaser-head">
			<div class="db-eyebrow cs-teaser-eyebrow">{{ \App\Custom\CapitalStoryOpening::EYEBROW }}</div>
			<button type="button" class="db-btn db-btn-ghost db-btn-sm" data-cs-teaser-hide aria-controls="capitalTeaserOpen" aria-expanded="true">Hide <i class="bi bi-chevron-up" aria-hidden="true"></i></button>
		</div>
		<h2 class="cs-teaser-title" id="capitalTeaserTitle">{{ \App\Custom\CapitalStoryOpening::HEADLINE }}</h2>
		<p class="cs-teaser-lead">{{ \App\Custom\CapitalStoryOpening::LEAD }}</p>
		<a class="db-btn db-btn-primary" href="{{ route('capital') }}">Read the introduction <i class="bi bi-arrow-right" aria-hidden="true"></i></a>
	</div>
	<button type="button" class="cs-teaser-show" data-cs-teaser-show aria-controls="capitalTeaserOpen" aria-expanded="false" hidden>
		Show the introduction to the capital program <i class="bi bi-chevron-down" aria-hidden="true"></i>
	</button>
</section>
<script>
	(function () {
		var KEY = 'db-capital-teaser-hidden';
		var root = document.getElementById('capitalTeaser');
		var open = document.getElementById('capitalTeaserOpen');
		var hideBtn = root.querySelector('[data-cs-teaser-hide]');
		var showBtn = root.querySelector('[data-cs-teaser-show]');
		function set(hidden, remember) {
			open.hidden = hidden;
			showBtn.hidden = !hidden;
			root.classList.toggle('is-collapsed', hidden);
			hideBtn.setAttribute('aria-expanded', hidden ? 'false' : 'true');
			showBtn.setAttribute('aria-expanded', hidden ? 'false' : 'true');
			if (remember) {
				try { if (hidden) { localStorage.setItem(KEY, '1'); } else { localStorage.removeItem(KEY); } } catch (e) {}
			}
		}
		var stored = false;
		try { stored = localStorage.getItem(KEY) === '1'; } catch (e) {}
		if (stored) { set(true, false); }
		hideBtn.addEventListener('click', function () { set(true, true); showBtn.focus(); });
		showBtn.addEventListener('click', function () { set(false, true); hideBtn.focus(); });
	})();
</script>
