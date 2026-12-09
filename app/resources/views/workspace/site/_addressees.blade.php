{{-- Settings › Questions (docs/MANAGE-SITE-REDESIGN-PLAN.md; was the foot of the Questions tab).
     Decision 45: addressing, apart from visibility. The names are public (they label the
     questions); the email addresses stay here and decide whose "waiting on you" a question is in. --}}
@php
    $addressees = collect($c['config']['addressees'] ?? []);
    $people = $c['addressee_people'] ?? [];
@endphp
<p class="ps-muted">A group (such as a partner's team) or one person. A question waiting on one shows in their
    "waiting on you" once they sign in with an address listed here. Names show on the site; addresses never do.</p>
<form method="post" action="{{ route('my.project.site.addressees', ['project' => $project]) }}">
    @csrf
    @php $rowsA = $addressees->map(fn ($a, $k) => ['key' => $k] + $a)->values()->push(['key' => '', 'name' => '', 'describes' => '']); @endphp
    @foreach ($rowsA as $i => $a)
        <div class="row g-2 mb-3 align-items-start">
            <div class="col-md-2">
                <label class="form-label small" for="ad-{{ $i }}-key">Key</label>
                <input id="ad-{{ $i }}-key" name="addressees[{{ $i }}][key]" class="form-control font-monospace" value="{{ $a['key'] }}" pattern="[a-z0-9][a-z0-9\-]{0,62}"@if($a['key'] !== '') readonly @endif>
            </div>
            <div class="col-md-3">
                <label class="form-label small" for="ad-{{ $i }}-name">Name</label>
                <input id="ad-{{ $i }}-name" name="addressees[{{ $i }}][name]" class="form-control" value="{{ $a['name'] ?? '' }}">
                <input name="addressees[{{ $i }}][describes]" class="form-control form-control-sm mt-1" placeholder="What it means (optional)" aria-label="What {{ $a['name'] ?: 'it' }} means" value="{{ $a['describes'] ?? '' }}">
            </div>
            <div class="col-md-6">
                <label class="form-label small" for="ad-{{ $i }}-people">Email addresses</label>
                <textarea id="ad-{{ $i }}-people" name="addressees[{{ $i }}][people]" rows="2" class="form-control font-monospace small">{{ implode("\n", $people[$a['key']] ?? []) }}</textarea>
                @if ($a['key'] !== '' && !empty($people[$a['key']]))
                    @php $st = collect($people[$a['key']])->map(fn ($e) => $inviteStatus[$e] ?? '')->countBy(); @endphp
                    <div class="form-text">
                        {{ collect(['joined' => 'joined', 'opened' => 'opened the invitation', 'invited' => 'invited', '' => 'not invited'])->filter(fn ($l, $s) => ($st[$s] ?? 0) > 0)->map(fn ($l, $s) => $st[$s] . ' ' . $l)->join(' · ') }}
                        · {{ $waitingCount[$a['key']] ?? 0 }} open public {{ \Illuminate\Support\Str::plural('question', $waitingCount[$a['key']] ?? 0) }} waiting
                    </div>
                @endif
            </div>
            <div class="col-md-1 pt-4">
                @if ($a['key'] !== '')
                    <div class="form-check"><input class="form-check-input" type="checkbox" name="addressees[{{ $i }}][remove]" value="1" id="ad-{{ $i }}-rm"><label class="form-check-label small" for="ad-{{ $i }}-rm">Remove</label></div>
                @endif
            </div>
        </div>
    @endforeach
    <button type="submit" class="db-btn db-btn-primary">Save</button>
</form>
