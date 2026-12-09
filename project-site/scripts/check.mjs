// Compile each project tree in memory and check its question lock; write NOTHING.
//
//   node scripts/check.mjs ../projects/a ../projects/b
//
// For the nightly export (.github/workflows/site-content-export.yml), which runs it on
// the tree it is about to commit: the vendored CLI (compile/src/cli.js) always writes
// its build output INSIDE the project folder, which would be committed with it.
// Exits 1 on a compile error or a lock the compiler would change.
import fs from 'node:fs';
import path from 'node:path';
import { compile } from '../compile/src/index.js';

let failed = false;
for (const arg of process.argv.slice(2)) {
  const root = path.resolve(arg);
  const r = compile({ root });
  const lockPath = path.join(root, 'content/questions.lock');
  const lock = fs.existsSync(lockPath) ? fs.readFileSync(lockPath, 'utf8') : null;
  if (!r.ok) {
    failed = true;
    for (const e of r.errors) console.error(`${path.basename(root)}: error: ${e}`);
  } else if (lock !== r.lockText) {
    failed = true;
    console.error(`${path.basename(root)}: questions.lock would change (assigned ${JSON.stringify(r.assigned)}, retired ${JSON.stringify(r.retiredNow)})`);
  } else {
    console.log(`${path.basename(root)}: compiles; ${r.manifest.counts.documents} documents, ${r.manifest.counts.questions} questions`);
  }
}
process.exit(failed ? 1 : 0);
