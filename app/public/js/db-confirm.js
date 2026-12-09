/* A form that says data-confirm="…" asks before it is sent. For pages under the shared page's
 * strict Content-Security-Policy (App\Custom\SharedPage), where an inline onsubmit never runs
 * (review 2026-11-22 U13: the admin's Stop the link and Take down). */
(function () {
    'use strict';
    document.addEventListener('submit', function (e) {
        var f = e.target;
        if (f && f.dataset && f.dataset.confirm && !window.confirm(f.dataset.confirm)) e.preventDefault();
    }, true);
})();
