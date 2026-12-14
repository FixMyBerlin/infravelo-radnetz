#!/bin/bash
set -euo pipefail

# Aktualisiert den Bearbeitungsstand in TILDA. Darf unbeaufsichtigt laufen (Henris Automation am Morgen).
#
# Standard-Lauf (nur Bearbeitungsstand, baut nichts):
#   1. pullt infravelo-radnetz und tilda-static-data (--ff-only); bricht ab, wenn das nicht sauber geht,
#   2. liest die Markierungen "erledigt" aus der key-value-db (Netz und Tracks),
#   3. schreibt sie in die drei Datensätze, die schon in tilda-static-data liegen (bearbeitungsstand/apply_status.py):
#      nur bearbeitungsstand, erledigt_von, erledigt_am und km_erledigt, erledigt_prozent der Gebiete,
#      dazu das Datum in meta.ts. Netz, Kanten, lfd_nr und Geometrie bleiben, wie sie sind,
#   4. committet nur diese Dateien und pusht,
#   5. lädt die drei Datensätze nach TILDA hoch.
#
# --neu-bauen (nur von Hand, nach einem neuen Netz): baut vorher Zuteilung und Tracks in diesem Repo
# (update_assignment.py, build_kartierung_tracks.py) und kopiert sie nach tilda-static-data. Nimmt die Zuteilung
# neue Kanten auf, bricht es vorher ab: erst mapping-zuteilung/assignment.csv committen und pushen.
#
# Verwendung: bearbeitungsstand/4_publish_bearbeitungsstand.sh [--env production|staging] [--neu-bauen]
#                                                              [--ohne-upload]
#   --env          Ziel in TILDA (Standard: production)
#   --neu-bauen    siehe oben
#   --ohne-upload  bis einschließlich Push, aber nicht hochladen (zum Testen)
#
# Erwartet tilda-static-data und tilda-geo als Geschwister-Ordner dieses Repos
# (abweichend: TILDA_STATIC_DATA_DIR, TILDA_GEO_DIR).
# Exit-Code 0: hochgeladen (oder nichts geändert). Sonst steht der Grund in der letzten Zeile; nichts wurde
# committet oder gepusht, was nicht zu diesen drei Datensätzen gehört.

ENV="production"
BUILD=false
UPLOAD=true
while [[ $# -gt 0 ]]; do
    case $1 in
        --env)
            ENV="$2"
            shift 2
            ;;
        --neu-bauen)
            BUILD=true
            shift
            ;;
        --ohne-upload)
            UPLOAD=false
            shift
            ;;
        *)
            echo "Unbekanntes Argument: $1 (erlaubt: --env production|staging, --neu-bauen, --ohne-upload)"
            exit 1
            ;;
    esac
done
if [[ "$ENV" != "production" && "$ENV" != "staging" ]]; then
    echo "Ungültiges Ziel: $ENV. Erlaubt sind: production, staging"
    exit 1
fi

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
STATIC_DIR="${TILDA_STATIC_DATA_DIR:-$REPO_DIR/../tilda-static-data}"
TILDA_DIR="${TILDA_GEO_DIR:-$REPO_DIR/../tilda-geo}"
DATASETS_DIR="geojson/region-infravelo"
NETZ_DATASETS=(infravelo-ren-netz-zuteilung-netz infravelo-ren-netz-zuteilung-gebiete)
TRACK_DATASET=infravelo-ren-kartierung-tracks
ALL_DATASETS=("${NETZ_DATASETS[@]}" "$TRACK_DATASET")
ASSIGNMENT="mapping-zuteilung/assignment.csv"
PYTHON="$REPO_DIR/.venv/bin/python"

fail() {
    echo "ABBRUCH: $*" >&2
    exit 1
}

