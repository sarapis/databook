/* A project site's public assistant (owner, 2026-10-28; project-site/_assistant.blade.php).
 * The corner button opens a small chat. One question at a time: a one-time ticket from
 * the site (SiteAssistant::ticket; a signed-out reader passes Cloudflare Turnstile first),
 * then POST /chat/run with the ticket, read as a stream of JSON lines; the last line is
 * the answer (agent/site_answer.py) or an error. The answer's [^n] markers link to the
 * site section each sentence rests on. The conversation (answers only) and whether the chat
 * was open are kept in THIS browser's localStorage, one entry per site, and restored on the
 * next visit (owner, 2026-10-28); nothing about it is stored on the server. */
(function () {
    var root = document.getElementById('psAsk');
    if (!root) return;
    var launch = document.getElementById('psAskLaunch'), panel = document.getElementById('psAskPanel'),
        closeBtn = document.getElementById('psAskClose'), log = document.getElementById('psAskLog'),
        form = document.getElementById('psAskForm'), input = document.getElementById('psAskInput'),
        send = document.getElementById('psAskSend'), examples = document.getElementById('psAskExamples'),
        tsBox = document.getElementById('psAskTurnstile'), clearBtn = document.getElementById('psAskClear');
    var siteKey = root.dataset.turnstile || '', busy = false, widget = null, tsToken = null, tsWaiters = [];

    // ── safe rendering (as js/ask.js): text is escaped first, then a few marks allowed ──
    function esc(s) {
        return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    }
    function inline(s, sources) {
        s = s.replace(/\[([^\]]{1,200})\]\((https:\/\/[^\s)]{1,500})\)/g, function (_, t, u) {
            return '<a href="' + u + '">' + t + '</a>';
        });
        // A bare https address (the model wrote an exam notice's that way, 2026-10-29) is a
        // link too: only one standing on its own, never one already inside a link above, and
        // without the sentence's closing punctuation. The text is escaped already, so an address
        // stops at an escaped quote or bracket.
        s = s.replace(/(^|[\s(]|&quot;)(https:\/\/(?:(?!&quot;|&#39;|&lt;|&gt;)[^\s<"]){1,500})/g, function (_, pre, u) {
            var tail = (u.match(/[.,;:!?)]+$/) || [''])[0];
            u = u.slice(0, u.length - tail.length);
            return pre + '<a href="' + u + '">' + u + '</a>' + tail;
        });
        s = s.replace(/\*\*([^*]{1,400})\*\*/g, '<strong>$1</strong>');
        return s.replace(/\[\^(\d{1,2})\]/g, function (_, n) {
            var src = sources[n];
            if (!src || !src.link) return '';
            return '<sup><a class="ps-ask-cite" href="' + esc(src.link) + '" title="' + esc(src.title || '') + '">' + n + '</a></sup>';
        });
    }
    function render(text, sources) {
        var out = [], list = false;
        esc(text).split('\n').forEach(function (raw) {
            var line = raw.trim(), m;
            if (!line) { if (list) { out.push('</ul>'); list = false; } return; }
            if ((m = line.match(/^(?:[-*•]|\d{1,2}[.)])\s+(.*)$/))) {
                if (!list) { out.push('<ul>'); list = true; }
                out.push('<li>' + inline(m[1], sources) + '</li>');
            } else {
                if (list) { out.push('</ul>'); list = false; }
                out.push('<p>' + inline(line, sources) + '</p>');
            }
        });
        if (list) out.push('</ul>');
        return out.join('');
    }
    function el(tag, cls, text) {
        var e = document.createElement(tag);
        if (cls) e.className = cls;
        if (text != null) e.textContent = text;
        return e;
    }

    // ── remembered in this browser: the answered turns, whether the chat was open, the scroll ──
    var KEY = 'psAsk:' + (root.dataset.site || location.pathname), KEEP = 20;
    var memory = {open: false, turns: [], scroll: null};
    function load() {
        try {
            var m = JSON.parse(localStorage.getItem(KEY) || 'null');
            if (m && Array.isArray(m.turns)) memory = {open: !!m.open, turns: m.turns.slice(-KEEP), scroll: m.scroll};
        } catch (e) { /* private window or blocked storage: start fresh */ }
    }
    function save() {
        try {
            if (!memory.turns.length && !memory.open) localStorage.removeItem(KEY);
            else localStorage.setItem(KEY, JSON.stringify(memory));
        } catch (e) { /* the chat works without it */ }
        clearBtn.hidden = !memory.turns.length;
    }

    // ── open and close ──
    // A phone (the CSS's breakpoint): the chat fills the screen. There it does not take the
    // keyboard by itself (opening it, or an answer arriving, would cover the page with the
    // keyboard), and it is not reopened on the next page: a reader who followed a citation
    // came to read that section.
    var phone = window.matchMedia('(max-width: 575.98px)');
    function open(state, restoring) {
        memory.open = !!state; save();
        panel.hidden = !state;
        launch.setAttribute('aria-expanded', state ? 'true' : 'false');
        root.classList.toggle('is-open', state);
        if (state) { prepareTurnstile(); fit(); if (!restoring) (phone.matches ? closeBtn : input).focus(); } else { launch.focus(); }
    }
    // The open chat's height on a phone is the VISIBLE screen's (visualViewport): with the
    // keyboard up that is the part above it, so the question box stays in view.
    function fit() {
        var vv = window.visualViewport;
        if (!vv || panel.hidden) return;
        root.style.setProperty('--ps-ask-vh', vv.height + 'px');
        root.style.setProperty('--ps-ask-top', vv.offsetTop + 'px');
    }
    if (window.visualViewport) {
        window.visualViewport.addEventListener('resize', fit);
        window.visualViewport.addEventListener('scroll', fit);
    }
    launch.addEventListener('click', function () { open(panel.hidden); });
    closeBtn.addEventListener('click', function () { open(false); });
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && !panel.hidden) open(false); });

    // ── Turnstile, for a signed-out reader only: loaded when the chat first opens ──
    function prepareTurnstile() {
        if (!siteKey || widget !== null) return;
        widget = 'loading';
        window.psAskTurnstileReady = function () {
            tsBox.hidden = false;
            widget = window.turnstile.render(tsBox, {
                sitekey: siteKey, action: 'site-assistant', appearance: 'interaction-only',
                // Shown only while Cloudflare needs the reader: its "Success!" no longer stays
                // in the chat after the tick (owner, 2026-10-28). Collapsed, not hidden: the next
                // question's check runs in the same widget, which must stay rendered.
                'before-interactive-callback': function () { tsBox.classList.remove('is-done'); },
                callback: function (t) {
                    tsToken = t; tsBox.classList.add('is-done');
                    tsWaiters.splice(0).forEach(function (f) { f(t); });
                },
                'expired-callback': function () { tsToken = null; },
                'error-callback': function () { tsToken = null; tsBox.classList.remove('is-done'); }
            });
        };
        var s = document.createElement('script');
        s.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit&onload=psAskTurnstileReady';
        s.async = true;
        document.head.appendChild(s);
    }
    // Waits for the check as long as a person may take to tick it: when Cloudflare shows its
    // checkbox, `waiting` tells the reader to tick it. Never asks without a token (the api
    // refuses that), so a slow tick no longer loses the question.
    function turnstileToken(waiting) {
        if (!siteKey) return Promise.resolve(null);
        if (tsToken) return Promise.resolve(tsToken);
        return new Promise(function (resolve, reject) {
            var hint = setTimeout(waiting, 3000);
            var stop = setTimeout(function () {
                var e = new Error('The person check did not finish. Ask again.');
                e.code = 'turnstile_timeout';
                reject(e);
            }, 180000);
            tsWaiters.push(function (t) { clearTimeout(hint); clearTimeout(stop); resolve(t); });
        });
    }
    function spendToken() {
        // A token is good for one ticket: take the next one.
        tsToken = null;
        if (window.turnstile && widget && widget !== 'loading') window.turnstile.reset(widget);
    }

    // ── one question ──
    function json(r) { return r.json().catch(function () { return {}; }); }
    function getTicket(waiting) {
        return turnstileToken(waiting).then(function (token) {
            spendToken();
            return fetch(root.dataset.ticketUrl, {
                method: 'POST', credentials: 'same-origin',
                headers: {'Accept': 'application/json', 'Content-Type': 'application/json', 'X-CSRF-TOKEN': root.dataset.csrf},
                body: JSON.stringify(token ? {turnstile: token} : {})
            });
        }).then(function (r) {
            return json(r).then(function (b) {
                if (r.ok && b.ticket) return b.ticket;
                var e = new Error(b.detail || 'You cannot ask right now.');
                e.code = b.code || 'refused';
                throw e;
            });
        });
    }
    // `onStep(label)`: each lookup as it starts ("Looking up the exam schedule…"), so a slow
    // answer reads as work (owner, 2026-10-29).
    function run(question, ticket, onStep) {
        return fetch(root.dataset.runUrl, {
            method: 'POST', credentials: 'omit',
            headers: {'Content-Type': 'application/json', 'X-Ask-Ticket': ticket},
            body: JSON.stringify({question: question, conversation_id: null})
        }).then(function (r) {
            if (!r.ok || !r.body) {
                return {type: 'error', message: r.status === 429 ? 'Too many questions at once. Wait a minute and try again.'
                    : "The assistant isn't answering right now. Try again shortly."};
            }
            var reader = r.body.getReader(), decoder = new TextDecoder(), buf = '', final = null;
            function pump() {
                return reader.read().then(function (chunk) {
                    if (chunk.done) return final || {type: 'error', message: 'The answer was cut off. Try again.'};
                    buf += decoder.decode(chunk.value, {stream: true});
                    var lines = buf.split('\n'); buf = lines.pop();
                    lines.forEach(function (line) {
                        var ev; try { ev = JSON.parse(line); } catch (e) { return; }
                        if (ev.type === 'answer' || ev.type === 'error') final = ev;
                        else if (ev.type === 'step' && ev.phase === 'start' && ev.label && onStep) onStep(ev.label);
                    });
                    return pump();
                });
            }
            return pump();
        });
    }
    function show(turn, ev) {
        turn.answer.classList.remove('is-waiting');
        if (ev.type !== 'answer') {
            turn.answer.classList.add('is-error');
            turn.answer.textContent = ev.message || 'Something went wrong. Try again.';
            return;
        }
        var sources = {};
        (ev.sources || []).forEach(function (s) { sources[s.n] = s; });
        turn.answer.innerHTML = render(String(ev.answer || '').replace(/\n*\[\d+ statement\(s\) removed:[^\]]*\]\s*$/, ''), sources);
        if ((ev.removed || []).length) {
            turn.answer.appendChild(el('p', 'ps-ask-note', ev.removed.length + (ev.removed.length === 1 ? ' sentence was' : ' sentences were')
                + " removed: its figures aren't on this site."));
        }
        var cited = (ev.sources || []).filter(function (s) { return s.link; });
        if (cited.length) {
            var ol = el('ol', 'ps-ask-sources');
            cited.forEach(function (s) {
                var li = el('li'), a = el('a', null, s.title || s.link);
                a.href = s.link; li.value = s.n;
                li.appendChild(a);
                if (s.mark === 'volunteer') li.appendChild(el('span', 'ps-ask-mark', ' volunteer answer'));
                ol.appendChild(li);
            });
            turn.answer.appendChild(ol);
        }
    }
    function ask(question) {
        question = (question || '').trim();
        if (!question || busy) return;
        busy = true; send.disabled = true; input.value = ''; grow();
        if (examples) examples.hidden = true;
        var turn = {q: el('p', 'ps-ask-q', question), answer: el('div', 'ps-ask-a is-waiting', 'Reading the site…')};
        log.appendChild(turn.q); log.appendChild(turn.answer);
        log.scrollTop = log.scrollHeight;
        getTicket(function () { turn.answer.textContent = 'Tick “Verify you are human” below to send your question.'; })
            .then(function (ticket) { turn.answer.textContent = 'Reading the site…'; return ticket; })
            .then(function (ticket) { return run(question, ticket, function (label) { turn.answer.textContent = label; }); },
                  function (e) { return {type: 'error', message: e.message}; })
            .catch(function () { return {type: 'error', message: "Couldn't reach the assistant. Check your connection."}; })
            .then(function (ev) {
                show(turn, ev);
                if (ev.type === 'answer') {
                    memory.turns.push({q: question, ev: {type: 'answer', answer: ev.answer, sources: ev.sources || [],
                                                         removed: ev.removed || []}});
                    memory.turns = memory.turns.slice(-KEEP); memory.scroll = null; save();
                }
            })
            .then(function () {
                busy = false; send.disabled = false; if (!phone.matches) input.focus();
                turn.q.scrollIntoView({block: 'start', behavior: 'smooth'});
            });
    }
    form.addEventListener('submit', function (e) { e.preventDefault(); ask(input.value); });
    input.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); ask(input.value); }
    });
    function grow() { input.style.height = 'auto'; input.style.height = Math.min(input.scrollHeight, 120) + 'px'; }
    input.addEventListener('input', grow);
    if (examples) examples.addEventListener('click', function (e) {
        if (e.target.tagName === 'BUTTON') ask(e.target.textContent);
    });

    // ── restore the last visit ──
    var scrollSave = null;
    log.addEventListener('scroll', function () {
        clearTimeout(scrollSave);
        scrollSave = setTimeout(function () { memory.scroll = log.scrollTop; save(); }, 300);
    });
    clearBtn.addEventListener('click', function () {
        memory.turns = []; memory.scroll = null; save();
        log.querySelectorAll('.ps-ask-q, .ps-ask-a').forEach(function (n) { n.remove(); });
        if (examples) examples.hidden = false;
        input.focus();
    });
    load();
    memory.turns.forEach(function (t) {
        var turn = {q: el('p', 'ps-ask-q', t.q), answer: el('div', 'ps-ask-a')};
        log.appendChild(turn.q); log.appendChild(turn.answer);
        show(turn, t.ev);
    });
    if (memory.turns.length && examples) examples.hidden = true;
    clearBtn.hidden = !memory.turns.length;
    if (memory.open && !phone.matches) {
        open(true, true);          // no focus: reopening the page must not jump to the chat's input
        log.scrollTop = memory.scroll != null ? memory.scroll : log.scrollHeight;
    }
})();
