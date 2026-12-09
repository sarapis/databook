{{-- Ask Databook's launcher (docs/ASK-DATABOOK-PLAN.md): the squirrel, bottom right,
     on the Digital Services pages and an agency's Digital tab only (sub/menubar
     decides). It is a link, not a widget: /ask holds the conversation. On an
     agency's tab it carries the agency, so the examples there name it. Signed-out
     readers get the same link; /ask asks them to sign in. --}}
@php
    $askAgency = isset($org) && is_array($org) ? (\App\Custom\OrgName::shown($org) ?: null) : null;
    $askHref = route('ask', array_filter(['agency' => \App\Http\Controllers\Ask::agency($askAgency)]));
@endphp
<a class="db-ask-launcher" href="{{ $askHref }}" aria-label="Ask Databook a question about City technology spending">
    <img src="{{ asset('img/ask-squirrel-128.png') }}" alt="" width="48" height="48" class="db-ask-squirrel">
    <span class="db-ask-launcher-label">Ask Databook</span>
</a>
