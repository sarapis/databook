{{-- A site's own Home cards (About, Get involved, the documents, the next
     steps). On a project whose Home is an artifact (decision 25: Digital Services'
     Overview) they follow the artifact; otherwise they are the Home page. f is
     ProjectSite::frame. --}}
@php
    $c = $f['counts'] ?? [];
    $s = $f['slug'];
    $documents = $f['documents'] ?? [];
    $decisions = $f['decisions'] ?? [];
@endphp
<section class="ps-home-cards mt-4" aria-label="About this project">
    @if(($f['waiting'] ?? 0) > 0)
        {{-- Decision 45: open questions addressed to this viewer that they have not answered since they were asked. --}}
        <x-db.card hoverable :href="route('project-site.questions', ['project' => $s, 'waiting' => 1])" class="mb-3 ps-waiting">
            <div class="db-card-title"><x-db.icon name="question-circle" class="me-2" /> {{ $f['waiting'] }} {{ \Illuminate\Support\Str::plural('question', $f['waiting']) }} waiting on you</div>
            <p class="mb-0 ps-muted">Asked of a group you are in, and not answered by you since.</p>
        </x-db.card>
    @endif
    <h2 class="h4">The project</h2>
    <div class="row">
        <div class="col-md-6 mb-3">
            <x-db.card hoverable :href="route('project-site.about', ['project' => $s])" class="h-100">
                <div class="db-card-title"><x-db.icon name="info-circle" class="me-2" /> About this project</div>
                <p class="mb-0 ps-muted">What it asks, how the analysis works and what it cannot tell you.
                    {{ count($documents) }} {{ \Illuminate\Support\Str::plural('document', count($documents)) }}, {{ $c['open'] ?? 0 }} open {{ \Illuminate\Support\Str::plural('question', $c['open'] ?? 0) }}, {{ count($decisions) }} {{ \Illuminate\Support\Str::plural('decision', count($decisions)) }}.</p>
            </x-db.card>
        </div>
        <div class="col-md-6 mb-3">
            <x-db.card hoverable :href="route('project-site.get-involved', ['project' => $s])" class="h-100">
                <div class="db-card-title"><x-db.icon name="people" class="me-2" /> Get involved</div>
                {{-- The ways this site's own Get involved page names (ProjectSite::involvedWays),
                     never one site's wording on every site ("review a contract" was Digital Services'). --}}
                @php
                    $ways = array_map(fn ($w, $i) => $i ? mb_strtolower(mb_substr($w, 0, 1)) . mb_substr($w, 1) : $w,
                        $f['involvedWays'] ?? [], array_keys($f['involvedWays'] ?? []));
                    $ways[] = $ways ? 'or connect your AI assistant' : 'Connect your AI assistant';
                @endphp
                <p class="mb-0 ps-muted">{{ implode(', ', $ways) }}.</p>
            </x-db.card>
        </div>
    </div>
    <h3 class="h5 mt-2">Documents</h3>
    <ul class="ps-list">
        @foreach($documents as $d)
            <li>
                <a href="{{ route('project-site.document', ['project' => $s, 'doc' => $d['slug']]) }}">{{ $d['title'] }}</a>
                @if(!empty($d['sample']))<x-db.badge tone="warning">Sample</x-db.badge>@endif
            </li>
        @endforeach
    </ul>
    <div class="mt-3">
        <x-db.button :href="route('project-site.questions', ['project' => $s])">Answer the open questions</x-db.button>
    </div>
</section>
