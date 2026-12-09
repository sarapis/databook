@extends('layout')

{{-- /sites/ops/styleguide/provenance (was /styleguide/provenance) — the design pass for docs/VOLUNTEER-ANNOTATION-PLAN.md
     §6 (Phase 0 item 6). MOCKUPS FOR OWNER REVIEW: every value, vendor and contract
     on this page is fictional, and nothing here is wired to data or submits
     anywhere. The components themselves (x-db.provenance-*, x-db.volunteer-note)
     are real and are what the Digital Services conversion will use. --}}

@section('menubar')
    @include('sub.menubar')
@endsection

@section('content')
<style>
    .pv-wrap { max-width: 1040px; }
    .pv-section { margin: var(--db-space-5) 0; }
    .pv-section > h2 { font-size: var(--db-text-xl); border-bottom: 2px solid var(--db-border); padding-bottom: var(--db-space-1); margin-bottom: var(--db-space-1); }
    .pv-note { color: var(--db-text-muted); font-size: var(--db-text-sm); }
    .pv-demo { border: 1px solid var(--db-border); border-radius: var(--db-radius); padding: var(--db-space-3); background: var(--db-white); }
    .pv-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: var(--db-space-3); align-items: start; }
    .pv-label { font-size: var(--db-text-3xs); text-transform: uppercase; letter-spacing: var(--db-tracking-caps); color: var(--db-text-muted); font-weight: var(--db-weight-bold); margin-bottom: var(--db-space-1); }
    .pv-dossier dt { color: var(--db-text-muted); font-size: var(--db-text-2xs); font-weight: var(--db-weight-semibold); }
    .pv-dossier dd { margin: 0 0 var(--db-space-15); }
    .pv-static .db-prov-panel { position: static; width: auto; box-shadow: none; }
    .pv-tiers td, .pv-tiers th { vertical-align: top; }
</style>

