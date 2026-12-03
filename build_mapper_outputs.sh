#!/bin/bash
set -euo pipefail

# Outputs for TILDA and the Mapper, built on the result of ./1_build_ren_netz.sh (docs/network-pipeline.md).
# Runs only by hand, on request: 1_build_ren_netz.sh never calls it.
#   1. ren-network/create_mask.py                                  mask of the network
#   2. mapping-zuteilung/update_assignment.py                     Zuteilung: areas and edges per Mapper
#   3. befahrungsbedarf/build.py                                   Befahrungsbedarf
#   4. befahrungsbedarf/build_neue_kanten.py                       Befahrungsbedarf of edges the review list lacks
#   5. maproulette-centerline-tracks/extract_centerline_tracks.py MapRoulette tracks
# Stops at the first error.
#
# Usage (repo root):
#   ./build_mapper_outputs.sh
#
# All of them read the corrected network of step 3 (ren-network/output/ren_netz_korrigiert.gpkg,
# ren_netz_kartierung_korrigiert.gpkg): the Mapper maps on the position corrections, closer to OSM. The customer
# network ren_netz.gpkg is not used here. Also needs the inputs of the single scripts: befahrungsbedarf/data/
# (data/download_tilda.sh befahrungsbedarf, plus the base of the review list pruefliste_wege_*.geojson), dataset B
# of processing/2_process_tilda.sh and maproulette-centerline-tracks/data/bikelanes.fgb (symlink).
# Writes only into this repo. Nothing goes to tilda-static-data or TILDA; that stays a separate step
# (bearbeitungsstand/4_publish_bearbeitungsstand.sh, processing/3_publish_ergebnisse_tilda.sh).

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
PYTHON="${PYTHON:-$REPO_DIR/.venv/bin/python}"

case "${1:-}" in
    "") ;;
    -h|--help)
        sed -n '4,22p' "$0"
        exit 0
        ;;
    *)
        echo "Unknown argument: $1 (this script takes none)" >&2
        exit 1
        ;;
esac

if [[ ! -x "$PYTHON" ]]; then
    echo "Python not found: $PYTHON (create .venv, see README.md)" >&2
    exit 1
fi

cd "$REPO_DIR"

for input in ren-network/output/ren_netz_korrigiert.gpkg ren-network/output/ren_netz_kartierung_korrigiert.gpkg; do
    if [[ ! -f "$input" ]]; then
        echo "Missing $input: run ./1_build_ren_netz.sh first." >&2
        exit 1
    fi
done
echo "Corrected network of step 3 from $(date -r ren-network/output/ren_netz_korrigiert.gpkg '+%Y-%m-%d %H:%M')."

run() {
    echo ""
    echo "=== $1"
    shift
    "$@"
}

run "Mask" "$PYTHON" ren-network/create_mask.py
run "Zuteilung" "$PYTHON" mapping-zuteilung/update_assignment.py
run "Befahrungsbedarf" "$PYTHON" befahrungsbedarf/build.py
run "Befahrungsbedarf, new edges" "$PYTHON" befahrungsbedarf/build_neue_kanten.py
run "MapRoulette tracks" "$PYTHON" maproulette-centerline-tracks/extract_centerline_tracks.py
echo ""
echo "Done. If mapping-zuteilung/assignment.csv changed (new edges), commit it."
echo "If befahrungsbedarf/output/neue_kanten_strecken.geojson exists, add it to the review list (befahrungsbedarf/README.md)."
