@if ($test)A test: only you got this. Subscribers get it when you publish.

@endif
An update from {{ $project }}

{{ $title }}

{{ trim(html_entity_decode(strip_tags(preg_replace('#<(br|/p|/li|/h[1-6])>#i', "\n", $postHtml)))) }}

Read on the site: {{ $postUrl }}

You get this because you asked for {{ $project }}'s updates.@if ($stopUrl) Stop these emails: {{ $stopUrl }}@endif


Databook (databook.nyc) is a nonprofit project of the Sarapis Foundation, 134 Spring Street, Suite 302, New York, NY 10012.
