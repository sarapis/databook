/**
 * Capital Program storyscroller — /projects/about.
 *
 * Scroll-reveal / draw / grow / count animations (data-reveal, data-draw,
 * data-groww, data-count), the two pinned scenes (beats 01–06 and beat 09),
 * the progress rail, the floating "Let's fix the data" CTA, the city-cost
 * ticks and hover, and the "Collapse story" control that folds the story
 * away for returning visitors.
 *
 * Ported from the design handoff's prototype
 * (design_handoff_capital_storyscroller/design/Capital Program
 * Storyscroller.dc.html), following public/js/digital-services-storyboard.js
 * for everything the two share — the reveal vocabulary, the collapse/replay
 * control, and the rail's placement rules. The prototype's own responsive
 * pass rewrote inline styles by regex at runtime; here the narrow-width
 * layout is a <style> block in the partial and the JS only toggles the
 * tap-to-expand clamps.
 */
(function () {
    var SKIP_KEY = 'capStorySkipped';
    var MOBILE = 720;

    function qa(root, sel) { return Array.prototype.slice.call(root.querySelectorAll(sel)); }
    function sm(p, a, b) { var t = Math.min(1, Math.max(0, (p - a) / (b - a))); return t * t * (3 - 2 * t); }
    function win(p, a, b, c, d) { return sm(p, a, b) * (1 - sm(p, c, d)); }
    function isMobile() { return window.innerWidth < MOBILE; }

    // ---- Collapse / replay (identical mechanics to the DS storyboard) ----
    function initSkip(root) {
        var full = root.querySelector('[data-cs-full]');
        var collapsed = root.querySelector('[data-cs-collapsed]');
        var skipBtn = root.querySelector('[data-cs-skip]');
        var replayBtn = root.querySelector('[data-cs-replay]');
        if (!full || !collapsed) return;

        var COLLAPSE_MS = 480;
        var EASE = 'cubic-bezier(.22,.8,.3,1)';

        function persist(skipped) {
            try {
                if (skipped) localStorage.setItem(SKIP_KEY, '1');
                else localStorage.removeItem(SKIP_KEY);
            } catch (e) { /* storage unavailable — still works for this visit */ }
        }

        function setInitial(skipped) {
            full.hidden = skipped;
            collapsed.hidden = !skipped;
            if (skipBtn) skipBtn.hidden = skipped;
            if (replayBtn) replayBtn.hidden = !skipped;
            persist(skipped);
        }

        function collapse() {
            if (full.hidden) return;
            if (skipBtn) skipBtn.hidden = true;
            if (replayBtn) replayBtn.hidden = false;
            var startHeight = full.scrollHeight;
            full.style.height = startHeight + 'px';
            full.style.overflow = 'hidden';
            void full.offsetHeight;
            full.style.transition = 'height ' + COLLAPSE_MS + 'ms ' + EASE + ', opacity ' + Math.round(COLLAPSE_MS * 0.7) + 'ms ease';
            full.style.height = '0px';
            full.style.opacity = '0';
            setTimeout(function () {
                full.hidden = true;
                full.style.transition = '';
                full.style.height = '';
                full.style.overflow = '';
                full.style.opacity = '';
                collapsed.hidden = false;
                window.dispatchEvent(new Event('scroll'));
            }, COLLAPSE_MS);
            persist(true);
        }

        function expand() {
            if (!full.hidden) return;
            if (skipBtn) skipBtn.hidden = false;
            if (replayBtn) replayBtn.hidden = true;
            collapsed.hidden = true;
            full.hidden = false;
            full.style.height = 'auto';
            var targetHeight = full.scrollHeight;
            full.style.height = '0px';
            full.style.overflow = 'hidden';
            full.style.opacity = '0';
            void full.offsetHeight;
            full.style.transition = 'height ' + COLLAPSE_MS + 'ms ' + EASE + ', opacity ' + COLLAPSE_MS + 'ms ease';
            full.style.height = targetHeight + 'px';
            full.style.opacity = '1';
            setTimeout(function () {
                full.style.transition = '';
                full.style.height = '';
                full.style.overflow = '';
                full.style.opacity = '';
                window.dispatchEvent(new Event('resize'));
            }, COLLAPSE_MS);
            persist(false);
        }

        var skippedBefore = false;
        try { skippedBefore = localStorage.getItem(SKIP_KEY) === '1'; } catch (e) { /* default to showing the story */ }
        setInitial(skippedBefore);

        if (skipBtn) skipBtn.addEventListener('click', collapse);
        if (replayBtn) replayBtn.addEventListener('click', expand);
    }

    // ---- Reveal / draw / grow / count ----
    function runCount(el, immediate) {
        if (el.getAttribute('data-counted')) return;
        el.setAttribute('data-counted', '1');
        var target = parseFloat(el.getAttribute('data-count'));
        var dec = +(el.getAttribute('data-dec') || 0);
        var pre = el.getAttribute('data-pre') || '';
        var post = el.getAttribute('data-post') || '';
        function fmt(v) { return pre + v.toLocaleString('en-US', { minimumFractionDigits: dec, maximumFractionDigits: dec }) + post; }
        if (immediate) { el.textContent = fmt(target); return; }
        var t0 = performance.now(), dur = 1100;
        function step(now) {
            var p = Math.min(1, Math.max(0, (now - t0) / dur));
            el.textContent = fmt(target * (1 - Math.pow(1 - p, 3)));
            if (p < 1) requestAnimationFrame(step);
        }
        requestAnimationFrame(step);
    }

    function initReveals(root, motion) {
        var reveals = qa(root, '[data-reveal]');
        var draws = qa(root, '[data-draw]');
        var grows = qa(root, '[data-groww]');
        var counts = qa(root, '[data-count]');

        if (motion) {
            reveals.forEach(function (el) {
                el.style.opacity = '0';
                el.style.transform = 'translateY(20px)';
                el.style.transition = 'opacity .75s cubic-bezier(.22,.8,.3,1), transform .75s cubic-bezier(.22,.8,.3,1)';
                el.style.transitionDelay = (el.getAttribute('data-delay') || 0) + 'ms';
            });
            draws.forEach(function (el) {
                var len = 0;
                try { len = el.getTotalLength(); } catch (e) { len = 0; }
                if (!len) return;
                // An already-dashed path cannot draw in by dash offset without
                // losing its dashes, so it fades instead (handoff rule).
                if (!el.getAttribute('stroke-dasharray')) {
                    el.style.strokeDasharray = len;
                    el.style.strokeDashoffset = len;
                    el.style.transition = 'stroke-dashoffset 1.1s ease';
                    el.setAttribute('data-drawable', '1');
                } else {
                    el.style.opacity = '0';
                    el.style.transition = 'opacity .8s ease';
                }
                el.style.transitionDelay = (el.getAttribute('data-delay') || 0) + 'ms';
            });
            grows.forEach(function (el) {
                el.style.width = '0%';
                el.style.transition = 'width .95s cubic-bezier(.22,.8,.3,1)';
                el.style.transitionDelay = (el.getAttribute('data-delay') || 0) + 'ms';
            });
        } else {
            grows.forEach(function (el) { el.style.width = el.getAttribute('data-groww') + '%'; });
            counts.forEach(function (el) { runCount(el, true); });
        }

        var io = new IntersectionObserver(function (entries) {
            entries.forEach(function (entry) {
                if (!entry.isIntersecting) return;
                var el = entry.target;
                if (el.hasAttribute('data-reveal')) { el.style.opacity = '1'; el.style.transform = 'none'; }
                if (el.hasAttribute('data-drawable')) el.style.strokeDashoffset = '0';
                else if (el.hasAttribute('data-draw')) el.style.opacity = '1';
                if (el.hasAttribute('data-groww')) el.style.width = el.getAttribute('data-groww') + '%';
                if (el.hasAttribute('data-count')) runCount(el, false);
                io.unobserve(el);
            });
        }, { threshold: 0.2, rootMargin: '0px 0px -8% 0px' });
        if (motion) reveals.concat(draws, grows, counts).forEach(function (el) { io.observe(el); });

        // Zero-width targets never reach a fractional threshold at the default
        // observer, so the bars get a second one at threshold 0.
        var zio = new IntersectionObserver(function (entries) {
            entries.forEach(function (entry) {
                if (!entry.isIntersecting) return;
                var el = entry.target;
                el.style.width = el.getAttribute('data-groww') + '%';
                zio.unobserve(el);
            });
        }, { threshold: 0, rootMargin: '0px 0px -6% 0px' });
        if (motion) grows.forEach(function (el) { zio.observe(el); });
    }

    // ---- Progress rail ----
    // 14 dots: the seven views of the opening scene (0–6, set by its scroll
    // driver), beats 06/07/08 (7–9), beat 09's two views (10/11, set by its
    // driver), beats 10/11 (12/13). Same placement rules as the DS storyboard:
    // shown only while the story is on screen. Below MOBILE the partial's CSS
    // moves it to a bottom pill, so there is no "no gutter" case to hide for.
    var RAIL = { beat5: 7, beat6: 8, beat7: 9, whole0: 10, whole1: 11, beat9: 12, beat10: 13 };

    function initRail(root) {
        var dots = qa(root, '[data-rail-dot]');
        var nav = root.querySelector('[data-cs-rail]');
        var full = root.querySelector('[data-cs-full]');
        if (!dots.length || !nav || !full) return { set: function () {} };

        // Shown while the reader's midline is inside the story. "Any pixel on
        // screen" is not enough: with the last 100px of beat 11 still visible
        // the dots were painting over the Overview's own headings below.
        function place() {
            var r = full.getBoundingClientRect(), mid = window.innerHeight / 2;
            var inside = !full.hidden && r.top < mid && r.bottom > mid;
            nav.style.display = inside ? 'flex' : 'none';
        }
        place();
        window.addEventListener('scroll', place, { passive: true });
        window.addEventListener('resize', place);

        function setActive(i) {
            dots.forEach(function (d, n) {
                var on = n === i;
                d.style.background = on ? 'var(--db-brand)' : 'var(--db-gray-400)';
                d.style.width = on ? '9px' : '7px';
                d.style.height = on ? '9px' : '7px';
            });
        }
        var byBeat = { 5: RAIL.beat5, 6: RAIL.beat6, 7: RAIL.beat7, 9: RAIL.beat9, 10: RAIL.beat10 };
        var sio = new IntersectionObserver(function (entries) {
            entries.forEach(function (entry) {
                var b = +entry.target.getAttribute('data-beat');
                if (entry.isIntersecting && byBeat[b] !== undefined) setActive(byBeat[b]);
            });
        }, { threshold: 0.5 });
        qa(root, 'section[data-beat]').forEach(function (s) { sio.observe(s); });
        return { set: setActive };
    }

    // ---- Beat 09: the important question, then the whole picture ----
    function initWhole(root, rail) {
        var sec = root.querySelector('[data-whole-section]');
        if (!sec) return;
        var card = sec.querySelector('[data-whole-card]');
        var copy = sec.querySelector('[data-whole-copy]');
        var boxes = qa(sec, '[data-whole-box]');
        var inner = sec.querySelector('[data-whole-inner]');
        var dark = sec.querySelector('[data-whole-dark]');
        var darkInner = sec.querySelector('[data-whole-dark-inner]');
        var sticky = sec.querySelector('[data-whole-sticky]') || sec.firstElementChild;
        var last = -1;
        function tick() {
            var r = sec.getBoundingClientRect(), vh = window.innerHeight, vw = window.innerWidth;
            var p = Math.min(1, Math.max(0, -r.top / (r.height - vh)));
            if (Math.abs(p - last) < 0.0005) return;
            last = p;
            // The scene is pinned below the site chrome, so its box — not the
            // viewport — is what the panel shrinks from and the copy fits into.
            var sr = sticky.getBoundingClientRect(), sh = sr.height || vh;
            var scx = sr.left + sr.width / 2, scy = sr.top + sh / 2;
            var F = Math.min(1, (sh - 40) / inner.offsetHeight);
            inner.style.transform = F < 1 ? 'scale(' + F + ')' : '';
            if (darkInner) {
                var G = Math.min(1, (sh - 32) / darkInner.offsetHeight);
                darkInner.style.transform = G < 1 ? 'scale(' + G + ')' : '';
            }
            var cr = card.getBoundingClientRect(), cx = cr.left + cr.width / 2, cy = cr.top + cr.height / 2;
            var z = sm(p, .22, .55), ds = 1 + (cr.width / vw - 1) * z, dOp = 1 - sm(p, .42, .55);
            dark.style.transform = 'translate(' + ((cx - scx) * z) + 'px, ' + ((cy - scy) * z) + 'px) scale(' + ds + ')';
            dark.style.opacity = dOp;
            dark.style.borderRadius = (14 * z) + 'px';
            dark.style.pointerEvents = p < .3 ? 'auto' : 'none';
            card.style.opacity = sm(p, .38, .55);
            boxes.forEach(function (b, i) {
                var o = sm(p, .5 + i * .05, .65 + i * .05);
                b.style.opacity = o;
                b.style.transform = 'translate(' + (+b.getAttribute('data-dx') * (1 - o)) + 'px, ' + (+b.getAttribute('data-dy') * (1 - o)) + 'px)';
            });
            if (r.top < vh * .5 && r.bottom > vh * .5) rail.set(p < .45 ? RAIL.whole0 : RAIL.whole1);
            var c = sm(p, .7, .82);
            copy.style.opacity = c;
            copy.style.transform = 'translateY(' + (16 * (1 - c)) + 'px)';
            copy.style.pointerEvents = c > .5 ? 'auto' : 'none';
        }
        window.addEventListener('scroll', tick, { passive: true });
        window.addEventListener('resize', function () { last = -1; requestAnimationFrame(tick); });
        tick();
    }

    // ---- Floating "Let's fix the data" CTA ----
    function initFixCta(root) {
        var cta = root.querySelector('[data-fix-cta]');
        var start = root.querySelector('section[data-beat="5"]');
        var end = root.querySelector('section[data-beat="10"]');
        var full = root.querySelector('[data-cs-full]');
        if (!cta || !start) return;
        var dot = cta.querySelector('[data-fix-dot]');
        // One look on every beat — white pill, navy text — owner request
        // 2026-09-28. The handoff's navy-with-inversion-over-the-dark-beat is gone.
        var nw = root.querySelector('[data-fix-new]');
        var pulse = [{ opacity: 1, boxShadow: '0 0 0 0 rgba(255,148,31,.6)' }, { opacity: .35, boxShadow: '0 0 0 8px rgba(255,148,31,0)' }, { opacity: 1, boxShadow: '0 0 0 0 rgba(255,148,31,0)' }];
        if (nw && nw.animate) nw.animate([{ opacity: 1, boxShadow: '0 0 0 0 rgba(255,148,31,.6)' }, { opacity: .45, boxShadow: '0 0 0 6px rgba(255,148,31,0)' }, { opacity: 1, boxShadow: '0 0 0 0 rgba(255,148,31,0)' }], { duration: 1400, iterations: Infinity });
        if (dot && dot.animate) dot.animate(pulse, { duration: 1400, iterations: Infinity });
        function upd() {
            var vh = window.innerHeight;
            var on = !full.hidden && start.getBoundingClientRect().top < vh * 0.5 && (!end || end.getBoundingClientRect().top > vh * 0.5);
            cta.style.opacity = on ? '1' : '0';
            cta.style.pointerEvents = on ? 'auto' : 'none';
            cta.style.transform = on ? 'translateY(0)' : 'translateY(-12px)';
        }
        window.addEventListener('scroll', upd, { passive: true });
        window.addEventListener('resize', upd);
        upd();
    }

    // ---- Tap-to-expand clamps (phone only; the clamp itself is CSS) ----
    function initClamps(root) {
        qa(root, '[data-cs-clamp]').forEach(function (el) {
            el.addEventListener('click', function () {
                if (!isMobile()) return;
                el.setAttribute('data-open', el.getAttribute('data-open') === '1' ? '' : '1');
                window.dispatchEvent(new Event('resize'));
            });
        });
    }

    // ---- Beat 10: one tick per city, hover to name it ----
    var CITIES = [["New York",5744],["San Francisco",5504],["Geneva",5385],["Zurich",5385],["London",5385],["Los Angeles",4787],["Chicago",4696],["Tokyo",4647],["Philadelphia",4604],["Sapporo",4577],["Boston",4556],["Seattle",4513],["Osaka",4480],["Hiroshima",4437],["Fukuoka",4426],["Hong Kong",4378],["Macau",4152],["Dublin",3996],["San Diego",3969],["Munich",3866],["Washington DC",3861],["Frankfurt",3678],["Vienna",3667],["Manchester",3506],["Copenhagen",3500],["Hamburg",3500],["Bristol",3349],["Berlin",3333],["Newcastle",3290],["Edinburgh",3279],["Glasgow",3279],["Stockholm",3226],["Birmingham",3215],["Amsterdam",3193],["Paris",3150],["Brisbane",3134],["Riyadh",3113],["Detroit",3107],["Singapore",3102],["Charlotte",3064],["Las Vegas",3053],["Sydney",3048],["Belfast",3043],["Brussels",3032],["Milan",3005],["Vancouver",2994],["Montreal",2919],["Toronto",2913],["Calgary",2908],["Atlanta",2897],["Edmonton",2892],["Madrid",2865],["Perth",2816],["Auckland",2779],["Denver",2768],["Indianapolis",2719],["Ottawa",2719],["Melbourne",2655],["Warsaw",2655],["Phoenix",2639],["Doha",2612],["Adelaide",2585],["Nashville",2569],["Seoul",2488],["Houston",2407],["Buenos Aires",2402],["Dallas",2391],["Austin",2359],["San Antonio",2359],["Monterrey",2197],["Tampa",2116],["Harare",2041],["Mexico City",1933],["Dubai",1928],["Santiago",1901],["Abu Dhabi",1874],["São Paulo",1454],["Rio de Janeiro",1411],["Kuala Lumpur",1357],["Bogota",1265],["Lagos",1185],["Cape Town",1169],["Ho Chi Minh City",1169],["Hanoi",1147],["Johannesburg",1142],["Manila",1136],["Kampala",1055],["Gaborone",1034],["Kigali",980],["Shanghai",975],["Guangzhou",942],["Jakarta",942],["Shenzhen",942],["Beijing",899],["Nairobi",835],["Mumbai",722],["Bengaluru",662],["New Delhi",657],["Hyderabad",652]];

    function initCities(root) {
        var wrap = root.querySelector('[data-cs-cities-wrap]');
        if (!wrap) return;
        var tip = wrap.querySelector('[data-cs-tip]');
        var tipName = wrap.querySelector('[data-cs-tip-name]');
        var tipDetail = wrap.querySelector('[data-cs-tip-detail]');
        var NS = 'http://www.w3.org/2000/svg';

        // One geometry per layout: x = x0 + v / 6000 * span.
        var rigs = [
            { svg: wrap.querySelector('[data-cs-cities-svg]'), g: wrap.querySelector('[data-cs-ticks]'), guide: wrap.querySelector('[data-cs-guide]'), x0: 40, span: 880, w: 1000, y1: 134, y2: 160, ny1: 126, ny2: 168, sw: 1.25, nysw: 3, onsw: 2.5, hit: 24, flipAt: 700, guideTo: 118 },
            { svg: wrap.querySelector('[data-cs-cities-svg-m]'), g: wrap.querySelector('[data-cs-ticks-m]'), guide: wrap.querySelector('[data-cs-guide-m]'), x0: 12, span: 336, w: 360, y1: 142, y2: 168, ny1: 132, ny2: 176, sw: 1, nysw: 2.5, onsw: 2, hit: 10, flipAt: 230, guideTo: 100 }
        ];
        rigs.forEach(function (R) {
            if (!R.svg || !R.g) return;
            R.lines = CITIES.map(function (c) {
                var ny = c[0] === 'New York';
                var x = (R.x0 + c[1] / 6000 * R.span).toFixed(1);
                var l = document.createElementNS(NS, 'line');
                l.setAttribute('x1', x); l.setAttribute('x2', x);
                l.setAttribute('y1', ny ? R.ny1 : R.y1); l.setAttribute('y2', ny ? R.ny2 : R.y2);
                l.setAttribute('stroke', ny ? 'var(--db-brand)' : 'var(--db-primary)');
                l.setAttribute('stroke-width', ny ? R.nysw : R.sw);
                l.setAttribute('stroke-opacity', ny ? 1 : 0.4);
                l.style.transition = 'stroke-opacity .15s ease, stroke-width .15s ease';
                R.g.appendChild(l);
                return l;
            });
            function paint(h) {
                R.lines.forEach(function (l, i) {
                    var ny = CITIES[i][0] === 'New York', on = i === h;
                    l.setAttribute('stroke-width', ny ? R.nysw : on ? R.onsw : R.sw);
                    l.setAttribute('stroke-opacity', ny || on ? 1 : 0.4);
                });
                if (h < 0) {
                    tip.hidden = true;
                    if (R.guide) R.guide.style.display = 'none';
                    return;
                }
                var c = CITIES[h], x = R.x0 + c[1] / 6000 * R.span, right = x > R.flipAt;
                if (R.guide) {
                    R.guide.setAttribute('x1', x); R.guide.setAttribute('x2', x);
                    R.guide.setAttribute('y1', c[0] === 'New York' ? R.ny1 : R.y1);
                    R.guide.setAttribute('stroke', c[0] === 'New York' ? 'var(--db-brand)' : 'var(--db-primary)');
                    R.guide.style.display = '';
                }
                tipName.textContent = c[0];
                tipDetail.textContent = '$' + c[1].toLocaleString('en-US') + ' per m² · #' + (h + 1) + ' of 99';
                tip.style.left = (x / R.w * 100).toFixed(2) + '%';
                tip.style.transform = right ? 'translate(-100%, -100%)' : 'translateY(-100%)';
                tip.style.textAlign = right ? 'right' : 'left';
                tip.hidden = false;
            }
            var cur = -1;
            function move(e) {
                var r = R.svg.getBoundingClientRect();
                var vx = (e.clientX - r.left) / r.width * R.w;
                var best = -1, bd = 1e9;
                CITIES.forEach(function (c, i) { var d = Math.abs(R.x0 + c[1] / 6000 * R.span - vx); if (d < bd) { bd = d; best = i; } });
                if (bd > R.hit) best = -1;
                if (best !== cur) { cur = best; paint(best); }
            }
            function leave() { if (cur !== -1) { cur = -1; paint(-1); } }
            R.svg.addEventListener('pointermove', move);
            R.svg.addEventListener('pointerdown', move);
            R.svg.addEventListener('pointerleave', leave);
        });
    }

    // ---- Beats 01–06: the pinned opening scene ----
    function initSky(root, rail) {
        var sec = root.querySelector('[data-sky-section]');
        if (!sec) return;
        var q = function (s) { return qa(sec, s); };
        var sky = sec.querySelector('[data-sky-svg]');
        var shapes = q('[data-sky-shape]'), lbls = q('[data-sky-lbl]'), fades = q('[data-sky-fade]'), figs = q('[data-sky-fig]'), ep = sec.querySelector('[data-sky-ep]');
        var texts = [1, 2, 3, 4, 5, 6].map(function (i) { return q('[data-sky-t' + i + ']'); });
        var tdivs = [1, 2, 3, 4, 5, 6].map(function (i) { return sec.querySelector('div[data-sky-t' + i + ']'); });
        var L6d = sec.querySelector('[data-sky-layer="6"]'), L6m = sec.querySelector('[data-sky-layer-m="6"]'), skyCta = sec.querySelector('[data-sky-cta]');
        var tgrid = sec.querySelector('[data-sky-grid]');
        tgrid.style.transition = 'height .45s ease';
        tgrid.style.alignItems = 'start';
        tgrid.style.position = 'relative';
        var ov = sec.querySelector('div[data-sky-t0]');
        var tdivsAll = [tdivs[0], ov || tdivs[0]].concat(tdivs.slice(1));
        var ovCopyEl = ov && ov.querySelector('[data-ov-copy]'), ovTl = ov && ov.querySelector('[data-ov-tl]');
        var ovFades = ov ? qa(ov, '[data-ov-fade]') : [];
        var ovChips = ov ? qa(ov, '[data-ov-chip]') : [];

        // One persistent stage row: lift Stage 1's copy out and pin it above
        // the grid; hide the copies in Stages 2–5 and pad them down instead.
        var chipRow = sec.querySelector('[data-sky-chiprow]');
        var chipTargets = chipRow ? Array.prototype.filter.call(chipRow.children, function (c, i) { return i % 2 === 0; }) : [];
        if (chipRow) {
            var rowH = chipRow.offsetHeight + parseFloat(getComputedStyle(chipRow).marginBottom || 0);
            chipRow.style.position = 'absolute'; chipRow.style.top = '0'; chipRow.style.left = '0'; chipRow.style.right = '0';
            chipRow.style.marginBottom = '0'; chipRow.style.zIndex = '2'; chipRow.style.pointerEvents = 'none';
            chipRow.style.opacity = '0';
            tgrid.appendChild(chipRow);
            tdivs.slice(1).forEach(function (d, i) {
                if (i > 0 && d.firstElementChild) d.firstElementChild.style.display = 'none';
                d.style.paddingTop = rowH + 'px';
            });
        }
        function paintChips(stage) {
            chipTargets.forEach(function (c, i) {
                var dotEl = c.firstElementChild, st = i < stage ? 'done' : i === stage ? 'on' : 'off';
                c.style.color = st === 'on' ? 'var(--db-brand)' : st === 'done' ? 'var(--db-primary)' : 'var(--db-gray-500)';
                if (dotEl) {
                    dotEl.style.background = st === 'on' ? 'var(--db-brand)' : st === 'done' ? 'var(--db-primary)' : 'transparent';
                    dotEl.style.borderColor = st === 'on' ? 'var(--db-brand)' : st === 'done' ? 'var(--db-primary)' : 'var(--db-gray-500)';
                }
            });
        }
        var paintedStage = -1;
        var keep = sec.querySelector('[data-sky-keep]'), keepShape = keep && keep.querySelector('[data-sky-shape]');
        var skyOthers = Array.prototype.filter.call(sky.children, function (c) { return c !== keep; });
        function mkRig(attr) {
            var L = [3, 4, 5].map(function (i) { return sec.querySelector('[' + attr + '="' + i + '"]'); });
            var keep2 = L[0].querySelector('[data-sky-keep2]'), keep2Shape = L[0].querySelector('[data-sky-keep2-shape]');
            return {
                L: L, keep2: keep2, keep2Shape: keep2Shape,
                target: L[0].querySelector('[data-park-target]'),
                target2: L[1].querySelector('[data-line-target]'),
                target3: L[2].querySelector('[data-line-target2]'),
                others: Array.prototype.filter.call(L[0].children, function (c) { return c !== keep2; }),
                cx: +keep2Shape.getAttribute('data-cx'), cy: +keep2Shape.getAttribute('data-cy'), h: +keep2Shape.getAttribute('data-h')
            };
        }
        var rigD = mkRig('data-sky-layer'), rigM = sec.querySelector('[data-sky-layer-m="3"]') ? mkRig('data-sky-layer-m') : null;
        [keep, rigD.keep2, rigM && rigM.keep2].forEach(function (el) { if (el) setTimeout(function () { el.style.transition = 'none'; }, 1500); });

        var mode = null, bi = 0, counted = false, last = -1;
        function setText(els, o, dir) {
            els.forEach(function (el) {
                el.style.opacity = o;
                el.style.pointerEvents = o > .5 ? 'auto' : 'none';
                if (el.tagName !== 'text' && el.tagName !== 'g') el.style.transform = 'translateY(' + ((1 - o) * dir * 10) + 'px)';
            });
        }
        function tick() {
            var r = sec.getBoundingClientRect(), vh = window.innerHeight;
            var qq = Math.min(1, Math.max(0, -r.top / (r.height - vh)));
            if (Math.abs(qq - last) < 0.0004) return;
            last = qq;
            var p = qq < .2 ? Math.min(.05, qq * .25) : Math.min(1, .05 + (qq - .2) / .68 * .95);
            var mob = !!rigM && isMobile(), R = mob ? rigM : rigD;
            if (mode !== mob) {
                mode = mob;
                rigD.L.forEach(function (l) { l.style.display = mob ? 'none' : 'block'; });
                if (rigM) rigM.L.forEach(function (l) { l.style.display = mob ? 'block' : 'none'; });
                if (L6d) L6d.style.display = mob ? 'none' : 'block';
                if (L6m) L6m.style.display = mob ? 'block' : 'none';
            }
            var l3Others = R.others, layers = R.L, keep2 = R.keep2, keep2Shape = R.keep2Shape, target = R.target, target2 = R.target2, target3 = R.target3;
            // Opener -> overview -> strategy
            var a = 1 - sm(qq, .05, .09), df = 1 - sm(p, .07, .13), rs = sm(p, .14, .26), ff = sm(p, .25, .31);
            var b = win(p, .24, .31, .36, .42);
            // Strategy -> budget -> commitment plan -> projects -> spending
            var skyOut = 1 - sm(p, .34, .41), fly = sm(p, .47, .55);
            var l3 = win(p, .54, .60, .62, .67), fly2 = sm(p, .68, .75), l4 = win(p, .76, .81, .83, .87), fly3 = sm(p, .88, .93), l5 = sm(p, .93, .98) * (1 - sm(qq, .90, .93)), l6 = sm(qq, .94, .98);
            setText(texts[0], a, -1); setText(texts[1], b, 1); setText(texts[2], l3, 1); setText(texts[3], l4, 1); setText(texts[4], l5, 1); setText(texts[5], l6, 1);
            var L6 = mob ? L6m : L6d; if (L6) L6.style.opacity = l6;
            if (skyCta) { skyCta.style.opacity = l6; skyCta.style.pointerEvents = l6 > .5 ? 'auto' : 'none'; }
            var ovIn = sm(qq, .09, .13), ovCopy = ovIn * (1 - sm(qq, .20, .26)), mm = rs, hand = sm(qq, .36, .38);
            if (ov) {
                ov.style.opacity = ovIn > 0 ? 1 : 0;
                ov.style.pointerEvents = ovCopy > .5 ? 'auto' : 'none';
                ovCopyEl.style.opacity = ovCopy;
                ovTl.style.opacity = ovIn * (1 - hand);
                ovFades.forEach(function (el) { el.style.opacity = 1 - sm(mm, 0, .5); });
                if (chipRow) chipRow.style.opacity = hand;
                // FLIP each overview chip onto its slot in the stage row.
                ovChips.forEach(function (el, i) {
                    var tg = chipTargets[i]; if (!tg) return;
                    var cur = el._t || [0, 0, 1];
                    var br = el.getBoundingClientRect();
                    var bx = br.left - cur[0], by = br.top - cur[1], bw = br.width / cur[2];
                    var tr = tg.getBoundingClientRect();
                    var s = 1 + (tr.width / bw - 1) * mm, tx = (tr.left - bx) * mm, ty = (tr.top - by) * mm;
                    el._t = [tx, ty, s];
                    el.style.transform = mm > 0 ? 'translate(' + tx + 'px, ' + ty + 'px) scale(' + s + ')' : '';
                    el.style.color = mm > .6 ? (i === 0 ? 'var(--db-brand)' : 'var(--db-gray-500)') : 'var(--db-primary)';
                });
            }
            var ops = [a, Math.max(ovCopy, ovIn * (1 - mm)), b, l3, l4, l5, l6];
            var mi = 0; ops.forEach(function (o, i) { if (o > ops[mi]) mi = i; });
            if (ops[mi] > .02) bi = mi;
            if (r.top < vh * .5 && r.bottom > vh * .5) rail.set(bi);
            var stage = Math.max(0, bi - 2);
            if (stage !== paintedStage) { paintedStage = stage; paintChips(stage); }
            if (mob) {
                var hh = tdivsAll[bi].offsetHeight;
                if (tgrid._h !== hh) { tgrid._h = hh; tgrid.style.height = hh + 'px'; }
            } else if (tgrid._h) { tgrid._h = 0; tgrid.style.height = ''; }
            l3Others.forEach(function (el) { el.style.opacity = l3; });
            layers[1].style.opacity = l4; layers[2].style.opacity = l5;
            if (keep2) {
                keep2.style.opacity = p < .61 ? l3 : (1 - sm(qq, .90, .93));
                if (keep2Shape && target2) {
                    var im = layers[0].getScreenCTM().inverse();
                    var pose = function (t) {
                        var bm = t.ownerSVGElement.getScreenCTM();
                        var cv = function (x, y) { return new DOMPoint(x, y).matrixTransform(bm).matrixTransform(im); };
                        var x0 = +t.getAttribute('x'), y0 = +t.getAttribute('y'), w = +t.getAttribute('width'), h = +t.getAttribute('height');
                        var c = cv(x0 + w / 2, y0 + h / 2), top = cv(x0 + w / 2, y0);
                        return { x: c.x - R.cx, y: c.y - R.cy, k: ((c.y - top.y) * 2) / R.h };
                    };
                    var lerp = function (A, B, t) { return { x: A.x + (B.x - A.x) * t, y: A.y + (B.y - A.y) * t, k: A.k + (B.k - A.k) * t }; };
                    var P = null;
                    if (fly3 > 0 && target3) P = lerp(pose(target2), pose(target3), fly3);
                    else if (fly2 > 0) P = lerp({ x: 0, y: 0, k: 1 }, pose(target2), fly2);
                    keep2Shape.style.transform = P ? 'translate(' + P.x + 'px, ' + P.y + 'px) scale(' + P.k + ')' : 'none';
                }
            }
            skyOthers.forEach(function (el) { el.style.opacity = skyOut; });
            if (keep) {
                keep.style.opacity = p < .62 ? 1 : 1 - sm(p, .62, .67);
                Array.prototype.forEach.call(keep.children, function (c) { if (c !== keepShape) c.style.opacity = skyOut; });
            }
            fades.forEach(function (el) { el.style.opacity = df; });
            lbls.forEach(function (el) { el.style.transform = 'translateX(' + (+el.getAttribute('data-dx') * rs) + 'px)'; });
            shapes.forEach(function (el) {
                var s = 1 + (+el.getAttribute('data-s') - 1) * rs;
                var off = +el.getAttribute('data-off'), cx1 = +el.getAttribute('data-cx1'), cx2 = +el.getAttribute('data-cx2');
                var dx = off + (cx2 - cx1 - off) * rs;
                var tx = dx, ty = 0, sc = s;
                if (el === keepShape && fly > 0 && target) {
                    var bm = target.ownerSVGElement.getScreenCTM(), sm2 = sky.getScreenCTM().inverse();
                    var cv = function (x, y) { return new DOMPoint(x, y).matrixTransform(bm).matrixTransform(sm2); };
                    var tb = cv(+target.getAttribute('x') + target.getAttribute('width') / 2, +target.getAttribute('y') + +target.getAttribute('height'));
                    var tt = cv(tb.x, +target.getAttribute('y'));
                    var S = (tb.y - tt.y) / 64, G = 150;
                    tx = dx + (tb.x - cx1 - dx) * fly; ty = (tb.y - G) * fly; sc = s + (S - s) * fly;
                }
                el.style.transform = 'translate(' + tx + 'px, ' + ty + 'px) scale(' + sc + ')';
            });
            figs.forEach(function (el) { if (!el.closest('[data-sky-t2]')) el.style.opacity = ff * skyOut; });
            if (ep) ep.style.transform = 'translateY(' + (101.9 * rs) + 'px)';
            if (ff > 0 && !counted) {
                counted = true;
                figs.forEach(function (el) {
                    el.setAttribute('data-count', el.getAttribute('data-fig'));
                    el.setAttribute('data-dec', '1'); el.setAttribute('data-pre', '$'); el.setAttribute('data-post', 'B');
                    runCount(el, false);
                });
            }
        }
        window.addEventListener('scroll', tick, { passive: true });
        window.addEventListener('resize', function () { last = -1; requestAnimationFrame(tick); });
        if (document.fonts && document.fonts.ready) document.fonts.ready.then(function () { last = -1; tick(); });
        tick();
    }

    function init() {
        var root = document.getElementById('capStoryboard');
        if (!root) return;
        initSkip(root);

        // Reduced motion disables the reveal/draw/grow/count animations; the
        // two pinned scenes are driven by the reader's own scrolling and stay.
        var reduce = false;
        try { reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches; } catch (e) { /* assume motion is fine */ }
        var motion = !reduce;

        initReveals(root, motion);
        var rail = initRail(root);
        initClamps(root);
        initCities(root);
        initSky(root, rail);
        initWhole(root, rail);
        initFixCta(root);
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
})();
