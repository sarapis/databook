/* =============================================================================
   db-tables.js — the Digital Services section's table standard, in one place.

   Opt in by putting `db-dt` on a <table>. Every such table gets:
     · 10 rows a page, with pagination once there are more than 10
     · click-to-sort on every column
     · the order the SERVER chose as the initial order (`order: []`)

   ⚠⚠ WHY THE MONEY SORT IS PARSED HERE RATHER THAN KEYED IN THE MARKUP.
   The section renders money two ways, and they do not sort alike — measured in
   a live page by building tables and reading DataTables' own detected type:

       $573,752,896   -> `num-fmt`  -> sorts correctly, needs nothing
       $10.0M         -> `string`   -> sorts $1.2B, $10.0M, $357.8M, $4.1M, $900K

   The abbreviated form is not monotonic in its value, so it needs a sort key.
   16 tables in this section carry it with NO `data-order` at all, including the
   408-row vendor table and a column where `$587K` sits beside `$574.6M`.

   The obvious fix is to emit `data-order` from the formatter — except `$fmtM` is
   defined FIVE times, once per view, 41 call sites. Adding the key at source
   means changing five copies of one rule and hoping the sixth is never written.
   Parsing the RENDERED TEXT has one owner, covers every table present and
   future, and cannot drift from a formatter it never reads.

   ⚠ Where `data-order` already exists DataTables uses it and ignores the text,
   so the two coexist and the server's key still wins. Nothing here overrides a
   key that was deliberately set.
   ============================================================================= */
// ⚠ ONE OWNER FOR THE PAGE SIZE. The Product families table keeps a bespoke
// init (it owns the `licFragOnly` filter, which needs the instance), so it reads
// this rather than typing 10 again -- two copies is how 25/25/25 drifted.
//
// ⚠⚠ HALVED ON A PHONE, AND THE REASON IS MEASURED. Every row on these tables
// wraps to several lines at 390px, so ten of them is most of the page's height:
// the product family page measured 13,677px at 390 against 7,834 at 1440, and
// four paginated tables were nearly all of the difference. Five rows a page is
// the same table with a pager that costs one more tap -- and a pager is cheaper
// than a scroll a reader cannot see the end of.
// ⚠ READ ONCE, AT LOAD, not on resize: DataTables fixes pageLength at init, so a
// value that changed with the viewport would leave a rotated phone showing a
// length its pager disagrees with. A reload applies the new one.
// ⚠ 768 is Bootstrap's own md breakpoint, the same one the layout's `col-md-*`
// and `d-none d-md-block` use, so the table and the sidebar change together.
window.DB_TABLE_PAGE = (window.matchMedia && window.matchMedia('(max-width: 767.98px)').matches) ? 5 : 10;

