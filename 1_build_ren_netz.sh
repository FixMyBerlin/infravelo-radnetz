#!/bin/bash
set -euo pipefail

# REN+ network pipeline in one command (docs/network-pipeline.md):
#   0. netzanpassungen/compare_app_input.py --vorab  before anything else: could the result be released? (code of
#                                            both repos committed, infravelo-apps, bun and S3 there); stops at once
#                                            if not, instead of after the whole build (skipped with --ohne-freigabe)
#   1. ren-network/merge_networks.py         step 1: raw network, node proposals;
#      ren-network/check_regression_spots.py the places where step 1 broke hand work before
#                                            (ren-network/regression_spots.json); stops on a failure
#   2. netzanpassungen/match_cycle_routes.py step 2: Radfernwege assigned automatically
#   3. netzanpassungen/write_app_input.py    input file of the Netzanpassungen app
#   4. netzanpassungen/apply_app_result.py   step 3: app entries from the KV database (read-only),
#                                            ren_netz.gpkg, ren_netz_korrigiert.gpkg (with Kartierung),
#                                            netzanpassungen/output/virtuelle_knoten.gpkg
#   5. data/virtuelle_knotenpunkte.py pruefen  check the virtual nodes
#   6. netzanpassungen/check_parallel_edges.py warns about edges lying on each other
#                                            (ren-network/output/parallele_kanten.csv), never stops the run
#   7. knotenpunkte/build_knotenpunkte.py    node list of the new network (knotenpunkte_gesamt.gpkg, node file of
#                                            the Knotenpunkt app). Inputs: ren_netz.gpkg, virtuelle_knoten.gpkg, Detailnetz; the files
#                                            in data/netzquellen/ (LSA, OSM signals, nodes 2025) only change by hand.
#                                            The ratings of the Knotenpunkt app come later (processing/2_process_tilda.sh)
#   8. netzanpassungen/compare_app_input.py --freigeben  release gate: compares the new app input file with the
#                                            released one (queues of the app against the KV entries) and uploads the files
#                                            for the apps to S3 (generiert/<gebiet>/, netzanpassungen/shared_release.py)
#                                            and to netzanpassungen/output/released/; the apps import only those.
#                                            What is open in the network does not stop it. It stops only when the
#                                            build itself may be wrong. The log ends with a block ERGEBNIS: what was
#                                            decided and who does what next.
#                                            Report: netzanpassungen/output/vergleich_eingabedatei.md
#                                            With --ohne-freigabe it only compares; nothing leaves this machine.
# The outputs for TILDA and the Mapper (mask, Zuteilung, Kartierung tracks) are not part of it: they run only
# by hand with ./build_mapper_outputs.sh, after this script. The Befahrungsbedarf is step 8 of
# processing/2_process_tilda.sh.
# Stops at the first error. In a terminal the bottom line shows the running step with a spinner, its time and
# the estimated remaining time (tools/status_line.sh); that line never ends up in a log (> file, | tee).
#
# Usage (repo root):
#   ./1_build_ren_netz.sh                       # steps 1 to 3, app entries of area berlin from the KV database
#   ./1_build_ren_netz.sh --gebiet neukoelln    # another area of the app
#   ./1_build_ren_netz.sh --export <file>.json  # app export „Alle Einträge“ instead of the KV database
#   ./1_build_ren_netz.sh --trotz-offener-punkte  # release although the gate doubts the build, only after a person said yes
#   ./1_build_ren_netz.sh --ohne-freigabe       # build with uncommitted code: no pre-check, nothing released
#
# Needs .env with the access to S3 (input data, released state), see .env.example. Uploading to TILDA stays a
# separate step
# (bearbeitungsstand/4_publish_bearbeitungsstand.sh, processing/3_publish_ergebnisse_tilda.sh).

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
PYTHON="${PYTHON:-$REPO_DIR/.venv/bin/python}"
GEBIET="berlin"
EXPORT=""
OPEN_POINTS=()
RELEASE=1

while [[ $# -gt 0 ]]; do
    case $1 in
        --gebiet)
            GEBIET="$2"
            shift 2
            ;;
        --export)
            EXPORT="$2"
            shift 2
            ;;
        --trotz-offener-punkte)
            OPEN_POINTS=(--trotz-offener-punkte)
            shift
            ;;
        --ohne-freigabe)
            RELEASE=0
            shift
            ;;
        -h|--help)
            sed -n '4,48p' "$0"
            exit 0
            ;;
        *)
            echo "Unknown argument: $1 (allowed: --gebiet <area>, --export <file>, --trotz-offener-punkte, --ohne-freigabe)" >&2
            exit 1
            ;;
    esac
done

if [[ ! -x "$PYTHON" ]]; then
    echo "Python not found: $PYTHON (create .venv, see README.md)" >&2
    exit 1
fi

cd "$REPO_DIR"

# Pre-check of the release gate (step 0), before the status line: it takes a second and is not one of the timed steps
if (( RELEASE )); then
    echo "=== Pre-check of the release"
    if ! "$PYTHON" netzanpassungen/compare_app_input.py --vorab --gebiet "$GEBIET"; then
        echo "✗ Pre-check of the release: nothing built" >&2
        exit 1
    fi
fi

# Status line in the bottom line of the terminal (tools/status_line.sh): spinner, step, times, remaining time
# from the last run. It goes to /dev/tty only, so a log of this script (> file, | tee) stays free of it.
source "$REPO_DIR/tools/status_line.sh"
STEP_NO=0
status_init 1_build_ren_netz 9

run() {
    local label=$1 rc=0
    shift
    STEP_NO=$((STEP_NO + 1))
    echo ""
    echo "=== $label"
    status_step_begin "$STEP_NO" "$label"
    "$@" || rc=$?
    if (( rc != 0 )); then
        status_cleanup
        echo "✗ $label: failed with exit code $rc after $(status_fmt "$(status_step_elapsed)")" >&2
        exit "$rc"
    fi
    status_step_end
    echo "✓ $label ($(status_fmt "$STATUS_STEP_SECS"))"
}

run "Step 1: merge the network" "$PYTHON" ren-network/merge_networks.py
run "Step 1: regression spots" "$PYTHON" ren-network/check_regression_spots.py
run "Step 2: assign Radfernwege" "$PYTHON" netzanpassungen/match_cycle_routes.py
run "App input" "$PYTHON" netzanpassungen/write_app_input.py
if [[ -n "$EXPORT" ]]; then
    run "Step 3: apply the app result (export $EXPORT)" "$PYTHON" netzanpassungen/apply_app_result.py --export "$EXPORT"
else
    run "Step 3: apply the app result (KV database, area $GEBIET)" "$PYTHON" netzanpassungen/apply_app_result.py --gebiet "$GEBIET"
fi
run "Check the virtual nodes" "$PYTHON" data/virtuelle_knotenpunkte.py pruefen
run "Check for parallel edges (warning only)" "$PYTHON" netzanpassungen/check_parallel_edges.py
run "Node list (build_knotenpunkte.py)" "$PYTHON" knotenpunkte/build_knotenpunkte.py
GATE=(--gebiet "$GEBIET")
if (( RELEASE )); then
    GATE+=(--freigeben)
fi
if [[ -n "$EXPORT" ]]; then
    GATE+=(--export "$EXPORT")
fi
run "Release gate of the app input file" "$PYTHON" netzanpassungen/compare_app_input.py "${GATE[@]}" ${OPEN_POINTS[@]+"${OPEN_POINTS[@]}"}

echo ""
echo "Done in $(status_fmt "$(status_elapsed)"). Outputs for TILDA and the Mapper only by hand: ./build_mapper_outputs.sh"
