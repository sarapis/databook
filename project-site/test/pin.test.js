// compile/ and conformance/ are taken from sarapis/collab-template at the exact
// version compile.pin.json names (SOURCE.md). This is what stops them drifting
// by accident: every pinned file must match its recorded SHA-256, and no file may
// appear in either directory that the pin did not put there. The only way to
// change them is `node scripts/template-pin.mjs update <tag> --pin=compile.pin.json`;
// CI also checks the pin itself against the template (`verify`).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const PIN = JSON.parse(fs.readFileSync(path.join(ROOT, 'compile.pin.json'), 'utf8'));
// Hashed here rather than through scripts/template-pin.mjs, so an edit to that
// script cannot make this pass.
const hash = (p) => crypto.createHash('sha256').update(fs.readFileSync(p)).digest('hex');

// template path -> path under project-site/, through the pin's map.
function local(file) {
  for (const [from, to] of Object.entries(PIN.map)) {
    if (from.endsWith('/') ? file.startsWith(from) : file === from) return to + file.slice(from.length);
  }
  return null;
}
const walk = (dir) => fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
  e.name === 'node_modules' ? [] : e.isDirectory() ? walk(path.join(dir, e.name)) : [path.join(dir, e.name)]);

test('the pin names an exact version of the template and enough files', () => {
  assert.equal(PIN.source, 'sarapis/collab-template');
  assert.match(PIN.tag, /^v\d+\.\d+\.\d+$/);
  assert.match(PIN.commit, /^[0-9a-f]{40}$/);
  assert.ok(Object.keys(PIN.files).filter((f) => f.startsWith('packages/compile/')).length >= 8, 'too few compiler files: was the pin truncated?');
  for (const [f, h] of Object.entries(PIN.files)) {
    assert.ok(local(f), `${f} is pinned but the map takes no such path`);
    assert.match(h, /^[0-9a-f]{64}$/);
  }
});

test('every pinned file is byte-identical to the template version', () => {
  const bad = [];
  for (const [f, want] of Object.entries(PIN.files)) {
    const p = path.join(ROOT, local(f));
    if (!fs.existsSync(p)) bad.push(`${local(f)}: missing`);
    else if (hash(p) !== want) bad.push(`${local(f)}: differs from ${PIN.source} ${PIN.tag}`);
  }
  assert.deepEqual(bad, [], 'never edit these here: change the template and take a new version');
});

test('no file appears in a pinned directory that the pin did not put there', () => {
  const pinned = new Set(Object.keys(PIN.files).map(local));
  for (const to of Object.values(PIN.map).filter((t) => t.endsWith('/'))) {
    const extra = walk(path.join(ROOT, to)).map((p) => path.relative(ROOT, p).split(path.sep).join('/'))
      .filter((p) => !pinned.has(p));
    assert.deepEqual(extra, [], `files in ${to} that ${PIN.tag} does not have`);
  }
});
