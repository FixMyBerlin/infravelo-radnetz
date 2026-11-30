#!/bin/bash
# 3_publish_ergebnisse_tilda.sh
#
# Bringt die Ergebnisse 2026 des REN+ in einem Aufruf in tilda-static-data (region-infravelo) auf den
# neuesten Stand: Datensatz B und C (Kategorie „Ergebnisse REN+ 2026“, siehe dort
# _infravelo-ren-ergebnisse-2026/README.md) und die Knotenpunkte.
#   1. Knotenpunkte (vor dem Kopieren, weil hier am ehesten etwas schiefgeht):
#      ../knotenpunkte/build_knotenpunkte.py   Knoten des REN+ mit den virtuellen Knoten der App Netzanpassungen
#                                              (netzanpassungen/output/virtuelle_knoten.gpkg aus ../1_build_ren_netz.sh)
#      ../knotenpunkte/merge_bewertungen.py    Bewertungen aus dem Export der Knotenpunkt-App (--ratings)
#      infravelo-ren-knotenpunkte-ergebnisse/ und infravelo-ren-knotenpunkte-bewerten/ sind Symlinks auf
#      knotenpunkte/output/knotenpunkte_{abgabe,bewerten}.geojson und zeigen damit sofort den neuen Stand.
#      Beide bilden das gesamte REN+ ab, nicht nur das Radvorrangnetz.
#      Zusätzlich entsteht knotenpunkte/output/knotenpunkte_abgabe_rvn.{gpkg,geojson} (nur radverkehrsnetz =
#      Radvorrangnetz, scripts/export_rvn_teilnetz.py --knoten); es wird nicht nach tilda-static-data kopiert.
#   2. output/snapping_converted_bikelanes_ren.geojson.gz -> infravelo-ren-datensatz-b-fortlaufend/
#      output/aggregated_rvn_final_ren.geojson.gz         -> infravelo-ren-datensatz-c-fortlaufend/
#   3. infravelo-rvn-2026-datensatz-{b,c}-fortlaufend/ verlinken auf dieselbe Datei (Symlink),
#      ihr transform.ts behält beim Upload nur das Radvorrangnetz. Es gibt je Datensatz eine GeoJSON.
#   4. Datenstand (dataUpdatedNote) setzen: _infravelo-ren-ergebnisse-2026/buildMeta.ts (B und C) und
#      meta.ts der beiden Knotenpunkt-Ordner (immer heute: der Stand der App, nicht des TILDA-Exports)
#   5. CSV für den TILDA-Pseudo-Tag infravelo_netz aus Datensatz C neu bauen (../tilda-pseudo-tags)
# Committet und pusht nichts, weder hier noch in tilda-static-data.
#
# Voraussetzung: ../1_build_ren_netz.sh (Netz und virtuelle Knoten), für B und C außerdem
# scripts/convert_to_geojson.py --netz ren (Schritt 5 von 2_process_tilda.sh). Für die Knoten ein GeoJSON-Export
# der Knotenpunkt-App (Export, „ratings-<bereich>-<datum>.geojson“).
# Datensatz A und das Radvorrangnetz 2025 (infravelo-datensatz-{a,b,c}-fortlaufend) werden nicht
# kopiert: Das ist das Ergebnis 2025, aus dem ren-network/merge_networks.py liest.
#
# Verwendung (von überall):
#   processing/3_publish_ergebnisse_tilda.sh --ratings <export>.geojson   # alles, Datenstand = heute
#   processing/3_publish_ergebnisse_tilda.sh --ratings <export>.geojson --use-tilda-date
#                                                       # Datenstand von B und C = neuester TILDA-Export
#   processing/3_publish_ergebnisse_tilda.sh --ohne-knoten    # nur B und C (dann ohne --ratings)
#   processing/3_publish_ergebnisse_tilda.sh --nur-knoten --ratings <export>.geojson   # nur die Knotenpunkte
#   processing/3_publish_ergebnisse_tilda.sh --ohne-csv       # Pseudo-Tag-CSV nicht neu bauen
# --netz ren wird für alte Aufrufe noch angenommen; ein anderes Netz gibt es nicht.

set -euo pipefail

CALL_DIR="$PWD"
SCRIPT="$(realpath "$0")"
cd "$(dirname "$SCRIPT")"

