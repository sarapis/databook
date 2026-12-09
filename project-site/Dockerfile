# The site compiler service (PROJECT-SITES-PLAN decision 37): the vendored compiler
# behind a small HTTP endpoint the api calls when a site is built from its rows.
# Internal only; no port is published (docker-compose.yml `site-compiler`).
FROM node:22.12.0-alpine

WORKDIR /srv
COPY package.json package-lock.json ./
COPY compile/package.json compile/package.json
RUN npm ci --omit=dev --no-audit --no-fund
COPY compile/ compile/
COPY scripts/compile-files.mjs scripts/serve.mjs scripts/

USER node
EXPOSE 8095
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD wget -q -O- http://127.0.0.1:8095/health >/dev/null || exit 1
CMD ["node", "scripts/serve.mjs"]
