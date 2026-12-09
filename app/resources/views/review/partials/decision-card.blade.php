{{-- A reviewer's decision on one item (review/item.blade.php, which passes its
     own variables through: an included view renders in its own scope). --}}
                <div class="db-card">
                    <div class="db-card-body">
                        <h2 class="db-eyebrow mb-3">{{ $isAnswers ? 'Or reject every answer' : 'Your decision' }}</h2>

                        <form method="POST" action="{{ route('review.decide', [$qname, $item['item_id']]) }}">
                            @csrf
                            <input type="hidden" name="next" value="{{ $nextId }}">
                            <input type="hidden" name="proposal_sig" value="{{ $item['proposal_sig'] ?? '' }}">

                            @if ($canAmend && count($pickOptions ?? []) > 0)
                                {{-- One of many values (org-names: any org in the register). A real
                                     <select> (a datalist is a plain text box in Safari: owner,
                                     2026-10-09), this item's candidates first, then every value A-Z.
                                     The filter box rebuilds the options from a list, because Safari
                                     ignores hidden <option>s. The value sent is the org id. --}}
                                <label class="form-label" for="amend-value" style="{{ $fieldLabel }}">{{ $amendLabel }}</label>
                                <input type="search" id="amend-filter" class="form-control form-control-sm mb-2"
                                    placeholder="Filter the list" autocomplete="off" aria-controls="amend-value">
                                <select name="value" id="amend-value" class="form-select mb-1" size="8">
                                    @if (count($pickCandidates ?? []) > 0)
                                        <optgroup label="This name's candidates">
                                            @foreach ($pickCandidates as $v => $label)
                                                <option value="{{ $v }}" @if ((string) $pickCurrent === (string) $v) selected @endif>{{ $label }}</option>
                                            @endforeach
                                        </optgroup>
                                    @endif
                                    <optgroup label="All organizations">
                                        @foreach ($pickAll ?? [] as $v => $label)
                                            @continue(isset($pickCandidates[$v]))
                                            <option value="{{ $v }}" @if ((string) $pickCurrent === (string) $v && !isset($pickCandidates[$v])) selected @endif>{{ $label }}</option>
                                        @endforeach
                                    </optgroup>
                                </select>
                                <p class="text-muted small mb-3">The number after each name is the org's id in the register.</p>
                                <script>
                                (function () {
                                    var sel = document.getElementById('amend-value');
                                    var box = document.getElementById('amend-filter');
                                    if (!sel || !box) return;
                                    var groups = Array.prototype.map.call(sel.querySelectorAll('optgroup'), function (g) {
                                        return { label: g.label, opts: Array.prototype.map.call(g.querySelectorAll('option'), function (o) {
                                            return { value: o.value, text: o.textContent }; }) };
                                    });
                                    box.addEventListener('input', function () {
                                        var q = box.value.trim().toLowerCase(), keep = sel.value;
                                        sel.innerHTML = '';
                                        groups.forEach(function (g) {
                                            var hits = g.opts.filter(function (o) { return !q || o.text.toLowerCase().indexOf(q) !== -1; });
                                            if (!hits.length) return;
                                            var og = document.createElement('optgroup'); og.label = g.label;
                                            hits.forEach(function (o) {
                                                var op = document.createElement('option'); op.value = o.value; op.textContent = o.text;
                                                if (o.value === keep) op.selected = true;
                                                og.appendChild(op);
                                            });
                                            sel.appendChild(og);
                                        });
                                        // ⚠ Never pick for the reviewer: a filter that auto-selected its
                                        // first hit would send an org nobody chose. No selection is
                                        // refused by the api ("choose an org from the list").
                                    });
                                })();
                                </script>
                            @elseif ($canAmend && count($kinds ?? []) > 0)
                                {{-- ⚠ Amend carries a VALUE, which is why it is a field and not
                                     just another button; the values are the queue's. --}}
                                <label class="form-label" for="amend-value" style="{{ $fieldLabel }}">{{ $amendLabel }}</label>
                                <select name="value" id="amend-value" class="form-select mb-3">
                                    @foreach ($kinds as $k)
                                        <option value="{{ $k }}" @if ($amendCurrent === $k) selected @endif>{{ $k }}</option>
                                    @endforeach
                                </select>
                            @endif

                            @if ($canAmend && count($amendText ?? []) > 0)
                                {{-- A typed value (publisher-cases): filled in, it is sent in place of
                                     the one picked above (Review::decide). The api validates it. --}}
                                <label class="form-label" for="amend-text" style="{{ $fieldLabel }}">{{ $amendText['label'] ?? 'Or type a value' }}</label>
                                <input type="text" name="value_text" id="amend-text" class="form-control mb-1"
                                    maxlength="360" autocomplete="off" placeholder="{{ $amendText['placeholder'] ?? '' }}">
                                @if (($amendText['hint'] ?? '') !== '')
                                    <p class="text-muted small mb-3">{{ $amendText['hint'] }}</p>
                                @endif
                            @endif

                            <label class="form-label" for="decision-note" style="{{ $fieldLabel }}">Note</label>
                            <textarea name="note" id="decision-note" class="form-control mb-3" rows="3"
                                placeholder="Why this decision, for whoever checks it later"></textarea>

                            {{-- ⚠ Only the verbs THIS queue accepts, in its own words. Data
                                 answers: accepting names WHICH answer, so it is on each row above. --}}
                            @include('review.partials.verb-buttons', ['verbs' => $verbs, 'vl' => $vl, 'canAmend' => $canAmend,
                                'current' => $decisionVerb, 'skipAccept' => $isAnswers])
                        </form>
                    </div>
                </div>

