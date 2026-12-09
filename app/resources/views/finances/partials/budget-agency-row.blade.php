{{-- One budget unit's row on /finances/budget: OMB at each stage, then Checkbook's
     modified and spent for the same organisation. Needs $a (an /oce/budget/stages
     agency), $cbByOrg, $fy, $short and $label from the page; $link false for a unit
     that is not an agency (no explorer). Computes nothing. --}}
@php
    $c = $a['org_id'] ? $cbByOrg->get((string) $a['org_id']) : null;
    $s = $a['stages'] ?? [];
    $link = ($link ?? true) && $a['org_id'];
@endphp
<tr>
    <td class="fw-semibold">
        @if($link)<a href="{{ route('finances.budget.agency', ['id' => $a['org_id']]) . ($fy ? '?fiscal_year=' . $fy : '') }}">{{ $label($a) }}</a>
        @else{{ $label($a) }}@endif
    </td>
    @foreach(['Preliminary', 'Executive', 'Adopted'] as $name)
        <td class="fin-num" data-order="{{ $s[$name]['total'] ?? 0 }}">{{ isset($s[$name]) ? $short($s[$name]['total']) : '—' }}</td>
    @endforeach
    <td class="fin-num">{{ isset($s['Adopted']) ? number_format($s['Adopted']['positions']) : '—' }}</td>
    <td class="fin-num">{{ $c ? $short($c['modified']) : '—' }}</td>
    <td class="fin-num">{{ $c ? $short($c['spent']) : '—' }}</td>
</tr>
