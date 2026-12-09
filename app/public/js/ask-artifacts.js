/* The Artifacts list (/chat/artifacts, design study 2026-11-21 A4): search by title, in
 * place. Without it every artifact is still listed and linked. */
(function () {
    'use strict';
    var input = document.querySelector('[data-art-search]');
    var list = document.querySelector('[data-art-list]');
    if (!input || !list) return;
    var none = document.querySelector('[data-art-none]');
    input.addEventListener('input', function () {
        var q = input.value.trim().toLowerCase(), shown = 0;
        list.querySelectorAll('.db-artlist-item').forEach(function (li) {
            var hit = !q || (li.dataset.title || '').indexOf(q) !== -1;
            li.hidden = !hit;
            if (hit) shown++;
        });
        // A16: the status line stays in the tree and its words change, so it is announced.
        if (none) none.textContent = shown > 0 ? '' : 'No artifact matches.';
    });
})();
