#!/usr/bin/env bash
# Build the /map's tiles from the staged GeoJSON (step 2 of 2; api/modules/maptiles.py).
#
#   map-tiles-build            # dry run: says what it would build, writes nothing
#   map-tiles-build --apply
#
# Reads  <dir>/.stage/{buildings,lots}.geojsonl   (api/build_map_tiles.py --apply)
#        <dir>/.stage/boundary-<code>.geojsonl + .json (optional: Databook's 16 boundary files, their boxes)
# Writes <dir>/buildings-<stamp>.pmtiles, lots-<stamp>.pmtiles, basemap-<stamp>.pmtiles,
#        boundary-<code>-<stamp>.pmtiles + .json per set (its shapes; each shape's box, for ?focus=),
#        <dir>/assets-<sha>/ (the basemap's fonts and sprites, a pinned commit),
#        then swaps <dir>/current.json, the ONE file the page reads to find them.
#
# ⚠ Every file but current.json carries its stamp, so nginx serves it as immutable;
#   current.json is swapped LAST (write .next, then mv), so a reader never sees a set
#   that is half built, and the previous set is kept for pages already open.
# ⚠ A build that yields no tiles fails (exit 1) and current.json is left as it was.
set -euo pipefail

DIR="${MAP_TILES_DIR:-/data/map-tiles}"
APPLY=0
[ "${1:-}" = "--apply" ] && APPLY=1
STAMP="$(date -u +%Y%m%d%H%M)"
BBOX="${MAP_BASEMAP_BBOX:--74.30,40.47,-73.65,40.95}"
MAXZOOM="${MAP_BASEMAP_MAXZOOM:-15}"
# protomaps/basemaps-assets, pinned (2025-10-31): fonts and sprites for @protomaps/basemaps 5.x.
ASSETS_SHA="028c18f713baecad011301ff7a69acc39bcc2ae7"
FONTS=("Noto Sans Regular" "Noto Sans Medium" "Noto Sans Italic")
# The newest daily planet build, or MAP_BASEMAP_BUILD (e.g. 20261112.pmtiles) to pin one.
BUILDS="https://build-metadata.protomaps.dev/builds.json"

log() { echo "[$(date -u +%H:%M:%S)] $*"; }
die() { echo "FAIL: $*" >&2; exit 1; }

for k in buildings lots; do
    [ -s "$DIR/.stage/$k.geojsonl" ] || [ "$APPLY" != 1 ] \
        || die "no staged $k at $DIR/.stage/$k.geojsonl (run build_map_tiles.py --apply first)"
done
KEY="${MAP_BASEMAP_BUILD:-$(curl -fsS -m 60 "$BUILDS" | jq -r 'map(.key) | sort | last')}"
[[ "$KEY" =~ ^[0-9]{8}\.pmtiles$ ]] || die "no basemap build found (got '$KEY')"

if [ "$APPLY" != 1 ]; then
    for k in buildings lots; do
        if [ -s "$DIR/.stage/$k.geojsonl" ]; then log "would tile $(wc -l < "$DIR/.stage/$k.geojsonl") $k features"
        else log "would tile $k once build_map_tiles.py --apply has staged it"; fi
    done
    n=0; for f in "$DIR"/.stage/boundary-*.geojsonl; do [ -s "$f" ] && n=$((n + 1)); done
    log "would tile $n boundary sets (16 once build_map_tiles.py --apply has staged them)"
    log "would cut the basemap from https://build.protomaps.com/$KEY, bbox $BBOX, z0-$MAXZOOM"
    [ -d "$DIR/assets-$ASSETS_SHA" ] && log "assets-$ASSETS_SHA already present" || log "would fetch assets $ASSETS_SHA"
    log "dry run: nothing written"
    exit 0
fi

BUILD="$DIR/.build"
rm -rf "$BUILD"; mkdir -p "$BUILD"
trap 'rm -rf "$BUILD"' EXIT

