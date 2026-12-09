/* An AI helper's box (docs/AI-HELPERS-PLAN.md §3; components/db/ai-helper.blade.php).
 *
 * Two ways to fill the box with title cards:
 *   search  POST data-search-url {q, min_pay}    the words against each title's name and spec, no model
 *                                                (a body: what a reader types never sits in a URL or a log)
 *   ai      POST data-ticket-url → a one-time ticket (Turnstile first, signed out), then
 *           POST data-run-url (/chat/run) with X-Ask-Ticket, read as NDJSON: "step" events while
 *           it looks things up, then ONE "cards" (the api's cards, each with the model's "why"
 *           line) or "error".
 * A refinement is the same run with the earlier run's id (at most three, the api counts).
 * Every card's figures are the api's (modules/titlecards); this file only draws them. Nothing is
 * saved without a click: Add and Follow are the site's own forms, posted by the person.
 * Never logs or puts the request in a URL other than the plain search's own query.
 */
(function () {
    'use strict';

    function el(tag, cls, text) {
        var e = document.createElement(tag);
        if (cls) e.className = cls;
        if (text != null) e.textContent = text;
        return e;
    }
    function money(n) { return '$' + Math.round(n).toLocaleString('en-US'); }
    function date(iso) {
        if (!iso) return '';
        return DBDate.date(iso) || '';
    }
    function plural(n, one, many) { return n + ' ' + (n === 1 ? one : many); }
    // A title's name as the Work tab shows it (Str::title: every word capitalised, also after
    // "(", "-" or "/"). The api already completes names the City's titles list cuts at 30
    // characters (modules/titlenames); one still near 30 long (the dataset's trailing space is
    // trimmed) with an unclosed "(" is cut, so it says so.
    var CUT = 30;
    function titleName(s) {
        s = String(s || '');
        var cut = s.length >= CUT - 2 && s.length <= CUT && s.lastIndexOf('(') > s.lastIndexOf(')');
        var t = s.toLowerCase().replace(/(^|[^a-z0-9'’])([a-z])/g, function (m, p, c) { return p + c.toUpperCase(); });
        return cut ? t.replace(/\s+$/, '') + '…' : t;
    }

    function init(root) {
        var form = root.querySelector('.db-helper-form');
        var input = form.querySelector('textarea[name=request]');
        var status = root.querySelector('.db-helper-status');
        var list = root.querySelector('.db-helper-cards');
        var noteBox = root.querySelector('.db-helper-note');
        var aiNote = root.querySelector('.db-helper-ai');
        var after = root.querySelector('.db-helper-after');
        var refine = root.querySelector('.db-helper-refine');
        var rateBox = root.querySelector('.db-helper-rate');
        var markTpl = root.querySelector('template.db-helper-mark');
        var tsBox = root.querySelector('.db-helper-turnstile');
        var d = root.dataset;
        var wanted = (d.wanted || '').split(',').filter(Boolean);
        var signedIn = d.signedIn === '1';
        var busy = false, lastRun = null, lastMode = 'search';

        // ── Turnstile (signed out, AI runs only), loaded on the first AI run ──
        var widget = null, tsToken = null, waiters = [];
        function prepareTurnstile() {
            if (!d.turnstile || widget !== null) return;
            widget = 'loading';
            var cb = 'dbHelperTurnstile_' + Math.random().toString(36).slice(2);
            window[cb] = function () {
                tsBox.hidden = false;
                widget = window.turnstile.render(tsBox, {
                    sitekey: d.turnstile, action: 'ai-helper', appearance: 'interaction-only',
                    'before-interactive-callback': function () { tsBox.classList.remove('is-done'); },
                    callback: function (t) { tsToken = t; tsBox.classList.add('is-done'); waiters.splice(0).forEach(function (f) { f(t); }); },
                    'expired-callback': function () { tsToken = null; },
                    'error-callback': function () { tsToken = null; tsBox.classList.remove('is-done'); }
                });
            };
            var s = document.createElement('script');
            s.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit&onload=' + cb;
            s.async = true;
            document.head.appendChild(s);
        }
        function turnstileToken() {
            if (!d.turnstile) return Promise.resolve(null);
            prepareTurnstile();
            if (tsToken) return Promise.resolve(tsToken);
            return new Promise(function (resolve, reject) {
                var hint = setTimeout(function () { say('Tick “Verify you are human” to continue.'); }, 3000);
                var stop = setTimeout(function () { reject(new Error('The person check did not finish. Try again.')); }, 180000);
                waiters.push(function (t) { clearTimeout(hint); clearTimeout(stop); resolve(t); });
            });
        }
        function spendToken() {
            tsToken = null;
            if (window.turnstile && widget && widget !== 'loading') window.turnstile.reset(widget);
        }

        function say(text, isError) {
            status.textContent = text || '';
            status.classList.toggle('is-error', !!isError);
        }
        function fields() {
            return {min_pay: (form.elements.min_pay.value || '').replace(/[^0-9]/g, ''),
                    education: form.elements.education.value, exam_ok: form.elements.exam_ok.value};
        }

        // ── one card ──
        function postForm(action, values, label, cls) {
            var f = el('form');
            f.method = 'post'; f.action = action;
            values._token = d.csrf;
            Object.keys(values).forEach(function (k) {
                var i = el('input'); i.type = 'hidden'; i.name = k; i.value = values[k]; f.appendChild(i);
            });
            var b = el('button', cls || 'db-btn db-btn-outline db-btn-sm', label);
            b.type = 'submit';
            f.appendChild(b);
            return f;
        }
        function card(c, ai, runId) {
            var art = el('article', 'db-helper-card');
            var head = el('div', 'db-helper-card-head');
            var a = el('a', 'db-helper-card-title', titleName(c.title));
            a.href = c.href;
            head.appendChild(a);
            head.appendChild(el('span', 'db-helper-card-code', c.code));
            art.appendChild(head);
            var facts = [];
            if (c.pay && c.pay.min != null && c.pay.max != null)
                facts.push((c.pay.of === 'paid' ? 'People in it are paid ' : 'Pay band ') + money(c.pay.min) + '–' + money(c.pay.max));
            if (c.people != null) facts.push(plural(c.people, 'person holds it', 'people hold it'));
            if (facts.length) art.appendChild(el('p', 'db-helper-card-facts', facts.join(' · ')));
            if (c.duties) art.appendChild(el('p', 'db-helper-card-duties', c.duties));
            var e = c.exam || {}, exam;
            if (e.state === 'open') exam = 'Exam open now, until ' + date(e.closes);
            else if (e.state === 'scheduled') exam = 'Exam window ' + date(e.opens) + ' to ' + date(e.closes);
            else if (e.state === 'last') exam = 'No exam on the schedule; the last window closed ' + date(e.closed);
            else exam = 'Not on DCAS’s exam schedule';
            art.appendChild(el('p', 'db-helper-card-facts', exam + ' · ' + plural(c.open_postings || 0, 'job', 'jobs')
                + ' posted now · ' + plural(c.lists || 0, 'active list', 'active lists')));
            if (c.takes) {
                var det = el('details', 'db-helper-card-takes');
                det.appendChild(el('summary', null, 'What it takes'));
                det.appendChild(el('p', null, c.takes));
                art.appendChild(det);
            }
            if (ai && c.why) {
                var why = el('p', 'db-helper-card-why');
                why.appendChild(el('strong', null, 'Why it fits: '));
                why.appendChild(document.createTextNode(c.why + ' '));
                if (markTpl) why.appendChild(markTpl.content.cloneNode(true));
                art.appendChild(why);
            }
            var acts = el('div', 'db-helper-card-actions');
            if (signedIn && d.addUrl) {
                if (wanted.indexOf(c.code) >= 0) acts.appendChild(el('span', 'small db-muted', 'In your titles ✓'));
                else acts.appendChild(postForm(d.addUrl, {title_code: c.code}, 'Add to my titles', 'db-btn db-btn-primary db-btn-sm'));
            }
            if (signedIn) acts.appendChild(postForm(d.followUrl, {kind: 'title', target: c.code}, 'Follow'));
            else {
                var f = el('a', 'db-btn db-btn-outline db-btn-sm', 'Follow by email');
                f.href = '/t/' + encodeURIComponent(c.code) + '#follow';
                acts.appendChild(f);
            }
            var j = el('a', 'db-btn db-btn-outline db-btn-sm', (c.open_postings ? 'See ' + plural(c.open_postings, 'job', 'jobs') : 'Jobs in this title'));
            j.href = c.jobs_href;
            acts.appendChild(j);
            if (ai && runId) {
                var nr = el('button', 'btn btn-link btn-sm db-muted p-0 ms-auto', 'Not relevant');
                nr.type = 'button';
                nr.addEventListener('click', function () {
                    rate('down', c.code, ['other'], 'Not relevant').then(function (ok) {
                        if (ok) { nr.replaceWith(el('span', 'small db-muted ms-auto', 'Thanks, noted')); }
                    });
                });
                acts.appendChild(nr);
            }
            art.appendChild(acts);
            return art;
        }
        function draw(cards, ai, runId, note) {
            list.textContent = '';
            noteBox.textContent = note || '';
            aiNote.hidden = !ai || !cards.length;
            cards.forEach(function (c) { list.appendChild(card(c, ai, runId)); });
            after.hidden = !(ai && runId);
            if (rateBox) rateBox.querySelectorAll('button').forEach(function (b) { b.disabled = false; b.classList.remove('is-on'); });
            if (!signedIn && d.signInUrl && cards.length) {
                var p = el('p', 'small db-muted mt-2');
                var s = el('a', null, 'Sign in');
                s.href = d.signInUrl;
                p.appendChild(s);
                p.appendChild(document.createTextNode(' to keep these titles on your Work page and follow them.'));
                list.appendChild(p);
            }
        }

        // ── the plain search (no model) ──
        function search(text) {
            var f = fields(), body = {q: text};
            if (f.min_pay) body.min_pay = f.min_pay;
            say('Searching titles…');
            return fetch(d.searchUrl, {method: 'POST', credentials: 'same-origin', body: JSON.stringify(body),
                headers: {'Accept': 'application/json', 'Content-Type': 'application/json', 'X-CSRF-TOKEN': d.csrf}})
                .then(function (r) { return r.json().then(function (b) { return {ok: r.ok, b: b}; }); })
                .then(function (x) {
                    if (!x.ok) { say(x.b.detail || 'Titles can’t be searched just now.', true); return; }
                    var cards = x.b.cards || [];
                    say(cards.length ? plural(cards.length, 'title matches', 'titles match') + ' your words.' : '');
                    draw(cards, false, null, cards.length ? '' : (x.b.note || 'No title matches those words. Try other words for the work.'));
                    lastRun = null;
                });
        }

        // ── the AI run ──
        function ticket(refineOf) {
            return turnstileToken().then(function (token) {
                spendToken();
                var f = fields(), body = {min_pay: f.min_pay, education: f.education, exam_ok: f.exam_ok};
                if (token) body.turnstile = token;
                if (refineOf) body.refine_of = refineOf;
                return fetch(d.ticketUrl, {method: 'POST', credentials: 'same-origin',
                    headers: {'Accept': 'application/json', 'Content-Type': 'application/json', 'X-CSRF-TOKEN': d.csrf},
                    body: JSON.stringify(body)});
            }).then(function (r) {
                return r.json().catch(function () { return {}; }).then(function (b) {
                    if (r.ok && b.ticket) return b.ticket;
                    throw new Error(b.detail || 'This can’t run right now.');
                });
            });
        }
        function stream(text, tk) {
            return fetch(d.runUrl, {method: 'POST', credentials: 'omit',
                headers: {'Content-Type': 'application/json', 'X-Ask-Ticket': tk},
                body: JSON.stringify({question: text, conversation_id: null})
            }).then(function (r) {
                if (!r.ok || !r.body)
                    return {type: 'error', message: r.status === 429 ? 'Too many at once. Wait a minute and try again.' : 'This isn’t answering right now. Try again shortly.'};
                var reader = r.body.getReader(), dec = new TextDecoder(), buf = '', fin = null;
                function pump() {
                    return reader.read().then(function (ch) {
                        if (ch.done) return fin || {type: 'error', message: 'The answer was cut off. Try again.'};
                        buf += dec.decode(ch.value, {stream: true});
                        var lines = buf.split('\n'); buf = lines.pop();
                        lines.forEach(function (line) {
                            var ev; try { ev = JSON.parse(line); } catch (e) { return; }
                            if (ev.type === 'cards' || ev.type === 'error') fin = ev;
                            else if (ev.type === 'step' && ev.phase === 'start' && ev.label) say(ev.label);
                        });
                        return pump();
                    });
                }
                return pump();
            });
        }
        function suggest(text, refineOf) {
            say('Looking through the City’s titles…');
            return ticket(refineOf)
                .then(function (tk) { return stream(text, tk); }, function (e) { return {type: 'error', message: e.message}; })
                .then(function (ev) {
                    if (ev.type !== 'cards') { say(ev.message || 'Something went wrong. Try again.', true); return; }
                    lastRun = ev.run_id || null;
                    var n = (ev.cards || []).length;
                    say(n ? plural(n, 'title suggested', 'titles suggested') + '.' : '');
                    draw(ev.cards || [], true, lastRun, ev.note);
                });
        }

        function rate(rating, target, reasons, comment) {
            if (!lastRun) return Promise.resolve(false);
            return fetch(d.rateUrl, {method: 'POST', credentials: 'same-origin',
                headers: {'Accept': 'application/json', 'Content-Type': 'application/json', 'X-CSRF-TOKEN': d.csrf},
                body: JSON.stringify({run_id: lastRun, target: target || '', rating: rating, reasons: reasons || [], comment: comment || ''})
            }).then(function (r) { return r.ok; }, function () { return false; });
        }

        function go(mode, text, refineOf) {
            text = (text || '').trim();
            if (!text || busy) { if (!text) say('Describe the work you are looking for.', true); return; }
            busy = true; lastMode = mode;
            form.querySelectorAll('button').forEach(function (b) { b.disabled = true; });
            var p = mode === 'ai' ? suggest(text, refineOf) : search(text);
            p.catch(function () { say('Couldn’t reach Databook. Check your connection.', true); })
             .then(function () { busy = false; form.querySelectorAll('button').forEach(function (b) { b.disabled = false; }); });
        }

        form.addEventListener('submit', function (e) {
            e.preventDefault();
            var mode = (e.submitter && e.submitter.dataset.mode) || (d.ai === '1' ? 'ai' : 'search');
            go(mode, input.value, null);
        });
        if (refine) refine.addEventListener('submit', function (e) {
            e.preventDefault();
            var t = refine.elements.refine.value;
            if (lastRun && t.trim()) { go('ai', t, lastRun); refine.elements.refine.value = ''; }
        });
        if (rateBox) rateBox.addEventListener('click', function (e) {
            var b = e.target.closest('button[data-rate]');
            if (!b) return;
            var down = b.dataset.rate === 'down';
            var comment = down ? (window.prompt('What was wrong with these suggestions? (optional)') || '') : '';
            rate(b.dataset.rate, '', down ? ['other'] : [], comment).then(function (ok) {
                if (!ok) { say('That rating could not be saved.', true); return; }
                rateBox.querySelectorAll('button').forEach(function (x) { x.disabled = true; });
                b.classList.add('is-on');
                say('Thanks: your rating helps improve these suggestions.');
            });
        });
        if (d.turnstile) input.addEventListener('focus', prepareTurnstile, {once: true});
    }

    function start() { document.querySelectorAll('.db-helper').forEach(init); }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
    else start();
})();
