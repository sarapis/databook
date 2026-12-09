{{-- "Follow this title" in the title header (owner, 2026-10-27). Since 2026-12-01 the one Follow
     component (<x-db.follow>, docs/FOLLOWING-EXPANSION-PLAN.md §3 G4): signed in one click, signed
     out an email + Turnstile + one confirmation; "Following ✓" for a title already followed. Its
     modal (#followModal) is opened by the Exams and Candidates prompts too (sub/title-follow-prompt).
     $followCode: the title code as the URL names it. --}}
@php $followTarget = str_pad(strtoupper(preg_replace('/[^0-9A-Za-z]/', '', (string) $followCode)), 5, '0', STR_PAD_LEFT); @endphp
<x-db.follow kind="title" :target="$followTarget" class="db-title-follow mt-2 d-flex flex-wrap gap-2"
	:feed="route('feed.title', ['code' => $followCode])" />