# Buildings: every footprint from z14 (a block's worth), up to z16; MapLibre overzooms past it.
log "tiling buildings"
tippecanoe -q -f -o "$BUILD/buildings-$STAMP.pmtiles" -l buildings -n "NYC building footprints" \
    -A "NYC Open Data: BUILDING (5zhs-2jue)" -Z14 -z16 --read-parallel \
    --drop-densest-as-needed --extend-zooms-if-still-dropping "$DIR/.stage/buildings.geojsonl"
# Lots: from z15, where a lot is big enough to click; shared borders kept shared.
log "tiling lots"
tippecanoe -q -f -o "$BUILD/lots-$STAMP.pmtiles" -l lots -n "NYC tax lots" \
    -A "NYC Open Data: DOF Digital Tax Map (i38t-6if2); land use: PLUTO" -Z15 -z16 --read-parallel \
    --detect-shared-borders --drop-densest-as-needed "$DIR/.stage/lots.geojsonl"

# Heat (api/modules/maptiles.py HEAT): a count per lot, one layer per staged file. Close points are
# CLUSTERED and their counts SUMMED where a tile is full, never dropped, so the heat stays true at
# every zoom. Optional: a build without staged heat still builds the rest.
HEAT_ARGS=(); HEAT_KEYS=()
for f in "$DIR"/.stage/heat-*.geojsonl; do
    [ -s "$f" ] || continue
    k="$(basename "$f" .geojsonl)"; k="${k#heat-}"
    HEAT_ARGS+=(-L "$k:$f"); HEAT_KEYS+=("$k")
done
if [ "${#HEAT_ARGS[@]}" -gt 0 ]; then
    log "tiling heat: ${HEAT_KEYS[*]}"
    tippecanoe -q -f -o "$BUILD/heat-$STAMP.pmtiles" -n "NYC HPD activity by lot" \
        -A "NYC Open Data: HPD violations (wvxf-dwi5), HPD complaints (ygpa-z7cr); placed by PLUTO" \
        -Z9 -z14 -r1 --cluster-densest-as-needed --accumulate-attribute=n:sum "${HEAT_ARGS[@]}"
fi

# Boundaries (api/modules/maptiles.py BOUNDARY_*): Databook's own 16 sets, ONE FILE EACH, so a reader
# downloads only the sets switched on (one file for all made every tile carry all 16). No shape is
# ever dropped, merged or shrunk to a dot (a missing district is a wrong answer, not a lighter tile),
# and a border two districts share is simplified once, so neighbours never gap or overlap.
# Optional like the heat: without staged boundaries the page reads the whole files, as before.
BND_KEYS=()
for f in "$DIR"/.stage/boundary-*.geojsonl; do
    [ -s "$f" ] || continue
    k="$(basename "$f" .geojsonl)"; k="${k#boundary-}"
    [ -s "$DIR/.stage/boundary-$k.json" ] || die "boundary set $k staged without its index (.stage/boundary-$k.json)"
    [ -s "$DIR/.stage/label-$k.geojsonl" ] || die "boundary set $k staged without its labels (.stage/label-$k.geojsonl)"
    # Two layers: the shapes ($k) and one point per district for its name (labels). --low-detail=10
    # below z14: a 1,024-step grid per 512-pixel tile is still one step per pixel on a 2x screen, at
    # half the bytes of the default 4,096 (map review 2026-11-18); z14, the last zoom, keeps full detail.
    # -r1: no point is ever dropped, so every district keeps its name at every zoom it is shown.
    tippecanoe -q -f -o "$BUILD/boundary-$k-$STAMP.pmtiles" -n "NYC district boundaries: $k" \
        -A "NYC Databook boundary files" -Z8 -z14 --low-detail=10 -r1 --detect-shared-borders \
        --no-feature-limit --no-tile-size-limit --no-tiny-polygon-reduction \
        -L "$k:$f" -L "labels:$DIR/.stage/label-$k.geojsonl"
    cp "$DIR/.stage/boundary-$k.json" "$BUILD/boundary-$k-$STAMP.json"
    BND_KEYS+=("$k")
