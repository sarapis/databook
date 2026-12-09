/*
 * An artifact's own chat (design study 2026-11-21, B2b): ask for a change in words.
 *
 * A turn is the chat's: a one-time ticket from this app (POST /chat/ticket naming the
 * artifact, as the signed-in person), then POST /chat/run to the chat service with the
 * ticket in X-Ask-Ticket and the artifact's thread id. The api checks the artifact is
 * the person's own and its CHARGE picks the artifact engine; nothing here can.
 *
 * When the answer comes the page reloads: the thread and the newest version are drawn
 * by the server, one way, whatever changed. Text from the service is set with
 * textContent only.
 */
(function () {
    'use strict';
    var root = document.getElementById('artChat');
    if (!root) return;
    var form = document.getElementById('artChatForm'), input = document.getElementById('artChatInput'),
        send = document.getElementById('artChatSend'), status = document.getElementById('artChatStatus'),
        step = document.getElementById('artChatStep'), errorBox = document.getElementById('artChatError'),
        thread = document.getElementById('artThread'), suggest = document.getElementById('artSuggest');
    var busy = false, live = document.getElementById('artChatLive');
    var DONE = 'db-art-chat-done';

    // A8: after the reload a change made here is said (a status region that stays in the page)
    // and focus goes to its newest turn, never left at the top of a silent page.
    try {
        if (sessionStorage.getItem(DONE)) {
            sessionStorage.removeItem(DONE);
            if (live) live.textContent = 'Changed. The newest version is shown.';
            var last = thread && thread.lastElementChild;
            if (last) { last.tabIndex = -1; last.focus(); }
        }
    } catch (e) { /* storage blocked: the page still shows the change */ }

    function json(r) { return r.json().catch(function () { return {}; }); }

    function showError(msg) {
        errorBox.textContent = msg;
        errorBox.hidden = false;
    }

    function ticket() {
        return fetch(root.dataset.ticketUrl, {
            method: 'POST', credentials: 'same-origin',
            headers: {'Accept': 'application/json', 'Content-Type': 'application/json', 'X-CSRF-TOKEN': window.DB_ASK_CSRF},
            body: JSON.stringify({artifact: root.dataset.artifact})
        }).then(function (r) {
            return json(r).then(function (b) {
                if (r.ok && b.ticket) return b.ticket;
                throw new Error(b.detail || 'You cannot ask right now.');
            });
        });
    }

    function run(question, t) {
        return fetch(root.dataset.runUrl, {
            method: 'POST', credentials: 'omit',
            headers: {'Content-Type': 'application/json', 'X-Ask-Ticket': t},
            body: JSON.stringify({question: question, conversation_id: root.dataset.thread || null})
        }).then(function (r) {
            if (!r.ok || !r.body)
                return {type: 'error', message: r.status === 429 ? 'Too many questions at once. Wait a minute and try again.'
                    : "Ask Databook isn't answering right now. Try again shortly."};
            var reader = r.body.getReader(), decoder = new TextDecoder(), buf = '', final = null;
            function pump() {
                return reader.read().then(function (chunk) {
                    if (chunk.done) return final || {type: 'error', message: 'The answer was cut off. Try again.'};
                    buf += decoder.decode(chunk.value, {stream: true});
                    var lines = buf.split('\n'); buf = lines.pop();
                    lines.forEach(function (line) {
                        if (!line.trim()) return;
                        var ev; try { ev = JSON.parse(line); } catch (e) { return; }
                        if (ev.type === 'step' && ev.phase === 'start' && ev.label) step.textContent = ev.label;
                        else if (ev.type === 'answer' || ev.type === 'error') final = ev;
                    });
                    return pump();
                });
            }
            return pump();
        });
    }

    function pending(question) {
        var li = document.createElement('li');
        li.className = 'db-art-turn is-pending';
        var q = document.createElement('p');
        q.className = 'db-art-q';
        q.textContent = question;
        li.appendChild(q);
        thread.appendChild(li);
        return li;
    }

    function ask(question) {
        question = (question || '').trim();
        if (!question || busy) return;
        busy = true; send.disabled = true; input.disabled = true;
        errorBox.hidden = true;
        if (suggest) suggest.hidden = true;
        var li = pending(question);
        status.hidden = false;
        ticket()
            .then(function (t) { return run(question, t); }, function (e) { return {type: 'error', message: e.message}; })
            .catch(function () { return {type: 'error', message: "Couldn't reach Ask Databook. Check your connection."}; })
            .then(function (ev) {
                if (ev.type === 'answer') {
                    // The server draws the thread and the newest version.
                    try { sessionStorage.setItem(DONE, '1'); } catch (e) { /* the reload still shows it */ }
                    window.location.reload();
                    return;
                }
                li.remove();
                status.hidden = true;
                showError(ev.message || 'Something went wrong. Try again.');
                input.value = question;
                busy = false; send.disabled = false; input.disabled = false;
                input.focus();
            });
    }

    form.addEventListener('submit', function (e) {
        e.preventDefault();
        ask(input.value);
    });
    input.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
            e.preventDefault();
            ask(input.value);
        }
    });
    // U6: a suggestion fills the box; the person sends it. One click never spends a question or,
    // with "always show the newest" on, publishes a change.
    if (suggest) suggest.addEventListener('click', function (e) {
        var b = e.target.closest('[data-suggest]');
        if (!b) return;
        input.value = b.dataset.suggest;
        input.focus();
    });
})();
