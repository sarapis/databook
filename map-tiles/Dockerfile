# The /map's tile builder (api/modules/maptiles.py; scripts/map-tiles-refresh.sh).
# Never started by `up` (compose profile "jobs"). It fetches nothing from the City: the api
# image stages the City's GeoJSON (api/build_map_tiles.py); this tiles it with tippecanoe,
# cuts the basemap with go-pmtiles and fetches the basemap's fonts and sprites.
#
#   docker compose build map-tiles
#   docker compose run --rm --no-deps map-tiles            # dry run
#   docker compose run --rm --no-deps map-tiles --apply
FROM debian:trixie-slim

# tippecanoe from Debian (2.53: writes .pmtiles itself).
RUN apt-get update \
 && apt-get install -y --no-install-recommends tippecanoe curl ca-certificates jq tar \
 && rm -rf /var/lib/apt/lists/*

# go-pmtiles, a pinned release, checked against the release's own published sha256.
ARG PMTILES_VERSION=1.31.2
ARG PMTILES_SHA256_AMD64=3ed7dbf4ec2e6dfe5e25b6f70d1ffc932729f93c86db353bf514dd71010a312f
ARG PMTILES_SHA256_ARM64=f8bd47e7ea866863489cad588fbaf2f31f42e5821f7a03f009b3769f05801cb1
RUN set -eu; arch="$(dpkg --print-architecture)"; \
    case "$arch" in \
      amd64) f=Linux_x86_64; sum="$PMTILES_SHA256_AMD64";; \
      arm64) f=Linux_arm64;  sum="$PMTILES_SHA256_ARM64";; \
      *) echo "unsupported arch $arch" >&2; exit 1;; \
    esac; \
    curl -fsSL -o /tmp/pmtiles.tgz "https://github.com/protomaps/go-pmtiles/releases/download/v${PMTILES_VERSION}/go-pmtiles_${PMTILES_VERSION}_${f}.tar.gz"; \
    echo "$sum  /tmp/pmtiles.tgz" | sha256sum -c -; \
    tar -xzf /tmp/pmtiles.tgz -C /usr/local/bin pmtiles; rm /tmp/pmtiles.tgz; pmtiles version

COPY build.sh /usr/local/bin/map-tiles-build
RUN chmod +x /usr/local/bin/map-tiles-build
ENTRYPOINT ["map-tiles-build"]
