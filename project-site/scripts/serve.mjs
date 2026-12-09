// The site compiler as a service (container `site-compiler`; PROJECT-SITES-PLAN decision 37).
//
//   GET  /health          -> 200 "ok"
//   POST /compile {files} -> {ok, errors, manifest, fragments, sources, lockText}
//
// Internal only: the compose service publishes no port, and the api is its one
// caller. It holds no state and no credentials: it turns text into text.
import http from 'node:http';
import { compileFiles } from './compile-files.mjs';

const PORT = Number(process.env.PORT || 8095);
const MAX_BYTES = 8 * 1024 * 1024;

function send(res, status, body) {
  const text = typeof body === 'string' ? body : JSON.stringify(body);
  res.writeHead(status, { 'Content-Type': typeof body === 'string' ? 'text/plain' : 'application/json' });
  res.end(text);
}

const server = http.createServer((req, res) => {
  if (req.method === 'GET' && req.url === '/health') return send(res, 200, 'ok');
  if (req.method !== 'POST' || req.url !== '/compile') return send(res, 404, { error: 'not found' });
  let size = 0;
  const chunks = [];
  req.on('data', (c) => {
    size += c.length;
    if (size > MAX_BYTES) { send(res, 413, { error: 'too large' }); req.destroy(); return; }
    chunks.push(c);
  });
  req.on('end', () => {
    if (res.writableEnded) return;
    let body;
    try { body = JSON.parse(Buffer.concat(chunks).toString('utf8')); } catch { return send(res, 400, { error: 'not JSON' }); }
    try {
      const r = compileFiles(body.files);
      send(res, r.ok ? 200 : 422, r);
    } catch (e) {
      console.error(`compile failed: ${e.stack || e}`);
      send(res, 500, { ok: false, errors: [String(e.message || e)] });
    }
  });
});

server.listen(PORT, () => console.log(`site-compiler listening on ${PORT}`));
