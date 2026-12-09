@extends('layouts.workspace')

@section('content')
{{-- /connect/authorize (decision 47; App\Http\Controllers\SiteConnect): a person lets an
     AI assistant use ONE project site as them. Says who asks, for what, and what it may do. --}}
<x-db.workspace section="ai-tools" width="640px">
    <h1 class="h3">Connect {{ $client['client_name'] }} to {{ $site['name'] }}?</h1>
    <p class="db-page-lead">{{ $client['client_name'] }} is asking to use the project
        <a href="{{ route('project-site', ['project' => $site['slug']]) }}">{{ $site['name'] }}</a> as you,
        {{ $me['name'] ?? 'you' }}.</p>
    {{-- Any client registers itself and picks its own name: the host is what to check. --}}
    <div class="db-alert db-alert-warning mb-3" data-connect-destination><i class="bi bi-exclamation-triangle"></i><div class="db-alert-body">
        Allowing sends the connection to <strong>{{ $destination['host'] }}</strong>@if ($destination['local']) (an app on your own computer)@endif.
        “{{ $client['client_name'] }}” is the name the assistant gave itself; Databook has not checked it.
        Allow only if you started this from your assistant and that address is its own (claude.ai for Claude on the web).
    </div></div>
    <div class="db-card mb-3"><div class="db-card-body">
        <h2 class="h6">It will be able to</h2>
        <ul class="mb-2">
            <li>read the site's documents and questions, as the site shows them to you;</li>
            <li>see which questions are waiting on you;</li>
            <li>post an answer to a public question <strong>in your name</strong>, published on the site at once, up to the same 20 a day as you.</li>
            {{-- A manager's token also gets create_task/update_task (review 2026-11-14 M19). --}}
            @if ($manager)
            @php $whenOn = $site['tasks'] ? '' : ' (once the site turns its tasks on)'; @endphp
            <li data-connect-task-tools>create and update the site's tasks <strong>in your name</strong>, as you can because you manage this project{{ $whenOn }}.</li>
            @endif
        </ul>
        <h2 class="h6">It will not be able to</h2>
        <ul class="mb-0">
            <li>use any other project, or anything else in Databook;</li>
            <li>{{ $manager ? "change the site's pages or settings" : 'change the site' }}, see your email address, or act after you disconnect it.</li>
        </ul>
    </div></div>
    <p class="small text-muted">You can disconnect it at any time under <a href="{{ route('my.ai-tools') }}#connections">Your own AI tool</a>.
        After it signs in, the connection lasts 30 days from its last use.</p>
    <form method="post" action="{{ route('connect.authorize.decide') }}" class="d-flex gap-2">
        @csrf
        @foreach ($p as $k => $v)<input type="hidden" name="{{ $k }}" value="{{ $v }}">@endforeach
        <button type="submit" name="decision" value="allow" class="db-btn db-btn-primary">Allow</button>
        <button type="submit" name="decision" value="deny" class="db-btn db-btn-ghost">Cancel</button>
    </form>
</x-db.workspace>
@endsection
