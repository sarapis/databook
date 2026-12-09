@if ($project)
Someone asked to get email updates about {{ $project }}, a project on Databook, at this address.

Confirm and keep me updated: {{ $link }}

Confirming also signs you in to Databook, and makes your account if you don't have one yet. You'll also get Databook's occasional newsletter; you can stop either one at any time.
@else
Someone asked to get Databook's occasional newsletter at this address.

Confirm the newsletter: {{ $link }}
@endif

If this was not you, ignore this email: nothing more will be sent. The link works for 7 days.

Databook (databook.nyc) is a nonprofit project of the Sarapis Foundation, 134 Spring Street, Suite 302, New York, NY 10012.
