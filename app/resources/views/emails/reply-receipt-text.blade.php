{{-- App\Mail\ReplyReceiptMail, plain text only (a receipt; ⚠ never HTML-escaped: values print with {!! !!}). --}}
@if ($kind === 'posted')
Your answer to Q{!! $number !!}@if ($site) on {!! $site !!}@endif is up. As we posted it:

{!! $answer !!}

See it: {!! $questionUrl !!}
Whether it shows your name or "a Databook User" is set on your account (sign in with this email address): {!! $accountUrl !!}
Take it down (no sign-in needed): {!! $takedownUrl !!}

Reply to this email to add to your answer.
@elseif ($kind === 'held')
Thanks. A project manager will read your answer before it goes up. You'll hear from us either way; you don't need to do anything more.
@elseif ($kind === 'forwarded')
Thanks. Because this came from an address we didn't send the question to, a project manager will read it before it goes up. You'll hear from us either way.
@elseif ($kind === 'empty')
We couldn't find an answer in your reply: once we left out the quoted email and your signature, nothing was left. Write your answer at the top of a reply and send it again.
@elseif ($kind === 'expired')
Thanks for replying. We take replies for 30 days after we send a question, so this one wasn't posted. You can still answer on the question's page: {!! $questionUrl !!}
@elseif ($kind === 'not_public')
This question is no longer open to the public, so your reply wasn't posted. Thanks for writing.
@elseif ($kind === 'declined')
The project team read your answer and decided not to post it. Thanks for writing.
@endif

--
Databook is a nonprofit project of Sarapis (sarapis.org) and is not affiliated with NYC government.
