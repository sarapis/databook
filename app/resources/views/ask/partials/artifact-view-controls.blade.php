{{-- The view controls for one saved table (design study 2026-11-21, step B1): no model, no
     cost. A plain form: the controller keeps the rest of the view as it stands, the api checks
     the whole view and writes a new version, and nothing here changes what the table holds.
     Needs: $artifactId, $base (the version shown), $info (AskArtifacts::viewInfo), $tableId
     (a document's table, or null). --}}
@php
    $v = $info['view'];
    $shownCols = $v['columns'] ?? array_map(fn ($c) => $c['key'], $info['columns']);
    $sortNow = isset($v['sort']['key']) ? $v['sort']['key'] . ':' . ($v['sort']['dir'] ?? 'asc') : '';
    $f = $v['filters'][0] ?? null;
    $moreFilters = max(0, count($v['filters'] ?? []) - 1);
    $chartNow = array_key_exists('chart', $v) ? ($v['chart'] === null ? 'none' : $v['chart']['kind'] . ':' . $v['chart']['value']) : 'keep';
    $uid = 'artv-' . substr(md5(($tableId ?? 'main') . $artifactId), 0, 8);
    $ops = ['contains' => 'contains', 'eq' => 'is', 'ne' => 'is not', 'gt' => 'is over', 'gte' => 'is at least', 'lt' => 'is under', 'lte' => 'is at most'];
@endphp
<details class="db-art-controls">
    <summary><i class="bi bi-sliders" aria-hidden="true"></i> Change how this table looks</summary>
    <form method="post" action="{{ route('ask.artifact.view', ['artifact' => $artifactId]) }}" class="db-art-controls-form">
        @csrf
        <input type="hidden" name="base_version" value="{{ $base }}">
        @if ($tableId !== null)<input type="hidden" name="table_id" value="{{ $tableId }}">@endif
        <div class="db-art-field">
            <label for="{{ $uid }}-title">Title</label>
            <input id="{{ $uid }}-title" name="title" type="text" maxlength="200" value="{{ $v['title'] ?? $info['savedTitle'] }}">
        </div>
        <div class="db-art-field">
            <label for="{{ $uid }}-cap">Caption <span class="db-art-hint">(optional)</span></label>
            <input id="{{ $uid }}-cap" name="caption" type="text" maxlength="500" value="{{ $v['caption'] ?? '' }}">
        </div>
        <fieldset class="db-art-field">
            <legend>Columns</legend>
            <div class="db-art-checks">
                @foreach ($info['columns'] as $c)
                    <label><input type="checkbox" name="cols[]" value="{{ $c['key'] }}" @checked(in_array($c['key'], $shownCols, true))> {{ $c['label'] }}</label>
                @endforeach
            </div>
        </fieldset>
        <div class="db-art-row2">
            <div class="db-art-field">
                <label for="{{ $uid }}-sort">Sort</label>
                <select class="form-select" id="{{ $uid }}-sort" name="sort">
                    <option value="" @selected($sortNow === '')>As saved</option>
                    @foreach ($info['columns'] as $c)
                        @php [$up, $down] = match ($c['format']) { 'money', 'number' => ['lowest first', 'highest first'],
                            'date' => ['earliest first', 'latest first'], default => ['A to Z', 'Z to A'] }; @endphp
                        <option value="{{ $c['key'] }}:desc" @selected($sortNow === $c['key'] . ':desc')>{{ $c['label'] }}, {{ $down }}</option>
                        <option value="{{ $c['key'] }}:asc" @selected($sortNow === $c['key'] . ':asc')>{{ $c['label'] }}, {{ $up }}</option>
                    @endforeach
                </select>
            </div>
            <div class="db-art-field">
                <label for="{{ $uid }}-limit">Rows</label>
                <select class="form-select" id="{{ $uid }}-limit" name="limit">
                    <option value="" @selected(empty($v['limit']))>All {{ $info['rowsSaved'] }}</option>
                    @foreach ([5, 10, 20] as $n)
                        @if ($n < $info['rowsSaved'])<option value="{{ $n }}" @selected(($v['limit'] ?? null) === $n)>First {{ $n }}</option>@endif
                    @endforeach
                    @if (!empty($v['limit']) && !in_array($v['limit'], [5, 10, 20], true))
                        <option value="{{ $v['limit'] }}" selected>First {{ $v['limit'] }}</option>
                    @endif
                </select>
            </div>
            <div class="db-art-field">
                <label for="{{ $uid }}-chart">Chart</label>
                <select class="form-select" id="{{ $uid }}-chart" name="chart">
                    @if ($info['savedChart'])<option value="keep" @selected($chartNow === 'keep')>As saved</option>@endif
                    <option value="none" @selected($chartNow === 'none' || (!$info['savedChart'] && $chartNow === 'keep'))>No chart</option>
                    @foreach ($info['numeric'] as $c)
                        <option value="bar:{{ $c['key'] }}" @selected($chartNow === 'bar:' . $c['key'])>Bars of {{ $c['label'] }}</option>
                        <option value="column:{{ $c['key'] }}" @selected($chartNow === 'column:' . $c['key'])>Columns of {{ $c['label'] }}</option>
                    @endforeach
                </select>
            </div>
        </div>
        <fieldset class="db-art-field">
            <legend>Only rows where</legend>
            <div class="db-art-filter">
                <select class="form-select" name="filter_key" aria-label="Column">
                    <option value="">(every row)</option>
                    @foreach ($info['columns'] as $c)
                        <option value="{{ $c['key'] }}" @selected(($f['key'] ?? '') === $c['key'])>{{ $c['label'] }}</option>
                    @endforeach
                </select>
                <select class="form-select" name="filter_op" aria-label="Test">
                    @foreach ($ops as $op => $word)
                        <option value="{{ $op }}" @selected(($f['op'] ?? 'contains') === $op)>{{ $word }}</option>
                    @endforeach
                </select>
                <input name="filter_value" type="text" maxlength="200" aria-label="Value" value="{{ $f['value'] ?? '' }}">
            </div>
            @if ($moreFilters)
                <p class="db-art-hint">And {{ $moreFilters }} more {{ $moreFilters === 1 ? 'filter' : 'filters' }} set earlier, kept as they are.</p>
            @endif
        </fieldset>
        <p class="db-art-hint">Each change is a new version; the saved data never changes. Undo with the version menu.</p>
        <button type="submit" class="db-btn db-btn-primary db-btn-sm">Apply</button>
    </form>
</details>
