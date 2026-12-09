<!DOCTYPE html>
<html lang="{{ str_replace('_', '-', app()->getLocale()) }}">
{{-- The one site shell, for signed-in people in its trial (App\Custom\SiteShell;
     docs/SITE-SHELL-AND-CHAT-PLAN.md §5): the same page content inside
     <x-db.site-shell>, with the ONE left menu (SiteNav::menu, docs/ONE-MENU-PLAN.md), and
     the view's `menubar` section is not drawn. An error page's menu asks the api nothing
     ($exception). Everyone else, and every signed-out reader, gets today's design below,
     unchanged (owner, 2026-10-29: signed-out readers keep the normal site for now). --}}
@php($siteShell = \App\Custom\SiteShell::on($me ?? null))
{{-- A profile shown INSIDE a map (owner, 2026-11-19: "the user never leaves the map"): ?embed=map draws the page's
     content and scripts only, no header, menu, banner, footer or report bar; the map frame shows it in its expanded
     panel (db-map-shell.js expand()). A page marks what the map already shows (its own small map) data-embed-hide. --}}
@php($embedded = request()->query('embed') === 'map')
<head>
	@include('sub.head')
	@if ($siteShell)
	<script>try { if (localStorage.getItem('db-ws-rail') === 'collapsed') document.documentElement.classList.add('db-ws-rail-collapsed'); } catch (e) {}</script>
	@endif
</head>

