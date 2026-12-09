#!/usr/bin/env bash
# End-to-end check of a project site's connector (decision 47): a throwaway Postgres 17,
# the api's real routers (server.py, in the databook-api image, this checkout's api/
# mounted), and the official MCP client signing in by OAuth (client.py, databook-mcp
# image). Nothing touches the local stack or prod. Needs both images and node.
#   scripts/site-connector-e2e/run.sh
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"; repo="$(cd "$here/../.." && pwd)"
net="connector-e2e-$$"; tmp="$(mktemp -d)"
cleanup() { docker rm -f "$net-db" "$net-server" >/dev/null 2>&1 || true; docker network rm "$net" >/dev/null 2>&1 || true; rm -rf "$tmp"; }
trap cleanup EXIT
node "$here/build-site.mjs" "$tmp/version.json"
docker network create "$net" >/dev/null
docker run -d --name "$net-db" --network "$net" --network-alias db -e POSTGRES_PASSWORD=e2e -e POSTGRES_DB=databook postgres:17 >/dev/null
for i in $(seq 1 60); do docker exec "$net-db" pg_isready -U postgres >/dev/null 2>&1 && break; sleep 1; done
sleep 2
docker exec "$net-db" psql -q -U postgres -c "CREATE DATABASE accounts" >/dev/null
docker exec "$net-db" psql -q -U postgres -d accounts -c "CREATE TABLE person (id bigint PRIMARY KEY, email text, display_name text, disabled_at timestamptz); CREATE TABLE grants (id serial, person_id bigint, role text, scope text, revoked_at timestamptz, expires_at timestamptz); INSERT INTO person VALUES (7, 'ana@un.test', 'Ana Answerer', NULL);" >/dev/null
docker run -d --name "$net-server" --network "$net" --network-alias server -v "$repo/api:/app:ro" -v "$here:/e2e:ro" -w /app \
  -e POSTGRES_HOST=db -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=e2e -e POSTGRES_DB=databook \
  -e PROJECT_SITE_PUBLISH_KEY=e2e-publish -e SITE_PUBLIC_BASE=http://server:8000 \
  --entrypoint sh databook-api -c "cp /e2e/server.py /tmp/ && cd /tmp && exec uvicorn server:app --host 0.0.0.0 --port 8000" >/dev/null
for i in $(seq 1 30); do docker exec "$net-server" python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/.well-known/oauth-authorization-server')" >/dev/null 2>&1 && break; sleep 1; done
docker cp "$tmp/version.json" "$net-server:/tmp/version.json"
docker exec "$net-server" python -c "
import json, urllib.request
r = urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8000/project-sites/conformance/versions', data=open('/tmp/version.json','rb').read(),
    headers={'Content-Type': 'application/json', 'X-Publish-Key': 'e2e-publish'}))
print('published version', json.load(r)['id'])
# A second live project, so a token's one-project rule is tested against a site that exists.
body = json.load(open('/tmp/version.json'))
body['manifest'] = json.loads(json.dumps(body['manifest']).replace('\"conformance:', '\"other:'))
body['manifest']['project']['id'] = 'other'
body['fragments'] = {k: v.replace('conformance:', 'other:') for k, v in body['fragments'].items()}
r = urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8000/project-sites/other/versions', data=json.dumps(body).encode(),
    headers={'Content-Type': 'application/json', 'X-Publish-Key': 'e2e-publish'}))
print('published other', json.load(r)['id'])"
# The addressee "reviewers" is the person, so Q1 waits on them.
docker exec "$net-db" psql -q -U postgres -d databook -c "INSERT INTO project_site_content (project, config) VALUES ('conformance', '{}') ON CONFLICT DO NOTHING;" >/dev/null
docker exec "$net-server" python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/project-sites/conformance')" >/dev/null
docker exec "$net-db" psql -q -U postgres -d databook -c "INSERT INTO project_site_addressee_person (project, addressee, email) VALUES ('conformance', 'reviewers', 'ana@un.test');" >/dev/null
docker run --rm --network "$net" -v "$here:/e2e:ro" --entrypoint python databook-mcp /e2e/client.py
status=$?
docker exec "$net-db" psql -U postgres -d databook -tAc "SELECT 'stored: ' || count(*) || ' answer(s), person ' || max(person_id) || ', target ' || max(target_id) FROM project_site_comment"
exit $status
