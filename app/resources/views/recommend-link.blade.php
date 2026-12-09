@extends('layout')

@section('menubar')
    @include('sub.menubar')
@endsection

@section('content')
{{-- /r/{token} (App\Http\Controllers\RecommendLink; docs/QUESTIONS-ANSWER-FLOW-PLAN.md §8 step 7):
     "Not the right person?", no sign-in. Every choice is a POST; nobody is told which. --}}
<div class="container py-5" style="max-width: 640px">
    <h1 class="h3">Not the right person for Q{{ (int) $r['number'] }}?</h1>
    @if (empty($r['public']))
        <p>This question is no longer open to the public. Thanks for coming.</p>
    @else
        <p class="text-muted">On {{ $r['site'] ?? 'a Databook project' }}.
            @if ($questionUrl)<a href="{{ $questionUrl }}">Read the question</a>.@endif
            Nobody is told what you choose here.</p>
    @endif
    @if ($done)
        <x-db.alert tone="success" icon="check2-circle">{{ $done }}</x-db.alert>
    @endif
    @if (!$done || $passedOn)
        <div class="d-flex flex-wrap gap-2 mb-4">
            <form method="post" action="{{ route('recommend.decline', ['token' => $token]) }}">@csrf
                <button type="submit" class="db-btn db-btn-primary">Don't send me Q{{ (int) $r['number'] }} again</button></form>
            <form method="post" action="{{ route('recommend.stop', ['token' => $token]) }}">@csrf
                <button type="submit" class="db-btn db-btn-ghost">Don't send me any suggestions</button></form>
            @if ($projectStop)<a class="db-btn db-btn-ghost" href="{{ $projectStop }}">Stop emails about this project</a>@endif
        </div>
    @endif
    @if (!empty($r['public']) && !$passedOn)
        <h2 class="h5 mt-4" id="pass-on">Know someone better? Pass it on</h2>
        <p class="text-muted small">We'll email them this question in your place, once. No sign-in needed.</p>
        @if (session('pass_on_error'))<x-db.alert tone="danger" icon="exclamation-triangle">{{ session('pass_on_error') }}</x-db.alert>@endif
        <form method="post" action="{{ route('recommend.pass-on', ['token' => $token]) }}">@csrf
            <label class="form-label" for="po-email">Their email</label>
            <input class="form-control mb-2" type="email" id="po-email" name="email" maxlength="254" required value="{{ old('email') }}">
            <label class="form-label" for="po-name">Their name <span class="text-muted">(optional)</span></label>
            <input class="form-control mb-2" id="po-name" name="name" maxlength="80" value="{{ old('name') }}">
            <label class="form-label" for="po-note">A note for them <span class="text-muted">(optional, 500 characters, no links)</span></label>
            <textarea class="form-control mb-2" id="po-note" name="note" rows="3" maxlength="500">{{ old('note') }}</textarea>
            <button type="submit" class="db-btn db-btn-primary">Pass it on</button>
        </form>
    @endif
</div>
@endsection
