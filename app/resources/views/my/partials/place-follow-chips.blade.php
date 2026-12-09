{{-- A section's own follow controls (WORKSPACE-PLAN §3): each recommended follow for this section, a
     "Following" chip or a one-click Follow (the band's form, one follow). Variable: chipSection.
     A Follow chip carries its key (data-rec): while the band above offers the same follow, the band's script hides
     the chip, so each follow is offered once at a time (design review 2026-12-04, N15). --}}
@php $chips = array_values(array_filter($recs ?? [], fn ($r) => $r['section'] === $chipSection)); @endphp
@if ($chips && $followsRead)
    <div class="db-place-chips">
        @foreach ($chips as $r)
            @if ($r['following'])
                <a class="db-chip db-chip-on" href="{{ route('my.following') }}"><i class="bi bi-check2" aria-hidden="true"></i> Following {{ preg_match('/^(Your|This) /', $r['label']) ? \Illuminate\Support\Str::lcfirst($r['label']) : $r['label'] }}</a>
            @else
                <form method="post" action="{{ route('my.places.follow', ['place' => $place['id']]) }}" class="d-inline" data-rec="{{ $r['key'] }}">
                    @csrf
                    <input type="hidden" name="follow[]" value="{{ $r['key'] }}">
                    <button class="db-chip" type="submit"><i class="bi bi-bell" aria-hidden="true"></i> Follow {{ preg_match('/^(Your|This) /', $r['label']) ? \Illuminate\Support\Str::lcfirst($r['label']) : $r['label'] }}</button>
                </form>
            @endif
        @endforeach
    </div>
@endif
