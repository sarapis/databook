{{-- The answer or comment form (and its flash), from _comments: the same variables, which the
     including view passes (it recomputes the flags below; the question page includes
     _comments first, then this inside its "Answer this question" button). --}}
@php
    $isQuestion = $kind === 'question';
    $noun = $isQuestion ? 'answer' : 'comment';
    $flashHere = session('site_comment_target') === $kind . ':' . $target;
    $signedIn = config('identity.enabled') && !empty($me);
    $maySendPrivately = $isQuestion && is_array($privateAnswers ?? null) && !empty($privateAnswers['may_send']);
@endphp
    @if($flashHere && session('site_comment_ok'))
        <x-db.alert tone="success" icon="check2-circle">{{ session('site_comment_ok') }}</x-db.alert>
    @elseif($flashHere && session('site_comment_error'))
        <x-db.alert tone="danger" icon="exclamation-triangle">{{ session('site_comment_error') }}</x-db.alert>
    @endif

    @if(!empty($site['preview']))
        {{-- A preview takes no answers: they belong to the live version. --}}
    @elseif($signedIn)
        <form method="post" action="{{ route('project-site.comment', ['project' => $site['slug']]) }}" class="ps-comment-form">
            @csrf
            <input type="hidden" name="target_kind" value="{{ $kind }}">
            <input type="hidden" name="target_id" value="{{ $target }}">
            <input type="hidden" name="return" value="{{ $back }}">
            <label class="form-label ps-muted" for="ps-{{ $kind }}-{{ md5($target) }}">{{ $isQuestion ? 'Your answer' : 'Your comment' }}</label>
            <textarea class="form-control" rows="3" maxlength="2000" required name="body"
                      id="ps-{{ $kind }}-{{ md5($target) }}">{{ $flashHere ? old('body') : '' }}</textarea>
            @if($maySendPrivately)
                <div class="form-check mt-2">
                    <input class="form-check-input" type="checkbox" name="private" value="1" id="ps-private-{{ md5($target) }}">
                    <label class="form-check-label small" for="ps-private-{{ md5($target) }}">Send privately to the project team.
                        Only its managers read it; it is not shown here, and nobody else is told you answered.</label>
                </div>
            @endif
            <div class="d-flex flex-wrap gap-2 align-items-center mt-2">
                <button type="submit" class="btn btn-sm btn-outline-primary">Post {{ $noun }}</button>
                <span class="ps-muted">It shows at once, credited as on <a href="{{ route('identity.account') }}">your account</a>. Reviewers may hide it.</span>
            </div>
        </form>
    @elseif(config('identity.enabled'))
        <p class="ps-muted mb-0"><a href="{{ route('identity.signin', ['return' => $back]) }}">Sign in</a> to {{ $noun }}{{ $isQuestion ? ' this question' : '' }}.</p>
    @endif
