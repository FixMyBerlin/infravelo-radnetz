#!/bin/bash
set -euo pipefail

# Outputs for TILDA and the Mapper, built on the result of ./1_build_ren_netz.sh (docs/network-pipeline.md).
# Runs only by hand, on request: 1_build_ren_netz.sh never calls it.
#   1. ren-network/create_mask.py                                  mask of the network
#   2. mapping-zuteilung/update_assignment.py                     Zuteilung: areas and edges per Mapper
#   3. ren-kartierung-tracks/build_kartierung_tracks.py            Kartierung tracks (TILDA dataset infravelo-ren-kartierung-tracks)
# Stops at the first error. The Befahrungsbedarf is step 8 of processing/2_process_tilda.sh, because it needs
# Datensatz B.
#
# Usage (repo root):
#   ./build_mapper_outputs.sh
#
# All of them read the corrected network of step 3 (ren-network/output/ren_netz_korrigiert.gpkg,
# ren_netz_kartierung_korrigiert.gpkg): the Mapper maps on the position corrections, closer to OSM. The customer
# network ren_netz.gpkg is not used here. Step 3 also needs the TILDA export of the processing
# (processing/data-raw-tilda/bikelanes.fgb, data/download_tilda.sh processing).
# Writes only into this repo. Nothing goes to tilda-static-data or TILDA; that stays a separate step
# (bearbeitungsstand/4_publish_bearbeitungsstand.sh, processing/3_publish_ergebnisse_tilda.sh).

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
PYTHON="${PYTHON:-$REPO_DIR/.venv/bin/python}"

case "${1:-}" in
    "") ;;
    -h|--help)
        sed -n '4,20p' "$0"
        exit 0
        ;;
    *)
        echo "Unknown argument: $1 (only -h)" >&2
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
if [[ ! -f processing/data-raw-tilda/bikelanes.fgb ]]; then
    echo "Missing processing/data-raw-tilda/bikelanes.fgb: run data/download_tilda.sh processing first." >&2
    exit 1
fi
echo "Corrected network of step 3 from $(date -r ren-network/output/ren_netz_korrigiert.gpkg '+%Y-%m-%d %H:%M')."

run() {
    echo ""
    echo "=== $1"
    shift
    "$@"
}

run "Mask" "$PYTHON" ren-network/create_mask.py
run "Zuteilung" "$PYTHON" mapping-zuteilung/update_assignment.py
run "Kartierung tracks" "$PYTHON" ren-kartierung-tracks/build_kartierung_tracks.py
echo ""
echo "Done. If mapping-zuteilung/assignment.csv changed (new edges), commit it."
