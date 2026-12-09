# Where `compile/` and `conformance/` come from

Both are taken from **[sarapis/collab-template](https://github.com/sarapis/collab-template)**
at the exact version `compile.pin.json` names (tag, commit, and the SHA-256 of
every file), with `scripts/template-pin.mjs`, which comes from the same version.
That repository is the compiler's one home; the two collab-site instances take it
the same way (PROJECT-SITES-PLAN decision 41).

| Here | From the template |
| --- | --- |
| `compile/` | `packages/compile/`: the compiler |
| `conformance/` | `conformance/`: a sample project with its expected manifest, fragments, sections and digest (HOST-CONTRACT.md in the template) |
| `scripts/template-pin.mjs` | `scripts/template-pin.mjs` |

⚠️ **Never edit these here.** `test/pin.test.js` fails if a pinned file differs
by a byte, goes missing, or a new file appears in `compile/` or `conformance/`.
CI's `verify` step checks the pin itself against the template, so editing a file
and its hash together fails too.

To take a new version, after it is tagged in the template:

```bash
cd project-site
node scripts/template-pin.mjs update v1.1.0 --pin=compile.pin.json
npm test && node scripts/template-pin.mjs verify --pin=compile.pin.json
```

then rebuild the `site-compiler` image (`docker compose up -d --build --no-deps
site-compiler`). A version that changes the compiler's output changes
`conformance/expected/` with it, and `api/tests/test_project_site_conformance.py`
shows what moved.