@if ($embedded)
<body class="db-embedded">
	@include('sub.view-as-bar')
	<div class="loading" style="display:none;">Loading&#8230;</div>
	<main class="db-embed-main">
		@yield('content')
	</main>
	@yield('scripts')
	{{-- the section menus' dropdowns (a school's "More data", a building's sections) --}}
	@include('sub.tab-dd-script')
	<script src="{{ asset('js/db-embed.js') }}?v={{ filemtime(public_path('js/db-embed.js')) }}"></script>
</body>
@elseif ($siteShell)
<body class="db-app db-site">
	@include('sub.view-as-bar')
	<div class="loading" style="display:none;">Loading&#8230;</div>
	<x-db.site-shell :me="$me ?? null" :quiet="isset($exception)" :breadcrumbs="$breadcrumbs ?? null" :site-frame="$siteFrame ?? (isset($frame) && is_array($frame) ? $frame : null)"
		:launcher="config('identity.enabled') && config('ask.enabled')
			&& (request()->routeIs('research.digital-reform*')
				|| (request()->routeIs('orgSection') && request()->route('section') === 'digital'))">
		@if (!empty($siteFrame))
			@include('project-site._frame', ['f' => $siteFrame, 'yieldName' => 'content',
				'sideActive' => ($siteFrame['isHome'] ?? false) ? 'home' : 'artifacts'])
		@else
			@yield('content')
		@endif
		@include('sub.report-problem')
	</x-db.site-shell>
	<div id="return-to-top" style="display:none;">
		<a href="#" onclick="topFunction()" aria-label="Return to top"><i class="bi bi-arrow-up"></i></a>
	</div>
	@yield('scripts')
	@include('sub.tab-dd-script')
	<script src="{{ asset('js/db-project-trail.js') }}?v={{ filemtime(public_path('js/db-project-trail.js')) }}" defer></script>
</body>
@else
<body>
	@include('sub.view-as-bar')
	<!-- Nonprofit Disclaimer Bar -->
	<div id="disclaimer-bar" class="db-disclaimer">
		<span class="db-disclaimer-long">Databook is a nonprofit project of <a href="https://sarapis.org" target="_blank" rel="noopener">Sarapis</a> and is not affiliated with NYC government.</span>
		<span class="db-disclaimer-short">Nonprofit <a href="https://sarapis.org" target="_blank" rel="noopener">Sarapis</a> project, not NYC government</span>
		<button class="db-disclaimer-close" onclick="document.getElementById('disclaimer-bar').style.display='none';sessionStorage.setItem('disclaimerHidden','1');" aria-label="Dismiss">&times;</button>
	</div>
	<script>if(sessionStorage.getItem('disclaimerHidden')){document.getElementById('disclaimer-bar').style.display='none';}</script>
	
	<!-- Loader -->
	<div class="loading" style="display:none;">Loading&#8230;</div>
	<!-- /Loader -->
	
    <div id="app" class="container-fluid p-0">
        {{-- .db-chrome is what actually sticks. The bars inside it each declare
             position:sticky, but a sticky box can only travel inside its PARENT and
             this wrapper is exactly as tall as they are -- so for as long as it has
             existed, every one of those declarations has been inert. Sticking the
             wrapper is what realises them. --}}
        <header class="db-chrome">
           	@yield('menubar')
        </header>

        <main class="container">
            {{-- A project site's ARTIFACT (the `site-artifact` middleware shares $siteFrame):
                 the same page, inside its site's frame (project-site/_frame;
                 docs/PROJECT-SITES-PLAN.md decisions 20-25). Otherwise unchanged. --}}
            @if (!empty($siteFrame))
                @include('project-site._frame', ['f' => $siteFrame, 'yieldName' => 'content',
                    'sideActive' => ($siteFrame['isHome'] ?? false) ? 'home' : 'artifacts'])
            @else
                @yield('content')
            @endif
        </main>

        @include('sub.report-problem')

		<footer class="db-footer">
			<div class="container">
				<div class="db-footer-cols">
					<div>
						<x-db.brand />
						<p style="font-size:var(--db-text-sm); color:var(--db-text-on-navy-muted); margin:var(--db-space-1) 0 var(--db-space-2);">Combining dozens of open datasets to help people understand NYC government.</p>
						<h6>Newsletter</h6>
						<div class="db-newsletter">
							<input type="email" id="newsletter-email" placeholder="Your email address" aria-label="Your email address">
							<button class="db-btn db-btn-sm" type="button" style="background:var(--db-accent); color:#fff;" onclick="subscribe_newsletter()">Subscribe</button>
						</div>
						@include('sub.newsletter-turnstile')
						<small id="newsletter-status" role="status" aria-live="polite" style="display:block; color:var(--db-text-on-navy-muted); margin-top:var(--db-space-1);"></small>
					</div>
					<div>
						<h6>Sections</h6>
						<ul>
							{{-- WeGov.NYC's site has no News & Events or Tools page any more (both 404'd,
							     2026-10-27): its news is its blog. --}}
							<li><a href="https://wegov.nyc/blog" target="_blank" rel="noopener">WeGov.NYC news</a></li>
						</ul>
					</div>
					<div>
						<h6>Contribute</h6>
						<ul>
							<li><a href="https://www.notion.so/wegovnyc/Get-Involved-d31cee2e3ea04051b600e0a5b902daab" target="_blank" rel="nofollow">Get Involved</a></li>
							<li><a href="https://opencollective.com/wegovnyc" target="_blank" rel="nofollow">Donate</a></li>
						</ul>
					</div>
					<div>
						<h6>About</h6>
						<ul>
							<li><a href="{{ route('about.methods') }}">Sources and methods</a></li>
							<li><a href="{{ route('glossary') }}">Glossary</a></li>
							<li><a href="https://wegov.nyc/about" target="_blank" rel="noopener">WeGovNYC</a></li>
							<li><a href="https://sarapis.org/about/" target="_blank" rel="noopener">Sarapis</a></li>
						</ul>
					</div>
					<div>
						<h6>Social</h6>
						<ul>
							<li><a href="https://x.com/wegovnyc" target="_blank" rel="nofollow">X (Twitter)</a></li>
							<li><a href="https://www.facebook.com/wegovnyc" target="_blank" rel="nofollow">Facebook</a></li>
							<li><a href="https://github.com/sarapis/databook" target="_blank" rel="noopener">GitHub</a></li>
						</ul>
					</div>
				</div>

				<div class="db-footer-legal">
					<span>Databook is a nonprofit project of <a href="https://sarapis.org" target="_blank" rel="noopener">Sarapis</a> and is not affiliated with NYC government.</span>
					{{-- The three icons always meant CC BY-SA; they linked to "#". --}}
					<a href="https://creativecommons.org/licenses/by-sa/4.0/" rel="license noopener" target="_blank"
					   style="margin-left:auto; display:inline-flex; gap:8px; align-items:center;"
					   aria-label="Content licensed under Creative Commons Attribution-ShareAlike 4.0">
						<img src="/img/cc.xlarge.png" alt="">
						<img src="/img/by.xlarge.png" alt="">
						<img src="/img/sa.xlarge.png" alt="">
					</a>
				</div>
			</div>
		</footer>

		<div id="return-to-top" style="display:none;">
			<a href="#" onclick="topFunction()" aria-label="Return to top"><i class="bi bi-arrow-up"></i></a>
		</div>
		@yield('scripts')

		{{-- Chat Widget (hidden — re-enable when ready) --}}
    </div>

	{{-- Global shell behavior: responsive nav drawer toggle (ported from db-shell.js) --}}
	<script>
	(function(){
		var t=document.getElementById('dbNavToggle'), n=document.getElementById('dbNav');
		if(t&&n){t.addEventListener('click',function(){
			var open=n.classList.toggle('is-open');
			t.setAttribute('aria-expanded',open?'true':'false');
			var i=t.querySelector('.bi'); if(i){ i.className=open?'bi bi-x-lg':'bi bi-list'; }
		});}
	})();
	</script>

	@include('sub.tab-dd-script')
	<script src="{{ asset('js/db-project-trail.js') }}?v={{ filemtime(public_path('js/db-project-trail.js')) }}" defer></script>

</body>
@endif
</html>

