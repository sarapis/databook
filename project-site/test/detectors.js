// The project-site gate: checks over compiled projects that the compiler itself
// does not make. Every detector here is exercised both ways in
// projects.test.js — a structural check that silently matches nothing passes
// forever (the collab-site's rule, kept here).
//
// `manifestIntegrity` and `questionsWrittenAsProse` are copied from the
// collab-site's test/detectors.js (sarapis/comms-strat at bc313be). The rest are
// Databook's own (docs/PROJECT-SITES-PLAN.md).

import fs from 'node:fs';
import path from 'node:path';

/** The manifest must be internally consistent with the config. (collab-site) */
export function manifestIntegrity(manifest) {
  const out = [];
  const audiences = new Set(Object.keys(manifest.audiences || {}));
  const rounds = new Set(Object.keys(manifest.asked_rounds || {}));
  const anchors = new Set();
  for (const d of manifest.docs) for (const h of d.headings) if (h.id) anchors.add(`${d.slug}#${h.id}`);
  const seen = new Set();
  for (const q of manifest.questions) {
    if (!audiences.has(q.audience)) out.push(`Q${q.number}: audience "${q.audience}" is not declared`);
    if (!rounds.has(q.asked)) out.push(`Q${q.number}: asked round "${q.asked}" is not declared`);
    if (q.margin && !anchors.has(`${q.doc}#${q.section}`)) out.push(`Q${q.number}: section anchor ${q.doc}#${q.section} does not exist`);
    if (seen.has(q.number)) out.push(`Q${q.number} is used twice`);
    seen.add(q.number);
    if (q.resolved) {
      const ref = q.resolved.startsWith('#') ? `${q.doc}${q.resolved}` : q.resolved;
      if (!anchors.has(ref)) out.push(`Q${q.number}: resolved against ${q.resolved}, which is not an anchor`);
    }
  }
  return out;
}

/**
 * Open questions written as a bulleted list are never numbered, answered or
 * resolved; only a `:::question` is. (collab-site)
 */
