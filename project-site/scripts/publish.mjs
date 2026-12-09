#!/usr/bin/env node
// Compile one project and store it as a version in Databook (CI; docs/PROJECT-SITES-PLAN.md).
//
//   node scripts/publish.mjs ../projects/digital-services [--publish] [--out=payload.json]
//
// Env: PROJECT_SITE_API (default https://api.databook.nyc), PROJECT_SITE_PUBLISH_KEY,
// GIT_COMMIT (default: GITHUB_SHA, then `git rev-parse HEAD`).
//
// Without --publish the version is stored but not live: that is a preview, which an
// admin can open. Only main publishes. --out writes the payload and sends nothing.
// A compile error, a stale question lock or a refused store exits non-zero: a
// publish that did nothing must never look like one that worked.
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { compile } from '../compile/src/index.js';

const args = process.argv.slice(2);
const root = path.resolve(args.find((a) => !a.startsWith('-')) || '.');
const publish = args.includes('--publish');
const out = args.find((a) => a.startsWith('--out='))?.slice(6);

const r = compile({ root });
for (const e of r.errors) console.error(`error: ${e}`);
if (!r.ok) process.exit(1);
const lockPath = path.join(root, 'content/questions.lock');
if (!fs.existsSync(lockPath) || fs.readFileSync(lockPath, 'utf8') !== r.lockText) {
  console.error('error: content/questions.lock is out of date. Compile and commit it first.');
  process.exit(1);
}

const sources = {};
for (const d of r.manifest.docs) {
  const file = d.source === 'README.md' ? path.join(root, 'README.md') : path.join(root, 'content', d.source);
  sources[d.slug] = fs.readFileSync(file, 'utf8');
}
const commit = process.env.GIT_COMMIT || process.env.GITHUB_SHA
  || execFileSync('git', ['rev-parse', 'HEAD'], { cwd: root, encoding: 'utf8' }).trim();
const payload = { git_commit: commit, manifest: r.manifest, fragments: r.fragments, sources, publish };
const project = r.manifest.project.id;

if (out) {
  fs.writeFileSync(out, JSON.stringify(payload));
  console.log(`wrote ${out}: ${project}, ${r.manifest.counts.documents} documents, ${r.manifest.counts.questions} questions`);
  process.exit(0);
}

const key = process.env.PROJECT_SITE_PUBLISH_KEY;
if (!key) { console.error('error: PROJECT_SITE_PUBLISH_KEY is not set'); process.exit(1); }
const api = (process.env.PROJECT_SITE_API || 'https://api.databook.nyc').replace(/\/$/, '');
const res = await fetch(`${api}/project-sites/${encodeURIComponent(project)}/versions`, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json', 'X-Publish-Key': key, 'User-Agent': 'databook-project-site-publish/1' },
  body: JSON.stringify(payload),
});
const text = await res.text();
if (!res.ok) { console.error(`error: ${res.status} ${text.slice(0, 500)}`); process.exit(1); }
const body = JSON.parse(text);
console.log(`${publish ? 'published' : 'stored (preview)'} ${project}: version ${body.id}, sha256 ${body.sha256}`);
