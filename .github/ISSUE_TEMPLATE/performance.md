---
name: Performance — slow page or endpoint
about: Log a slow page or api endpoint for the performance session to triage, measure and fix
title: "perf: <page or endpoint> takes <N>s <cold|warm>"
labels: performance
---

<!-- Log it; don't fix it in passing (CLAUDE.md, "Working here"). Every field below is required.
     An issue without a measured time and the command that measured it gets closed as unreproducible. -->

## Where
<!-- Full URL, e.g. https://databook.nyc/o/170010068-administration-for-childrens-services/workforce
     or the api path, e.g. /oce/licenses?org=... . Name the api calls behind the page if you know them. -->
- URL:

## Measured
<!-- Measure at the ORIGIN, past nginx, not through Cloudflare:
       page: docker compose exec -T app curl -s -o /dev/null -w '%{http_code} %{time_total}\n' -H Host:databook.nyc http://nginx/<path> </dev/null
       api:  docker compose exec -T api curl -s -o /dev/null -w '%{http_code} %{time_total}\n' http://localhost:8000/<path> </dev/null
     If you only have an edge timing (through databook.nyc), say so: Cloudflare adds its own stalls. -->
- Origin or edge:
- Cold (first load after `cache:clear` / an api restart / TTL expiry) — times and number of runs:
- Warm (repeat loads) — times and number of runs:
- Time since the last api restart (`docker compose ps api` / the warm-up log lines; under ~2 min does not count):
- Exact command(s) used:

## What else was running
<!-- Paste `scripts/deploy-lock.sh status` (it lists compose-run batch jobs), and name any job you know was
     running: typed-sign (nightly, a full CPU), oce-refresh, passport-fetch, a deploy, an ingest. Load average helps. -->
```
scripts/deploy-lock.sh status
```

## Found by
<!-- The session (name + id) or person, and what they were doing when they hit it. -->

## Suspected cause (optional)