done
[ "${#BND_KEYS[@]}" -gt 0 ] && log "tiled boundaries: ${BND_KEYS[*]}"

# Overlays (api/modules/maptiles.py OVERLAYS; the Capital Planning map): one file per group, one layer per
# staged file, the groups build_map_tiles.py staged WHOLE this run (.stage/overlays.json). Polygons as the
# boundaries are (never dropped, shared borders once, --low-detail below z14); POINT layers (housing,
# 112,000 projects) thin where a tile is crowded below z14 and are all there from z14.
OVL_KEYS=()
if [ -s "$DIR/.stage/overlays.json" ]; then
    for g in $(jq -r 'keys[]' "$DIR/.stage/overlays.json"); do
        [[ "$g" =~ ^[a-z]+$ ]] || die "overlay group name '$g'"
        args=(); pts="$(jq -r --arg g "$g" '.[$g].points | join(" ")' "$DIR/.stage/overlays.json")"
        for l in $(jq -r --arg g "$g" '.[$g].layers[]' "$DIR/.stage/overlays.json"); do
            f="$DIR/.stage/overlay-$g-$l.geojsonl"
            [ -s "$f" ] || die "overlay $g staged without its layer $l"
            args+=(-L "$l:$f")
        done
        z="$(jq -r --arg g "$g" '.[$g].minzoom' "$DIR/.stage/overlays.json")"
        if [ "$(jq -r --arg g "$g" '.[$g].keep_all // false' "$DIR/.stage/overlays.json")" = "true" ]; then
            # counts in squares (the Public safety map): every square at every zoom, or the heat undercounts
            tippecanoe -q -f -o "$BUILD/overlay-$g-$STAMP.pmtiles" -n "NYC $g" -A "NYC Open Data" \
                -Z"$z" -z14 -r1 --no-feature-limit --no-tile-size-limit "${args[@]}"
        elif [ -n "$pts" ]; then
            tippecanoe -q -f -o "$BUILD/overlay-$g-$STAMP.pmtiles" -n "NYC $g" -A "NYC Open Data, City Planning" \
                -Z"$z" -z14 --drop-densest-as-needed --extend-zooms-if-still-dropping "${args[@]}"
        else
            tippecanoe -q -f -o "$BUILD/overlay-$g-$STAMP.pmtiles" -n "NYC $g" -A "NYC Open Data, City Planning" \
                -Z"$z" -z14 --low-detail=10 --detect-shared-borders --no-feature-limit --no-tile-size-limit \
                --no-tiny-polygon-reduction "${args[@]}"
        fi
        OVL_KEYS+=("$g")
    done
fi
[ "${#OVL_KEYS[@]}" -gt 0 ] && log "tiled overlays: ${OVL_KEYS[*]}"

log "cutting the basemap from $KEY"
# --quiet: its progress bar would fill the monthly log with redraws.
pmtiles extract "https://build.protomaps.com/$KEY" "$BUILD/basemap-$STAMP.pmtiles" --bbox="$BBOX" --maxzoom="$MAXZOOM" --quiet

CHECK=(buildings lots basemap); [ "${#HEAT_KEYS[@]}" -gt 0 ] && CHECK+=(heat)
for k in "${BND_KEYS[@]+"${BND_KEYS[@]}"}"; do CHECK+=("boundary-$k"); done
for g in "${OVL_KEYS[@]+"${OVL_KEYS[@]}"}"; do CHECK+=("overlay-$g"); done
for f in "${CHECK[@]}"; do
    n="$(pmtiles show "$BUILD/$f-$STAMP.pmtiles" | awk -F': *' '/addressed tiles count/ {print $2}')"
    [ "${n:-0}" -gt 0 ] || die "$f-$STAMP.pmtiles holds no tiles"
    log "$f: $n tiles, $(du -h "$BUILD/$f-$STAMP.pmtiles" | cut -f1)"
done

