{{-- /admin/people › Invite people (owner, 2026-10-16; App\Identity\Invitations). The form
     emails each address a link to create an account, with the admin's message; the list
     shows every invitation, newest first, and whether that address has joined. An
     invitation may carry a role (never admin), granted at the person's first sign-in.
     An @include renders in its own scope: pass invitations, inviteMax, inviteMessageMax,
     inviteRoles, roleLabels, scopeOptions. --}}
@php
    $statusTone = ['joined' => 'success', 'opened' => 'info', 'sent' => 'neutral', 'not sent' => 'danger', 'withdrawn' => 'neutral'];
    $openCount = count(array_filter($invitations, fn ($i) => in_array($i->status, ['sent', 'opened', 'not sent'], true)));
    $joinedCount = count(array_filter($invitations, fn ($i) => $i->status === 'joined'));
    $summary = number_format(count($invitations)) . ' ' . \Illuminate\Support\Str::plural('invitation', count($invitations)) . ' · ' . number_format($joinedCount) . ' joined · ' . number_format($openCount) . ' waiting';
@endphp
<section class="db-card mb-4" id="invite" aria-label="Invite people" style="padding: var(--db-space-3);">
    <p class="small text-muted mb-3">
        Each address gets an email from Databook with your message and a link to create an account; replies
        come to you. Choose a role to grant it automatically the first time they sign in; with no role,
        approve them below once they have signed up. Admin is never given by invitation.
    </p>
    <form method="post" action="{{ route('admin.people.invite') }}">
        @csrf
        <div class="mb-2">
            <label class="form-label small fw-semibold" for="invite-emails">Email addresses</label>
            <textarea class="form-control" id="invite-emails" name="emails" rows="2" required
                placeholder="ana@example.org, ben@example.org">{{ old('emails') }}</textarea>
            <div class="form-text">Separate with commas, spaces or new lines; at most {{ $inviteMax }} at a time.</div>
        </div>
        <div class="mb-2">
            <label class="form-label small fw-semibold" for="invite-message">Message <span class="text-muted fw-normal">(optional)</span></label>
            <textarea class="form-control" id="invite-message" name="message" rows="3" maxlength="{{ $inviteMessageMax }}"
                placeholder="Why you are inviting them, in a sentence or two.">{{ old('message') }}</textarea>
        </div>
        <div class="d-flex flex-wrap gap-2 mb-3">
            <div>
                <label class="form-label small fw-semibold" for="invite-role">Role when they first sign in</label>
                <select class="form-select form-select-sm" id="invite-role" name="invite_role" style="width: auto;">
                    <option value="">None: approve them myself</option>
                    @foreach ($inviteRoles as $r)
                        <option value="{{ $r }}" @selected(old('invite_role') === $r)>{{ $roleLabels[$r] ?? $r }}</option>
                    @endforeach
                </select>
            </div>
            <div>
                <label class="form-label small fw-semibold" for="invite-scope">Limited to</label>
                <select class="form-select form-select-sm" id="invite-scope" name="invite_scope" style="width: auto;">
                    <option value="">Everywhere (no limit)</option>
                    <optgroup label="A project: every task in it">
                        @foreach ($scopeOptions['projects'] as $sv => $sl)
                            <option value="{{ $sv }}" @selected(old('invite_scope') === $sv)>Project: {{ $sl }}</option>
                        @endforeach
                    </optgroup>
                    @if ($scopeOptions['queues'] !== null)
                        <optgroup label="One queue (reviewer)">
                            @foreach ($scopeOptions['queues'] as $sv => $sl)
                                <option value="{{ $sv }}" @selected(old('invite_scope') === $sv)>Queue: {{ $sl }}</option>
                            @endforeach
                        </optgroup>
                    @endif
                </select>
            </div>
        </div>
        <button type="submit" class="db-btn db-btn-primary"><i class="bi bi-envelope me-1" aria-hidden="true"></i>Send invitations</button>
    </form>

    @if ($invitations)
        <details class="mt-3" open>
            <summary class="small fw-semibold">Invitations: {{ $summary }}</summary>
            <div class="db-table-wrap mt-2">
                <table class="db-table">
                    <thead><tr><th>Email</th><th>Status</th><th>Role on joining</th><th>Invited</th><th>Message</th><th></th></tr></thead>
                    <tbody>
                    @foreach ($invitations as $i)
                        @php
                            $when = \App\Custom\DateText::date($i->created_at);
                            $by = $i->invited_by_name ? ' by ' . $i->invited_by_name : '';
                            $open = in_array($i->status, ['sent', 'opened', 'not sent'], true);
                        @endphp
                        <tr>
                            <td>{{ $i->email }}</td>
                            <td><x-db.badge :tone="$statusTone[$i->status] ?? 'neutral'">{{ $i->status }}</x-db.badge>
                                @if ($i->status === 'not sent' && $i->send_error)<div class="small text-muted" style="max-width: 32ch;">{{ \Illuminate\Support\Str::limit($i->send_error, 120) }}</div>@endif
                            </td>
                            <td class="small">
                                @if ($i->role)
                                    {{ $roleLabels[$i->role] ?? $i->role }}@if ($i->scope)<span class="text-muted">, {{ \App\Identity\GrantScopes::describe($i->scope) }}</span>@endif
                                    @if ($i->applied_at)<div class="text-success">granted</div>
                                    @elseif ($i->grant_error)<div class="text-danger" style="max-width: 28ch;">not granted: {{ \Illuminate\Support\Str::limit($i->grant_error, 100) }}</div>
                                    @endif
                                @else
                                    <span class="text-muted">none</span>
                                @endif
                            </td>
                            <td class="small">{{ $when }}{{ $by }}</td>
                            <td class="small text-muted">{{ \Illuminate\Support\Str::limit((string) $i->message, 80) }}</td>
                            <td class="text-nowrap">
                                @if ($open)
                                    <form method="post" action="{{ route('admin.people.invite.resend', ['id' => $i->id]) }}" class="d-inline">
                                        @csrf <button type="submit" class="db-btn db-btn-sm">Resend</button>
                                    </form>
                                    <form method="post" action="{{ route('admin.people.invite.revoke', ['id' => $i->id]) }}" class="d-inline"
                                        onsubmit="return confirm('Withdraw this invitation? Its link will stop working.');">
                                        @csrf <button type="submit" class="db-btn db-btn-sm db-btn-ghost">Withdraw</button>
                                    </form>
                                @endif
                            </td>
                        </tr>
                    @endforeach
                    </tbody>
                </table>
            </div>
        </details>
    @endif
</section>
