{{-- The admin's takedown on a shared artifact (SharedArtifactsAdmin::show). Needs: $id, $down, $reason. --}}
<div class="db-shared-admin">
    @if ($down)
        <p><strong>Taken down.</strong> {{ $reason }}</p>
    @else
        {{-- U13: the gentler tool first. Neither reaches copies people made or a project site's own copy. --}}
        <form method="post" action="{{ route('admin.shared-artifacts.stop', ['id' => $id]) }}" class="db-shared-report-form"
              data-confirm="Stop its link? The link and any embeds stop at once. Its owner keeps it and may share it again."
>
            @csrf
            <button type="submit" class="db-btn db-btn-sm db-btn-outline">Stop the link</button>
            <span class="db-shared-note">Reversible: its owner keeps it and may share it again.</span>
        </form>
        <form method="post" action="{{ route('admin.shared-artifacts.takedown', ['id' => $id]) }}" class="db-shared-report-form"
              data-confirm="Take it down for good? Its link and embeds stop, and its owner can no longer open, change or share it (only delete it). This cannot be undone."
>
            @csrf
            <label for="tdReason">Take it down: its link stops, and its owner can no longer open, change or share it; they are shown your reason and may delete it. Copies people already made and pages a project site placed are not affected. Why?</label>
            <textarea id="tdReason" name="reason" rows="2" maxlength="500" required></textarea>
            <button type="submit" class="db-btn db-btn-sm db-btn-outline">Take down</button>
        </form>
        @if (session('takedownError'))<p class="db-shared-note is-error" role="alert">{{ session('takedownError') }}</p>@endif
    @endif
    <p><a href="{{ route('admin.shared-artifacts') }}">All shared artifacts</a></p>
</div>
<script src="{{ asset('js/db-confirm.js') }}?v={{ filemtime(public_path('js/db-confirm.js')) }}" defer></script>