GREEN='\033[0;32m'
BLUE='\033[0;34m'
YELLOW='\033[0;33m'
RED='\033[0;31m'
NC='\033[0m'

USE_TILDA_DATE=false
BUILD_CSV=true
DO_KNOTEN=true
DO_BC=true
RATINGS=""

while [[ $# -gt 0 ]]; do
    case $1 in
        --use-tilda-date) USE_TILDA_DATE=true; shift ;;
        --ohne-csv) BUILD_CSV=false; shift ;;
        --ohne-knoten) DO_KNOTEN=false; shift ;;
        --nur-knoten) DO_BC=false; BUILD_CSV=false; shift ;;
        --ratings)
            if [[ -z "${2:-}" ]]; then
                echo -e "${RED}--ratings braucht eine Datei.${NC}" >&2
                exit 1
            fi
            # Relativ zum Aufrufort, nicht zu processing/
            RATINGS="$(cd "$CALL_DIR" && realpath -m "$2")"
            shift 2
            ;;
        --netz)
            if [[ "${2:-}" != "ren" ]]; then
                echo -e "${RED}Nur --netz ren ist möglich.${NC} Das Radvorrangnetz 2025 wird nicht mehr kopiert; das RVN 2026 entsteht in tilda-static-data per Filter aus dem REN+." >&2
                exit 1
            fi
            shift 2
            ;;
        -h|--help) sed -n '2,40p' "$SCRIPT" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo -e "${RED}Unbekanntes Argument: $1${NC} (erlaubt: --ratings <datei>, --ohne-knoten, --nur-knoten, --use-tilda-date, --ohne-csv)" >&2; exit 1 ;;
    esac
done

if [[ "$DO_KNOTEN" == false && "$DO_BC" == false ]]; then
    echo -e "${RED}--ohne-knoten und --nur-knoten zusammen lassen nichts übrig.${NC}" >&2
    exit 1
fi

PYTHON="${PYTHON:-$(cd .. && pwd)/.venv/bin/python}"
KNOTEN_OUTPUT="$(realpath -m ../knotenpunkte/output)"
TILDA_STATIC_BASE="$(realpath -m ../../tilda-static-data/geojson/region-infravelo)"
SHARED_DIR="$TILDA_STATIC_BASE/_infravelo-ren-ergebnisse-2026"
BUILD_META="$SHARED_DIR/buildMeta.ts"

# Datensatz -> GeoJSON (Name in output/ und in tilda-static-data) und Quelle der Konvertierung
declare -A GEOJSON=(
    [b]="snapping_converted_bikelanes_ren.geojson.gz"
    [c]="aggregated_rvn_final_ren.geojson.gz"
)
declare -A QUELLE=(
    [b]="output/snapping_converted_bikelanes_ren.fgb"
    [c]="output/aggregated_rvn_final_ren.gpkg"
)

# Knotenpunkt-Ordner in tilda-static-data -> Datei in knotenpunkte/output/, auf die der Symlink zeigt
declare -A KNOTEN_DATEI=(
    [infravelo-ren-knotenpunkte-ergebnisse]="knotenpunkte_abgabe.geojson"
    [infravelo-ren-knotenpunkte-bewerten]="knotenpunkte_bewerten.geojson"
)

# ---- Prüfen, bevor irgendetwas geschrieben wird ----
if [[ ! -d "$TILDA_STATIC_BASE" ]]; then
    echo -e "${RED}Nicht gefunden: $TILDA_STATIC_BASE${NC} (tilda-static-data neben infravelo-radnetz auschecken)" >&2
    exit 1
fi

