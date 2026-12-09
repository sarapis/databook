{{-- An address form for Places (MyPlaces): NYC Planning's address search as you type (js/db-address.js, one
     owner), the picked address's building and lot in hidden fields; the server reads its districts and point
     (YourPlace::withDistricts). Typed and not picked, the search's best match is used.
     Its variables: af (a prefix for its ids, one per form on the page), action, extra (hidden fields),
     withName (ask for a name too), button (its label). --}}
@php $afExtra = $extra ?? []; @endphp
<form method="post" action="{{ $action }}" id="{{ $af }}Form" class="db-place-form">
    @csrf
    @foreach ($afExtra as $k => $v)<input type="hidden" name="{{ $k }}" value="{{ $v }}">@endforeach
    @if (!empty($withName))
        <div>
            <label for="{{ $af }}Name" class="form-label small mb-1">Name</label>
            <input id="{{ $af }}Name" name="name" type="text" class="db-input w-100" maxlength="40" placeholder="Home, Work, Parents…">
        </div>
    @endif
    <div class="db-place-field">
        <label for="{{ $af }}Address" class="form-label small mb-1">Address</label>
        <input id="{{ $af }}Address" type="text" class="db-input w-100" placeholder="Start typing the address" maxlength="200" autocomplete="off" required
            role="combobox" aria-autocomplete="list" aria-expanded="false" aria-controls="{{ $af }}Suggest"
            aria-describedby="{{ $af }}Error" @if (!empty($afError)) aria-invalid="true" @endif>
        <div class="db-place-suggest" id="{{ $af }}Suggest" role="listbox" aria-label="Matching addresses" hidden></div>
        {{-- The error under the field it is about, and the field marked invalid (design review 2026-12-03, p6). --}}
        <p class="small text-danger mb-0 mt-1" id="{{ $af }}Error" role="alert" @if (empty($afError)) hidden @endif>{{ $afError ?? '' }}</p>
    </div>
    @foreach (['label', 'bin', 'bbl', 'cd', 'cc', 'sd'] as $pf)<input type="hidden" name="{{ $pf }}" id="{{ $af }}_{{ $pf }}">@endforeach
    <div><button type="submit" class="db-btn db-btn-primary" id="{{ $af }}Save">{{ $button ?? 'Save' }}</button></div>
</form>
@once
    <script src="{{ asset('js/db-address.js') }}?v={{ filemtime(public_path('js/db-address.js')) }}"></script>
@endonce
<script>
(function () {
    var af = @json($af), btnText = @json($button ?? 'Save');
    var form = document.getElementById(af + 'Form'), err = document.getElementById(af + 'Error'), btn = document.getElementById(af + 'Save');
    var input = document.getElementById(af + 'Address'), dd = document.getElementById(af + 'Suggest');
    if (!form || !window.DBAddress) { return; }
    var set = function (k, v) { document.getElementById(af + '_' + k).value = v || ''; };
    function fail(m) { err.textContent = m; err.hidden = false; input.classList.add('is-invalid'); input.setAttribute('aria-invalid', 'true'); }
    function clear() { err.hidden = true; input.classList.remove('is-invalid'); input.removeAttribute('aria-invalid'); }
    if (!err.hidden) { input.classList.add('is-invalid'); }
    var box = DBAddress.attach(input, dd, { onPick: function () { clear(); btn.focus(); } });
    function save(m) { set('label', m.label); set('bin', m.bin); set('bbl', m.bbl); form.submit(); }
    form.addEventListener('submit', function (e) {
        if (document.getElementById(af + '_label').value) { return; }
        e.preventDefault();
        if (box.picked()) { save(box.picked()); return; }
        var addr = input.value.trim();
        if (addr.length < 6) { fail('Please give a street address.'); input.focus(); return; }
        btn.disabled = true; btn.textContent = 'Saving…'; clear();
        DBAddress.search(addr).then(function (m) {
            if (!m || !(m.bin || m.bbl)) { throw new Error('not found'); }
            save(m);
        }).catch(function () {
            btn.disabled = false; btn.textContent = btnText;
            fail('We could not find that address in New York City. Start typing it and pick it from the list.'); input.focus();
        });
    });
})();
</script>
