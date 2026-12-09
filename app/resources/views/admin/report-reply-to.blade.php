@extends('layouts.workspace')

@section('head')
	<meta name="robots" content="noindex, nofollow" />
@endsection

@section('content')
{{-- RESTRICTED: the email address a signed-out sender gave on a contract page ("Share more
     information about this contract"). ADMINS ONLY (workspace:admin; the api checks the
     person's admin grant again: routers/page_reports.py). Shown here and nowhere else: the
     page-reports queue links here and never carries the address. --}}
<x-db.workspace section="review">
        <div class="db-eyebrow">Admin · Reports of a problem</div>
        <h1 class="mb-1">Reply to report {{ $id }}</h1>
        <div class="db-alert db-alert-warning mb-3" role="note">
            <i class="bi bi-lock"></i>
            <div class="db-alert-body">
                <strong>Restricted. Do not share this page.</strong> A sender's email address is private: it is shown
                only here, to admins, so you can follow up.
            </div>
        </div>
        @if ($report === null)
            <div class="db-alert db-alert-danger mb-3" role="alert"><i class="bi bi-exclamation-triangle"></i>
                <div class="db-alert-body">The address could not be read just now. Please try again.</div></div>
        @elseif (empty($report['email']))
            <p>This report was sent by a signed-in person, not from a contract page: there is no address here.
               Their name is on the report.</p>
        @else
            <dl class="db-dl mb-3">
                <dt>Email</dt><dd><a href="mailto:{{ $report['email'] }}">{{ $report['email'] }}</a></dd>
                <dt>Page</dt><dd><a href="{{ $report['page_path'] }}">{{ $report['page_path'] }}</a></dd>
                <dt>Sent</dt><dd>{{ $report['submitted_at'] ? \App\Custom\DateText::dateTime(\Illuminate\Support\Carbon::parse($report['submitted_at'])) : '' }}</dd>
            </dl>
        @endif
        <p><a href="{{ route('review.item', ['queue' => 'page-reports', 'item' => $id]) }}"><i class="bi bi-arrow-left"></i> Back to the report</a></p>
</x-db.workspace>
@endsection
