{{-- Your home, a compact card in the Feed's right rail (Board 1; it was a full-width band under the feed until the
     design review of 2026-12-03, M1). App\Identity\YourPlace::of (Places' Home) via MyDashboard::following: $place,
     $placeLinks. Its address is set ONLY on Places (/my/places): the form that saved it here was retired (owner,
     2026-12-03), so the one address store has one editor. --}}
<h2 id="your-place">Your home</h2>
@if (!empty($placeHidden))
	<p class="db-my-muted"><i class="bi bi-eye-slash" aria-hidden="true"></i> Not shown while you view as someone: a saved address is private to the person.</p>
@elseif ($place)
	<p><i class="bi bi-house" aria-hidden="true"></i> <strong>{{ $place['label'] }}</strong></p>
	<ul class="mb-2">
		@foreach ($placeLinks as [$plLabel, $plUrl, $plWhat])
			<li><a href="{{ $plUrl }}">{{ $plLabel }}</a></li>
		@endforeach
	</ul>
	<p><a href="{{ route('my.places') }}">Everything about your places <span aria-hidden="true">&rarr;</span></a></p>
@else
	<p class="db-my-muted">Save your address to get straight to your building, who represents you, and your districts. Only you see it.</p>
	<p><a href="{{ route('my.places', ['add' => 1]) }}">Save your home on Places <span aria-hidden="true">&rarr;</span></a></p>
@endif
