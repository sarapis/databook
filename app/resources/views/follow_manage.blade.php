@extends('layout')

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
{{-- "Change what you follow" from any follow email (App\Http\Controllers\Follow::manage): the link
     carries the address's hash and its signature, never the address. A reader with an account
     can do the same under /my/following ("Following"). --}}
<div class="inner_container">
	<div class="container" style="padding-top: var(--db-space-4); padding-bottom: var(--db-space-6); max-width: 760px;">
		<h1>What you follow</h1>
		@if (!$ok)
			<p>{{ $error ?: 'This link is not valid.' }}</p>
		@else
			@if ($saved)<div class="db-alert db-alert-success mb-3" role="status"><div class="db-alert-body">{{ $saved }}</div></div>@endif
			{{-- Signed out (docs/FOLLOW-ACCOUNTS-PLAN.md §5): this works without signing in, and it is all on their account too. --}}
			@if (!empty($accountLine))
				<p>This is on your Databook account. <a href="{{ route('identity.signin', ['return' => '/my/following']) }}">Sign in</a> with this email address to see it with everything else you follow, or change it here without signing in.</p>
			@endif
			<form method="post" action="{{ $action }}">
				@csrf
				<fieldset class="mb-4">
					<legend class="form-label fs-6 fw-semibold mb-1">Your digest</legend>
					@foreach ($data['cadences'] as $c)
						<div class="form-check"><input class="form-check-input" type="radio" name="cadence" value="{{ $c['cadence'] }}" id="cad{{ $loop->index }}" @if ($data['cadence'] === $c['cadence']) checked @endif><label class="form-check-label" for="cad{{ $loop->index }}">{{ $c['label'] }}</label></div>
					@endforeach
				</fieldset>
				@if (!$data['follows'])
					<p>You follow nothing at the moment.</p>
				@else
					<table class="db-table">
						<thead><tr><th scope="col">What</th><th scope="col">Email me</th><th scope="col">Stop</th></tr></thead>
						<tbody>
						@foreach ($data['follows'] as $f)
							<tr>
								<td><a href="{{ $f['url'] }}">{{ $f['label'] }}</a>@if ($f['kind'] === 'list_position' && isset($f['params']['list_no']))<br><span class="small">Your list number: {{ $f['params']['list_no'] }}</span>@endif</td>
								<td><select name="delivery[{{ $f['id'] }}]" class="db-select" aria-label="How to hear about {{ $f['label'] }}">
									@foreach ($data['deliveries'] as $d)
										<option value="{{ $d['delivery'] }}" @if ($f['delivery'] === $d['delivery']) selected @endif>{{ $d['label'] }}</option>
									@endforeach
								</select></td>
								<td><input type="hidden" name="stop[{{ $f['id'] }}]" value="0"><input class="form-check-input" type="checkbox" name="stop[{{ $f['id'] }}]" value="1" aria-label="Stop following {{ $f['label'] }}"></td>
							</tr>
						@endforeach
						</tbody>
					</table>
				@endif
				<button type="submit" class="db-btn db-btn-primary mt-3">Save</button>
			</form>
			<p class="small mt-4">Have a Databook account? Sign in to follow anything in one click and see it all under <a href="{{ route('my.following') }}">Following</a>.</p>
		@endif
	</div>
</div>
@endsection
