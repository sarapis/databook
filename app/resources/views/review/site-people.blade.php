@extends('layouts.workspace')

@section('content')
{{-- /review/site-comments/people (App\Http\Controllers\SiteModeration): suspend one person's
     answering and commenting on a project's site, and lift it. Their account and
     everything else they do are untouched. Every value renders escaped. --}}
<x-db.workspace section="review">
        <div class="mb-4">
            <div class="db-eyebrow">Moderation</div>
            <h1 class="mb-1">Project commenting{{ $project ? ': ' . $label : '' }}</h1>
            <p class="db-page-lead">
                Answers and comments on a project show at once. Hide one from the
                <a href="{{ url('/review/site-comments') }}">Project comments</a> queue. If one person keeps
                posting what you hide, suspend their commenting on this project: they keep their account
                and everything else, and you can lift it.
            </p>
        </div>

        @if (session('recorded'))
            <div class="db-alert db-alert-success mb-3" role="status"><i class="bi bi-check2-circle" aria-hidden="true"></i> {{ session('recorded') }}</div>
        @elseif (session('error') || $error)
            <div class="db-alert db-alert-danger mb-3" role="alert"><i class="bi bi-exclamation-triangle" aria-hidden="true"></i> {{ session('error') ?: $error }}</div>
        @endif

        @if (!$project)
            <div class="db-card"><p class="mb-2">Choose a project:</p>
                <ul class="mb-0">
                    @foreach ($projects as $slug => $name)
                        <li><a href="{{ route('review.site-people', ['project' => $slug]) }}">{{ $name }}</a></li>
                    @endforeach
                </ul>
            </div>
        @else
            <div class="db-card mb-4">
                <h2 class="mb-2" style="font-size: var(--db-text-lg);">Suspend someone</h2>
                <form method="post" action="{{ route('review.site-people.act', ['action' => 'suspend']) }}">
                    @csrf
                    <input type="hidden" name="project" value="{{ $project }}">
                    <div class="row g-2 align-items-end">
                        <div class="col-sm-3">
                            <label class="form-label small" for="spPerson">Person (id)</label>
                            <input class="form-control" type="number" min="1" required name="person_id" id="spPerson" value="{{ $person }}">
                        </div>
                        <div class="col-sm-7">
                            <label class="form-label small" for="spReason">Why (reviewers read this; the person is not shown it)</label>
                            <input class="form-control" type="text" maxlength="500" required name="reason" id="spReason">
                        </div>
                        <div class="col-sm-2"><button type="submit" class="btn btn-outline-danger w-100">Suspend</button></div>
                    </div>
                </form>
            </div>

            <h2 class="mb-2" style="font-size: var(--db-text-xl);">Suspensions</h2>
            @if (!$rows)
                <div class="db-card"><p class="mb-0 text-muted">Nobody is suspended on this project.</p></div>
            @else
                <div class="table-responsive">
                    <table class="db-table">
                        <thead><tr><th>Person</th><th>Why</th><th>Since</th><th>Lifted</th><th></th></tr></thead>
                        <tbody>
                        @foreach ($rows as $r)
                            <tr>
                                <td>{{ $r['name'] ?? ('person ' . $r['person_id']) }} <span class="text-muted small">(person {{ $r['person_id'] }})</span></td>
                                <td>{{ $r['reason'] }}</td>
                                <td class="text-nowrap">{{ substr((string) $r['suspended_at'], 0, 10) }}</td>
                                <td class="text-nowrap">{{ $r['lifted_at'] ? substr((string) $r['lifted_at'], 0, 10) : '' }}</td>
                                <td>
                                    @if (!$r['lifted_at'])
                                    <form method="post" action="{{ route('review.site-people.act', ['action' => 'lift']) }}">
                                        @csrf
                                        <input type="hidden" name="project" value="{{ $project }}">
                                        <input type="hidden" name="person_id" value="{{ $r['person_id'] }}">
                                        <button type="submit" class="btn btn-sm btn-outline-secondary">Lift</button>
                                    </form>
                                    @endif
                                </td>
                            </tr>
                        @endforeach
                        </tbody>
                    </table>
                </div>
            @endif
        @endif
</x-db.workspace>
@endsection