export function questionsWrittenAsProse(sources, manifest) {
  const out = [];
  for (const { slug, text } of sources) {
    const heading = text.match(/^##+\s+.*\b(open questions?|questions for|things to (ask|decide))\b.*$/im);
    if (!heading) continue;
    const after = text.slice(text.indexOf(heading[0]) + heading[0].length);
    const bullets = (after.match(/^\s*[-*]\s+\S/gm) || []).length;
    if (!bullets) continue;
    const declared = (manifest.questions || []).filter((q) => q.doc === slug).length;
    if (!declared) {
      out.push(`${slug}: "${heading[0].trim()}" lists ${bullets} bullet(s) and the document declares no :::question — they will never be numbered, notified, answered or resolved`);
    }
  }
  return out;
}

/**
 * Audiences carry VISIBILITY on Databook (plan, decision 4): exactly `public`
 * and `members`. A third audience would be a question Databook cannot decide
 * who may see, and the safe reading of an unknown visibility is nobody — which
 * would silently hide it.
 */
export const VISIBILITIES = ['members', 'public'];
export function visibilityAudiences(manifest) {
  const declared = Object.keys(manifest.audiences || {}).sort();
  return JSON.stringify(declared) === JSON.stringify(VISIBILITIES)
    ? []
    : [`audiences must be exactly ${VISIBILITIES.join(' and ')}; found: ${declared.join(', ') || 'none'}`];
}

/** Every slug on the project's `sample` list must be a document it has. */
export function sampleDeclared(manifest) {
  const docs = new Set(manifest.docs.map((d) => d.slug));
  const sample = manifest.project?.sample;
  if (sample != null && !Array.isArray(sample)) return ['project.sample must be a list of document slugs'];
  return (sample || []).filter((s) => !docs.has(s)).map((s) => `project.sample names "${s}", which is not a document`);
}

/**
 * ⚠️ A SAMPLE DOCUMENT MAY STATE NO FIGURES (owner, 2026-10-10). Sample content is
 * synthetic, and a number in it reads as a finding however the page is labelled:
 * a dollar amount, a percentage, or a count of contracts, vendors, agencies,
 * days. Front matter (dates) is not prose and is not checked.
 */
const FIGURE = [
  /\$\s?\d/,
  /\d[\d,.]*\s?(%|percent\b|million\b|billion\b|thousand\b)/i,
  /\b\d[\d,]*\s+(contracts?|vendors?|agenc(y|ies)|days|weeks|months|years|licen[cs]es?|products?|reviews?|volunteers?|exams?)\b/i,
];
export function figuresInSample(sources, manifest) {
  const sample = new Set(manifest.project?.sample || []);
  const out = [];
  for (const { slug, text } of sources) {
    if (!sample.has(slug)) continue;
    const body = text.replace(/^---\n[\s\S]*?\n---\n/, '');
    for (const re of FIGURE) {
      const m = body.match(re);
      if (m) out.push(`${slug}: sample content states a figure ("${m[0]}"); a sample document may state none`);
    }
  }
  return out;
}

/**
 * `project-site/` must import nothing from outside itself (plan: "one seam,
 * kept clean"). Allowed: relative imports that stay inside the folder, `node:`
 * built-ins, and the packages its package.json files declare.
 */
export function importsOutside(root) {
  const out = [];
  const declared = new Set();
  for (const pj of [path.join(root, 'package.json'), path.join(root, 'compile/package.json')]) {
    const j = JSON.parse(fs.readFileSync(pj, 'utf8'));
    for (const k of Object.keys({ ...j.dependencies, ...j.devDependencies })) declared.add(k);
  }
  const walk = (dir) => fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.name === 'node_modules' || e.name === 'build' ? [] :
    e.isDirectory() ? walk(path.join(dir, e.name)) : e.name.endsWith('.js') || e.name.endsWith('.mjs') ? [path.join(dir, e.name)] : []);
  for (const file of walk(root)) {
    const src = fs.readFileSync(file, 'utf8');
    for (const m of src.matchAll(/(?:^|\n)\s*import\s[^;]*?from\s+['"]([^'"]+)['"]|import\(\s*['"]([^'"]+)['"]\s*\)/g)) {
      const spec = m[1] || m[2];
      if (spec.startsWith('node:')) continue;
      if (spec.startsWith('.')) {
        const target = path.resolve(path.dirname(file), spec);
        if (!target.startsWith(root + path.sep)) out.push(`${path.relative(root, file)}: imports ${spec}, outside project-site/`);
        continue;
      }
      const pkg = spec.startsWith('@') ? spec.split('/').slice(0, 2).join('/') : spec.split('/')[0];
      if (!declared.has(pkg)) out.push(`${path.relative(root, file)}: imports "${spec}", which no package.json here declares`);
    }
  }
  return out;
}

/**
 * ⚠ EVERY DATE MUST REACH THE MANIFEST AS YYYY-MM-DD. The compiler does
 * `String(data.date).slice(0, 10)`, and js-yaml reads an unquoted `date: 2026-10-10`
 * as a Date, so the manifest said "Fri Oct 09": the wrong DAY, shifted by the
 * build machine's time zone (found 2026-10-11 by ProjectSiteTest). Fixed in the
 * compiler the same day (isoDate, in all three copies: sarapis/comms-strat#1,
 * sarapis/undatacommons-collab#1); this stays as a second guard on what reaches
 * the manifest.
 */
export function malformedDates(manifest) {
  return (manifest.docs || []).filter((d) => d.date != null && !/^\d{4}-\d{2}-\d{2}$/.test(d.date))
    .map((d) => `${d.slug}: date "${d.date}" is not YYYY-MM-DD; quote it in the front matter (date: "2026-10-10")`);
}
