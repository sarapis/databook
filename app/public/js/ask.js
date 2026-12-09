/* Ask Databook (docs/ASK-DATABOOK-PLAN.md): the conversation on /chat.
 *
 * Each question: a one-time ticket from this app (POST /chat/ticket, as the signed-in
 * person), then POST /chat/run to the chat service with the ticket in X-Ask-Ticket.
 * The service streams one JSON event per line: start, a plain-English step per
 * lookup, then ONE answer (already checked against what the sources returned) or
 * an error. While it works, the squirrel gathers: it bobs, and each step is listed.
 *
 * ⚠ The answer is model output. It is rendered by renderMarkdown below, which
 * escapes ALL HTML first and only then adds bold, lists and http(s) links: no
 * markup from the model ever reaches the page as markup.
 *
 * Data tables (phase C, 2026-10-06): an answer may carry the tables its lookups
 * returned (`artifacts`, checked by the chat service's artifacts.py). Each gets a
 * card under the answer that opens the panel beside the conversation (a sheet on
 * a phone). ⚠ The panel is built from the DATA with textContent only; a link is
 * drawn only to https://databook.nyc/. Nothing in it is the model's writing.
 *
 * Citations (docs/SITE-SHELL-AND-CHAT-PLAN.md §8 F2, canvas row 12): a project chat's
 * answer carries `sources`, numbered in the order cited, and marks them in its text as
 * [^1], [^2]. Each mark becomes a numbered button with a hover card; the Sources tab in
 * the panel lists them. ⚠ Built from the DATA with textContent only, like the tables:
 * kind from a fixed list, links to https://databook.nyc/ only (agent/citations.py
 * checks both too), except a web source's own https page (web search, W1), which opens
 * in a new tab with no referrer. A mark with no source of that number is dropped.
 *
 * Saved conversations (phase B, 2026-10-06): the api keeps each one until the
 * person deletes it. A saved conversation's turns arrive as JSON (#askTranscript)
 * and are drawn by the same renderer. After a NEW conversation's first answer the
 * address becomes /chat/c/{id} and the conversation joins the lists beside it.
 */
