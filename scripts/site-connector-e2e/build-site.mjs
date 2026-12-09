// Compile the conformance sample (project-site/conformance/sample) into the body
// POST /project-sites/{p}/versions takes: {git_commit, manifest, fragments, sources, publish}.
import fs from 'node:fs';
import path from 'node:path';
import { compile } from '../../project-site/compile/src/index.js';
import { sourcesOf } from '../../project-site/conformance/digest.mjs';

const root = path.resolve(path.dirname(new URL(import.meta.url).pathname), '../../project-site/conformance/sample');
const r = compile({ root });
if (!r.ok) { console.error(r.errors.join('\n')); process.exit(1); }
fs.writeFileSync(process.argv[2], JSON.stringify({
  git_commit: 'e2e0000', manifest: r.manifest, fragments: r.fragments, sources: sourcesOf(root, r.manifest), publish: true,
}));