if [ ! -d "$DIR/assets-$ASSETS_SHA" ]; then
    log "fetching basemap fonts and sprites ($ASSETS_SHA)"
    rm -rf "$BUILD/assets"; mkdir -p "$BUILD/assets"
    curl -fsSL -m 300 "https://github.com/protomaps/basemaps-assets/archive/$ASSETS_SHA.tar.gz" \
        | tar -xz -C "$BUILD/assets" --strip-components=1 \
          "${FONTS[@]/#/basemaps-assets-$ASSETS_SHA/fonts/}" "basemaps-assets-$ASSETS_SHA/sprites/v4"
    for font in "${FONTS[@]}"; do [ -s "$BUILD/assets/fonts/$font/0-255.pbf" ] || die "font $font missing"; done
    [ -s "$BUILD/assets/sprites/v4/light.json" ] || die "sprites missing"
    mv "$BUILD/assets" "$DIR/assets-$ASSETS_SHA"
fi

mv "$BUILD"/*.pmtiles "$DIR/"
for f in "$BUILD"/boundary-*.json; do [ -e "$f" ] && mv "$f" "$DIR/"; done
PREV="$(cat "$DIR/current.json" 2>/dev/null || echo '{}')"
jq -n --arg stamp "$STAMP" --arg built "$(date -u +%Y-%m-%dT%H:%M:%SZ)" --arg basemap_build "$KEY" \
      --arg assets "assets-$ASSETS_SHA" \
      --argjson bcount "$(wc -l < "$DIR/.stage/buildings.geojsonl")" \
      --argjson lcount "$(wc -l < "$DIR/.stage/lots.geojsonl")" \
      --argjson prev "$PREV" \
      --argjson heat "$( [ "${#HEAT_KEYS[@]}" -gt 0 ] && printf '%s\n' "${HEAT_KEYS[@]}" | jq -R . | jq -s . || echo '[]')" \
      --argjson bnd "$( [ "${#BND_KEYS[@]}" -gt 0 ] && printf '%s\n' "${BND_KEYS[@]}" | jq -R . | jq -s . || echo '[]')" \
      --argjson ovl "$( [ "${#OVL_KEYS[@]}" -gt 0 ] && printf '%s\n' "${OVL_KEYS[@]}" | jq -R . | jq -s . || echo '[]')" \
      '{stamp: $stamp, built_at: $built,
        buildings: "buildings-\($stamp).pmtiles", lots: "lots-\($stamp).pmtiles", basemap: "basemap-\($stamp).pmtiles",
        heat: (if ($heat | length) > 0 then "heat-\($stamp).pmtiles" else null end), heat_layers: $heat,
        boundaries: ($bnd | map({key: ., value: "boundary-\(.)-\($stamp).pmtiles"}) | from_entries),
        overlays: ($ovl | map({key: ., value: "overlay-\(.)-\($stamp).pmtiles"}) | from_entries),
        assets: $assets, basemap_build: $basemap_build, features: {buildings: $bcount, lots: $lcount},
        previous: ($prev.stamp // null)}' > "$DIR/current.json.next"
mv "$DIR/current.json.next" "$DIR/current.json"
log "current.json → $STAMP"

# Keep this set and the one before it (pages opened before the swap still read it).
KEEP="$STAMP $(jq -r '.previous // empty' "$DIR/current.json")"
for f in "$DIR"/{buildings,lots,basemap,heat}-*.pmtiles "$DIR"/boundary-*.pmtiles "$DIR"/boundary-*.json "$DIR"/overlay-*.pmtiles; do
    [ -e "$f" ] || continue
    s="$(basename "$f")"; s="${s%.*}"; s="${s##*-}"
    case " $KEEP " in *" $s "*) ;; *) log "pruning $(basename "$f")"; rm -f "$f";; esac
done
for d in "$DIR"/assets-*; do
    [ "$(basename "$d")" = "assets-$ASSETS_SHA" ] || { log "pruning $(basename "$d")"; rm -rf "$d"; }
done
log "done"
