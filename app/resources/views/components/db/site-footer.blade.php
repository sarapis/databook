{{-- The site footer (owner, 2026-10-27: light, with the newsletter): the one footer of the
     site shell, in place of the classic navy footer and the shell's one-line footnote.
     Three columns of where-to-go-next links, then a provenance line and the legal line.
     Light, inside the main column (beside the navy rail, a second navy band reads as
     chrome twice). Links only to pages that exist and answer 200 signed out. --}}
<footer class="db-site-footer" aria-labelledby="dbSiteFooterTitle">
    <h2 id="dbSiteFooterTitle" class="visually-hidden">About Databook</h2>
    <div class="db-site-footer-cols">
        <div class="db-site-footer-lead">
            <x-db.brand tone="light" />
            <p>One searchable picture of New York City government, built from the City's own open data.</p>
            <form class="db-site-footer-news" onsubmit="subscribe_newsletter(); return false;">
                <label for="newsletter-email">Newsletter</label>
                <div>
                    <input type="email" id="newsletter-email" placeholder="Your email address" autocomplete="email">
                    <button class="db-btn db-btn-sm db-btn-primary" type="submit">Subscribe</button>
                </div>
                @include('sub.newsletter-turnstile')
                <small id="newsletter-status" role="status" aria-live="polite"></small>
            </form>
        </div>
        <nav aria-label="About the data">
            <h3>About the data</h3>
            <ul>
                <li><a href="{{ route('about') }}">About Databook</a></li>
                <li><a href="{{ route('help') }}">Help</a></li>
                <li><a href="{{ route('about.methods') }}">Sources and methods</a></li>
                <li><a href="{{ route('glossary') }}">Glossary</a></li>
                <li><a href="{{ route('about.tables') }}">Database tables</a></li>
                <li><a href="{{ route('about.log') }}">Data freshness</a></li>
            </ul>
        </nav>
        <nav aria-label="Use Databook elsewhere">
            <h3>Use it elsewhere</h3>
            <ul>
                <li><a href="{{ route('mcp') }}">MCP server for AI tools</a></li>
                <li><a href="https://api.databook.nyc/docs" rel="noopener">API reference</a></li>
                <li><a href="/llms.txt">llms.txt</a></li>
                <li><a href="https://github.com/sarapis/databook" rel="noopener">Open source on GitHub</a></li>
            </ul>
        </nav>
        <nav aria-label="Get involved">
            <h3>Get involved</h3>
            <ul>
                <li><a href="{{ route('sites') }}">Projects</a></li>
                <li><a href="https://www.notion.so/wegovnyc/Get-Involved-d31cee2e3ea04051b600e0a5b902daab" rel="noopener">Volunteer</a></li>
                <li><a href="https://opencollective.com/wegovnyc" rel="noopener">Donate</a></li>
                <li><a href="{{ \App\Custom\SiteLinks::CONTACT_URL }}" rel="noopener">Contact us</a></li>
                <li><a href="{{ route('blog') }}">Blog</a></li>
            </ul>
        </nav>
    </div>
    <p class="db-site-footer-prov"><i class="bi bi-info-circle" aria-hidden="true"></i>
        Figures come from official NYC sources. A figure Databook calculated, an AI suggested, or a person reviewed carries a mark that says so.
        <a href="{{ route('maintenance.styleguide.provenance') }}">What the marks mean</a></p>
    <div class="db-site-footer-legal">
        <span>Databook is a nonprofit project of <a href="https://sarapis.org" rel="noopener">Sarapis</a> and is not affiliated with NYC government.</span>
        <span>Code <a href="https://github.com/sarapis/databook/blob/main/LICENSE" rel="noopener">MIT</a> &middot; Content <a href="https://creativecommons.org/licenses/by-sa/4.0/" rel="license noopener">CC BY-SA 4.0</a></span>
    </div>
</footer>
