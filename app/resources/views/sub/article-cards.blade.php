{{-- The newest Databook posts as cards (PayloadService::getLatestArticles): the home page's
     "The Latest from WeGovNYC" and About's Blog (owner, 2026-11-09: "like they are on the home
     page"). ONE copy, so the two cannot drift. Pass `articles`; nothing renders without any. --}}
@if (!empty($articles))
<div class="row mb-5" style="margin-top: 12px;">
        @foreach($articles as $article)
        <div class="col-md-4 d-flex align-items-stretch">
            <a href="{{ route('article', ['slug' => $article['slug']]) }}" class="w-100" style="text-decoration: none; color: inherit; display: block;">
            <div class="card w-100 shadow-sm border-0" style="border-radius: 4px; overflow: hidden; transition: border-color 0.2s, box-shadow 0.2s; border: 1px solid transparent; height: 100%;">
                @if(isset($article['image']['url']))
                    <div style="height: 200px; background-image: url('{{ $article['image']['url'] }}'); background-size: cover; background-position: center;"></div>
                @endif
                <div class="card-body d-flex flex-column">
                    <div class="mb-2">
                        <span class="badge bg-light text-dark border" style="font-weight: 500;">{{ $article['category'] ?? 'Update' }}</span>
                        <small class="text-muted ms-2">{{ \App\Custom\DateText::date($article['originalPublishDate'] ?? $article['publishedAt']) }}</small>
                    </div>
                    <h5 class="card-title fw-bold text-dark">{{ $article['title'] }}</h5>
                    <p class="card-text text-muted small flex-grow-1">
                        {{-- The CMS's text arrives HTML-encoded (&quot;): decode it once, or it shows literally. --}}
                        {{ \Illuminate\Support\Str::limit(html_entity_decode(strip_tags($article['description'] ?? $article['content'] ?? ''), ENT_QUOTES | ENT_HTML5, 'UTF-8'), 120) }}
                    </p>
                </div>
            </div>
            </a>
        </div>
        @endforeach
    </div>
@endif
