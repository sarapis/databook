@extends('layouts.workspace')

@section('content')
{{-- /admin/emails: the follow emails in one place (FollowEmailsAdmin). Counts from the follow
     store, then each email rendered with sample data, HTML and plain text. Admin only. Every
     conditional phrase is precomputed (a directive glued to a word character is not compiled). --}}
<x-db.workspace section="emails">

        <div class="mb-4">
            <div class="db-eyebrow">Admin · Emails</div>
            <h1 class="mb-1">Follow emails</h1>
            <p class="db-page-lead">
                What Databook emails the people who follow a title, a list, a contract or a search.
                Databook writes each email for its reader and sends it through Resend. In Resend's email log,
                which other Sarapis projects share, each one's detail shows an <code>X-Databook-Mail</code>
                header naming the email (below). The log cannot be filtered by it: Resend sets tags only on
                emails sent through its API, and these go by SMTP.
            </p>
        </div>

        <h2 class="h4">Sent in the last 7 and 30 days</h2>
        @if ($countsDown)
            <x-db.alert tone="warning" class="mb-3">The counts could not be read from the API ({{ $countsDown }}). The previews below do not need it.</x-db.alert>
        @endif
        <div class="db-table-wrap mb-2">
            <table class="db-table">
                <thead>
                    <tr><th>Email</th><th class="text-end">7 days</th><th class="text-end">30 days</th></tr>
                </thead>
                <tbody>
                @foreach ($counts as $c)
                    @php
                        $c7 = $c['d7'] === null ? '—' : number_format($c['d7']);
                        $c30 = $c['d30'] === null ? '—' : number_format($c['d30']);
                    @endphp
                    <tr>
                        <td><strong>{{ $c['label'] }}</strong><div class="small text-muted">{{ $c['how'] }}</div></td>
                        <td class="text-end">{{ $c7 }}</td>
                        <td class="text-end">{{ $c30 }}</td>
                    </tr>
                @endforeach
                </tbody>
            </table>
        </div>
        <p class="small text-muted mb-5">Counted from Databook's follow records, which hold who agreed to which emails. No address is read for these counts.</p>

        <h2 class="h4">The emails, with sample data</h2>
        <p class="text-muted">The sample updates come from a test run of the real detector. Every link to stop or manage a follow carries a sample signature and does nothing.</p>

        @foreach ($samples as $s)
            @php
                $sOneClick = $s['oneClick'] ? 'One-click unsubscribe header' : 'No unsubscribe header (nothing is sent again unless they confirm)';
            @endphp
            <section class="db-card mb-4" id="email-{{ $s['type'] }}">
                <div class="db-card-body">
                    <h3 class="db-card-title h5 mb-1">{{ $s['label'] }}</h3>
                    <p class="small text-muted mb-2">{{ $s['when'] }}</p>
                    <dl class="row small mb-3">
                        <dt class="col-sm-3">Subject</dt><dd class="col-sm-9">{{ $s['subject'] }}</dd>
                        <dt class="col-sm-3">Header</dt><dd class="col-sm-9"><code>X-Databook-Mail: {{ $s['mailHeader'] }}</code></dd>
                        <dt class="col-sm-3">Unsubscribe</dt><dd class="col-sm-9">{{ $sOneClick }}</dd>
                    </dl>
                    <div class="row g-3">
                        <div class="col-xl-7">
                            <div class="small fw-semibold mb-1">HTML</div>
                            {{-- sandbox: no script, no navigation from the preview. --}}
                            <iframe class="w-100 border rounded bg-white" style="height: 560px;" sandbox title="{{ $s['label'] }} email, HTML" srcdoc="{{ $s['html'] }}"></iframe>
                        </div>
                        <div class="col-xl-5">
                            <div class="small fw-semibold mb-1">Plain text</div>
                            <pre class="border rounded p-3 small mb-0" style="height: 560px; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere;">{{ $s['text'] }}</pre>
                        </div>
                    </div>
                </div>
            </section>
        @endforeach
</x-db.workspace>
@endsection
