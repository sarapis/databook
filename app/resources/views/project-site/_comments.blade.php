{{-- Answers on one question, or comments on one document or artifact (phase 2, and decision 22;
     api/modules/sitecomments.py). Included with: site, kind ('question'|'document'|'artifact'),
     target (question slug, document slug or artifact slug, `home` for Home),
     items (the api's published ones), back (this page's path, with its anchor), me, and on
     Questions taskRefs (SiteTasks::refs): each answer's "Led to T5 · Open" line.
     ⚠ A stranger's text, shown at once (decision 16): escaped here, never Markdown or HTML.
     A reviewer hides one after the fact (the site-comments review queue).
     privateAnswers (one question's page only, §9 R2): {answers, may_send} from the api: the answers
     sent privately to the project team (all of them for its managers, the reader's own for them),
     and whether this reader may send one. formButton (one question's page): the form is not here;
     the page puts it behind that button (_comment-form). --}}
@php
    $isQuestion = $kind === 'question';
    $noun = $isQuestion ? 'answer' : 'comment';
    $flashHere = session('site_comment_target') === $kind . ':' . $target;
    $signedIn = config('identity.enabled') && !empty($me);
    $privateItems = $isQuestion && is_array($privateAnswers ?? null) ? ($privateAnswers['answers'] ?? []) : [];
    $maySendPrivately = $isQuestion && is_array($privateAnswers ?? null) && !empty($privateAnswers['may_send']);
@endphp
<div class="ps-comments">
    @foreach($items as $c)
        <div class="ps-comment" id="c{{ (int) $c['id'] }}">
            <p class="ps-comment-body">{{ $c['body'] }}</p>
            <div class="ps-comment-meta">
                <x-db.provenance-mark tier="volunteer" :label="$isQuestion ? 'Answer' : 'Comment'" />
                From {{ $c['credit'] ?? 'a Databook User' }}, {{ \App\Custom\DateText::date($c['date']) }}. Not reviewed.
            </div>
            @if($isQuestion && !empty($taskRefs['answers'][(string) (int) $c['id']]))
                <p class="ps-comment-led small mb-0"><span class="ps-muted">Led to</span>
                    @include('project-site._task-refs', ['refs' => $taskRefs['answers'][(string) (int) $c['id']], 'linked' => $taskRefs['linked']])</p>
            @endif
            {{-- Its outcome once the question is resolved (CONTRIBUTION-LOOP-PLAN §3): cited, or the question resolved. --}}
            @if($isQuestion && !empty($resolution) && collect($resolution['cites'] ?? [])->contains(fn ($x) => ($x['kind'] ?? '') === 'answer' && (int) ($x['ref'] ?? 0) === (int) $c['id']))
                <p class="ps-comment-led small mb-0"><x-db.badge tone="success">Cited in the resolution</x-db.badge></p>
            @elseif($isQuestion && !empty($resolved) && empty($taskRefs['answers'][(string) (int) $c['id']]))
                <p class="ps-comment-led small mb-0 ps-muted">Question resolved</p>
            @endif
        </div>
    @endforeach

    @if($privateItems)
        {{-- Never shown to the public: the api returns these only to the project's managers, and each
             author their own. A task made from one is the managers' alone (sitetasks.hidden_comments). --}}
        <div class="ps-private-answers mt-2" id="private-answers">
            <p class="small mb-1"><x-db.badge tone="info">Sent privately</x-db.badge>
                <span class="ps-muted">Only the project team reads these. They are not shown on this page to anyone else.</span></p>
            @foreach($privateItems as $pc)
                <div class="ps-comment" id="c{{ (int) $pc['id'] }}">
                    <p class="ps-comment-body">{{ $pc['body'] ?? '' }}</p>
                    <div class="ps-comment-meta">
                        <x-db.provenance-mark tier="volunteer" label="Answer" />
                        From {{ $pc['credit'] ?? 'a Databook User' }}, {{ \App\Custom\DateText::date($pc['date']) }}. Sent privately to the project team.
                    </div>
                </div>
            @endforeach
        </div>
    @endif

    @unless(!empty($formButton))
        @include('project-site._comment-form')
    @endunless
</div>
