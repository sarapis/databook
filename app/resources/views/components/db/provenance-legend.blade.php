{{-- Once per page that uses compact marks: what each mark means. City-published
     data carries no mark, and the legend says so, because an absence is only
     readable if it is stated. --}}
@props(['tiers' => ['derived', 'ai', 'reviewed', 'volunteer']])
<div {{ $attributes->merge(['class' => 'db-prov-legend']) }} role="note">
    <span>Unmarked values are as the City published them.</span>
    @foreach ($tiers as $tier)
        <x-db.provenance-mark :tier="$tier" />
    @endforeach
    @if (\Illuminate\Support\Facades\Route::has('about.provenance'))<a href="{{ route('about.provenance') }}">What these mean</a>@endif
</div>