<div class="inner_container">
<div class="container pv-wrap" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-6);">

    {{-- ⚠ Owner decision 2026-09-28: a page that shows AI-generated content says so
         at the page level. This page renders AI marks, so it carries the indicator. --}}
    @include('sub.analysis-tag')
    <div class="db-eyebrow">Styleguide &middot; design review</div>
    <h1>Provenance, annotation and sign-in</h1>
    <p class="db-page-lead">
        One way to say where every value came from, whether that is the City, us, a model or a
        volunteer. Every figure, vendor and contract below is <strong>fictional</strong>, and nothing
        here is wired to data.
    </p>

    {{-- ============================ 1. THE TIERS ============================ --}}
    <section class="pv-section" id="tiers">
        <h2>1. Five tiers, four marks</h2>
        <p class="pv-note">
            City-published data is the default and carries <strong>no mark</strong>, which keeps
            the site's official data quiet. Every mark has an icon and a word, so colour is never
            the only signal. AI keeps the orange Analysis identity readers already know.
        </p>
        <div class="db-table-wrap">
        <table class="db-table pv-tiers">
            <thead><tr><th>Tier</th><th>Mark</th><th>Means</th><th>Panel shows</th></tr></thead>
            <tbody>
                <tr><td><strong>Source</strong></td><td>&mdash;</td><td>As the City published it (PASSPort, Checkbook, City Record)</td><td>No panel. The page's dataset block names the source.</td></tr>
                <tr><td><strong>Derived</strong></td><td><x-db.provenance-mark tier="derived" /></td><td>Calculated by us from City data: sums, matches, flags, utilization</td><td>The method, in one sentence, and its inputs</td></tr>
                <tr><td><strong>AI</strong></td><td><x-db.provenance-mark tier="ai" /></td><td>Model output nobody has checked</td><td>What kind of claim it is, the model, the date, the model's reasoning, and "Is this right?"</td></tr>
                <tr><td><strong>Reviewed</strong></td><td><x-db.provenance-mark tier="reviewed" /></td><td>An AI or derived value a reviewer confirmed or corrected</td><td>The reviewer (a person, not a name), the date, the source, and what the AI said, if it was corrected</td></tr>
                <tr><td><strong>Volunteer</strong></td><td><x-db.provenance-mark tier="volunteer" /></td><td>A volunteer contributed it, and a reviewer accepted it</td><td>Credit (anonymous by default), the source, the reviewer, and the date</td></tr>
            </tbody>
        </table>
        </div>
        <div class="pv-label mt-3">Compact marks and the page legend (for dense tables)</div>
        <div class="pv-demo">
            <x-db.provenance-legend />
            <div class="mt-2" style="font-size: var(--db-text-sm);">
                Data / analytics <x-db.provenance-mark tier="ai" compact /> &nbsp;
                84% <x-db.provenance-mark tier="derived" compact /> &nbsp;
                Software licence <x-db.provenance-mark tier="reviewed" compact />
            </div>
        </div>
    </section>

    {{-- ============================ 2. IN CONTEXT ============================ --}}
    <section class="pv-section" id="in-context">
        <h2>2. In context: one Renewal Review dossier</h2>
        <p class="pv-note">
            How a real dossier would read. Click any mark: one panel opens at a time, and Escape
            or a click outside closes it. On a phone the panel docks to the bottom of the screen.
        </p>
        <div class="pv-demo">
            <div class="d-flex justify-content-between flex-wrap gap-2 mb-2">
                <div>
                    <div class="db-eyebrow">CT1-000-EXAMPLE &middot; Example Department of Services</div>
                    <h3 class="mb-0" style="font-size: var(--db-text-lg);">Example Systems Inc. &mdash; case management platform renewal</h3>
                </div>
                <div class="text-end">
                    <div class="db-meta">Ends 30 Jun 2027</div>
                    <strong>$4.2M</strong>
                </div>
            </div>
            <dl class="row pv-dossier mb-0">
                <div class="col-md-6">
                    <dt>Category</dt>
                    <dd>Data / analytics
                        <x-db.provenance-mark tier="ai" label="AI-classified" annotate="#annotate">
                            <dl>
                                <dt>Claim</dt><dd>The model's classification of what the contract buys</dd>
                                <dt>Model</dt><dd>gemini-3.5-flash-lite</dd>
                                <dt>When</dt><dd>12 Aug 2026</dd>
                                <dt>From</dt><dd>Contract title, Checkbook purpose</dd>
                            </dl>
                            <blockquote>Title and purpose describe a reporting and dashboard platform for caseworkers.</blockquote>
                        </x-db.provenance-mark>
                    </dd>
                    <dt>Purchase class</dt>
                    <dd>Software licence
                        <x-db.provenance-mark tier="reviewed">
                            <dl>
                                <dt>Checked</dt><dd>By a Databook reviewer, 30 Sep 2026</dd>
                                <dt>AI said</dt><dd><span class="db-prov-replaced">Professional services</span></dd>
                                <dt>Source</dt><dd><a href="#">example-systems.test/pricing</a></dd>
                            </dl>
                        </x-db.provenance-mark>
                    </dd>
                    <dt>Product</dt>
                    <dd>CaseTrack Pro
                        <x-db.provenance-mark tier="ai" label="AI-identified" annotate="#annotate">
                            <dl>
                                <dt>Claim</dt><dd>The product name the model read from the contract description. The City records no product field.</dd>
                                <dt>Model</dt><dd>gemini-3.5-flash-lite, 12 Aug 2026</dd>
                            </dl>
                        </x-db.provenance-mark>
                    </dd>
                </div>
                <div class="col-md-6">
                    <dt>Spent to date</dt>
                    <dd>$3.5M &middot; 84% of committed
                        <x-db.provenance-mark tier="derived">
                            <dl>
                                <dt>Method</dt><dd>Checkbook payments matched to this contract id, divided by the committed amount</dd>
                                <dt>Inputs</dt><dd>Checkbook NYC spending, FY2023&ndash;FY2027</dd>
                            </dl>
                        </x-db.provenance-mark>
                    </dd>
                    <dt>Successor on record</dt>
                    <dd>CT1-000-EXAMPLE2 (Other Vendor LLC)
                        <x-db.provenance-mark tier="volunteer">
                            <dl>
                                <dt>From</dt><dd>A volunteer</dd>
                                <dt>Reviewed</dt><dd>By a Databook reviewer, 2 Oct 2026</dd>
                                <dt>Source</dt><dd><a href="#">a856-cityrecord.nyc.gov</a></dd>
                            </dl>
                        </x-db.provenance-mark>
                    </dd>
                    <dt>Procurement method</dt>
                    <dd>Negotiated acquisition <span class="db-meta">(no mark: the City's own field)</span></dd>
                </div>
            </dl>
            <x-db.volunteer-note source="https://a856-cityrecord.nyc.gov/example" reviewed="2026-10-02">The agency's 2026 City Record notice describes this platform being replaced by a citywide case system from a different vendor, starting in FY2028.</x-db.volunteer-note>
        </div>
    </section>

    {{-- ============================ 3. PANELS ============================ --}}
    <section class="pv-section" id="panels">
        <h2>3. The panel, per tier (shown open)</h2>
        <div class="pv-grid pv-static">
            @foreach (['derived', 'ai', 'reviewed', 'volunteer'] as $tier)
                <div>
                    <div class="pv-label">{{ $tier }}</div>
                    @php $demoMark = ['derived' => ['Calculated', 'bi-calculator'], 'ai' => ['AI', 'bi-stars'], 'reviewed' => ['Reviewed', 'bi-patch-check'], 'volunteer' => ['Volunteer', 'bi-people']][$tier]; @endphp
                    <details class="db-prov db-prov--{{ $tier }}" open data-demo-static>
                        <summary><i class="bi {{ $demoMark[1] }}" aria-hidden="true"></i><span class="db-prov-word">{{ $demoMark[0] }}</span></summary>
                        <div class="db-prov-panel">
                            @if ($tier === 'derived')
                                <div class="db-prov-panel-head"><i class="bi bi-calculator"></i><strong>Calculated</strong><span>by Databook from City data</span></div>
                                <dl><dt>Method</dt><dd>Payments matched to this contract, over the committed amount</dd><dt>Inputs</dt><dd>Checkbook NYC</dd></dl>
                            @elseif ($tier === 'ai')
                                <div class="db-prov-panel-head"><i class="bi bi-stars"></i><strong>AI-classified</strong><span>not reviewed by a person</span></div>
                                <dl><dt>Model</dt><dd>gemini-3.5-flash-lite, 12 Aug 2026</dd><dt>From</dt><dd>Contract title, Checkbook purpose</dd></dl>
                                <blockquote>Title and purpose describe a reporting and dashboard platform.</blockquote>
                                <div class="db-prov-panel-foot"><span></span><a class="db-btn db-btn-sm db-btn-outline" href="#annotate"><i class="bi bi-chat-square-text"></i> Is this right?</a></div>
                            @elseif ($tier === 'reviewed')
                                <div class="db-prov-panel-head"><i class="bi bi-patch-check"></i><strong>Reviewed</strong><span>checked by a Databook reviewer</span></div>
                                <dl><dt>Checked</dt><dd>30 Sep 2026</dd><dt>AI said</dt><dd><span class="db-prov-replaced">Professional services</span></dd><dt>Source</dt><dd><a href="#">example-systems.test</a></dd></dl>
                            @else
                                <div class="db-prov-panel-head"><i class="bi bi-people"></i><strong>Volunteer</strong><span>contributed, then reviewed</span></div>
                                {{-- The wording's owners: <x-db.volunteer-checked> (reviewed or not) and <x-db.volunteer-source> (by domain, http(s) only). --}}
                                <dl><dt>From</dt><dd>A volunteer (anonymous by default)</dd><x-db.volunteer-checked :item="['reviewed_at' => '2 Oct 2026']" /></dl>
                                <x-db.volunteer-source href="https://a856-cityrecord.nyc.gov/example" />
                            @endif
                        </div>
                    </details>
                </div>
            @endforeach
        </div>
    </section>

    {{-- ============================ 4. COVERAGE ============================ --}}
    <section class="pv-section" id="coverage">
        <h2>4. Review coverage</h2>
        <p class="pv-note">
            Stated beside any set of AI values, such as a table, a chart or a page's tiles, so
            "how much of this has a person checked" is never implied. It replaces today's
            reviewed-share sentences, which are phrased differently on each page.
        </p>
        <div class="pv-demo"><x-db.provenance-coverage :reviewed="18" :total="146" noun="contracts" /></div>
    </section>

    {{-- ============================ 5. ANNOTATION ============================ --}}
    <section class="pv-section" id="annotate">
        <h2>5. "Is this right?" — the annotation panel</h2>
        <p class="pv-note">
            Opened from an AI mark's panel. The four states a person can be in: signed out,
            signed up but not yet approved (sign-up grants nothing), an approved volunteer, and
            after submitting. Nothing a volunteer submits shows up publicly until a reviewer
            accepts it.
        </p>
        <div class="pv-grid">
            <div>
                <div class="pv-label">Signed out</div>
                <div class="db-annotate">
                    <div class="db-annotate-head"><div class="db-annotate-field">Category</div><div class="db-annotate-value">Data / analytics <x-db.provenance-mark tier="ai" compact /></div></div>
                    <div class="db-annotate-state"><i class="bi bi-person-lock"></i>Volunteers can check and correct values like this one.
                        <div class="mt-2"><a class="db-btn db-btn-primary db-btn-sm" href="#signin">Sign in to contribute</a></div></div>
                </div>
            </div>
            <div>
                <div class="pv-label">Awaiting approval</div>
                <div class="db-annotate">
                    <div class="db-annotate-head"><div class="db-annotate-field">Category</div><div class="db-annotate-value">Data / analytics <x-db.provenance-mark tier="ai" compact /></div></div>
                    <div class="db-annotate-state"><i class="bi bi-hourglass-split"></i>Thanks for signing up. An admin will approve your account as a volunteer, and we'll email you when you can start.</div>
                </div>
            </div>
            <div>
                <div class="pv-label">Approved volunteer</div>
                <form class="db-annotate" onsubmit="return false;">
                    <div class="db-annotate-head"><div class="db-annotate-field">Category &middot; CT1-000-EXAMPLE</div><div class="db-annotate-value">Data / analytics <x-db.provenance-mark tier="ai" compact /></div></div>
                    <div class="db-annotate-body">
                        <div class="db-annotate-choice" role="radiogroup" aria-label="Your answer">
                            <label><input type="radio" name="pv-a" value="agree"> <span>Looks right</span></label>
                            <label><input type="radio" name="pv-a" value="correct" checked> <span>It's wrong: suggest a correction</span></label>
                            <label><input type="radio" name="pv-a" value="note"> <span>Add a note or source</span></label>
                        </div>
                        <div>
                            <label class="form-label db-meta" for="pv-cat">Correct category</label>
                            <select id="pv-cat" class="form-select form-select-sm"><option>Case management / CRM</option><option>Data / analytics</option><option>Not technology</option></select>
                        </div>
                        <div>
                            <label class="form-label db-meta" for="pv-src">Source <strong>(required)</strong></label>
                            <input id="pv-src" class="form-control form-control-sm" type="url" placeholder="https://…  where you found this">
                        </div>
                        <div>
                            <label class="form-label db-meta" for="pv-why">Why (optional)</label>
                            <textarea id="pv-why" class="form-control form-control-sm" rows="2"></textarea>
                        </div>
                        <label class="d-flex gap-2 align-items-start db-meta"><input type="checkbox"> <span>Credit me by name if this is published (off by default)</span></label>
                    </div>
                    <div class="db-annotate-foot"><span>Reviewed before it appears &middot; <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a></span><button class="db-btn db-btn-primary db-btn-sm" type="submit">Submit for review</button></div>
                </form>
            </div>
            <div>
                <div class="pv-label">Submitted</div>
                <div class="db-annotate">
                    <div class="db-annotate-head"><div class="db-annotate-field">Category</div><div class="db-annotate-value">Data / analytics <x-db.provenance-mark tier="ai" compact /></div></div>
                    <div class="db-annotate-state"><i class="bi bi-check2-circle" style="color: var(--db-success);"></i>Sent for review. Only you can see it until a reviewer accepts it.
                        <div class="mt-2"><a href="#">My contributions</a></div></div>
                </div>
            </div>
        </div>
    </section>

    {{-- ============================ 6. SIGN-IN ============================ --}}
    <section class="pv-section" id="signin">
        <h2>6. Sign-in at accounts.databook.nyc</h2>
        <p class="pv-note">
            One account for databook.nyc and map.databook.nyc. There are no passwords. The page
            names the site the person came from, so signing in from the map doesn't look like
            leaving it.
        </p>
        <div class="pv-grid">
            <div class="db-signin">
                <div class="db-signin-host">accounts.databook.nyc</div>
                <h1>Sign in to Databook</h1>
                <div class="db-meta">to continue to <strong>map.databook.nyc</strong></div>
                <div class="db-signin-providers">
                    <a class="db-btn db-btn-outline" href="#"><i class="bi bi-google"></i> Continue with Google</a>
                    <a class="db-btn db-btn-outline" href="#"><i class="bi bi-github"></i> Continue with GitHub</a>
                    <a class="db-btn db-btn-outline" href="#"><i class="bi bi-linkedin"></i> Continue with LinkedIn</a>
                </div>
                <div class="db-signin-or">or</div>
                <label class="form-label db-meta" for="pv-email">Email</label>
                <input id="pv-email" class="form-control" type="email" placeholder="you@example.org">
                <button class="db-btn db-btn-primary w-100 mt-2" type="button">Email me a sign-in link</button>
                <p class="db-signin-fine">
                    No password to remember. A new account can't do anything until an admin approves
                    you as a volunteer. <a href="#">Privacy</a> &middot; <a href="#">User terms</a>
                </p>
            </div>
            <div class="db-signin">
                <div class="db-signin-host">accounts.databook.nyc</div>
                <h1>Check your email</h1>
                <p>We sent a sign-in link to <strong>you@example.org</strong>. It works once, for 15 minutes.</p>
                <p class="db-signin-fine">
                    Opening the link takes you to a page with a <em>Sign in</em> button. Nothing
                    happens until you press it, so an email scanner that opens links can't use it
                    up. Wrong address? <a href="#">Start again</a>.
                </p>
            </div>
        </div>
    </section>

    {{-- ============================ 7. DECISIONS ============================ --}}
    <section class="pv-section" id="review-questions">
        <h2>7. Decisions (owner, 2026-09-28)</h2>
        <ol class="pv-note">
            <li><strong>Calculated keeps its mark.</strong> Dense tables use the compact form plus one legend per page.</li>
            <li><strong>Reviewed is purple</strong> (<code>--db-reviewed*</code>). Green would read as "go", and a reviewer can confirm a <em>bad</em> finding. Blue is the site's highlight and link colour. Purple is used nowhere else, so the mark can't be mistaken for a status or a link.</li>
            <li><strong>Every page that contains AI-generated content says so at the page level</strong>, with the AI analysis note at the top of the page (grey, like the site's other notes). It sits above this page's title for that reason. The per-value marks then say <em>which</em> values are AI. A page without the indicator may not render an AI mark.</li>
            <li><strong>Volunteer is teal</strong> (<code>--db-volunteer*</code>). It isn't blue because blue is the highlight and link colour; teal is used nowhere else. Credit shows "a volunteer" unless the person opts in, and there are no profile links yet.</li>
        </ol>
    </section>

</div>
</div>
<script>
// The static demo panels in section 3 stay open: they are illustrations.
document.querySelectorAll('[data-demo-static]').forEach(function (d) {
    d.addEventListener('toggle', function () { if (!d.open) d.open = true; });
});
</script>
@endsection
