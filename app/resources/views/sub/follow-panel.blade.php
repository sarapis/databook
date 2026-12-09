{{-- Kept for the pages that include it (a contract, a solicitations search): it is the one Follow
     component (<x-db.follow>, docs/FOLLOWING-EXPANSION-PLAN.md §3 G4). $fpKind: a kind in the kinds
     file. $fpTarget: what is followed ('' for a search). $fpParams: hidden fields (a search's q,
     method, industry). $fpTitle and $fpLead: the button title and lead, else the kinds file's.
     $fpFeed: an Atom feed URL, or null. --}}
<x-db.follow :kind="$fpKind" :target="(string) ($fpTarget ?? '')" :params="$fpParams ?? []" :feed="$fpFeed ?? null"
	:title="$fpTitle ?? null" :lead="$fpLead ?? null" source="page" class="db-follow-inline" />
