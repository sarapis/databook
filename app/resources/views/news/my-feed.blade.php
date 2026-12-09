@extends('layout')
{{-- My feed (/news/my-feed; owner, 2026-12-07): for a reader who is not signed in, what a Databook feed does and one
     easy way to start one. A signed-in reader never sees it: News::myFeed sends them to /my, their feed. The words
     describe what the Feed does today (Follow kinds in api/seed/follow_kinds.json, the Feed on /my, the digest
     email); they state no measured figure. --}}

@section('head')
	<meta name="description" content="Follow NYC agencies, community boards, Council committees, contracts, civil service titles and places, and get every change in one free feed" />
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
@php $join = route('identity.signup', ['return' => '/my/welcome']); $signin = route('identity.signin', ['return' => '/my']); @endphp
<div class="inner_container"><div class="container">
	<section class="db-myfeed-hero">
		<div>
			<p class="db-myfeed-eyebrow"><i class="bi bi-star-fill" aria-hidden="true"></i> My feed</p>
			<h1 class="db-myfeed-title">The parts of NYC government you care about, in one feed</h1>
			<p class="db-myfeed-lead">Follow an agency, your community board, a Council committee, a contract, a civil service title or your block. Databook watches them and puts every change in your feed, and in an email if you want one.</p>
			<div class="db-myfeed-cta">
				<a class="db-btn db-btn-primary db-btn-lg" href="{{ $join }}">Create your free account</a>
				<a class="db-btn db-btn-outline db-btn-lg" href="{{ $signin }}">Sign in</a>
			</div>
			<p class="db-news-foot">Free. Sign in with an email link, Google or GitHub; no password to remember.</p>
		</div>
		<div class="db-myfeed-sample" aria-hidden="true">
			<div class="db-myfeed-sample-h">Your feed</div>
			<div class="db-myfeed-sample-row"><span class="db-news-kind is-board">Board meeting</span>Your community board posted Thursday&rsquo;s land use agenda</div>
			<div class="db-myfeed-sample-row"><span class="db-news-kind">Release</span>An agency you follow announced a new program</div>
			<div class="db-myfeed-sample-row"><span class="db-news-kind is-council">Council</span>A bill you follow was approved by its committee</div>
			<div class="db-myfeed-sample-row"><span class="db-news-kind is-city-record">Contract</span>A contract you follow was amended</div>
			<div class="db-myfeed-sample-row"><span class="db-news-kind">Jobs</span>A civil service list for your title was established</div>
			<p class="db-news-foot mb-0">An example of what a feed looks like.</p>
		</div>
	</section>

	<section class="mb-4" aria-labelledby="what-you-can-follow">
		<x-db.section-head title="What you can follow" icon="star" id="what-you-can-follow" />
		<div class="db-myfeed-grid">
			<div class="db-news-card"><h3><i class="bi bi-building" aria-hidden="true"></i> Agencies and offices</h3><p class="muted mb-0">Their press releases and statements, their contracts and their hearings, from the Mayor to the District Attorneys.</p></div>
			<div class="db-news-card"><h3><i class="bi bi-people" aria-hidden="true"></i> Community boards</h3><p class="muted mb-0">Every meeting your board posts, with its agenda, so you know before the vote.</p></div>
			<div class="db-news-card"><h3><i class="bi bi-bank" aria-hidden="true"></i> The City Council</h3><p class="muted mb-0">A committee&rsquo;s hearings, a Council member&rsquo;s bills, or one bill as it moves.</p></div>
			<div class="db-news-card"><h3><i class="bi bi-geo-alt" aria-hidden="true"></i> Places</h3><p class="muted mb-0">Your address, building or district: permits, capital projects and what changes near you, on a map.</p></div>
			<div class="db-news-card"><h3><i class="bi bi-file-earmark-text" aria-hidden="true"></i> Contracts and vendors</h3><p class="muted mb-0">When a contract is registered or amended, and what a vendor wins.</p></div>
			<div class="db-news-card"><h3><i class="bi bi-briefcase" aria-hidden="true"></i> Jobs and exams</h3><p class="muted mb-0">A civil service title&rsquo;s exams, its lists and your place on one, and new postings.</p></div>
		</div>
	</section>

	<section class="mb-4" aria-labelledby="how-it-works">
		<x-db.section-head title="How it works" icon="lightning" id="how-it-works" />
		<ol class="db-myfeed-steps">
			<li><strong>Create your account.</strong> One email link and you&rsquo;re in.</li>
			<li><strong>Follow what you care about.</strong> Every agency, board, bill, contract, title and place on Databook has a Follow button; you can also follow straight from <a href="{{ route('news.all') }}">All news</a>.</li>
			<li><strong>Read your feed.</strong> Everything new, newest first, at <a href="/my">databook.nyc/my</a>, with a map of what&rsquo;s near you. On News, the Following chip narrows any page to what you follow.</li>
			<li><strong>Choose how you hear.</strong> A daily or weekly email, or your feed only. Stop following anything with one click.</li>
		</ol>
		<p class="db-news-foot">Databook only tells you what the City published or recorded, linked to its source. Other readers never see what you follow.</p>
	</section>

	<section class="db-myfeed-band" aria-label="Start your feed">
		<h2>Start your feed</h2>
		<p>It&rsquo;s free, and it takes a minute.</p>
		<a class="db-btn db-btn-primary db-btn-lg" href="{{ $join }}">Create your free account</a>
		<p class="db-news-foot mb-0">Already have one? <a href="{{ $signin }}">Sign in</a>.</p>
	</section>
</div></div>
@endsection
