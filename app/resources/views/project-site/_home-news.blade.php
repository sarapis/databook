{{-- Home's News band (docs/PROJECT-NEWS-PLAN.md): the newest few items of the site's News, where the project names what
     it follows. $f is the frame (ProjectSite::frame), whose `news` is read on Home only. Nothing when the read failed:
     Home never says "no news" for a failure (the News page says it could not be read). --}}
@if(!empty($f['newsOn']) && is_array($f['news'] ?? null) && $f['news']['items'])
    <section class="ps-home-news mt-4" aria-labelledby="ps-home-news-h">
        <h2 class="h4" id="ps-home-news-h">Latest news</h2>
        @foreach(array_slice($f['news']['items'], 0, \App\Http\Controllers\ProjectSite::NEWS_ON_HOME) as $u)
            @include('project-site._news-item', ['u' => $u])
        @endforeach
        <a href="{{ route('project-site.news', ['project' => $f['slug']]) }}">All news <span aria-hidden="true">&rarr;</span></a>
    </section>
@endif
