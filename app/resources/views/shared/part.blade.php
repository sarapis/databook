{{-- One table on a shared page: its caption, the table drawn from data, what a filter hides,
     and how fresh the data is. Needs: $part (App\Custom\SharedPage::fromApi). --}}
<div class="db-art-shown">
    @if ($part['caption'])
        <p class="db-art-caption">{{ $part['caption'] }}</p>
    @endif
    <x-db.artifact :table="$part['table']" class="db-art-table" />
    @if ($part['filtered'])
        <p class="db-art-hint">Filtered: {{ $part['rows_matching'] }} of the {{ $part['rows_saved'] }} saved {{ $part['rows_saved'] === 1 ? 'row match' : 'rows match' }}.</p>
    @endif
    @if ($part['words_edited'] ?? false)
        <p class="db-art-hint">Its title, caption or column names were written in Ask Databook; the figures are the City's data.</p>
    @endif
    @if ($part['as_of'])
        <p class="db-art-asof">Databook data as of {{ \App\Custom\DateText::date($part['as_of']) }}.</p>
    @endif
</div>
