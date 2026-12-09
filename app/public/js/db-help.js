/* Help icons (App\Custom\HelpIcon): the text behind a `.db-help` icon opens on
 * hover, on keyboard focus, and on click or tap (owner, 2026-09-30).
 *
 * ⚠ DELEGATED, so rows DataTables draws later (deferRender) work too: one Popover on
 * <body> with `selector`. A click reaches the icon as focus, which opens it; a second
 * click, or a click anywhere else, closes it.
 * ⚠ A help icon inside a sortable header must not sort the column: the click is
 * stopped in the CAPTURE phase, before DataTables' header handler sees it.
 */
(function () {
    function init() {
        if (!window.bootstrap || !bootstrap.Popover) { return; }
        new bootstrap.Popover(document.body, {
            selector: '.db-help',
            trigger: 'hover focus',
            placement: 'top',
            container: 'body',
            html: false
        });
        // ⚠ Pressing the pointer focuses the icon BEFORE `click` fires, so whether this
        // click opens or closes is decided from the focus it had at pointerdown.
        var wasFocused = null;
        document.addEventListener('pointerdown', function (e) {
            var icon = e.target.closest && e.target.closest('.db-help');
            wasFocused = icon && document.activeElement === icon ? icon : null;
        }, true);
        document.addEventListener('click', function (e) {
            var icon = e.target.closest && e.target.closest('.db-help');
            if (!icon) { return; }
            e.stopPropagation();
            e.preventDefault();
            if (wasFocused === icon) { icon.blur(); } else { icon.focus(); }
            wasFocused = null;
        }, true);
        document.addEventListener('keydown', function (e) {
            var icon = e.target.closest && e.target.closest('.db-help');
            if (icon && e.key === 'Escape') { icon.blur(); }
        });
    }
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
})();
