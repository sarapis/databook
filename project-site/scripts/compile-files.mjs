// Compile a project given as FILES rather than a directory (PROJECT-SITES-PLAN decision 37).
//
// The database is the source of a site's content; the api writes its rows out as the
// same file tree git held (api/modules/sitecontent.py render_files) and sends it here.
// This writes the tree to a temporary directory and runs the vendored compiler on it,
// exactly as scripts/publish.mjs does for a checkout, so a site compiled from the
// database and one compiled from git cannot differ by renderer. compile/ is never
// edited here: it is pinned from sarapis/collab-template (SOURCE.md).
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { compile } from '../compile/src/index.js';

// The only paths a project tree holds. Anything else is refused, never written:
// the paths arrive over the network.
const ALLOWED = /^(site\.config\.yml|README\.md|content\/questions\.lock|content\/([a-z0-9][a-z0-9-]*\/)*[a-z0-9][a-z0-9.-]*\.md)$/;

export function checkFiles(files) {
  if (!files || typeof files !== 'object' || Array.isArray(files)) return ['files must be an object of path -> text'];
  const errors = [];
  for (const [rel, text] of Object.entries(files)) {
    if (!ALLOWED.test(rel) || rel.includes('..')) errors.push(`path not allowed: ${rel}`);
    else if (typeof text !== 'string') errors.push(`not text: ${rel}`);
  }
  if (!files['site.config.yml']) errors.push('site.config.yml is missing');
  return errors;
}

export function compileFiles(files) {
  const bad = checkFiles(files);
  if (bad.length) return { ok: false, errors: bad };
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'site-'));
  try {
    for (const [rel, text] of Object.entries(files)) {
      const p = path.join(root, rel);
      fs.mkdirSync(path.dirname(p), { recursive: true });
      fs.writeFileSync(p, text);
    }
    const r = compile({ root });
    if (!r.ok) return { ok: false, errors: r.errors };
    // The sources a stored version carries, read back the way publish.mjs reads them.
    const sources = {};
    for (const d of r.manifest.docs) {
      const file = d.source === 'README.md' ? path.join(root, 'README.md') : path.join(root, 'content', d.source);
      sources[d.slug] = fs.readFileSync(file, 'utf8');
    }
    return { ok: true, errors: [], manifest: r.manifest, fragments: r.fragments, sources,
             lockText: r.lockText, assigned: r.assigned, retiredNow: r.retiredNow };
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
}
