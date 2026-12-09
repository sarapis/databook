#!/usr/bin/env node
// Compile (never run) every inline <script> in the HTML files named on the command line, and
// exit non-zero naming each page whose script does not parse. Blade lint compiles the views'
// PHP and php -l cannot see JavaScript, so a page whose inline script is broken renders 200 and
// passes every other check while its tables, filters and charts never start: /projects/categories
// shipped that way for weeks (2026-10-23, a leftover `});` from the column-filter migration).
// Run by scripts/frontend-smoke.sh over every page it probes.
//
//   node scripts/inline-js-check.mjs page1.html page2.html ...
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const SCRIPT = /<script\b([^>]*)>([\s\S]*?)<\/script>/gi;
const JS_TYPES = /^(|text\/javascript|application\/javascript)$/i;
let bad = 0, scripts = 0;
const files = process.argv.slice(2);
for (const file of files) {
  const html = readFileSync(file, 'utf8');
  let m, n = 0;
  while ((m = SCRIPT.exec(html)) !== null) {
    const attrs = m[1];
    if (/\bsrc\s*=/i.test(attrs)) continue;                        // an external file: not ours to parse here
    const type = (attrs.match(/\btype\s*=\s*["']?([^"'\s>]+)/i) || [, ''])[1];
    if (!JS_TYPES.test(type)) continue;                             // JSON-LD, templates, modules
    n++;
    scripts++;
    try {
      new vm.Script(m[2], { filename: `${file}#script${n}` });
    } catch (e) {
      bad++;
      const line = (e.stack || '').split('\n')[0];
      console.error(`${file}: inline script ${n}: ${e.name}: ${e.message}  (${line})`);
    }
  }
}
if (bad) {
  console.error(`::error::${bad} inline script(s) do not parse`);
  process.exit(1);
}
// Say what was checked: a check that reports nothing wrong looks the same as one that never ran.
console.log(`inline scripts OK: ${scripts} scripts on ${files.length} pages`);
if (!files.length || !scripts) {
  console.error('::error::no inline scripts were checked');
  process.exit(2);
}