# Pullt ein Repo mit --ff-only. Bricht ab, wenn es nicht auf main ist oder der Pull nicht ohne Merge geht.
# allow_ahead=false (tilda-static-data, wird gepusht): auch bei lokalen Commits, die noch nicht auf origin sind,
# denn die würden sonst mit gepusht. allow_ahead=true (infravelo-radnetz, wird nur gelesen): lokale Commits sind
# in Ordnung, solange origin nichts Neues hat.
pull_clean() {
    local dir="$1"
    local allow_ahead="$2"
    local branch
    branch="$(git -C "$dir" rev-parse --abbrev-ref HEAD)"
    [[ "$branch" == "main" ]] || fail "$dir ist auf Branch $branch, nicht main."
    git -C "$dir" fetch --quiet origin main || fail "git fetch in $dir fehlgeschlagen."
    local ahead
    ahead="$(git -C "$dir" rev-list --count origin/main..HEAD)"
    if [[ "$ahead" != "0" ]]; then
        $allow_ahead || fail "$dir hat $ahead lokale Commits, die nicht auf origin/main sind."
        [[ "$(git -C "$dir" rev-list --count HEAD..origin/main)" == "0" ]] || fail "$dir und origin/main sind auseinandergelaufen."
        return 0
    fi
    # merge --ff-only statt pull: unabhängig von pull.rebase in der git-Konfiguration; lokale Änderungen stören
    # nur, wenn der Pull dieselben Dateien ändert.
    git -C "$dir" merge --ff-only --quiet origin/main || fail "git merge --ff-only origin/main in $dir fehlgeschlagen (lokale Änderungen im Weg?)."
}

# Vorbedingungen prüfen, bevor etwas geschrieben wird.
for d in "$STATIC_DIR" "$TILDA_DIR/app"; do
    [[ -d "$d" ]] || fail "Ordner fehlt: $d"
done
[[ -x "$PYTHON" ]] || fail "Python-venv fehlt: $PYTHON"
DATASET_PATHS=()
for ds in "${ALL_DATASETS[@]}"; do
    DATASET_PATHS+=("$DATASETS_DIR/$ds")
done
if [[ -n "$(git -C "$STATIC_DIR" status --porcelain --untracked-files=all -- "${DATASET_PATHS[@]}")" ]]; then
    fail "tilda-static-data hat offene Änderungen in den Datensätzen ${ALL_DATASETS[*]}. Bitte erst committen oder verwerfen."
fi
if [[ -n "$(git -C "$REPO_DIR" status --porcelain -- "$ASSIGNMENT")" ]]; then
    fail "$ASSIGNMENT hat offene Änderungen. Bitte erst committen oder verwerfen."
fi
# Hochgeladen wird, worauf tilda-geo verlinkt (bun run static-datasets-link). Das muss dieses tilda-static-data sein.
LINKED="$(cd "$TILDA_DIR/app/scripts/StaticDatasets/geojson" 2>/dev/null && pwd -P || true)"
if $UPLOAD && [[ "$LINKED" != "$(cd "$STATIC_DIR/geojson" && pwd -P)" ]]; then
    fail "tilda-geo lädt aus ${LINKED:-(kein Link)} hoch, nicht aus $STATIC_DIR/geojson. In tilda-geo/app: bun run static-datasets-link"
fi

echo "== infravelo-radnetz und tilda-static-data pullen"
pull_clean "$REPO_DIR" true
pull_clean "$STATIC_DIR" false

cd "$REPO_DIR"
if $BUILD; then
    echo "== Zuteilung und Tracks neu bauen"
    "$PYTHON" mapping-zuteilung/update_assignment.py
    # Neue Kanten haben neue Nummern bekommen: Erst committen, sonst vergibt ein Lauf
    # anderswo dieselben Nummern neu und die Markierungen landen auf falschen Kanten.
    if [[ -n "$(git -C "$REPO_DIR" status --porcelain -- "$ASSIGNMENT")" ]]; then
        fail "Neue Kanten in $ASSIGNMENT aufgenommen. Bitte committen und pushen, dann erneut starten."
    fi
    "$PYTHON" ren-kartierung-tracks/build_kartierung_tracks.py
    echo "== Ausgaben nach tilda-static-data kopieren"
    copy_output() {
        local target="$STATIC_DIR/$DATASETS_DIR/$2"
        rm -f "$target"
        cp "$REPO_DIR/$1" "$target"
    }
    copy_output mapping-zuteilung/output/zuteilung_netz.geojson infravelo-ren-netz-zuteilung-netz/zuteilung_netz.geojson
    copy_output mapping-zuteilung/output/zuteilung_gebiete.geojson infravelo-ren-netz-zuteilung-gebiete/zuteilung_gebiete.geojson
    copy_output ren-kartierung-tracks/output/kartierung_tracks_pruefliste.geojson "$TRACK_DATASET/kartierung_tracks_pruefliste.geojson"
