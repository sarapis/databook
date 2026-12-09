@extends('layouts.workspace')

@section('content')
{{-- /admin/people/invite: invite people and follow their invitations (owner, 2026-10-16;
     App\Identity\Invitations). Reached from the "Invite people" button on /admin/people.
     PeopleAdmin::invitePage refuses anyone without the admin grant. --}}
@php
    $okMsg = session('people_ok');
    $errMsg = session('people_error');
@endphp
<x-db.workspace section="people">
    <div class="mb-3">
        <a href="{{ route('admin.people') }}" class="small"><i class="bi bi-arrow-left" aria-hidden="true"></i> People</a>
        <h1 class="mt-1 mb-0">Invite people</h1>
    </div>
    @if ($okMsg)
        <x-db.alert tone="success" class="mb-3">{{ $okMsg }}</x-db.alert>
    @endif
    @if ($errMsg)
        <x-db.alert tone="danger" class="mb-3">{{ $errMsg }}</x-db.alert>
    @endif
    @include('admin.partials.people-invites', ['invitations' => $invitations, 'inviteMax' => $inviteMax, 'inviteMessageMax' => $inviteMessageMax,
        'inviteRoles' => $inviteRoles, 'roleLabels' => $roleLabels, 'scopeOptions' => $scopeOptions])
</x-db.workspace>
@endsection
