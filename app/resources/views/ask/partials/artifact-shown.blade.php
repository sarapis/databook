{{-- One saved table as its view shows it (step B1): the caption, the table drawn from data,
     what a filter hides, and, on the newest version only, the controls.
     Needs: $artifact, $old, $head, $shown (the table to draw), $info (AskArtifacts::viewInfo), $tableId. --}}
<div class="db-art-shown">
    @if (!empty($info['caption']))
        <p class="db-art-caption">{{ $info['caption'] }}</p>
    @endif
    <x-db.artifact :table="$shown" class="db-art-table" />
    @if (!empty($info['view']['filters']))
        <p class="db-art-hint">Filtered: {{ $info['rowsMatching'] }} of the {{ $info['rowsSaved'] }} saved {{ $info['rowsSaved'] === 1 ? 'row match' : 'rows match' }}.</p>
    @endif
    @unless ($old)
        @include('ask.partials.artifact-view-controls', ['artifactId' => $artifact['id'], 'base' => $head, 'info' => $info, 'tableId' => $tableId])
    @endunless
</div>
