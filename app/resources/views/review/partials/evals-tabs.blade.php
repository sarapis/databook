{{-- The three Ask Databook evals pages (EvalRuns). $active: runs | judge | questions. --}}
<x-db.tabs aria-label="Ask Databook evals" class="mb-3">
    <x-db.tab :href="route('review.evals')" :active="$active === 'runs'" :aria-current="$active === 'runs' ? 'page' : null">Runs</x-db.tab>
    <x-db.tab :href="route('review.evals.judge')" :active="$active === 'judge'" :aria-current="$active === 'judge' ? 'page' : null">Check the judge</x-db.tab>
    <x-db.tab :href="route('review.evals.questions')" :active="$active === 'questions'" :aria-current="$active === 'questions' ? 'page' : null">Test questions</x-db.tab>
</x-db.tabs>
@if (session('evalsInfo'))
    <x-db.alert tone="info">{{ session('evalsInfo') }}</x-db.alert>
@endif
@if (session('evalsNotice'))
    <x-db.alert tone="success">{{ session('evalsNotice') }}</x-db.alert>
@endif
@if (session('evalsError'))
    <x-db.alert tone="danger">{{ session('evalsError') }}</x-db.alert>
@endif