if [[ "$DO_KNOTEN" == true ]]; then
    if [[ -z "$RATINGS" ]]; then
        echo -e "${RED}Für die Knotenpunkte fehlt --ratings <export>.geojson${NC} (GeoJSON-Export der Knotenpunkt-App). Nur B und C: --ohne-knoten" >&2
        exit 1
    fi
    if [[ ! -f "$RATINGS" ]]; then
        echo -e "${RED}Nicht gefunden: $RATINGS${NC}" >&2
        exit 1
    fi
    for dir in "${!KNOTEN_DATEI[@]}"; do
        link="$TILDA_STATIC_BASE/$dir/${KNOTEN_DATEI[$dir]}"
        if [[ ! -f "$TILDA_STATIC_BASE/$dir/meta.ts" ]]; then
            echo -e "${RED}Ordner oder meta.ts fehlt: $TILDA_STATIC_BASE/$dir${NC}" >&2
            exit 1
        fi
        # Der Ordner muss per Symlink auf knotenpunkte/output/ zeigen, sonst käme der neue Stand dort nicht an
        if [[ ! -L "$link" || "$(realpath -m "$link")" != "$KNOTEN_OUTPUT/${KNOTEN_DATEI[$dir]}" ]]; then
            echo -e "${RED}$link ist kein Symlink auf $KNOTEN_OUTPUT/${KNOTEN_DATEI[$dir]}.${NC}" >&2
            echo "  Anlegen mit: ln -sfn ../../../../infravelo-radnetz/knotenpunkte/output/${KNOTEN_DATEI[$dir]} \"$link\"" >&2
            exit 1
        fi
        if ! grep -q "dataUpdatedNote: '" "$TILDA_STATIC_BASE/$dir/meta.ts"; then
            echo -e "${RED}Kein dataUpdatedNote in $TILDA_STATIC_BASE/$dir/meta.ts${NC}" >&2
            exit 1
        fi
    done
fi

if [[ "$DO_BC" == true ]]; then
    if [[ ! -f "$BUILD_META" ]]; then
        echo -e "${RED}Nicht gefunden: $BUILD_META${NC}" >&2
        exit 1
    fi
    for d in b c; do
        src="output/${GEOJSON[$d]}"
        for dir in "infravelo-ren-datensatz-$d-fortlaufend" "infravelo-rvn-2026-datensatz-$d-fortlaufend"; do
            if [[ ! -f "$TILDA_STATIC_BASE/$dir/meta.ts" ]]; then
                echo -e "${RED}Ordner oder meta.ts fehlt: $TILDA_STATIC_BASE/$dir${NC}" >&2
                exit 1
            fi
        done
        if [[ ! -f "$src" ]]; then
            echo -e "${RED}Nicht gefunden: $src${NC} (zuerst ../.venv/bin/python scripts/convert_to_geojson.py --netz ren)" >&2
            exit 1
        fi
        # Ist die Quelle neuer als die GeoJSON, fehlt die Konvertierung des letzten Laufs
        if [[ -f "${QUELLE[$d]}" && "${QUELLE[$d]}" -nt "$src" ]]; then
            echo -e "${RED}${QUELLE[$d]} ist neuer als $src.${NC} Zuerst ../.venv/bin/python scripts/convert_to_geojson.py --netz ren" >&2
            exit 1
        fi
        if [[ ! -f "${QUELLE[$d]}" ]]; then
            echo -e "${YELLOW}Hinweis: ${QUELLE[$d]} fehlt, Aktualität von $src nicht prüfbar (Stand $(date -r "$src" +%d.%m.%Y\ %H:%M)).${NC}"
        fi
    done
fi

# ---- Datenstand ----
TODAY=$(date +"%d.%m.%Y")
if [[ "$DO_BC" == true && "$USE_TILDA_DATE" == true ]]; then
    # Neuestes Datum in den Dateinamen aus data-raw-tilda/tilda_export.json
    # (geschrieben von ../data/download_tilda.sh processing, z. B. "infravelo_bikelanes_2026-11-24.fgb")
    EXPORT_JSON="data-raw-tilda/tilda_export.json"
    if [[ ! -f "$EXPORT_JSON" ]]; then
        echo -e "${RED}$EXPORT_JSON fehlt.${NC} TILDA-Daten mit ../data/download_tilda.sh processing laden oder ohne --use-tilda-date aufrufen." >&2
        exit 1
    fi
    LATEST_DATE=$(grep -oE '_[0-9]{4}-[0-9]{2}-[0-9]{2}\.(fgb|gpkg)' "$EXPORT_JSON" | grep -oE '[0-9]{4}-[0-9]{2}-[0-9]{2}' | sort | tail -1 || true)
    if [[ -z "$LATEST_DATE" ]]; then
        echo -e "${RED}Kein Datenstand in $EXPORT_JSON gefunden.${NC}" >&2
        exit 1
    fi
    UPDATE_DATE=$(date -d "$LATEST_DATE" +"%d.%m.%Y")
    echo -e "${GREEN}Datenstand B und C aus dem TILDA-Export: ${UPDATE_DATE}${NC}"
else
    UPDATE_DATE="$TODAY"
fi

