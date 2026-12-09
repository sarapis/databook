@extends('layouts.workspace')

@section('head')
	<meta name="robots" content="noindex, nofollow" />
@endsection

@section('content')
{{-- RESTRICTED (owner, 2026-10-20; docs/CIVIL-SERVICE-PEOPLE-FINDING.md): who might answer a
     project site's questions, each with the public record that makes them a candidate.
     ADMINS ONLY (workspace:admin; the api checks the person's admin grant again and holds
     every rule: routers/people_finding.py, modules/peoplefinding.py). --}}
@php
    $okMsg = session('pf_ok');
    $errMsg = session('pf_error');
    $addressees = $data['addressees'] ?? [];
    $candidates = $data['candidates'] ?? [];
    $counts = $data['counts'] ?? [];
    $transitions = $data['transitions'] ?? [];
    $byAddressee = [];
    foreach ($candidates as $c)
        $byAddressee[$c['addressee']][] = $c;
    $verb = ['approved' => 'Approve', 'invited' => 'Mark invited', 'joined' => 'Mark joined',
             'declined' => 'Mark declined', 'not-a-fit' => 'Not a fit', 'candidate' => 'Back to candidate'];
    $badge = ['candidate' => 'neutral', 'approved' => 'info', 'invited' => 'warning', 'joined' => 'success',
              'declined' => 'neutral', 'not-a-fit' => 'neutral'];
