{{-- The Civil List's pay class codes (App\Custom\PayClass, the one owner). Contributed, not
     City-published, so it carries the Volunteer mark. --}}
<div class="db-pay-class-legend">
    <p class="small mb-2">
        <x-db.provenance-mark tier="volunteer">
            <p class="mb-1">The City publishes no dictionary for these codes. This legend was contributed as an
                answer on the <a href="{{ \App\Custom\PayClass::sourceHref() }}">Civil Service Reform site</a>.</p>
            <p class="mb-0">It agrees with the data: the codes it calls hourly or daily are the ones whose rates on
                the Civil List are too small to be yearly salaries.</p>
        </x-db.provenance-mark>
        A code not listed here appears on the Civil List as it is, with no meaning given.
    </p>
    <div class="table-responsive">
        <table class="table table-sm db-table small mb-0">
            <thead><tr><th scope="col">Code</th><th scope="col">Time</th><th scope="col">Worker type</th><th scope="col">Rate stated</th></tr></thead>
            <tbody>
                @foreach (\App\Custom\PayClass::LEGEND as $code => $row)
                    <tr><td><code>{{ $code }}</code></td><td>{{ $row[0] }}</td><td>{{ $row[1] }}</td><td>{{ $row[2] }}</td></tr>
                @endforeach
            </tbody>
        </table>
    </div>
</div>
