{{-- The page editor's behaviour (docs/MANAGE-SITE-REDESIGN-PLAN.md §3): the formatting toolbar
     wraps or prefixes the selection in Markdown, and the preview follows the typing. A preview
     is the site's own compiler (POST .../site/preview): it is asked once the typing pauses,
     and an older answer arriving after a newer one is dropped. $previewDoc is the page's slug. --}}
<script>
(function () {
    var form = document.getElementById('docForm'), text = document.getElementById('body_md'),
        title = document.getElementById('title'), out = document.getElementById('preview'),
        state = document.getElementById('previewState');
    if (!form || !text) return;

    // ── toolbar ──
    var wrap = {bold: ['**', '**', 'bold text'], italic: ['*', '*', 'italic text'], link: ['[', '](https://)', 'link text']};
    var line = {h2: '## ', h3: '### ', ul: '- ', ol: '1. ', quote: '> '};
    document.querySelectorAll('[data-md]').forEach(function (b) {
        b.addEventListener('click', function () {
            var cmd = b.getAttribute('data-md'), s = text.selectionStart, e = text.selectionEnd, v = text.value, sel = v.slice(s, e);
            if (wrap[cmd]) {
                var w = wrap[cmd], inner = sel || w[2];
                text.setRangeText(w[0] + inner + w[1], s, e, 'end');
                if (!sel) text.setSelectionRange(s + w[0].length, s + w[0].length + inner.length);
            } else {
                var from = v.lastIndexOf('\n', s - 1) + 1, block = v.slice(from, e);
                text.setRangeText(block.split('\n').map(function (l) { return line[cmd] + l; }).join('\n'), from, e, 'end');
            }
            text.focus();
            text.dispatchEvent(new Event('input'));
        });
    });

    // ── live preview ──
    var timer = null, seq = 0;
    function preview() {
        var mine = ++seq;
        state.textContent = 'Updating…';
        fetch(@json(route('my.project.site.preview', ['project' => $project])), {
            method: 'POST', credentials: 'same-origin',
            headers: {'Content-Type': 'application/json', 'Accept': 'application/json',
                      'X-CSRF-TOKEN': form.querySelector('input[name=_token]').value},
            body: JSON.stringify({doc: @json($previewDoc), body_md: text.value, title: title ? title.value : ''})
        }).then(function (r) { return r.json(); }).then(function (j) {
            if (mine !== seq) return;
            if (j.ok) { out.innerHTML = j.html; state.textContent = 'As the site will show it (not saved).'; }
            else { out.innerHTML = ''; var p = document.createElement('p'); p.className = 'text-danger';
                   p.textContent = 'The site would refuse this: ' + (j.errors || []).join(' · '); out.appendChild(p); state.textContent = ''; }
        }).catch(function () { if (mine === seq) state.textContent = 'The preview could not be built.'; });
    }
    function soon() { clearTimeout(timer); timer = setTimeout(preview, 700); }
    text.addEventListener('input', soon);
    if (title) title.addEventListener('input', soon);
    preview();
})();
</script>
