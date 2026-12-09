{{-- The lists this address is on (docs/PROJECT-UPDATES-PLAN.md §6; App\Identity\Subscriptions),
     each with its own switch, where it came from (their own data), and stop-all. Who
     follows a project is never on their profile. --}}
<div class="db-card mt-4" id="lists">
    <div class="db-card-title">Databook Updates, the newsletter and project updates</div>
    @if (session('emailNotice'))<p class="small text-success mb-1 mt-1">{{ session('emailNotice') }}</p>@endif
    @if ($listsHidden ?? false)
        <p class="text-muted small mb-0"><i class="bi bi-eye-slash" aria-hidden="true"></i> Not shown while you view as someone: the lists an address is on are private to the person.</p>
    @elseif (empty($subscriptions))
        <p class="text-muted small mb-0">You get no Databook newsletter or project updates. A project's site offers "Keep me updated".</p>
    @else
        <ul class="list-unstyled mb-2 mt-1">
            @foreach ($subscriptions as $sub)
                @php
                    $on = !$sub->unsubscribed_at;
                    $from = \App\Identity\Subscriptions::projectOf((string) $sub->source);
                    $fromText = $sub->source === 'account' ? 'as a Databook account holder' : ($sub->source === 'footer' ? 'from the newsletter form' : ($sub->source === 'member' ? 'as a member of the project'
                        : ($from ? 'from ' . \App\Identity\Subscriptions::possessive(\App\Custom\WorkspaceProjects::labels()[$from] ?? $from) . ' site' : (str_starts_with((string) $sub->source, 'import:') ? 'from the old newsletter list' : ''))));
                @endphp
                <li class="d-flex flex-wrap align-items-center justify-content-between gap-2 py-1">
                    <span>{{ \App\Http\Controllers\ProjectUpdates::labelFor($sub->list) }}
                        <span class="text-muted small">· {{ $on ? 'since ' . \App\Custom\DateText::date($sub->subscribed_at) : 'stopped' }}{{ $fromText ? ' · ' . $fromText : '' }}</span></span>
                    <form method="post" action="{{ route('identity.account.email') }}">
                        @csrf<input type="hidden" name="list" value="{{ $sub->list }}"><input type="hidden" name="on" value="{{ $on ? '0' : '1' }}">
                        <button type="submit" class="db-btn db-btn-sm db-btn-outline">{{ $on ? 'Stop' : 'Start again' }}</button>
                    </form>
                </li>
            @endforeach
        </ul>
        <form method="post" action="{{ route('identity.account.email') }}" onsubmit="return confirm('Stop every one of these?');">
            @csrf<input type="hidden" name="all" value="off">
            <button type="submit" class="db-btn db-btn-sm">Stop every one of these</button>
        </form>
    @endif
</div>