(function () {
    if (!window.jQuery || !jQuery.fn || !jQuery.fn.DataTable) { return; }
    var $ = jQuery;

    // ⚠⚠ A CELL READ FROM AN OBJECT FIELD IS TEXT, NOT HTML (review 2026-11-14 M17).
    // 33 views give DataTables `{data: 'field'}` columns with no render, and DataTables
    // writes a cell's display value as innerHTML: a City or api field holding
    // `<img src=x onerror=...>` ran on the page. So the DEFAULT render, for every table on
    // every page, escapes a display value when ALL of these hold:
    //   - the column reads a NAMED field (`data: 'x'`), not a function (those build their
    //     own markup on purpose) and not a column index;
    //   - the row did not come from the page's own HTML (`src: 'dom'`: a server-rendered
    //     cell is markup the view escaped already);
    //   - the column sets no render of its own (`columns` or `columnDefs`: either replaces
    //     this default, as DataTables does with any column default).
    // Sorting, type detection and filtering read the raw value, unchanged.
    var dtEsc = function (s) {
        return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
                .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    };
    if ($.fn.dataTable.defaults && $.fn.dataTable.defaults.column) {
        $.fn.dataTable.defaults.column.mRender = function (data, type, row, meta) {
            if (type !== 'display' || typeof data !== 'string' || !meta || !meta.settings) { return data; }
            var col = meta.settings.aoColumns[meta.col];
            var rec = meta.settings.aoData[meta.row];
            if (!col || typeof col.mData !== 'string' || (rec && rec.src === 'dom')) { return data; }
            return dtEsc(data);
        };
    }

    // $1.04B · $593.4M · $587K · $2,847.5M · 12.3% · 1,205 · $0 · — · (blank)
    var NUMISH = /^\s*[-+]?\$?\s*[\d,]+(?:\.\d+)?\s*(?:[KMB]|%)?\s*$/i;
    var MULT = { k: 1e3, m: 1e6, b: 1e9 };

    function parseNum(raw) {
        if (raw === null || raw === undefined) { return null; }
        var s = String(raw).replace(/<[^>]*>/g, '').trim();
        if (!s || !NUMISH.test(s)) { return null; }
        var suffix = s.slice(-1).toLowerCase();
        var mult = MULT[suffix] || 1;
        var n = parseFloat(s.replace(/[^0-9.\-+]/g, ''));
        return isNaN(n) ? null : n * mult;
    }

    // A column is ours only if EVERY non-empty cell parses AND at least one
    // carries a suffix or a currency mark — otherwise leave DataTables' own
    // `num`/`num-fmt`/`string` detection alone. ⚠ Claiming a plain-integer
    // column would change nothing but would hide which mechanism is sorting it.
    $.fn.dataTable.ext.type.detect.unshift(function (d) {
        if (d === null || d === undefined) { return null; }
        var s = String(d).trim();
        if (s === '' || s === '—' || s === '-') { return 'db-money'; }
        if (!NUMISH.test(s)) { return null; }
        return /[KMB%$]/i.test(s) ? 'db-money' : null;
    });

    // ⚠ An unparseable or empty cell sorts LAST in both directions rather than
    // as zero: "not published" is not "$0", and this repo has shipped a rendered
    // $0 that was a claim the City never made. -Infinity would put every em dash
    // at the top of an ascending sort and read as the cheapest rows.
    $.fn.dataTable.ext.type.order['db-money-pre'] = function (d) {
        var n = parseNum(d);
        return n === null ? -Infinity : n;
    };

    // ⚠⚠ A DATE SORTS BY ITS DAY, NOT ITS SPELLING (owner 2026-12-04: one format, "March 31, 2030").
    // The legacy formatters in script.js (toDashDate, usToDashDate, toUsDateNowrap) used to return ISO,
    // which sorted right as a string; they now return DBDate's text, which as a string puts April before
    // March. Like the money sort above, this reads the RENDERED text back (dbDateSortKey in script.js), so
    // it covers every table those formatters feed, from views and *Datasets.php alike, without a key at
    // each call site (DataTables calls a `data: function (r)` column with the row only). A column is ours
    // only if every non-empty cell is a DBDate date; a `data-order` key still wins where one is set.
    $.fn.dataTable.ext.type.detect.unshift(function (d) {
        if (d === null || d === undefined || typeof window.dbDateSortKey !== 'function') { return null; }
        var s = String(d).replace(/<[^>]*>/g, '').trim();
        if (s === '' || s === '—' || s === '-') { return 'db-date'; }
        return window.dbDateSortKey(s) ? 'db-date' : null;
    });
    // An empty cell keys as '' (first ascending), as it did when the cells were ISO strings.
    $.fn.dataTable.ext.type.order['db-date-pre'] = function (d) {
        return window.dbDateSortKey(d) || '';
    };

    /* -------------------------------------------------------------------------
       DBTable.columnFilters(api, opts) -- the ONE builder of per-column filter
       dropdowns.

       ⚠⚠ WHY THIS EXISTS. About 16 views built their own column filters inside
       `initComplete`, three ways (measured 2026-10-22): an unlabelled
       `<select class="filter">` whose only label was the placeholder
       "- Column Name -" (cut off once it outgrew its box), option values with HTML
       stripped and sometimes split on a per-column delimiter, and three different
       searches (substring; exact regex, unescaped; exact regex, escaped). Each
       copy drifted on its own, so a look or behaviour change meant editing every
       view. Reviewer feedback asked for the /projects look: a label above the
       field and "All" as the empty choice. That is the design system's own
       `.db-field`, so the builder emits exactly that.

       opts:
         columns   column indexes to filter (required)
         into      where the fields go; default the table's legacy `div.toolbar
                   .row`, else a `.db-table-filters` strip made above the table
         delims    {col: delimiter} for cells holding several values
         exact     true: whole-value match (escaped); default: substring match
         defaults  {col: value} chosen at once (an exact option, else the first
                   option containing it)
         labels    {col: 'Label'} instead of the column header
         format    {col: fn(value) -> option text}
         all       the empty choice's text (default 'All')
         onChange  fn(col, value) after the table redraws
         ids       {col: 'id'} instead of `filter-<col>`: a page with two tables
                   filtering the same column index needs distinct ids, and pages
                   whose own code finds a filter by a fixed id (#filter-tags) keep it
         extract   {col: fn(cell) -> [values]} instead of strip-and-split, for a
                   cell holding several linked values (an org's tags)
         values    {col: [values]} the choices, instead of reading the loaded rows:
                   a server-paged table holds one page, so its choices come from
                   the api (orgsection, #1142)
         selected  {col: value} shown as chosen WITHOUT searching or redrawing:
                   the caller already set that search (a server table's preset,
                   so it fetches once)
       Returns {col: jQuery select}. Each select keeps `id="filter-<col>"` (unless
       `ids` names one) and class `filter`, so page code that finds a filter by id
       still does.
       ------------------------------------------------------------------------- */
    function columnFilters(api, opts) {
        opts = opts || {};
        var delims = opts.delims || {}, labels = opts.labels || {}, format = opts.format || {};
        var defaults = opts.defaults || {}, ids = opts.ids || {}, extract = opts.extract || {};
        var given = opts.values || {}, selected = opts.selected || {};
        var tableId = $(api.table().node()).attr('id') || '';
        var $wrap = $(api.table().container());
        var $into = opts.into ? $(opts.into) : $wrap.find('div.toolbar .row').first();
        if (!$into.length) {
            $into = $('<div class="db-table-filters"></div>').insertBefore($(api.table().node()));
        }
        var out = {};
        (opts.columns || []).forEach(function (c) {
            var column = api.column(c);
            var id = ids[c] || ('filter-' + c);
            var label = labels[c] || $(column.header()).text().trim();
            var $field = $('<div class="db-field"></div>');
            $('<label></label>').attr('for', id).text(label).appendTo($field);
            var $sel = $('<select class="filter"></select>').attr({id: id, name: id, 'aria-controls': tableId})
                .append($('<option value="" selected></option>').text(opts.all || 'All'))
                .appendTo($field);
            $field.appendTo($into);

            var seen = {};
            (given[c] || []).forEach(function (v) { v = String(v).trim(); if (v !== '') { seen[v] = true; } });
            // Given choices replace the loaded rows' (an empty DataTables API, so `each` keeps its signature).
            (c in given ? column.data().filter(function () { return false; }) : column.data()).each(function (d) {
                if (d === null || d === undefined) { return; }
                var parts;
                if (extract[c]) {
                    parts = extract[c](d) || [];
                } else {
                    d = typeof d === 'string' ? d.replace(/<[^>]+>/g, '') : String(d);
                    parts = (c in delims && delims[c]) ? d.split(delims[c]) : [d];
                }
                parts.forEach(function (v) { v = String(v).trim(); if (v !== '') { seen[v] = true; } });
            });
            // ⚠ A formatter may return MARKUP: toDashDate wraps the date in a
            // <span class="text-nowrap">. The old hand-built selects concatenated it
            // into the option's HTML, where it collapsed to text; set as text it
            // showed the tags. Reduced to text in an INERT document (DOMParser runs
            // no script and loads no image), never through .html(), since the value
            // inside it comes from the data.
            Object.keys(seen).sort().forEach(function (v) {
                var txt = format[c]
                    ? new DOMParser().parseFromString(String(format[c](v)), 'text/html').body.textContent
                    : v;
                $('<option></option>').attr('value', v).text(txt).appendTo($sel);
            });

            function apply(v) {
                if (opts.exact) {
                    column.search(v ? '^' + $.fn.dataTable.util.escapeRegex(v) + '$' : '', true, false).draw();
                } else {
                    column.search(v || '', false, false).draw();
                }
                if (opts.onChange) { opts.onChange(c, v); }
            }
            $sel.on('change', function () { apply($(this).val()); });
            if (selected[c] !== undefined && selected[c] !== null) { $sel.val(String(selected[c])); }

            var want = defaults[c];
            if (want !== undefined && want !== null && want !== '') {
                var $opt = $sel.find('option').filter(function () { return this.value === String(want); });
                if (!$opt.length) {
                    $opt = $sel.find('option').filter(function () { return this.value && this.value.indexOf(String(want)) !== -1; });
                }
                if ($opt.length) { $sel.val($opt.first().val()); apply($sel.val()); }
            }
            out[c] = $sel;
        });
        return out;
    }

    /* -------------------------------------------------------------------------
       DBTable.foldColumns(table) -- a wide table's lower-priority columns fold
       into an expandable row when, and only when, the table does not fit its box.

       Opt in with `data-db-fold` on the <table> and `db-fold` on each folding <th>
       and its <td>s; every such table is set up on load. Unfolded, the table is
       exactly as rendered. Folded (`is-folded`), the `db-fold` cells hide and each
       row gets a leading button that opens a detail row listing them, label and
       value, the cell's own markup kept (links, marks).

       ⚠⚠ WHY "WHEN IT DOES NOT FIT", MEASURED, NOT A BREAKPOINT. The same table
       sits in boxes of very different widths at one window width: the shared title
       explorer (/titles, Low-paying titles, Exams offered) had 1,342px on /titles
       and 846px on a project page inside the signed-in site shell, both at 1400px,
       against ~1,105px for all fifteen columns (measured 2026-10-23). A media query
       would fold the one that fits or keep the one that scrolls. The box is watched
       (ResizeObserver), so a rail opening or closing refolds it.
       ------------------------------------------------------------------------- */
    function foldColumns(table) {
        if (!table || table.getAttribute('data-db-fold-ready')) { return; }
        var head = table.tHead && table.tHead.rows[0];
        var box = table.parentElement;
        if (!head || !box || !head.querySelector('th.db-fold')) { return; }
        table.setAttribute('data-db-fold-ready', '1');
        var labels = Array.prototype.map.call(head.cells, function (th) {
            return th.classList.contains('db-fold') ? th.textContent.replace(/\s+/g, ' ').trim() : null;
        });

        var th = document.createElement('th');
        th.className = 'db-fold-toggle';
        th.scope = 'col';
        th.innerHTML = '<span class="visually-hidden">More</span>';
        head.insertBefore(th, head.firstChild);

        Array.prototype.forEach.call(table.tBodies[0] ? table.tBodies[0].rows : [], function (tr, i) {
            // A message row ("No titles match") spans the table: it gets no button.
            if (tr.cells.length !== labels.length) {
                if (tr.cells.length === 1) { tr.cells[0].colSpan += 1; }
                return;
            }
            var folded = [];
            Array.prototype.forEach.call(tr.cells, function (td, c) {
                if (labels[c] !== null) { folded.push([labels[c], td]); }
            });
            var td = document.createElement('td');
            td.className = 'db-fold-toggle';
            var id = (table.id || 'db-fold') + '-more-' + i;
            var btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'db-fold-btn';
            btn.setAttribute('aria-expanded', 'false');
            btn.setAttribute('aria-controls', id);
            btn.setAttribute('aria-label', 'Show ' + folded.length + ' more figures');
            btn.innerHTML = '<i class="bi bi-chevron-right" aria-hidden="true"></i>';
            td.appendChild(btn);
            tr.insertBefore(td, tr.firstChild);

            btn.addEventListener('click', function () {
                var more = document.getElementById(id);
                var open = btn.getAttribute('aria-expanded') !== 'true';
                if (open && !more) {
                    more = document.createElement('tr');
                    more.id = id;
                    more.className = 'db-fold-more';
                    var cell = document.createElement('td');
                    // Every cell but the folded ones is showing while folded.
                    cell.colSpan = tr.cells.length - folded.length;
                    var dl = document.createElement('dl');
                    // One <div> per label/value pair (valid in a <dl>), so the grid
                    // never parts a label from its value across a row.
                    folded.forEach(function (f) {
                        var pair = document.createElement('div');
                        var dt = document.createElement('dt'); dt.textContent = f[0];
                        var dd = document.createElement('dd'); dd.innerHTML = f[1].innerHTML;
                        pair.appendChild(dt); pair.appendChild(dd);
                        dl.appendChild(pair);
                    });
                    cell.appendChild(dl);
                    more.appendChild(cell);
                    tr.parentNode.insertBefore(more, tr.nextSibling);
                }
                if (more) { more.hidden = !open; }
                btn.setAttribute('aria-expanded', open ? 'true' : 'false');
            });
        });

        var update = function () {
            table.classList.remove('is-folded');
            var fold = table.scrollWidth > box.clientWidth + 1;
            table.classList.toggle('is-folded', fold);
        };
        update();
        if (window.ResizeObserver) {
            var queued = false;
            new ResizeObserver(function () {
                if (queued) { return; }
                queued = true;
                requestAnimationFrame(function () { queued = false; update(); });
            }).observe(box);
        }
    }

    window.DBTable = { columnFilters: columnFilters, foldColumns: foldColumns };
    $(function () { $('table[data-db-fold]').each(function () { foldColumns(this); }); });

    $(function () {
        $('table.db-dt').each(function () {
            if ($.fn.DataTable.isDataTable(this)) { return; }
            // Count real body rows: a table whose rows all fit on one page gets
            // sorting and nothing else. A pager and "Showing 1 to 6 of 6" under a
            // six-row table is furniture, not information.
            var rows = $(this).find('tbody > tr').filter(function () {
                return !$(this).hasClass('rr-dossier-row') && $(this).find('td').length > 1;
            }).length;
            // A table may ask for a shorter page (`data-db-page="5"`): the agency
            // tab stacks six tables, and ten tall rows each made it 10,500px.
            // Unset, every table keeps the house length.
            var asked = parseInt(this.getAttribute('data-db-page'), 10);
            var len = asked || window.DB_TABLE_PAGE;
            // ⚠ Unset, the threshold stays 10 exactly as before (a 7-row table on a
            // phone keeps showing all its rows, unpaged).
            var paged = rows > (asked || 10);
            // ⚠ THE HOUSE `dom`, NOT DataTables' DEFAULT. `databook-components.css`
            // has skinned DataTables since the design system landed, but only for
            // nodes it can find: `.db-table-toolbar` (a bordered strip) and
            // `.db-table-footer` (space-between, border-top). The default layout
            // puts the filter and pager loose in `.dataTables_wrapper`, so none of
            // that styling applied and the controls rendered raw. Same string as
            // titles.blade.php, which also runs pageLength 10 -- this standard
            // already existed in the app and had simply never reached this section.
            // ⚠ `l` is omitted: lengthChange is false, so it would contribute an
            // empty node and leave the pager alone against `space-between`.
            // ⚠ A table that fits on one page gets `rt` -- no chrome at all. Giving
            // it a toolbar would render an empty bordered strip above it.
            $(this).DataTable({
                dom: paged
                    ? "<'db-table-toolbar'f>rt<'db-table-footer'ip>"
                    : 'rt',
                // ⚠ `order: []` keeps the order the API chose. Several of these
                // tables are deliberately ranked (the function table by distinct
                // products, with "Function not identified" pinned last) and an
                // initial client sort would silently undo that ranking.
                order: [],
                pageLength: len,
                paging: paged,
                info: paged,
                // ⚠ `data-db-searchable`: a page's own column filter needs DataTables'
                // searching even on a table too short to page (no search box is drawn).
                searching: paged || this.hasAttribute('data-db-searchable'),
                lengthChange: false,
                deferRender: true,
                // ⚠ "Page X of Y", NOT DataTables' default "Showing 1 to 10 of N".
                // The three server-paginated tables in this section cannot safely
                // print a row range: the page ceiling is only known after the API
                // answers, so ?page=99999 would compute a first row past the last --
                // this repo published exactly that on /projects ("Showing
                // 4,999,901-17,024"). Matching THEM here gives one wording across
                // both mechanisms and keeps the range arithmetic out of the section.
                language: {
                    search: '', searchPlaceholder: 'Filter these rows…',
                    info: 'Page _PAGE_ of _PAGES_ · _TOTAL_ entries',
                    infoEmpty: 'No rows', infoFiltered: '(of _MAX_ )',
                    paginate: { previous: 'Previous', next: 'Next' }
                }
            });
            // ⚠ Reuse the site's own search component rather than restyling the
            // generated input: add its class and its icon, and `.db-search` does the
            // rest. One owner for what a search box looks like.
            var $label = $(this).closest('.dataTables_wrapper')
                                .find('.dataTables_filter label');
            if ($label.length && !$label.hasClass('db-search')) {
                $label.addClass('db-search')
                      .prepend('<i class="bi bi-search" aria-hidden="true"></i>');
            }
        });
    });
})();
