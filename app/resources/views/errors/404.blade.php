{{-- The 404 (design review 2026-12-03, m20): inside the Workspace (/my…, signed in) a missing page keeps the
     Workspace row and offers the Feed (errors/404-workspace); everywhere else the site's (errors/404-site).
     The fallback route runs in the `web` group, so $me is known even for a URL no route matches. Each of the
     two extends its layout literally (SiteShellTest scans for it). --}}
@include(config('identity.enabled') && !empty($me) && preg_match('#^my(/|$)#', request()->path()) ? 'errors.404-workspace' : 'errors.404-site')
