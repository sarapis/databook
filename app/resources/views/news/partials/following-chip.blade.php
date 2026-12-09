{{-- The Following chip (owner, 2026-12-07): signed in, it narrows the page to what the reader follows (organizations,
     community boards, Council committees); signed out, it says what it would do and links to My feed. Pass `route`,
     `f` (the page's filters) and `following` (NewsPage::following, null signed out). --}}
@if ($following === null)
    <a class="db-news-chip is-follow" href="{{ route('news.myfeed') }}" title="Sign in to see only what you follow"><i class="bi bi-star" aria-hidden="true"></i> Following</a>
@elseif (!$following['orgs'] && !$following['committees'])
    <a class="db-news-chip is-follow" href="{{ route('my.following', ['tab' => 'find']) }}" title="You follow nothing News carries yet: follow an agency, a board or a Council committee"><i class="bi bi-star" aria-hidden="true"></i> Following</a>
@else
    @php $on = (bool) $f['following']; @endphp
    <a class="db-news-chip is-follow @if ($on) is-on @endif" aria-pressed="{{ $on ? 'true' : 'false' }}"
       href="{{ \App\Custom\NewsPage::href($route, $f, ['following' => $on ? null : '1']) }}"><i class="bi bi-star{{ $on ? '-fill' : '' }}" aria-hidden="true"></i> Following</a>
@endif