# Setzt dataUpdatedNote in einer meta.ts bzw. buildMeta.ts und prüft das Ergebnis
set_updated_note() {
    local file="$1" value="$2"
    sed -i -E "s/dataUpdatedNote: '[^']*',/dataUpdatedNote: '${value}',/" "$file"
    if ! grep -q "dataUpdatedNote: '${value}'," "$file"; then
        echo -e "${RED}dataUpdatedNote in $file nicht gesetzt.${NC}" >&2
        exit 1
    fi
    echo -e "${GREEN}✓${NC} dataUpdatedNote = ${value} in ${file#"$TILDA_STATIC_BASE/"}"
}

# ---- 1. Knotenpunkte ----
if [[ "$DO_KNOTEN" == true ]]; then
    echo -e "${BLUE}Baue die Knotenpunkte neu (build_knotenpunkte.py) ...${NC}"
    "$PYTHON" ../knotenpunkte/build_knotenpunkte.py
    echo -e "${BLUE}Übernehme die Bewertungen aus $(basename "$RATINGS") (merge_bewertungen.py) ...${NC}"
    "$PYTHON" ../knotenpunkte/merge_bewertungen.py "$RATINGS"
    "$PYTHON" scripts/export_rvn_teilnetz.py --knoten
    echo -e "${GREEN}✓${NC} knotenpunkte/output/knotenpunkte_abgabe_rvn.{gpkg,geojson} (nur Radvorrangnetz, nicht kopiert)"
    for dir in "${!KNOTEN_DATEI[@]}"; do
        echo -e "${GREEN}✓${NC} $dir/${KNOTEN_DATEI[$dir]} -> knotenpunkte/output/${KNOTEN_DATEI[$dir]} (Symlink)"
        set_updated_note "$TILDA_STATIC_BASE/$dir/meta.ts" "$TODAY"
    done
fi

# ---- 2. und 3. Datensatz B und C kopieren und verlinken ----
if [[ "$DO_BC" == true ]]; then
    echo -e "${BLUE}Kopiere Datensatz B und C nach $TILDA_STATIC_BASE ...${NC}"
    for d in b c; do
        file="${GEOJSON[$d]}"
        ren_dir="infravelo-ren-datensatz-$d-fortlaufend"
        rvn_dir="infravelo-rvn-2026-datensatz-$d-fortlaufend"

        # Genau eine GeoJSON je Ordner (sonst überspringt tilda-geo den Ordner): alte Dateien weg
        find "$TILDA_STATIC_BASE/$ren_dir" "$TILDA_STATIC_BASE/$rvn_dir" -maxdepth 1 \
            \( -name '*.geojson' -o -name '*.geojson.gz' \) ! -name "$file" -print -delete

        cp "output/$file" "$TILDA_STATIC_BASE/$ren_dir/$file"
        echo -e "${GREEN}✓${NC} $ren_dir/$file"

        ln -sfn "../$ren_dir/$file" "$TILDA_STATIC_BASE/$rvn_dir/$file"
        echo -e "${GREEN}✓${NC} $rvn_dir/$file -> ../$ren_dir/$file (Filter Radvorrangnetz in transform.ts)"
    done

    # ---- 4. Datenstand B und C ----
    set_updated_note "$BUILD_META" "$UPDATE_DATE"
fi

# ---- 5. Pseudo-Tag-CSV ----
if [[ "$BUILD_CSV" == true ]]; then
    echo -e "${BLUE}Baue die CSV für den TILDA-Pseudo-Tag infravelo_netz ...${NC}"
    "$PYTHON" ../tilda-pseudo-tags/build_csv.py --input "output/${GEOJSON[c]}"
fi

echo -e "${GREEN}Fertig.${NC} Nichts committet. Prüfen mit:"
echo "  git -C \"$(dirname "$(dirname "$TILDA_STATIC_BASE")")\" status"
echo "Upload (in tilda-geo/app), z. B. erst auf staging:"
if [[ "$DO_BC" == true ]]; then
    echo "  cd ~/Code/tilda-geo/app && bun run static-datasets-update -- --env=staging --folder-filter=infravelo-rvn-2026-datensatz"
fi
if [[ "$DO_KNOTEN" == true ]]; then
    echo "  cd ~/Code/tilda-geo/app && bun run static-datasets-update -- --env=staging --folder-filter=infravelo-ren-knotenpunkte-ergebnisse"
fi
