{{-- What a title's size counts (modules/titleanalysis.STAFF): salaried staff by default,
     everyone on the Civil List on request. First in every form that sizes titles, so a
     reader sees what is counted before any threshold. Passed in: $fv, $id. --}}
<div class="col-12 col-md-4"><label class="form-label small mb-1" for="{{ $id }}">Count</label>
	<select class="form-select form-select-sm" id="{{ $id }}" name="staff">
		<option value="salaried" @if ($fv('staff') !== 'all') selected @endif>Salaried staff (paid an annual rate)</option>
		<option value="all" @if ($fv('staff') === 'all') selected @endif>Everyone on the Civil List (hourly and per-session too)</option>
	</select></div>
{{-- A threshold in the same form says what it counts ("Titles held by at least this many
     salaried staff", a [data-count-unit] span): it follows the select as it changes. --}}
<script>
(function () {
	var sel = document.getElementById(@json($id));
	if (!sel || !sel.form) return;
	sel.addEventListener('change', function () {
		var unit = sel.value === 'all' ? 'people' : 'salaried staff';
		sel.form.querySelectorAll('[data-count-unit]').forEach(function (el) { el.textContent = unit; });
	});
})();
</script>
