{{-- One vendor on /admin/vendor-hq: the evidence, then the decision form.
     Included with `it` (one item of the api's /admin/vendor-hq payload) and
     `deciders` (decided_by => display name). ⚠ An @include renders in its own
     scope, so nothing else from the page is visible here. Every conditional
     phrase is precomputed below (a directive glued to a word character is not
     compiled). --}}
@php
    $key = (string)($it['key'] ?? '');
    $name = (string)($it['vendor_name'] ?? '');
    $committed = (float)($it['committed'] ?? 0);
    $ceiling = (float)($it['ceiling'] ?? 0);
    $fmtM = \App\Custom\Money::short(...);
    $moneyLine = $fmtM($committed) . ' committed';
    if ($ceiling > 0)
        $moneyLine .= ' · ' . $fmtM($ceiling) . ' master-agreement registered amount';
    $contracts = (int)($it['contracts'] ?? 0);
    $contractsLine = number_format($contracts) . ($contracts === 1 ? ' contract' : ' contracts');
    $place = function ($city, $state, $country) {
        $parts = array_values(array_filter([$city, $state, $country], fn ($p) => is_string($p) && trim($p) !== ''));
        return $parts ? implode(', ', $parts) : 'not stated';
    };
    $res = $it['research'] ?? null;
    $pp = $it['passport'] ?? null;
    $ppRaw = $it['passport_raw'] ?? null;
    $csv = $it['curated'] ?? null;
    $rv = $it['review'] ?? null;
    $resolved = $it['resolved'] ?? [];
    $flags = $it['flags'] ?? [];
    $sourceLabels = ['reviewed' => 'a review decision', 'curated' => 'the hand-edit CSV',
        'researched' => 'grounded research', 'passport' => 'PASSPort', 'unknown' => 'nothing (not known)'];
    $decisionLabels = ['research' => 'Accepted the research', 'passport' => 'Accepted the PASSPort address',
        'custom' => 'Entered a location', 'undetermined' => "Can't determine"];
    $mapNow = $place($resolved['city'] ?? null, $resolved['state'] ?? null, $resolved['country'] ?? null);
    $mapParent = $resolved['parent_country'] ?? null;
    $mapSource = $sourceLabels[$resolved['source'] ?? 'unknown'] ?? ($resolved['source'] ?? '');
    $resPlace = $res ? $place($res['company_city'] ?? null, $res['company_state'] ?? null, $res['company_country'] ?? null) : null;
    $resParent = $res && !empty($res['is_subsidiary'])
        ? trim(($res['parent_name'] ?? 'a parent') . ', ' . $place($res['parent_city'] ?? null, null, $res['parent_country'] ?? null))
        : null;
    $resConfidence = $res['confidence'] ?? null;
    $resTone = $resConfidence === 'high' ? 'success' : ($resConfidence === 'medium' ? 'warning' : 'danger');
    $resChecked = $res && !empty($res['checked_at']) ? \App\Custom\DateText::date((string)$res['checked_at']) : null;
    $ppPlace = $ppRaw ? $place($ppRaw['city'] ?? null, $ppRaw['state'] ?? null, $ppRaw['country'] ?? null) : null;
    $csvPlace = $csv ? $place($csv['company_city'] ?? null, $csv['company_state'] ?? null, $csv['company_country'] ?? null) : null;
    $rvLabel = $rv ? ($decisionLabels[$rv['decision'] ?? ''] ?? ($rv['decision'] ?? '')) : null;
    $rvPlace = $rv && ($rv['decision'] ?? '') !== 'undetermined'
        ? $place($rv['company_city'] ?? null, $rv['company_state'] ?? null, $rv['company_country'] ?? null) : null;
    $rvBy = $rv ? ($deciders[$rv['decided_by'] ?? ''] ?? ($rv['decided_by'] ?? '')) : null;
    $rvAt = $rv && !empty($rv['decided_at']) ? \App\Custom\DateText::dateTime(\Illuminate\Support\Carbon::parse((string)$rv['decided_at'])) : null;
    $canResearch = $res && !empty($res['company_country']);
    $canPassport = (bool)$pp;
    $current = $rv['decision'] ?? ($canResearch ? 'research' : ($canPassport ? 'passport' : 'custom'));
    $fid = 'vhq-' . preg_replace('/[^A-Za-z0-9]/', '-', $key);
    $hay = strtolower($name . ' ' . $key . ' ' . $mapNow . ' ' . ($resPlace ?? '') . ' ' . ($ppPlace ?? ''));
    $isCustom = $current === 'custom';
    $prefill = $rv ?: [];
    $vendorHref = !empty($it['vendor_id']) ? route('procurement.vendor', ['id' => $it['vendor_id']]) : null;
@endphp
<div class="db-card mb-3 vhq-item" data-hay="{{ $hay }}">
    <div class="db-card-body">
        <div class="d-flex justify-content-between align-items-start flex-wrap gap-2 mb-2">
            <div>
                <h3 class="h5 mb-1">
                    @if ($vendorHref)
                        <a href="{{ $vendorHref }}">{{ $name }}</a>
                    @else
                        {{ $name }}
                    @endif
                </h3>
                <div class="db-meta">{{ $moneyLine }} · {{ $contractsLine }} · <code>{{ $key }}</code></div>
            </div>
            <div class="d-flex flex-wrap gap-1">
                @foreach ($flags as $f)
                    <x-db.badge tone="warning">{{ $f }}</x-db.badge>
                @endforeach
            </div>
        </div>

        <div class="db-meta mb-3">
            The map shows <strong>{{ $mapNow }}</strong>@if ($mapParent), parent country <strong>{{ $mapParent }}</strong>@endif,
            from {{ $mapSource }}.
        </div>

        <div class="row g-3 mb-3">
            <div class="col-md-6">
                <div class="db-eyebrow">Researched headquarters</div>
                @if ($res)
                    <div><strong>{{ $resPlace }}</strong> <x-db.badge :tone="$resTone">{{ $resConfidence ?: 'no' }} confidence</x-db.badge></div>
                    @if ($resParent)
                        <div class="small">Part of {{ $resParent }}</div>
                    @else
                        <div class="small">Not a subsidiary, per the research</div>
                    @endif
                    @if (!empty($res['note']))
                        <div class="small mt-1"><span class="text-muted">Model's note:</span> {{ $res['note'] }}</div>
                    @endif
                    @if (!empty($res['sources']))
                        <ul class="small mb-0 mt-1 ps-3">
                            @foreach ($res['sources'] as $s)
                                <li><a href="{{ $s['uri'] }}" target="_blank" rel="noopener noreferrer nofollow">{{ $s['title'] ?: $s['uri'] }}</a> <i class="bi bi-box-arrow-up-right" aria-hidden="true"></i></li>
                            @endforeach
                        </ul>
                    @endif
                    @if ($resChecked)
                        <div class="db-meta mt-1">Researched {{ $resChecked }}</div>
                    @endif
                @else
                    <div class="small text-muted">No grounded research for this vendor.</div>
                @endif
            </div>
            <div class="col-md-6">
                <div class="db-eyebrow">PASSPort address</div>
                @if ($ppPlace)
                    <div><strong>{{ $ppPlace }}</strong></div>
                    <div class="small text-muted">The address registered with the City; often a branch or remit-to office.</div>
                @else
                    <div class="small text-muted">No PASSPort address.</div>
                @endif
                @if ($csv)
                    <div class="db-eyebrow mt-3">Hand-edit CSV correction</div>
                    <div><strong>{{ $csvPlace }}</strong>, parent country {{ $csv['parent_country'] ?? 'not stated' }}</div>
                    @if (!empty($csv['note']))
                        <div class="small">{{ $csv['note'] }}</div>
                    @endif
                @endif
                @if ($rv)
                    <div class="db-eyebrow mt-3">Decision</div>
                    <div><strong>{{ $rvLabel }}</strong>@if ($rvPlace): {{ $rvPlace }}@endif</div>
                    <div class="small">by {{ $rvBy }}, {{ $rvAt }}</div>
                    @if (!empty($rv['note']))
                        <div class="small">{{ $rv['note'] }}</div>
                    @endif
                    @if (!empty($rv['source_url']))
                        <div class="small"><a href="{{ $rv['source_url'] }}" target="_blank" rel="noopener noreferrer nofollow">Source</a></div>
                    @endif
                @endif
            </div>
        </div>

        <form class="vhq-form" data-key="{{ $key }}" novalidate>
            <fieldset>
                <legend class="db-eyebrow">Decide</legend>
                <div class="d-flex flex-wrap gap-3 mb-2">
                    <label class="form-check">
                        <input class="form-check-input" type="radio" name="decision" value="research"
                               @checked($current === 'research') @disabled(!$canResearch)>
                        <span class="form-check-label">Accept the research</span>
                    </label>
                    <label class="form-check">
                        <input class="form-check-input" type="radio" name="decision" value="passport"
                               @checked($current === 'passport') @disabled(!$canPassport)>
                        <span class="form-check-label">Accept the PASSPort address</span>
                    </label>
                    <label class="form-check">
                        <input class="form-check-input" type="radio" name="decision" value="custom" @checked($isCustom)>
                        <span class="form-check-label">Enter a location</span>
                    </label>
                    <label class="form-check">
                        <input class="form-check-input" type="radio" name="decision" value="undetermined" @checked($current === 'undetermined')>
                        <span class="form-check-label">Can&rsquo;t determine</span>
                    </label>
                </div>
            </fieldset>
            <div class="row g-2 mb-2 vhq-custom" @if (!$isCustom) hidden @endif>
                <div class="col-md-3">
                    <label class="form-label small" for="{{ $fid }}-city">City</label>
                    <input class="form-control form-control-sm" id="{{ $fid }}-city" name="company_city"
                           value="{{ $prefill['company_city'] ?? '' }}" autocomplete="off">
                </div>
                <div class="col-md-3">
                    <label class="form-label small" for="{{ $fid }}-state">State or province</label>
                    <input class="form-control form-control-sm" id="{{ $fid }}-state" name="company_state" list="vhqStates"
                           value="{{ $prefill['company_state'] ?? '' }}" autocomplete="off">
                </div>
                <div class="col-md-3">
                    <label class="form-label small" for="{{ $fid }}-country">Country <span class="db-required">*</span></label>
                    <input class="form-control form-control-sm" id="{{ $fid }}-country" name="company_country" list="vhqCountries"
                           value="{{ $prefill['company_country'] ?? '' }}" autocomplete="off">
                </div>
                <div class="col-md-3">
                    <label class="form-label small" for="{{ $fid }}-parent">Parent&rsquo;s country</label>
                    <input class="form-control form-control-sm" id="{{ $fid }}-parent" name="parent_country" list="vhqCountries"
                           value="{{ $prefill['parent_country'] ?? '' }}" placeholder="same as the company" autocomplete="off">
                </div>
            </div>
            <div class="row g-2 mb-2">
                <div class="col-md-7">
                    <label class="form-label small" for="{{ $fid }}-note">Note <span class="vhq-note-req">(required to enter a location or say you can&rsquo;t determine)</span></label>
                    <input class="form-control form-control-sm" id="{{ $fid }}-note" name="note" maxlength="1000"
                           value="{{ $prefill['note'] ?? '' }}" autocomplete="off">
                </div>
                <div class="col-md-5">
                    <label class="form-label small" for="{{ $fid }}-url">Source URL (optional)</label>
                    <input class="form-control form-control-sm" id="{{ $fid }}-url" name="source_url" type="url"
                           value="{{ $prefill['source_url'] ?? '' }}" placeholder="https://" autocomplete="off">
                </div>
            </div>
            <div class="d-flex align-items-center gap-2">
                <button type="submit" class="db-btn db-btn-primary db-btn-sm">Save decision</button>
                <div class="vhq-result small" aria-live="polite"></div>
            </div>
        </form>
    </div>
</div>
