{{-- Home's Updates band (docs/PROJECT-UPDATES-PLAN.md §6, §7): the latest post and "Keep me
     updated", where the project switched them on (Settings › Updates). On the site's own Home
     (project-site.home) and on a Home that is an artifact page (_frame, after its cards).
     $f is the frame (ProjectSite::frame), whose `latestPost` is this viewer's newest post. --}}
@if(!empty($f['updates']['posts']) || !empty($f['updates']['subscribe']))
    @php $latest = !empty($f['updates']['posts']) ? ($f['latestPost'] ?? null) : null; @endphp
    <div class="ps-home-updates mt-4">
        @if($latest)
            <x-db.card hoverable :href="route('project-site.document', ['project' => $f['slug'], 'doc' => $latest['slug']])" class="ps-latest-post">
                <div class="db-card-title"><x-db.icon name="megaphone" class="me-2" /> Latest update</div>
                <p class="fw-semibold mb-1">{{ $latest['title'] }}</p>
                @if(!empty($latest['date']))<p class="ps-muted small mb-0">{{ \App\Custom\DateText::date($latest['date']) }} · <a href="{{ route('project-site.updates', ['project' => $f['slug']]) }}">All updates</a></p>@endif
            </x-db.card>
        @endif
        @if(!empty($f['updates']['subscribe']))
            @include('project-site._keep-updated', ['slug' => $f['slug'], 'name' => $f['name'],
                'subscribed' => app(\App\Identity\Subscriptions::class)->isSubscribed(request()->attributes->get('me'), $f['slug'])])
        @endif
    </div>
@endif