(function () {
    'use strict';
    var root = document.getElementById('ask');
    if (!root) return;
    var log = document.getElementById('askLog');
    var form = document.getElementById('askForm');
    var input = document.getElementById('askInput');
    var send = document.getElementById('askSend');
    var quota = document.getElementById('askQuota');
    var examples = document.getElementById('askExamples');
    var squirrel = document.getElementById('askSquirrel');
    var title = document.getElementById('askTitle');
    var conversationId = root.dataset.conversationId || null;
    // The model picker (2026-10-11): shown only to someone granted more than the default,
    // only on a new conversation. Its value is a REQUEST: the api and the chat service
    // decide (and refuse a model this person may not use). Fixed once the conversation exists.
    var modelSelect = document.getElementById('askModel');
    var projectSelect = document.getElementById('askProject');
    var busy = false;
    // The one-chat view (docs/ONE-CHAT-PLAN.md S0, Basic AI view): the person's Databook chats as
    // ONE conversation, a line where each topic starts. The page never names a chat: a question's
    // ticket says "stream" (or "fresh" after Start fresh) and the api picks the topic. Underneath,
    // each topic is still a chat, so Save and the ratings name the topic their turn is in.
    var streamMode = root.dataset.stream === '1';
    var freshNext = false;

    // The table, chart and CSV drawing live in js/db-artifact.js (design study 2026-11-21,
    // A2), shared with the artifact pages; this page loads it first.
    var DBA = window.DBArtifact;
    var num = DBA.num, safeUrl = DBA.safeUrl, cellText = DBA.cellText, drawTable = DBA.drawTable, toCsv = DBA.toCsv;

    // ── saving (design study 2026-11-21, A4) ───────────────────────────────
    // Save on a table card, "Save as document" on an answer's receipt line. The request
    // names the conversation, the turn and the item only: the api copies the table or the
    // answer from the person's OWN stored chat, never from this page.
    var artifactsUrl = root.dataset.artifactsUrl || '';
    var savedItems = {};                      // "turn:item" -> artifact id
    var savedData = document.getElementById('askSaved');
    if (savedData) { try { savedItems = JSON.parse(savedData.textContent) || {}; } catch (e) { savedItems = {}; } }

    // ── ratings (docs/ASK-FEEDBACK-PLAN.md F2) ──────────────────────────────
    // 👍 / 👎 under an answer of a saved chat. A thumb opens a small form that says, BEFORE
    // anything is sent, that sending shares the question and answer with Databook's reviewers
    // (owner decision 1); a 👎 asks what went wrong. The request names the conversation, the
    // turn and the rating only: the api copies the answer from the person's own chat.
    var rateUrl = root.dataset.rateUrl || '', myFeedbackUrl = root.dataset.myFeedbackUrl || '';
    var ratedTurns = {};
    var ratedData = document.getElementById('askRated');
    if (ratedData) { try { ratedTurns = JSON.parse(ratedData.textContent) || {}; } catch (e) { ratedTurns = {}; } }
    var REASONS = [['wrong_figure', 'Wrong figure'], ['missing_data', 'Missing data'], ['no_answer', "Didn't answer"],
                   ['too_slow', 'Too slow'], ['hard_to_read', 'Hard to read'],
                   ['wrong_context', 'Used the wrong earlier conversation'], ['other', 'Other']];
    var rateSeq = 0;
    function rateControl(convId, turnNo) {
        if (!rateUrl || !convId || !turnNo) return null;
        var id = 'askRate' + (++rateSeq);
        var box = el('div', 'db-ask-rate');
        var lead = el('span', 'db-ask-rate-lead', 'Was this answer useful?');
        var up = el('button', 'db-ask-rate-btn', '👍'), down = el('button', 'db-ask-rate-btn', '👎');
        up.type = down.type = 'button';
        up.setAttribute('aria-label', 'Useful'); down.setAttribute('aria-label', 'Not useful');
        var status = el('span', 'db-ask-rate-status');
        status.setAttribute('role', 'status');
        var form = el('form', 'db-ask-rate-form');
        form.hidden = true;
        var why = el('fieldset', 'db-ask-rate-why');
        why.appendChild(el('legend', null, 'What went wrong?'));
        REASONS.forEach(function (r) {
            var l = el('label'), c = el('input');
            c.type = 'checkbox'; c.value = r[0];
            l.appendChild(c); l.appendChild(document.createTextNode(' ' + r[1]));
            why.appendChild(l);
        });
        var cl = el('label', 'visually-hidden', 'A comment (optional)');
        cl.htmlFor = id + 'c';
        var comment = el('textarea');
        comment.id = id + 'c'; comment.rows = 2; comment.maxLength = 2000; comment.placeholder = 'A comment (optional)';
        comment.setAttribute('aria-describedby', id + 'n');
        var note = el('p', 'db-ask-rate-note', 'Sending shares this question and answer with Databook\'s reviewers, who read every rating.');
        note.id = id + 'n';
        var send = el('button', 'db-btn db-btn-primary db-btn-sm', 'Send');
        send.type = 'submit';
        var cancel = el('button', 'db-btn db-btn-ghost db-btn-sm', 'Cancel');
        cancel.type = 'button';
        var actions = el('div', 'db-ask-rate-actions');
        actions.appendChild(send); actions.appendChild(cancel);
        form.appendChild(why); form.appendChild(cl); form.appendChild(comment); form.appendChild(note);
        form.appendChild(actions);
        var chosen = null;
        function pressed(r) {
            up.setAttribute('aria-pressed', r === 'up' ? 'true' : 'false');
            down.setAttribute('aria-pressed', r === 'down' ? 'true' : 'false');
        }
        pressed(ratedTurns[String(turnNo)] || null);
        if (ratedTurns[String(turnNo)]) status.textContent = 'You rated this answer.';
        function open(r) {
            chosen = r;
            why.hidden = r !== 'down';
            form.hidden = false;
            pressed(r);
            (r === 'down' ? why.querySelector('input') : comment).focus();
        }
        up.addEventListener('click', function () { open('up'); });
        down.addEventListener('click', function () { open('down'); });
        cancel.addEventListener('click', function () {
            form.hidden = true;
            pressed(ratedTurns[String(turnNo)] || null);
            (chosen === 'down' ? down : up).focus();
        });
        form.addEventListener('submit', function (e) {
            e.preventDefault();
            var reasons = chosen === 'down' ? Array.prototype.map.call(why.querySelectorAll('input:checked'), function (c) { return c.value; }) : [];
            send.disabled = true; status.textContent = '';
            fetch(rateUrl, {
                method: 'POST', credentials: 'same-origin',
                headers: {'Accept': 'application/json', 'Content-Type': 'application/json', 'X-CSRF-TOKEN': window.DB_ASK_CSRF},
                body: JSON.stringify({conversation_id: convId, turn: turnNo, rating: chosen, reasons: reasons, comment: comment.value})
            }).then(function (r) {
                return json(r).then(function (b) {
                    if (!r.ok || !b.ok) throw new Error(b.detail || 'Your rating could not be sent just now. Try again shortly.');
                });
            }).then(function () {
                ratedTurns[String(turnNo)] = chosen;
                form.hidden = true;
                status.textContent = 'Thank you: sent to Databook\'s reviewers. ';
                if (myFeedbackUrl) {
                    var a = el('a', null, 'My feedback');
                    a.href = myFeedbackUrl;
                    status.appendChild(a);
                    status.appendChild(document.createTextNode(' shows what comes of it.'));
                }
                (chosen === 'down' ? down : up).focus();
            }).catch(function (err) {
                status.textContent = err && err.message ? err.message : 'Your rating could not be sent just now.';
            }).then(function () { send.disabled = false; });
        });
        box.appendChild(lead); box.appendChild(up); box.appendChild(down); box.appendChild(status); box.appendChild(form);
        return box;
    }
    function icon(cls) { var i = el('i', 'bi ' + cls); i.setAttribute('aria-hidden', 'true'); return i; }
    function savedLink(id, cls, title) {
        var a = el('a', cls + ' is-saved');
        a.href = artifactsUrl + '/' + encodeURIComponent(id);
        a.appendChild(icon('bi-check2'));
        a.appendChild(document.createTextNode(' Saved · Open'));
        if (!title) return a;
        // E3 (design study 2026-11-21): change it from here; the turns go to its own chat.
        var box = el('span', 'db-ask-saved-wrap');
        var edit = el('button', 'db-ask-edit-here');
        edit.type = 'button';
        edit.appendChild(icon('bi-pencil'));
        edit.appendChild(document.createTextNode(' Edit here'));
        edit.addEventListener('click', function () { setEditing(id, title); });
        box.appendChild(a); box.appendChild(document.createTextNode(' ')); box.appendChild(edit);
        return box;
    }
    function bumpCount() {
        document.querySelectorAll('[data-art-count]').forEach(function (n) {
            n.textContent = String((parseInt(n.textContent, 10) || 0) + 1);
            n.hidden = false;
        });
    }
    // null where nothing can be saved (no Save url, or a turn still being answered).
    function saveButton(turnNo, item, label, iconCls, cls, title) {
        if (!artifactsUrl || !turnNo) return null;
        var key = turnNo + ':' + item;
        if (savedItems[key]) return savedLink(savedItems[key], cls, title);
        // The chat this turn is in, as it was when drawn: in the one-chat view each topic is its own.
        var conv = conversationId;
        var wrap = el('span', 'db-ask-save-wrap');
        // The same item may have two Saves (its card, and the open panel's header): one saving
        // turns every one of them into "Saved · Open".
        var domKey = (streamMode ? (conv || '') + ':' : '') + key;
        wrap.setAttribute('data-save-key', domKey);
        var b = el('button', cls);
        b.type = 'button';
        b.appendChild(icon(iconCls));
        b.appendChild(document.createTextNode(' ' + label));
        // A7 (re-review 2026-11-23): each Save names what it saves, its own words first (2.5.3).
        if (title) b.setAttribute('aria-label', label + ': ' + String(title).slice(0, 80));
        var note = el('span', 'db-ask-save-note');
        note.setAttribute('role', 'status');
        b.addEventListener('click', function () {
            var cid = conv || conversationId;
            if (!cid) return;
            b.disabled = true; note.textContent = '';
            fetch(artifactsUrl, {
                method: 'POST', credentials: 'same-origin',
                headers: {'Accept': 'application/json', 'Content-Type': 'application/json', 'X-CSRF-TOKEN': window.DB_ASK_CSRF},
                body: JSON.stringify({conversation_id: cid, turn: turnNo, item: item})
            }).then(function (r) {
                return json(r).then(function (body) {
                    if (!r.ok || !body.id) throw new Error(body.detail || 'Could not save just now. Try again shortly.');
                    return body;
                });
            }).then(function (body) {
                savedItems[key] = body.id;
                // A7: the link that replaces the focused button takes the focus, and says it saved.
                var done = savedLink(body.id, cls, title);
                document.querySelectorAll('[data-save-key]').forEach(function (w) {
                    if (w !== wrap && w.getAttribute('data-save-key') === domKey) w.replaceWith(savedLink(body.id, cls, title));
                });
                wrap.replaceWith(done);
                var go = done.tagName === 'A' ? done : done.querySelector('a');
                if (go) { go.setAttribute('aria-label', 'Saved. Open it in your Artifacts'); go.focus(); }
                if (body.created) bumpCount();
            }).catch(function (e) {
                b.disabled = false;
                note.textContent = ' ' + (e && e.message ? e.message : 'Could not save just now. Try again shortly.');
            });
        });
        wrap.appendChild(b); wrap.appendChild(note);
        return wrap;
    }

    // ── safe rendering ──────────────────────────────────────────────────────
    function esc(s) {
        return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    }
    function inline(s) {
        // s is ALREADY escaped. Links: [text](https://…) and bare https URLs only.
        s = s.replace(/\[([^\]]{1,200})\]\((https?:\/\/[^\s)]{1,500})\)/g, function (_, t, u) {
            return '<a href="' + u + '" target="_blank" rel="noopener">' + t + '</a>';
        });
        s = s.replace(/(^|[\s(])(https?:\/\/[^\s<)]{1,500})/g, function (_, pre, u) {
            var trail = u.match(/[.,;:]+$/); var t = trail ? trail[0] : '';
            u = t ? u.slice(0, -t.length) : u;
            return pre + '<a href="' + u + '" target="_blank" rel="noopener">' + u + '</a>' + t;
        });
        s = s.replace(/\*\*([^*]{1,400})\*\*/g, '<strong>$1</strong>');
        // *italic*: a single star on each side of a word, never a list marker (lines are split first).
        s = s.replace(/(^|[^*\w])\*(?!\s)([^*\n]{1,300}?)\*(?![*\w])/g, '$1<em>$2</em>');
        s = s.replace(/`([^`]{1,200})`/g, '<code>$1</code>');
        return s;
    }
    function renderMarkdown(text) {
        var lines = esc(text).split('\n'), out = [], list = null;
        function close() { if (list) { out.push('</' + list + '>'); list = null; } }
        lines.forEach(function (raw) {
            var line = raw.replace(/\s+$/, '');
            var m;
            if (!line.trim()) { close(); return; }
            if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) { close(); out.push('<hr>'); return; }   // --- *** ___
            if ((m = line.match(/^\s*[-*•]\s+(.*)$/))) {
                if (list !== 'ul') { close(); out.push('<ul>'); list = 'ul'; }
                out.push('<li>' + inline(m[1]) + '</li>');
            } else if ((m = line.match(/^\s*\d{1,3}[.)]\s+(.*)$/))) {
                if (list !== 'ol') { close(); out.push('<ol>'); list = 'ol'; }
                out.push('<li>' + inline(m[1]) + '</li>');
            } else if ((m = line.match(/^#{1,6}\s+(.*)$/))) {
                close(); out.push('<p><strong>' + inline(m[1]) + '</strong></p>');
            } else {
                close(); out.push('<p>' + inline(line) + '</p>');
            }
        });
        close();
        return out.join('');
    }
    // The grounding check appends its own bracketed note; the page shows the
    // removed sentences in a disclosure instead.
    function stripRemovedNote(text) {
        return String(text).replace(/\n*\[\d+ statement\(s\) removed:[^\]]*\]\s*$/, '');
    }

    // ── the log ─────────────────────────────────────────────────────────────
    function el(tag, cls, text) {
        var e = document.createElement(tag);
        if (cls) e.className = cls;
        if (text != null) e.textContent = text;
        return e;
    }
    function newTurn(question) {
        var li = el('li', 'db-ask-turn');
        li.appendChild(el('p', 'db-ask-q', question));
        var thinking = el('div', 'db-ask-thinking');
        var label = el('p', 'db-ask-thinking-label', 'Gathering…');
        if (squirrel) { squirrel.hidden = false; label.insertBefore(squirrel, label.firstChild); }
        thinking.appendChild(label);
        var steps = el('ul', 'db-ask-steps');
        thinking.appendChild(steps);
        li.appendChild(thinking);
        log.appendChild(li);
        li.scrollIntoView({block: 'nearest'});
        return {li: li, thinking: thinking, steps: steps, rows: {}, question: question};
    }
    function stepEvent(turn, ev) {
        if (ev.phase === 'start') {
            var row = el('li', 'is-running');
            var icon = el('i', 'bi bi-hourglass-split');
            icon.setAttribute('aria-hidden', 'true');
            row.appendChild(icon);
            row.appendChild(document.createTextNode(ev.label));
            turn.steps.appendChild(row);
            (turn.rows[ev.tool] = turn.rows[ev.tool] || []).push(row);
            nudge();
        } else {
            var open = (turn.rows[ev.tool] || []).filter(function (r) { return r.className === 'is-running'; });
            if (open[0]) {
                open[0].className = ev.ok ? 'is-done' : 'is-failed';
                open[0].querySelector('.bi').className = 'bi ' + (ev.ok ? 'bi-check-lg' : 'bi-x-lg');
            }
        }
    }
    // A round's tables, as soon as its lookups return (design study 2026-11-20, step 7): drawn
    // inside the "Gathering…" block while the answer is written. They are dropped when the answer
    // (which carries the turn's tables again, under the checked text) or an error arrives, so a
    // table never stays beside a turn that ended out of scope or failed.
    function earlyTables(turn, tables) {
        if (!tables || !tables.length) return;
        turn.early = (turn.early || []).concat(tables);
        if (turn.earlyBox) turn.earlyBox.remove();
        turn.earlyBox = el('div', 'db-ask-early');
        turn.earlyBox.appendChild(el('p', 'db-ask-early-label', 'Data found so far'));
        turn.earlyBox.appendChild(artifactCards(turn.early));
        turn.thinking.appendChild(turn.earlyBox);
        nudge();
    }
    function nudge() {
        if (!squirrel) return;
        squirrel.classList.remove('is-nudged');
        void squirrel.offsetWidth;            // restart the animation
        squirrel.classList.add('is-nudged');
    }
    function finish(turn, ev, replay) {
        // The one-chat view: Save on this answer's cards names the topic it landed in.
        if (streamMode && !replay && ev.type === 'answer' && ev.conversation_id) conversationId = ev.conversation_id;
        if (turn.earlyBox) { turn.earlyBox.remove(); turn.earlyBox = null; }
        // The model's own steps ("Reading what it found…") are not places it looked.
        (turn.rows._model || []).forEach(function (r) { r.remove(); });
        turn.thinking.querySelector('.db-ask-thinking-label').textContent =
            turn.steps.children.length ? 'Looked in:' : '';
        if (!turn.steps.children.length) turn.thinking.remove();
        if (ev.type === 'error') {
            var err = el('div', 'db-alert db-alert-danger');
            err.setAttribute('role', 'alert');
            var ic = el('i', 'bi bi-exclamation-circle'); ic.setAttribute('aria-hidden', 'true');
            var body = el('div', 'db-alert-body', ev.message || 'Something went wrong. Try again.');
            if (ev.code === 'no_ticket' || ev.code === 'signin') {
                var a = el('a', null, ' Sign in');
                a.href = root.dataset.signInUrl;
                body.appendChild(a);
            }
            err.appendChild(ic); err.appendChild(body);
            turn.li.appendChild(err);
            if (ev.code === 'conversation_expired') closeConversation(turn.li);
            return;
        }
        var answer = el('div', 'db-ask-a');
        answer.innerHTML = renderMarkdown(stripRemovedNote(ev.answer || ''));   // escaped first: see renderMarkdown
        var sources = cleanSources(ev.sources);
        var items = (sources.length ? [sourcesItem(sources)] : []).concat(ev.artifacts || []);
        citeMarks(answer, sources);
        turn.li.appendChild(answer);
        if (ev.removed && ev.removed.length) {
            var d = el('details', 'db-ask-removed');
            var n = ev.removed.length;
            d.appendChild(el('summary', null, n + (n === 1 ? ' sentence' : ' sentences') +
                ' removed: a figure no source returned'));
            var ul = el('ul');
            ev.removed.forEach(function (r) { ul.appendChild(el('li', null, r.sentence)); });
            d.appendChild(ul);
            turn.li.appendChild(d);
        }
        if (!ev.out_of_scope) {
            var receipt = el('p', 'db-ask-receipt');
            var lookups = (ev.tools || []).filter(function (t, i, a) { return a.indexOf(t) === i; }).length;
            // A follow-up can be answered from the conversation's earlier lookups alone:
            // its figures were checked against those, not against nothing.
            // ONE count of sources (W0, 2026-10-26): an answer that cites them shows how many
            // on its Sources card ("3 sources cited"); this line then names no number, since
            // "Checked against 7 sources" counted lookups and read as a second, different total.
            // ONE line (design review, owner 2026-10-26): "3 sources · Record #268". An answer that
            // cites gets a button opening its Sources tab (no separate card); one that does not says
            // what it was checked against. The record's privacy is on the link's title and its page.
            if (sources.length) {
                var srcBtn = el('button', 'db-ask-receipt-src', sources.length + (sources.length === 1 ? ' source' : ' sources'));
                srcBtn.type = 'button';
                srcBtn.setAttribute('aria-controls', 'askPanel');
                srcBtn.addEventListener('click', function () { openPanel(items, 0, srcBtn); });
                receipt.appendChild(srcBtn);
            } else {
                receipt.appendChild(document.createTextNode(lookups === 0 && ev.turn > 1
                    ? 'Checked against this conversation\'s earlier lookups'
                    : 'Checked against ' + lookups + (lookups === 1 ? ' source' : ' sources')));
            }
            if (ev.record_id) {
                receipt.appendChild(document.createTextNode(' · '));
                var link = el('a', null, 'Record #' + ev.record_id);
                link.href = root.dataset.answerUrl + '/' + encodeURIComponent(ev.record_id);
                link.title = 'Private to you; you can publish it there';
                receipt.appendChild(link);
            }
            var saveDoc = String(ev.answer || '').trim()
                ? saveButton(ev.turn, 'answer', 'Save as document', 'bi-file-earmark-plus', 'db-ask-save-doc', turn.question) : null;
            if (saveDoc) { receipt.appendChild(document.createTextNode(' · ')); receipt.appendChild(saveDoc); }
            turn.li.appendChild(receipt);
            // From a review page (a contract's, or a solicitation's brief): evidence buttons.
            if (ev.record_id && root.dataset.evidenceUrl) turn.li.appendChild(reviewActions(ev.record_id));
        }
        if (ev.limited) {
            // The chat stopped looking so the answer would arrive in time (the lookup
            // budget); the answer itself says what it did not check.
            turn.li.appendChild(el('p', 'db-ask-limited',
                'Databook stopped looking up more data so this answer would arrive in time. Ask a narrower ' +
                'follow-up for anything it says it did not check.'));
        }
        // The tables' cards; the Sources tab opens from the line above (no card of its own).
        if (ev.artifacts && ev.artifacts.length) turn.li.appendChild(artifactCards(ev.artifacts, items, ev.turn));
        var rate = rateControl(ev.conversation_id || conversationId, ev.turn);
        if (rate) turn.li.appendChild(rate);
        if (sources.length) answer.addEventListener('click', function (e) {
            var b = e.target.closest('.db-ask-cite');
            if (b) openPanel(items, 0, b, Number(b.dataset.n));
        });
        if (replay) return;             // a saved turn: drawn, nothing else changes
        if (ev.conversation_id && !conversationId && !streamMode) saved(ev.conversation_id, turn.question);
        conversationId = ev.conversation_id || conversationId;
        if (conversationId && modelSelect) modelSelect.disabled = true;   // fixed for this conversation
        if (typeof ev.questions_left === 'number') setLeft(ev.questions_left);
    }

    // From a contract's review page (docs/RENEWAL-REVIEW-RESEARCH-PLAN.md, PR 2): save this
    // answer as evidence for the question, or say it was not useful. Built from text only.
    function reviewActions(recordId) {
        var box = el('p', 'db-ask-review');
        var save = el('button', 'db-btn db-btn-sm db-btn-primary', 'Save as evidence');
        var nope = el('button', 'db-btn db-btn-sm db-btn-outline', 'Not useful');
        var note = el('span', 'db-ask-review-note');
        save.type = nope.type = 'button';
        function post(url, body) {
            return fetch(url, {method: 'POST', credentials: 'same-origin',
                headers: {'Accept': 'application/json', 'Content-Type': 'application/json',
                          'X-CSRF-TOKEN': window.DB_ASK_CSRF},
                body: JSON.stringify(body)});
        }
        save.addEventListener('click', function () {
            save.disabled = true;
            post(root.dataset.evidenceUrl, {record_id: recordId, question_id: root.dataset.reviewQuestion})
                .then(function (r) {
                    if (!r.ok) throw new Error(r.status);
                    note.textContent = ' Saved as evidence. ';
                    var back = el('a', null, root.dataset.backLabel || 'Back to the contract');
                    back.href = root.dataset.contractUrl;
                    note.appendChild(back);
                    save.remove(); nope.remove();
                })
                .catch(function () { save.disabled = false; note.textContent = ' Could not save just now. Try again.'; });
        });
        nope.addEventListener('click', function () {
            nope.disabled = true;
            post(root.dataset.feedbackUrl, {record_id: recordId, question_id: root.dataset.reviewQuestion})
                .then(function (r) { if (!r.ok) throw new Error(r.status); note.textContent = ' Thanks, noted.'; nope.remove(); })
                .catch(function () { nope.disabled = false; note.textContent = ' Could not send just now.'; });
        });
        box.appendChild(save); box.appendChild(document.createTextNode(' '));
        // "Not useful" only where the page takes that feedback (a contract's questions).
        if (root.dataset.feedbackUrl) box.appendChild(nope);
        box.appendChild(note);
        return box;
    }

    // A new conversation, now saved: its own address, its title, and a place at
    // the top of every list (beside the page, and in the phone drawer).
    function saved(id, question) {
        var url = root.dataset.conversationUrl.replace('__ID__', encodeURIComponent(id));
        if (root.dataset.reviewParam)    // a reload keeps "save as evidence" for this contract or solicitation
            url += '?' + root.dataset.reviewParam + '=' + encodeURIComponent(root.dataset.reviewId) +
                   '&qid=' + encodeURIComponent(root.dataset.reviewQuestion);
        try { history.replaceState(null, '', url); } catch (e) {}
        var text = question.replace(/\s+/g, ' ').trim().slice(0, 120);
        if (title) title.textContent = text;
        var lede = document.querySelector('.db-chat-head .db-ask-lede');   // the intro is for an empty chat
        if (lede) lede.remove();
        document.querySelectorAll('[data-conv-list]').forEach(function (list) {
            var empty = list.querySelector('[data-empty]');
            if (empty) empty.remove();
            var group = list.querySelector('[data-group="Today"]');
            if (!group) {
                group = el('div', 'db-chat-group');
                group.setAttribute('data-group', 'Today');
                group.appendChild(el('div', 'db-chat-group-label', 'Today'));
                group.appendChild(el('ul'));
                list.insertBefore(group, list.firstChild);
            }
            list.querySelectorAll('.db-chat-item.is-active').forEach(function (a) {
                a.classList.remove('is-active'); a.removeAttribute('aria-current');
            });
            var li = el('li'), a = el('a', 'db-chat-item is-active', text);
            a.href = url; a.title = text; a.setAttribute('aria-current', 'page');
            li.appendChild(a);
            var ul = group.querySelector('ul');
            ul.insertBefore(li, ul.firstChild);
        });
    }

    // No more questions here (the conversation is gone): say so, and offer a new one.
    // A conversation never fills up (owner, 2026-10-06): the model is sent its last
    // 20 turns, however long it runs.
    function closeConversation(li, why) {
        var p = el('p', 'db-ask-fineprint', (why ? why + ' ' : ''));
        var a = el('a', null, 'Start a new conversation');
        a.href = root.dataset.newUrl;
        p.appendChild(a);
        li.appendChild(p);
        input.disabled = true; send.disabled = true;
        input.placeholder = 'Start a new conversation to keep asking';
    }
    var QUOTA_SHOWN_AT = 20;       // the view's $showLeft: the limit shows only when it is close
    function setLeft(n) {
        quota.textContent = n > QUOTA_SHOWN_AT ? '' : n === 1 ? '1 question left today' : n + ' questions left today';
        if (n <= 0) { input.disabled = true; send.disabled = true; }
    }

    // ── editing a saved artifact from this chat (design study 2026-11-21, E3) ──
    // "Edit here" puts a chip in the composer: while it is there, a question goes to the
    // artifact's own engine and thread (never this chat's), and its reply says what changed.
    var editing = null;                       // {id, title, thread}
    var chip = null;
    function setEditing(id, title) {
        editing = {id: id, title: String(title || 'your artifact'), thread: null};
        if (chip) chip.remove();
        chip = el('div', 'db-ask-editing');
        chip.id = 'askEditing';
        chip.setAttribute('role', 'status');
        chip.appendChild(icon('bi-pencil'));
        chip.appendChild(document.createTextNode(' Editing: '));
        chip.appendChild(el('strong', null, editing.title.slice(0, 80)));
        var x = el('button', 'db-ask-editing-x');
        x.type = 'button';
        x.setAttribute('aria-label', 'Stop editing ' + editing.title.slice(0, 80));
        x.appendChild(document.createTextNode('×'));
        x.addEventListener('click', clearEditing);
        chip.appendChild(x);
        form.insertBefore(chip, form.firstChild);
        if (!input.dataset.placeholder) input.dataset.placeholder = input.placeholder;
        input.placeholder = 'Describe a change… e.g. only one agency, as a column chart';
        input.setAttribute('aria-describedby', 'askEditing');     // A14: the box says what it changes
        input.focus();
    }
    function clearEditing() {
        editing = null;
        if (chip) { chip.remove(); chip = null; }
        input.removeAttribute('aria-describedby');
        input.placeholder = input.dataset.placeholder || input.placeholder;
    }
    function finishEdit(turn, ev, ed) {
        if (ev.type === 'error') { finish(turn, ev); return; }
        if (turn.earlyBox) { turn.earlyBox.remove(); turn.earlyBox = null; }
        if (turn.thinking) turn.thinking.remove();
        turn.li.appendChild(el('div', 'db-ask-a', String(ev.answer || '')));
        var p = el('p', 'db-ask-receipt');
        p.appendChild(document.createTextNode('In the chat of ' + ed.title.slice(0, 80) + ' · '));
        var a = el('a', null, ev.artifact_version ? 'Open version ' + ev.artifact_version : 'Open it');
        a.href = artifactsUrl + '/' + encodeURIComponent(ed.id);
        p.appendChild(a);
        turn.li.appendChild(p);
        if (ev.conversation_id) ed.thread = ev.conversation_id;     // the artifact's thread, never this chat's
        if (typeof ev.questions_left === 'number') setLeft(ev.questions_left);
    }

    // ── asking ──────────────────────────────────────────────────────────────
    function json(resp) { return resp.json().catch(function () { return {}; }); }

    function getTicket() {
        // A new chat's project (§8 F): only the first question names it; a follow-up
        // continues on its conversation's own project, whatever is sent.
        var project = !conversationId && projectSelect ? projectSelect.value : '';
        var ed = editing;
        return fetch(root.dataset.ticketUrl, {
            method: 'POST', credentials: 'same-origin',
            headers: {'Accept': 'application/json', 'Content-Type': 'application/json', 'X-CSRF-TOKEN': window.DB_ASK_CSRF},
            // E3: an edit's ticket names only the artifact (its engine is chosen by the charge).
            body: JSON.stringify(ed ? {artifact: ed.id} : streamMode ? (freshNext ? {fresh: true} : {stream: true})
                : (project ? {project: project} : {}))
        }).then(function (r) {
            return json(r).then(function (b) {
                if (ed && r.ok && b.ticket && b.thread && !ed.thread) ed.thread = b.thread;
                if (r.ok && b.ticket) return b.ticket;
                var e = new Error(b.detail || 'You cannot ask right now.');
                e.code = b.code || (r.status === 401 ? 'signin' : 'refused');
                throw e;
            });
        });
    }

    function run(question, ticket, turn, ed) {
        return fetch(root.dataset.runUrl, {
            method: 'POST', credentials: 'omit',
            headers: {'Content-Type': 'application/json', 'X-Ask-Ticket': ticket},
            // E3: an edit continues the ARTIFACT's own thread, never this chat's.
            body: JSON.stringify(ed ? {question: question, conversation_id: ed.thread || null}
                : streamMode ? {question: question}         // the api picks the topic (S0)
                : conversationId || !modelSelect
                ? {question: question, conversation_id: conversationId}
                : {question: question, conversation_id: null, model: modelSelect.value})
        }).then(function (r) {
            if (!r.ok || !r.body) {
                var msg = r.status === 429 ? 'Too many questions at once. Wait a minute and try again.'
                    : "Ask Databook isn't answering right now. Try again shortly.";
                return {type: 'error', code: 'http_' + r.status, message: msg};
            }
            var reader = r.body.getReader(), decoder = new TextDecoder(), buf = '', final = null;
            function pump() {
                return reader.read().then(function (chunk) {
                    if (chunk.done) return final || {type: 'error', code: 'cut_off',
                        message: 'The answer was cut off. Try again.'};
                    buf += decoder.decode(chunk.value, {stream: true});
                    var lines = buf.split('\n'); buf = lines.pop();
                    lines.forEach(function (line) {
                        if (!line.trim()) return;
                        var ev; try { ev = JSON.parse(line); } catch (e) { return; }
                        if (ev.type === 'start' && streamMode && !ed) topicStarted(turn, ev);
                        else if (ev.type === 'step') stepEvent(turn, ev);
                        else if (ev.type === 'artifact') earlyTables(turn, ev.tables);
                        else if (ev.type === 'answer' || ev.type === 'error') final = ev;
                    });
                    return pump();
                });
            }
            return pump();
        });
    }

    // A new chat opens on its greeting (owner, 2026-10-21): the first question turns it
    // into the conversation, with its header (the title, the AI tag, the chat's menu).
    function leaveEmptyScreen(question) {
        var main = root.closest('.db-chat-main');
        if (!main || !main.classList.contains('is-new')) return;
        main.classList.remove('is-new');
        var greeting = document.getElementById('askGreeting');
        if (greeting) greeting.hidden = true;
        var head = document.getElementById('askHead');
        if (head) head.hidden = false;
        var tag = document.getElementById('askTag');
        if (tag) tag.hidden = false;
        if (projectSelect) projectSelect.disabled = true;      // the project is the chat's from here
        if (streamMode) return;                                 // the one conversation keeps its own name
        if (title) { title.textContent = question.replace(/\s+/g, ' ').trim().slice(0, 120); title.title = title.textContent; }
    }

    function ask(question) {
        question = (question || '').trim();
        if (!question || busy) return;
        busy = true; send.disabled = true; input.value = ''; input.style.height = '';
        examples.hidden = true;
        leaveEmptyScreen(question);
        if (squirrel) squirrel.classList.add('is-busy');
        var turn = newTurn(question);
        var ed = editing;
        getTicket()
            .then(function (ticket) { return run(question, ticket, turn, ed); },
                  function (e) { return {type: 'error', code: e.code, message: e.message}; })
            .catch(function () {
                return {type: 'error', code: 'network', message: "Couldn't reach Ask Databook. Check your connection."};
            })
            .then(function (ev) { if (ed) finishEdit(turn, ev, ed); else finish(turn, ev); })
            .then(function () {
                if (streamMode && !ed) setFresh(false);
                busy = false;
                if (squirrel) squirrel.classList.remove('is-busy');
                if (!input.disabled) { send.disabled = false; input.focus(); }
            });
    }

    // ── the one-chat view's topics (S0) ─────────────────────────────────────
    function topicDay(at) {
        var d = at ? new Date(at) : null;
        return d && !isNaN(d) ? DBDate.date(d) : '';
    }
    // A line where a topic starts: its name and day and, after the first, "Same topic as before",
    // which folds it into the one above (a wrong split, repaired in one click).
    function topicLine(id, name, at, joinable) {
        var li = el('li', 'db-ask-topic');
        li.setAttribute('data-topic', id || '');
        var label = el('span', 'db-ask-topic-label');
        if (joinable) label.appendChild(el('span', 'db-ask-topic-new', 'New topic'));
        label.appendChild(el('span', 'db-ask-topic-name', String(name || '').replace(/\s+/g, ' ').trim().slice(0, 120)));
        var day = topicDay(at);
        if (day) label.appendChild(el('span', 'db-ask-topic-day', day));
        li.appendChild(label);
        if (joinable && id && root.dataset.joinUrl) {
            var b = el('button', 'db-ask-topic-join', 'Same topic as before');
            b.type = 'button';
            b.title = 'Put these questions with the topic above, so its answers are remembered';
            b.addEventListener('click', function () { joinTopic(id, b); });
            li.appendChild(b);
        }
        return li;
    }
    function joinTopic(id, b) {
        if (busy) return;
        b.disabled = true;
        fetch(root.dataset.joinUrl.replace('__ID__', encodeURIComponent(id)), {
            method: 'POST', credentials: 'same-origin',
            headers: {'Accept': 'application/json', 'X-CSRF-TOKEN': window.DB_ASK_CSRF}
        }).then(function (r) {
            return json(r).then(function (body) {
                if (!r.ok) throw new Error(body.detail || 'That could not be done just now. Try again shortly.');
                window.location.reload();
            });
        }).catch(function (e) {
            b.disabled = false;
            var note = b.parentNode.querySelector('.db-ask-topic-note') || el('span', 'db-ask-topic-note');
            note.setAttribute('role', 'status');
            note.textContent = ' ' + (e && e.message ? e.message : 'That could not be done just now.');
            b.parentNode.appendChild(note);
        });
    }
    // The answer's topic is known when it starts: a new one gets its line above the question.
    function topicStarted(turn, ev) {
        if (!ev.conversation_id || ev.conversation_id === conversationId) return;
        var had = !!conversationId;
        log.insertBefore(topicLine(ev.conversation_id, turn.question, new Date().toISOString(), had), turn.li);
        conversationId = ev.conversation_id;
        savedItems = {}; ratedTurns = {};
    }
    var freshBtn = document.getElementById('askFresh');
    var freshNote = document.getElementById('askFreshNote');
    function setFresh(on) {
        freshNext = !!on;
        if (freshBtn) freshBtn.setAttribute('aria-pressed', freshNext ? 'true' : 'false');
        if (freshNote) freshNote.hidden = !freshNext;
    }
    if (freshBtn) freshBtn.addEventListener('click', function () { setFresh(!freshNext); input.focus(); });

    form.addEventListener('submit', function (e) { e.preventDefault(); ask(input.value); });
    function grow() { input.style.height = 'auto'; input.style.height = Math.min(input.scrollHeight, 240) + 'px'; }
    input.addEventListener('input', grow);
    input.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); ask(input.value); }
    });
    examples.addEventListener('click', function (e) {
        var b = e.target.closest('.db-ask-example');
        if (b) ask(b.dataset.question);
    });

    // ── data tables (phase C) ────────────────────────────────────────────────
    var panel = document.getElementById('askPanel');
    var panelBackdrop = document.getElementById('askPanelBackdrop');
    var chat = document.querySelector('.db-chat');
    var SITE = 'https://databook.nyc/';
    var panelOpener = null;

    // At most CARDS_SHOWN cards per answer, then "and N more" (owner, 2026-10-06): an
    // answer that took many lookups stays readable; every table stays one click away.
    var CARDS_SHOWN = 3;
    // `panelItems`: what the panel's tabs show (the Sources tab first when the answer cites);
    // the cards are the tables alone.
    // `turnNo`: the answered turn, so each table card gets Save (none while it is still being answered).
    var turnOf = typeof WeakMap === 'function' ? new WeakMap() : null;   // panel item -> its answered turn
    function artifactCards(tables, panelItems, turnNo) {
        panelItems = panelItems || tables;
        if (turnOf && turnNo) panelItems.forEach(function (t) { if (t && typeof t === 'object') turnOf.set(t, turnNo); });
        var offset = panelItems.length - tables.length;
        var wrap = el('div', 'db-ask-arts');
        tables.forEach(function (t, i) {
            var b = el('button', 'db-ask-art-card');
            b.type = 'button';
            b.setAttribute('aria-controls', 'askPanel');
            var ic = el('i', t.kind === 'sources' ? 'bi bi-bookmark' : 'bi bi-table'); ic.setAttribute('aria-hidden', 'true');
            var words = el('span', 'db-ask-art-words');
            words.appendChild(el('span', 'db-ask-art-title', t.kind === 'sources' ? 'Sources for this answer' : t.title));
            var shown = (t.rows || []).length, total = Math.max(t.total_rows || 0, shown);
            words.appendChild(el('span', 'db-ask-art-meta', t.kind === 'sources'
                ? num(t.sources.length) + (t.sources.length === 1 ? ' source cited' : ' sources cited') + ' · open'
                : 'Table · ' + (total > shown
                ? num(shown) + ' of ' + num(total) : num(shown) + (shown === 1 ? ' row' : ' rows')) + ' · open'));
            b.appendChild(ic); b.appendChild(words);
            b.addEventListener('click', function () { openPanel(panelItems, i + offset, b); });
            var save = t.kind !== 'sources' && t.id
                ? saveButton(turnNo, String(t.id), 'Save', 'bi-bookmark-plus', 'db-btn db-btn-sm db-btn-outline db-ask-save', t.title) : null;
            var row = b;
            if (save) { row = el('div', 'db-ask-art-row'); row.appendChild(b); row.appendChild(save); }
            if (i >= CARDS_SHOWN) row.hidden = true;
            wrap.appendChild(row);
        });
        if (tables.length > CARDS_SHOWN) {
            var more = tables.length - CARDS_SHOWN;
            var m = el('button', 'db-ask-art-more-btn', 'and ' + more + ' more ' + (more === 1 ? 'table' : 'tables'));
            m.type = 'button';
            m.addEventListener('click', function () {
                var hidden = wrap.querySelectorAll('.db-ask-art-card[hidden], .db-ask-art-row[hidden]');
                hidden.forEach(function (c) { c.hidden = false; });
                m.remove();
                var first = hidden[0] && (hidden[0].matches('.db-ask-art-card') ? hidden[0] : hidden[0].querySelector('.db-ask-art-card'));
                if (first) first.focus();
            });
            wrap.appendChild(m);
        }
        return wrap;
    }

    // ── citations (§8 F2) ───────────────────────────────────────────────
    var SOURCE_KINDS = {
        site: ['bi-house', 'Project'], document: ['bi-file-text', 'Project document'],
        questions: ['bi-question-circle', 'Project questions'], question: ['bi-question-circle', 'Project question'],
        city: ['bi-table', 'City data'], catalogue: ['bi-box-arrow-up-right', 'govoss.cat catalogue'],
        web: ['bi-globe', 'Web page']
    };
    var MAX_SOURCES = 40;          // agent/citations.py MAX_SOURCES
    function cleanSources(raw) {
        var seen = {};
        return (Array.isArray(raw) ? raw : []).filter(function (s) {
            var ok = s && typeof s === 'object' && SOURCE_KINDS.hasOwnProperty(s.kind) &&
                Number.isInteger(s.n) && s.n >= 1 && s.n <= MAX_SOURCES && !seen[s.n];
            if (ok) seen[s.n] = true;
            return ok;
        });
    }
    function sourcesItem(sources) {
        return {kind: 'sources', title: 'Sources (' + sources.length + ')', sources: sources};
    }
    // The answer's [^n] marks (escaped text by now: renderMarkdown ran first) become
    // numbered buttons; a mark with no source of that number is dropped.
    function citeMarks(answer, sources) {
        var byN = {};
        sources.forEach(function (s) { byN[s.n] = s; });
        answer.innerHTML = answer.innerHTML.replace(/\[\^(\d{1,2})\]/g, function (_, n) {
            return byN[n] ? '<button type="button" class="db-ask-cite" data-n="' + Number(n) +
                '" aria-label="Source ' + Number(n) + '" aria-controls="askPanel">' + Number(n) + '</button>' : '';
        });
        var card = null, timer = null;
        function hide() { clearTimeout(timer); if (card) { card.remove(); card = null; } }
        // Leaving the mark waits a moment, so the pointer can reach the card's link.
        function later() { clearTimeout(timer); timer = setTimeout(hide, 250); }
        function show(b) {
            hide();
            var s = byN[b.dataset.n];
            if (!s) return;
            card = sourceBody(s, 'db-ask-cite-card');
            card.setAttribute('role', 'tooltip');
            card.id = 'askCiteCard';
            b.setAttribute('aria-describedby', card.id);
            answer.appendChild(card);
            card.style.top = (b.offsetTop + b.offsetHeight + 6) + 'px';
            card.style.left = Math.max(0, Math.min(b.offsetLeft - 20, answer.clientWidth - card.offsetWidth)) + 'px';
            card.addEventListener('mouseenter', function () { clearTimeout(timer); });
            card.addEventListener('mouseleave', later);
        }
        answer.querySelectorAll('.db-ask-cite').forEach(function (b) {
            b.addEventListener('mouseenter', function () { show(b); });
            b.addEventListener('focus', function () { show(b); });
            b.addEventListener('mouseleave', later);
            b.addEventListener('blur', later);
        });
    }
    // One source, drawn from its data: kind, mark, title (a link), what it is, a passage.
    function sourceBody(s, cls) {
        var box = el(cls === 'li' ? 'li' : 'div', cls === 'li' ? 'db-ask-src' : cls);
        var top = el('div', 'db-ask-src-top');
        var k = SOURCE_KINDS[s.kind];
        var kind = el('span', 'db-ask-src-kind' + (s.kind === 'city' ? ' is-city' : s.kind === 'web' ? ' is-web' :
            s.kind === 'catalogue' ? '' : ' is-project'));
        var ki = el('i', 'bi ' + k[0]); ki.setAttribute('aria-hidden', 'true');
        kind.appendChild(ki); kind.appendChild(document.createTextNode(k[1]));
        top.appendChild(kind);
        if (s.mark === 'volunteer') {
            // The provenance mark's look (/sites/ops/styleguide/provenance): members' answers, before review.
            var v = el('span', 'db-prov db-prov--volunteer');
            v.title = 'Includes answers by project members, read before review';
            v.appendChild(el('span', 'db-prov-label', 'Volunteer'));
            top.appendChild(v);
        }
        box.appendChild(top);
        var title = el('div', 'db-ask-src-title');
        var url = s.kind === 'web' ? webUrl(s.link) : safeUrl(s.link);
        if (url) {
            var a = el('a', null, s.title || 'Untitled'); a.href = url;
            if (s.kind === 'web') { a.target = '_blank'; a.rel = 'noopener noreferrer nofollow'; }
            title.appendChild(a);
        } else title.textContent = s.title || 'Untitled';
        box.appendChild(title);
        if (s.kind === 'web') {
            box.appendChild(el('div', 'db-ask-src-meta', 'From the web, not City data. What the chat read is fingerprinted in its record.'));
        }
        if (typeof s.version === 'number') {
            box.appendChild(el('div', 'db-ask-src-meta', 'The version of the site this answer read is kept with its record.'));
        }
        if (s.passage) box.appendChild(el('blockquote', null, s.passage));
        return box;
    }
    function drawSources(item, on) {
        var body = el('div', 'db-ask-art-body');
        var ol = el('ol', 'db-ask-srcs');
        item.sources.forEach(function (s) {
            var li = sourceBody(s, 'li');
            li.id = 'askSrc' + s.n;
            li.insertBefore(el('span', 'db-ask-src-n', String(s.n)), li.firstChild);
            if (s.n === on) li.classList.add('is-on');
            ol.appendChild(li);
        });
        body.appendChild(ol);
        return body;
    }

    // A web source's own page (W1): https only, no spaces, no credentials.
    function webUrl(u) {
        if (typeof u !== 'string' || u.length > 2000 || /\s/.test(u) || u.indexOf('https://') !== 0) return '';
        try { var p = new URL(u); return p.protocol === 'https:' && !p.username && !p.password ? p.href : ''; }
        catch (e) { return ''; }
    }
    // `tables`: the turn's panel items, a Sources item first when the answer cites (§8 F2);
    // `on`: the source number to mark when a citation opened it.
    function openPanel(tables, index, opener, on) {
        if (!panel) return;
        panelOpener = opener || panelOpener;
        panel.innerHTML = '';
        // Claude.ai's frame (owner, 2026-11-23): the divider, the tabs on top, then the title
        // with Save and close; the table takes the rest of the height (the CSS).
        var grip = el('div', 'db-split-handle');
        grip.setAttribute('aria-label', 'Resize the table panel');
        panel.appendChild(grip);
        if (window.DBSplit && chat) {
            window.DBSplit.attach(grip, {host: chat, pane: panel, prop: '--db-panel-w', key: 'db-ask-panel-w', dir: -1, min: 400,
                max: function () { return chat.getBoundingClientRect().width - (chat.classList.contains('has-list') ? 272 : 0) - 420; }});
        }
        var item = tables[index];
        var head = el('div', 'db-ask-panel-head');
        var h = el('h2', 'h5', item.kind === 'sources' ? 'Sources for this answer' : item.title);
        h.id = 'askPanelTitle'; h.tabIndex = -1;
        var close = el('button', 'db-ask-panel-close');
        close.type = 'button'; close.setAttribute('aria-label', 'Close the table');
        var ci = el('i', 'bi bi-x-lg'); ci.setAttribute('aria-hidden', 'true'); close.appendChild(ci);
        close.addEventListener('click', closePanel);
        head.appendChild(h);
        var turnNo = turnOf && item.kind !== 'sources' && item.id ? turnOf.get(item) : null;
        var save = turnNo ? saveButton(turnNo, String(item.id), 'Save', 'bi-bookmark-plus', 'db-btn db-btn-sm db-btn-outline db-ask-save', item.title) : null;
        if (save) head.appendChild(save);
        head.appendChild(close);
        if (tables.length > 1) {
            var tabs = el('div', 'db-ask-panel-tabs');
            tabs.setAttribute('role', 'tablist');
            tables.forEach(function (t, i) {
                var b = el('button', 'db-ask-panel-tab' + (i === index ? ' is-active' : ''), t.title);
                b.type = 'button'; b.setAttribute('role', 'tab');
                b.title = t.title;              // a long name is cut to one line; the whole of it on hover
                b.setAttribute('aria-selected', i === index ? 'true' : 'false');
                b.addEventListener('click', function () { openPanel(tables, i); });
                tabs.appendChild(b);
            });
            panel.appendChild(tabs);
            var on_ = tabs.querySelector('.is-active');
            if (on_ && on_.scrollIntoView) on_.scrollIntoView({block: 'nearest', inline: 'nearest'});
        }
        panel.appendChild(head);
        panel.appendChild(tables[index].kind === 'sources' ? drawSources(tables[index], on) : drawTable(tables[index]));
        panel.hidden = false;
        if (panelBackdrop) panelBackdrop.hidden = false;
        if (chat) chat.classList.add('has-panel');
        var mark = on ? document.getElementById('askSrc' + on) : null;
        if (mark) mark.scrollIntoView({block: 'nearest'});
        h.focus();
    }
    function closePanel() {
        if (!panel || panel.hidden) return;
        panel.hidden = true; panel.innerHTML = '';
        if (panelBackdrop) panelBackdrop.hidden = true;
        if (chat) chat.classList.remove('has-panel');
        if (panelOpener && document.body.contains(panelOpener)) panelOpener.focus();
    }
    if (panelBackdrop) panelBackdrop.addEventListener('click', closePanel);
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape') closePanel(); });

    // A saved conversation: draw its turns as they were answered. ⚠ LAST, after every
    // definition above: a `var` assigned below this point is still undefined here.
    function drawTurns(turns) {
        turns.forEach(function (t) {
            // A move (§8 F, owner 2026-10-21): one line where it happened, not a turn.
            if (t.kind === 'moved') {
                var when = t.at && !isNaN(new Date(t.at)) ? DBDate.date(new Date(t.at)) : '';
                log.appendChild(el('li', 'db-ask-moved', 'Moved to ' + (t.name || 'No project') + (when ? ' on ' + when : '')));
                return;
            }
            var turn = newTurn(String(t.question || ''));
            finish(turn, {type: 'answer', answer: t.answer, removed: t.removed || [], out_of_scope: !!t.out_of_scope,
                          tools: t.tools || [], record_id: t.record_id, turn: t.turn, artifacts: t.artifacts || [],
                          limited: !!t.limited, sources: t.sources || [],
                          conversation_id: conversationId}, true);
        });
    }
    var saved_ = document.getElementById('askTranscript');
    if (saved_) {
        var turns = [];
        try { turns = JSON.parse(saved_.textContent) || []; } catch (e) { turns = []; }
        drawTurns(turns);
        if (turns.length) {
            examples.hidden = true;
            log.lastElementChild.scrollIntoView({block: 'end'});
        }
    }
    // The one-chat view: every topic in order, each drawn with its own chat's saved items and
    // ratings; the latest is the one the next question continues (if the api agrees).
    var stream_ = document.getElementById('askStream');
    if (stream_ && streamMode) {
        var topics = [];
        try { topics = JSON.parse(stream_.textContent) || []; } catch (e) { topics = []; }
        topics.forEach(function (t, i) {
            if (!t || typeof t.id !== 'string') return;
            conversationId = t.id;
            savedItems = (t.saved && typeof t.saved === 'object') ? t.saved : {};
            ratedTurns = (t.rated && typeof t.rated === 'object') ? t.rated : {};
            log.appendChild(topicLine(t.id, t.title, t.created_at, i > 0));
            drawTurns(Array.isArray(t.transcript) ? t.transcript : []);
        });
        if (topics.length) {
            examples.hidden = true;
            log.lastElementChild.scrollIntoView({block: 'end'});
        }
    }

    // Exposed for the headless check (scripts/headless/verify_ask.py) only.
    window.DB_ASK_TEST = {renderMarkdown: renderMarkdown, stripRemovedNote: stripRemovedNote, toCsv: toCsv,
                          drawTable: drawTable, artifactCards: artifactCards, citeMarks: citeMarks,
                          cleanSources: cleanSources, drawSources: drawSources};
})();
