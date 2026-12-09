@extends('layout')

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
{{-- ADD CONTEXT to a contract on the public review list (owner, 2026-10-19). Any signed-in
     person: the vendor, the agency, a researcher. Moderated: nothing here is shown until a
     reviewer accepts it. The api (/annotate/review/{id}) checks every value. --}}
<div class="inner_container">
    <div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5); max-width: 820px;">
        <div class="db-eyebrow"><a href="{{ route('procurement.review-priority') }}">Contracts worth a closer look</a></div>
        <h1>Add context to {{ $id }}</h1>
        <p class="db-page-lead">If you know why this contract looks the way it does, say so here. Vendors, agencies,
            researchers and anyone else are welcome. A reviewer reads every submission, and once accepted it is shown
            beside this contract on the list, with the role you write as and no name.</p>

        @if (session('context_ok'))
            <div class="db-alert db-alert-success mb-3" role="status"><i class="bi bi-check2-circle" aria-hidden="true"></i>
                <div class="db-alert-body">{{ session('context_ok') }}</div></div>
        @endif
        @if (session('context_error'))
            <div class="db-alert db-alert-danger mb-3" role="alert"><i class="bi bi-exclamation-triangle" aria-hidden="true"></i>
                <div class="db-alert-body">{{ session('context_error') }}</div></div>
        @endif

        <h2 class="h5">Why it is listed</h2>
        <ul>
            @foreach (($listing['flags'] ?? []) as $f)
                <li><strong>{{ $f['label'] }}.</strong> {{ $f['reason'] }}</li>
            @endforeach
        </ul>
        @if (!empty($listing['context']))
            <h2 class="h5 mt-3">Context already added</h2>
            <ul>
                @foreach ($listing['context'] as $c)
                    <li>{{ $c['body'] }} <span class="text-muted small">(written as: {{ $c['role'] }})</span></li>
                @endforeach
            </ul>
        @endif

        <form method="post" action="{{ route('procurement.review-priority.context.store', ['id' => $id]) }}" class="mt-4">
            @csrf
            <fieldset class="mb-3">
                <legend class="form-label">You are writing as</legend>
                @foreach ($roles as $key => $label)
                    <div class="form-check">
                        <input class="form-check-input" type="radio" name="role" id="role-{{ $key }}" value="{{ $key }}" @checked(old('role') === $key) required>
                        <label class="form-check-label" for="role-{{ $key }}">{{ $label }}</label>
                    </div>
                @endforeach
            </fieldset>
            <div class="mb-3">
                <label for="ctxBody" class="form-label">Context</label>
                <textarea id="ctxBody" name="body" class="form-control" rows="6" minlength="20" maxlength="2000" required>{{ old('body') }}</textarea>
                <div class="form-text">Facts that explain the pattern, such as an approval, a document, or why the work grew. Please leave out personal information.</div>
            </div>
            <div class="mb-3">
                <label for="ctxSource" class="form-label">A link to a source (optional)</label>
                <input id="ctxSource" name="source_url" type="url" class="form-control" placeholder="https://" value="{{ old('source_url') }}">
            </div>
            <button type="submit" class="btn btn-primary">Send for review</button>
        </form>
    </div>
</div>
@endsection
