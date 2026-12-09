{{-- The panel of an open-source candidate's AI / Reviewed mark in an Opportunities LIST cell
     (the entry page shows the same facts as table columns). Pass `$cand`: one payload candidate. --}}
<dl>
    <dt>Fit</dt><dd>{{ ucfirst($cand['confidence'] ?? 'not stated') }}</dd>
    @if (!empty($cand['licence']))<dt>Licence</dt><dd>{{ $cand['licence'] }}</dd>@endif
    @if (!empty($cand['why']))<dt>Why</dt><dd>{{ $cand['why'] }}</dd>@endif
</dl>
