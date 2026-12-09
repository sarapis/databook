@extends('layouts.workspace')

@section('content')
{{-- A project's Members page (App\Http\Controllers\ProjectMembers; docs/ACCESS-MODEL-PLAN.md §4.2):
     who is in the project at which level. Its Project admins add and remove all three and set how people
     join; its Managers read it and decide join requests. --}}
<x-db.workspace :section="$project">
    @include('workspace.site._head')
    <p class="db-page-lead">Who works on {{ $name }}.
        <strong>Members</strong> work its tasks and read what is for members.
        <strong>Managers</strong> also review task work, decide its queues, edit and publish the site and moderate it.
        <strong>Project admins</strong> also run its people and settings here.</p>

    <h2 class="h5 mt-4">People</h2>
    @if (!$members)
        <x-db.empty>Nobody holds a grant on this project yet. A Databook admin is in every project.</x-db.empty>
    @else
        <div class="table-responsive">
        <table class="table db-table">
            <thead><tr><th>Name</th><th>Email</th><th>Level</th></tr></thead>
            <tbody>
            @foreach ($members as $who)
                <tr>
                    <td>{{ $who['name'] }}</td>
                    <td class="small">{{ $who['email'] }}</td>
                    <td>
                        @foreach ($who['grants'] as $g)
                            <span class="d-inline-flex align-items-center gap-1 me-2">
                                <x-db.badge :tone="in_array($g['role'], ['member', 'volunteer'], true) ? 'neutral' : 'info'">{{ $g['label'] }}</x-db.badge>
                                @if ($g['removable'] && $canManage)
                                    <form method="post" action="{{ route('my.project.members.remove', ['project' => $project, 'grant' => $g['id']]) }}" class="d-inline">
                                        @csrf
                                        <button type="submit" class="db-btn db-btn-ghost db-btn-sm" aria-label="Remove {{ $who['name'] }} as {{ $g['label'] }}">Remove</button>
                                    </form>
                                @endif
                            </span>
                        @endforeach
                    </td>
                </tr>
            @endforeach
            </tbody>
        </table>
        </div>
    @endif

    {{-- Join requests (docs/ACCESS-MODEL-PLAN.md D7): Managers and Project admins decide them. --}}
    <h2 class="h5 mt-4">Asking to join</h2>
    @if (!$requests)
        <p class="ps-muted small">Nobody is waiting.</p>
    @else
        <div class="table-responsive">
        <table class="table db-table">
            <thead><tr><th>Name</th><th>Note</th><th>Asked</th><th></th></tr></thead>
            <tbody>
            @foreach ($requests as $r)
                <tr>
                    <td>{{ $r->display_name }}<div class="small text-muted">{{ $r->email }}</div></td>
                    <td class="small">{{ $r->note }}</td>
                    <td class="small">{{ \App\Custom\DateText::date($r->requested_at) }}</td>
                    <td class="d-flex gap-1">
                        <form method="post" action="{{ route('my.project.members.decide', ['project' => $project, 'id' => $r->id, 'verdict' => 'approve']) }}">@csrf
                            <button type="submit" class="db-btn db-btn-primary db-btn-sm">Approve</button></form>
                        <form method="post" action="{{ route('my.project.members.decide', ['project' => $project, 'id' => $r->id, 'verdict' => 'decline']) }}">@csrf
                            <button type="submit" class="db-btn db-btn-ghost db-btn-sm">Decline</button></form>
                    </td>
                </tr>
            @endforeach
            </tbody>
        </table>
        </div>
    @endif

    @if ($canManage)
    {{-- The membership policy (D7, D18): how a signed-in person becomes a Member. Subscribing to
         the project's updates is always one click, whatever this says. --}}
    <h2 class="h5 mt-4">How people join</h2>
    <form method="post" action="{{ route('my.project.members.policy', ['project' => $project]) }}" class="d-flex flex-wrap align-items-end gap-2 mb-4">
        @csrf
        <select class="form-select form-select-sm" name="policy" style="width: auto;" aria-label="How people join">
            @foreach (\App\Http\Controllers\ProjectMembers::POLICY_LABELS as $pv => $pl)
                <option value="{{ $pv }}" @selected($policy === $pv)>{{ ucfirst($pl) }}</option>
            @endforeach
        </select>
        <button type="submit" class="db-btn db-btn-sm">Save</button>
    </form>

    <h2 class="h5 mt-4">Add people</h2>
    <form method="post" action="{{ route('my.project.members.add', ['project' => $project]) }}" class="mb-4" style="max-width: 40rem;">
        @csrf
        <div class="mb-2">
            <label class="form-label small fw-semibold" for="members-emails">Email addresses</label>
            <textarea class="form-control" id="members-emails" name="emails" rows="2" required
                placeholder="ana@example.org, ben@example.org">{{ old('emails') }}</textarea>
            <div class="form-text">Someone without a Databook account is sent an invitation and joins when they first sign in.</div>
        </div>
        <div class="mb-2">
            <label class="form-label small fw-semibold" for="members-message">Message for invitations <span class="text-muted fw-normal">(optional)</span></label>
            <textarea class="form-control" id="members-message" name="message" rows="2" maxlength="{{ \App\Identity\Invitations::MAX_MESSAGE }}">{{ old('message') }}</textarea>
        </div>
        <div class="d-flex flex-wrap align-items-end gap-2">
            <div>
                <label class="form-label small fw-semibold" for="members-level">As</label>
                <select class="form-select form-select-sm" id="members-level" name="level" style="width: auto;">
                    <option value="member" @selected(old('level', 'member') === 'member')>Member</option>
                    <option value="manager" @selected(old('level') === 'manager')>Manager</option>
                    <option value="project-admin" @selected(old('level') === 'project-admin')>Project admin</option>
                </select>
            </div>
            <button type="submit" class="db-btn db-btn-primary db-btn-sm">Add</button>
        </div>
    </form>
    @endif

    @if ($invited->isNotEmpty())
        <h2 class="h5 mt-4">Invited, not yet joined</h2>
        <div class="table-responsive">
        <table class="table db-table">
            <thead><tr><th>Email</th><th>Level</th><th>Sent</th><th></th></tr></thead>
            <tbody>
            @foreach ($invited as $i)
                <tr>
                    <td class="small">{{ $i->email }}</td>
                    <td>{{ \App\Http\Controllers\ProjectMembers::LABELS[$i->role] ?? $i->role }}</td>
                    <td class="small">{{ \App\Custom\DateText::date($i->created_at) }}</td>
                    <td>
                        @if ($canManage && in_array($i->role, \App\Http\Controllers\ProjectMembers::LEVELS, true))
                            <form method="post" action="{{ route('my.project.members.withdraw', ['project' => $project, 'id' => $i->id]) }}" class="d-inline">
                                @csrf
                                <button type="submit" class="db-btn db-btn-ghost db-btn-sm">Withdraw</button>
                            </form>
                        @endif
                    </td>
                </tr>
            @endforeach
            </tbody>
        </table>
        </div>
    @endif
</x-db.workspace>
@endsection
