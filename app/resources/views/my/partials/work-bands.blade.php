{{-- One pay-spread chart on the Work tab (my/work): the api's bands, the "You" marker placed by the app
     (YourWork::bandOf; the rate is never sent). In: $bands, $you (band index or null), $what (aria). --}}
@php $peak = max(array_map(fn ($b) => (int) $b['people'], $bands)) ?: 1; @endphp
<div class="db-work-bands" role="img" aria-label="{{ $what }}, in {{ count($bands) }} bands{{ $you !== null ? ', with your rate marked' : '' }}">
    @foreach ($bands as $i => $b)
        <div class="db-work-band{{ $you === $i ? ' is-you' : '' }}">
            <span class="db-work-band-label">{{ \App\Custom\Money::short($b['from'], '—') }}–{{ \App\Custom\Money::short($b['to'], '—') }}</span>
            <span class="db-work-band-bar"><span style="width: {{ round(100 * (int) $b['people'] / $peak, 1) }}%"></span></span>
            <span class="db-work-band-n">{{ number_format((int) $b['people']) }}@if ($you === $i) <strong class="db-work-you">You</strong>@endif</span>
        </div>
    @endforeach
</div>