fi

echo "== Bearbeitungsstand lesen und in die Datensätze schreiben"
FETCHED="$("$PYTHON" bearbeitungsstand/apply_status.py "$STATIC_DIR/$DATASETS_DIR" | tail -1)"
fetched_at() {
    "$PYTHON" -c "import json,sys; print(json.loads(sys.argv[1])[sys.argv[2]])" "$FETCHED" "$1"
}
MAPPING_AT="$(fetched_at mapping)"
TRACK_AT="$(fetched_at track)"

# Setzt Datum und Uhrzeit in der description und das Datum in dataUpdatedNote.
set_date() {
    local meta="$STATIC_DIR/$DATASETS_DIR/$1/meta.ts"
    local at="$2"
    local day="${at%%T*}"
    local time="${at##*T}"
    perl -pi -e "s/(Bearbeitungsstand aus dem Editor vom )\d{4}-\d{2}-\d{2} \d{2}:\d{2}\./\${1}$day $time./; s/(dataUpdatedNote: ')[^']*(')/\${1}$day\${2}/" "$meta"
    grep -q "Bearbeitungsstand aus dem Editor vom $day $time\." "$meta" || fail "Datum in der description nicht gefunden: $meta"
}

echo "== Datum eintragen (Netz: $MAPPING_AT, Tracks: $TRACK_AT)"
for ds in "${NETZ_DATASETS[@]}"; do
    set_date "$ds" "$MAPPING_AT"
done
set_date "$TRACK_DATASET" "$TRACK_AT"

echo "== tilda-static-data committen und pushen (nur diese Datensätze)"
git -C "$STATIC_DIR" add --all -- "${DATASET_PATHS[@]}"
if git -C "$STATIC_DIR" diff --cached --quiet -- "${DATASET_PATHS[@]}"; then
    echo "Nichts geändert, nichts zu committen."
else
    # Mit Pfadangabe nimmt der Commit nur diese Pfade, auch wenn sonst etwas vorgemerkt ist.
    git -C "$STATIC_DIR" commit --quiet -m "infraVelo: Update the editing status of the mapping network and the track ways" -- "${DATASET_PATHS[@]}"
    if ! git -C "$STATIC_DIR" push --quiet origin HEAD:main; then
        # Jemand hat in der Zwischenzeit gepusht: einmal neu aufsetzen und erneut versuchen.
        git -C "$STATIC_DIR" fetch --quiet origin main && git -C "$STATIC_DIR" rebase --quiet origin/main || fail "Push abgelehnt und Rebase fehlgeschlagen. Lokaler Commit bleibt, bitte von Hand lösen."
        git -C "$STATIC_DIR" push --quiet origin HEAD:main || fail "Push abgelehnt."
    fi
fi

if ! $UPLOAD; then
    echo "== Fertig ohne Upload (--ohne-upload). Bearbeitungsstand Netz $MAPPING_AT, Tracks $TRACK_AT."
    exit 0
fi

echo "== Nach TILDA hochladen ($ENV)"
cd "$TILDA_DIR/app"
bun run static-datasets-update -- --env="$ENV" --folder-filter=infravelo-ren-netz-zuteilung
bun run static-datasets-update -- --env="$ENV" --folder-filter="$TRACK_DATASET"

echo "== Fertig. Bearbeitungsstand Netz $MAPPING_AT, Tracks $TRACK_AT, hochgeladen nach $ENV."
