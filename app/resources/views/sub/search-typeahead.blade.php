{{-- The header search's typeahead (sub/menubar and the Workspace app bar, one copy). Debounced fetch of /search/suggest; keyboard
     navigable (&uarr;/&darr;/Enter/Esc); click-out closes. Enter with nothing highlighted
     falls through to the form submit &rarr; full /search page. --}}
<script>
(function () {
    var input = document.getElementById('dbHeaderSearchInput');
    var dd = document.getElementById('dbHeaderSearchDD');
    if (!input || !dd) return;
    var SUGGEST_URL = @json(route('search.suggest'));

    var items = [], active = -1, lastQuery = '', timer = null, ctrl = null;

    function close() {
        dd.hidden = true; dd.innerHTML = ''; items = []; active = -1;
        input.setAttribute('aria-expanded', 'false');
    }

    function setActive(i) {
        if (active > -1 && items[active]) items[active].classList.remove('is-active');
        active = i;
        if (active > -1 && items[active]) {
            items[active].classList.add('is-active');
            items[active].scrollIntoView({ block: 'nearest' });
        }
    }

    function go(el) {
        if (!el) return;
        // Which suggestion people pick (Analytics: select_content, a key event).
        if (window.gtag) gtag('event', 'select_content', {content_type: 'search_suggestion',
            item_id: el.dataset.url, search_term: input.value.trim()});
        if (el.dataset.external === '1') window.open(el.dataset.url, '_blank', 'noopener');
        else window.location.href = el.dataset.url;
    }

    function render(suggestions) {
        if (!suggestions.length) { close(); return; }
        dd.innerHTML = '';
        suggestions.forEach(function (s) {
            var a = document.createElement('a');
            a.className = 'db-suggest-item';
            a.href = s.url;
            a.setAttribute('role', 'option');
            a.dataset.url = s.url;
            a.dataset.external = s.external ? '1' : '0';
            if (s.external) { a.target = '_blank'; a.rel = 'noopener'; }
            var title = document.createElement('span');
            title.className = 'db-suggest-title';
            title.textContent = s.title || '';
            var meta = document.createElement('span');
            meta.className = 'db-suggest-meta';
            meta.textContent = s.meta || s.type_label || '';
            a.appendChild(title); a.appendChild(meta);
            a.addEventListener('mousemove', function () { setActive(items.indexOf(a)); });
            // mousedown (not click) fires before the input's blur closes the dropdown.
            a.addEventListener('mousedown', function (e) { e.preventDefault(); go(a); });
            dd.appendChild(a);
        });
        items = Array.prototype.slice.call(dd.querySelectorAll('.db-suggest-item'));
        active = -1;
        dd.hidden = false;
        input.setAttribute('aria-expanded', 'true');
    }

    function fetchSuggest(q) {
        if (ctrl) ctrl.abort();
        ctrl = new AbortController();
        fetch(SUGGEST_URL + '?q=' + encodeURIComponent(q), {
            signal: ctrl.signal, headers: { 'Accept': 'application/json' }
        })
            .then(function (r) { return r.ok ? r.json() : null; })
            .then(function (data) {
                if (!data || input.value.trim() !== q) return;  // stale guard
                render(data.suggestions || []);
            })
            .catch(function () { /* aborted or network error - ignore */ });
    }

    input.addEventListener('input', function () {
        var q = input.value.trim();
        if (q === lastQuery) return;
        lastQuery = q;
        clearTimeout(timer);
        if (q.length < 2) { close(); return; }
        timer = setTimeout(function () { fetchSuggest(q); }, 180);
    });

    input.addEventListener('keydown', function (e) {
        if (dd.hidden || !items.length) return;
        if (e.key === 'ArrowDown') { e.preventDefault(); setActive((active + 1) % items.length); }
        else if (e.key === 'ArrowUp') { e.preventDefault(); setActive((active - 1 + items.length) % items.length); }
        else if (e.key === 'Enter') {
            if (active > -1) { e.preventDefault(); go(items[active]); }  // else: form submits -> /search
        }
        else if (e.key === 'Escape') { close(); }
    });

    input.addEventListener('focus', function () {
        if (items.length && input.value.trim().length >= 2) {
            dd.hidden = false; input.setAttribute('aria-expanded', 'true');
        }
    });

    document.addEventListener('click', function (e) {
        if (!e.target.closest || !e.target.closest('.db-header-search')) close();
    });
})();
</script>