@endphp
<x-db.workspace section="people-finding">
        <div class="db-eyebrow">Admin</div>
        <h1 class="mb-1">People finding</h1>
        <p class="db-page-lead mb-3">Who might answer the <a href="{{ route('project-site.questions', ['project' => $project]) }}">{{ $project }}</a>
            site's questions, found in public records.</p>
        <div class="db-alert db-alert-warning mb-3" role="note">
            <i class="bi bi-lock"></i>
            <div class="db-alert-body">
                <strong>Restricted. Do not share this page.</strong> A candidate is here because of a public professional
                role (a report, testimony, a listed City position, union office), never anything about them as a private
                person. Each one carries the one public record that makes them a candidate. A contact is only a channel
                published for the role: no social media, LinkedIn or people-search sites. Nobody can be marked invited
                without your approval first, and marking someone invited sends nothing.
            </div>
        </div>
        @if ($okMsg)
            <div class="db-alert db-alert-success mb-3" role="status"><i class="bi bi-check-circle"></i><div class="db-alert-body">{{ $okMsg }}</div></div>
        @endif
        @if ($errMsg)
            <div class="db-alert db-alert-danger mb-3" role="alert"><i class="bi bi-exclamation-triangle"></i><div class="db-alert-body">{{ $errMsg }}</div></div>
        @endif

        @if ($data === null)
            <div class="db-alert db-alert-danger" role="alert">
                <i class="bi bi-exclamation-triangle"></i>
                <div class="db-alert-body">The candidates could not be loaded (api status {{ (int) $apiStatus }}).</div>
            </div>
        @else
            <h2 class="h5 mt-4">By addressee</h2>
            <div class="table-responsive">
                <table class="db-table">
                    <thead><tr><th>Addressee</th>
                        @foreach ($data['statuses'] as $s)<th class="db-num">{{ $s }}</th>@endforeach
                    </tr></thead>
                    <tbody>
                    @foreach ($addressees as $key => $name)
                        <tr><td>{{ $name }}</td>
                            @foreach ($data['statuses'] as $s)<td class="db-num">{{ number_format($counts[$key][$s] ?? 0) }}</td>@endforeach
                        </tr>
                    @endforeach
                    </tbody>
                </table>
            </div>

            <details class="db-card p-3 mt-3" @if ($errMsg) open @endif>
                <summary class="fw-semibold">Record a candidate</summary>
                <form method="post" action="{{ route('admin.people-finding.add', ['project' => $project]) }}" class="row g-2 mt-2">
                    @csrf
                    <div class="col-md-4">
                        <label class="form-label" for="pf-addressee">Addressee</label>
                        <select class="form-select" id="pf-addressee" name="addressee" required>
                            @foreach ($addressees as $key => $name)
                                <option value="{{ $key }}" @selected(old('addressee') === $key)>{{ $name }}</option>
                            @endforeach
                        </select>
                    </div>
                    <div class="col-md-2">
                        <label class="form-label" for="pf-kind">Kind</label>
                        <select class="form-select" id="pf-kind" name="kind" required>
                            @foreach ($data['kinds'] as $k)
                                <option value="{{ $k }}" @selected(old('kind', 'organization') === $k)>{{ $k }}</option>
                            @endforeach
                        </select>
                    </div>
                    <div class="col-md-6">
                        <label class="form-label" for="pf-name">Name</label>
                        <input class="form-control" id="pf-name" name="name" maxlength="200" required value="{{ old('name') }}">
                    </div>
                    <div class="col-md-6">
                        <label class="form-label" for="pf-role">Public role, as the source states it</label>
                        <input class="form-control" id="pf-role" name="role" maxlength="300" value="{{ old('role') }}">
                    </div>
                    <div class="col-md-6">
                        <label class="form-label" for="pf-source">Source (the public record's URL)</label>
                        <input class="form-control" id="pf-source" name="source_url" type="url" maxlength="1000" required value="{{ old('source_url') }}">
                    </div>
                    <div class="col-md-6">
                        <label class="form-label" for="pf-questions">Which questions, and why (one sentence)</label>
                        <input class="form-control" id="pf-questions" name="questions" maxlength="1000" value="{{ old('questions') }}">
                    </div>
                    <div class="col-md-6">
                        <label class="form-label" for="pf-contact">Published contact for the role (email or page), or empty</label>
                        <input class="form-control" id="pf-contact" name="contact" maxlength="500" value="{{ old('contact') }}">
                    </div>
                    <div class="col-12">
                        <label class="form-label" for="pf-note">Note</label>
                        <input class="form-control" id="pf-note" name="note" maxlength="2000" value="{{ old('note') }}">
                    </div>
                    <div class="col-12"><button class="btn btn-primary btn-sm" type="submit">Record</button></div>
                </form>
            </details>

            @forelse ($addressees as $key => $name)
                @if (!empty($byAddressee[$key]))
                    <h2 class="h5 mt-4">{{ $name }} <span class="text-muted fw-normal">({{ count($byAddressee[$key]) }})</span></h2>
                    <div class="table-responsive">
                        <table class="db-table">
                            <thead><tr><th>Name</th><th>Role</th><th>Questions</th><th>Contact</th><th>Status</th><th></th></tr></thead>
                            <tbody>
                            @foreach ($byAddressee[$key] as $c)
                                <tr>
                                    <td>{{ $c['name'] }} <span class="db-badge db-badge-neutral">{{ $c['kind'] }}</span>
                                        <div class="small"><a href="{{ $c['source_url'] }}" rel="noopener noreferrer nofollow" target="_blank">source</a></div></td>
                                    <td>{{ $c['role'] }}</td>
                                    <td class="small">{{ $c['questions'] }}</td>
                                    <td class="small">{{ $c['contact'] !== '' ? $c['contact'] : '—' }}</td>
                                    <td><span class="db-badge db-badge-{{ $badge[$c['status']] ?? 'neutral' }}">{{ $c['status'] }}</span>
                                        @if (!empty($c['approved_by']))<div class="small text-muted">approved {{ \App\Custom\DateText::date((string) $c['approved_at']) }}</div>@endif
                                        @if (!empty($c['history']))
                                            <details class="small"><summary>history</summary>
                                                <ul class="list-unstyled mb-0">
                                                @foreach ($c['history'] as $h)
                                                    <li>{{ \App\Custom\DateText::date((string) $h['at']) }}: {{ $h['from'] ?? 'new' }} &rarr; {{ $h['to'] }} ({{ $h['by'] }})@if (!empty($h['note'])): {{ $h['note'] }}@endif</li>
                                                @endforeach
                                                </ul>
                                            </details>
                                        @endif
                                    </td>
                                    <td>
                                        @foreach ($transitions[$c['status']] ?? [] as $to)
                                            <form method="post" action="{{ route('admin.people-finding.move', ['project' => $project, 'id' => $c['id']]) }}" class="d-inline">
                                                @csrf
                                                <input type="hidden" name="to" value="{{ $to }}">
                                                <button class="btn btn-sm {{ $to === 'approved' ? 'btn-primary' : 'btn-outline-secondary' }} mb-1" type="submit">{{ $verb[$to] ?? $to }}</button>
                                            </form>
                                        @endforeach
                                    </td>
                                </tr>
                            @endforeach
                            </tbody>
                        </table>
                    </div>
                @endif
            @empty
                <p class="text-muted">This site declares no addressees.</p>
            @endforelse
            @if (!$candidates)
                <p class="text-muted mt-3">No candidates recorded yet.</p>
            @endif
        @endif
</x-db.workspace>
@endsection
