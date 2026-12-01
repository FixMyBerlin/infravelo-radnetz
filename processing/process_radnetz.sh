#!/usr/bin/env bash
set -euo pipefail

# =============================================================================
# Netz-Verarbeitung: Zielnetz (REN+ oder Radvorrangnetz) vorbereiten
# =============================================================================
# ren (Standard): ein Schritt, scripts/prepare_ren_netz.py. Übernimmt das REN+ mit Geometrie und
#   element_nr aus der Quelle, dreht die G-Kanten, prüft gegen die aktiven virtuellen Knoten (geteilt
#   wird dort nicht, nur in netzanpassungen/apply_app_result.py) und gegen den Netzvertrag
#   (helpers/netz_vertrag.py).
# rvn: die vier Schritte des Radvorrangnetzes (alter Zweig, nicht mehr genutzt):
#   1. Knotenpunkt-IDs der Verbindungspunkte (output/knotenpunkte/knotenpunkte_mit_id.gpkg)
#   2. Virtuelle Knotenpunkte verarbeiten
#   3. Element-Nummern zuweisen
#   4. Zielnetz mit Detailnetz anreichern
#
# Verwendung: ./process_radnetz.sh [--netz rvn|ren] [--quelle auto|korrigiert|original] [--knoten-warnung]
#   --netz ren  REN+ (Standard), alle Netzquellen gemeinsam (ren-network/output/ren_netz.gpkg),
#               Ausgabe in output/ren/
#   --netz rvn  Radvorrangnetz des Projekts 2025, Ausgabe in output/rvn/
#   --quelle    Nur für ren: Eingangsnetz. auto (Standard) nimmt ren_netz_korrigiert.gpkg
#               (App Netzanpassungen, netzanpassungen/apply_app_result.py), wenn die Datei existiert,
#               sonst das Original. korrigiert bricht ohne die Datei ab, original ignoriert sie.
#   --knoten-warnung  Nur für ren, nur zum Testen: Knoten mitten auf einer Kante nur melden statt abzubrechen
# =============================================================================

# Alle Pfade sind relativ zu processing/
cd "$(dirname "$0")"
PYTHON="$(cd .. && pwd)/.venv/bin/python"
export PYTHONWARNINGS=ignore  # Python-Warnungen nicht anzeigen

NETZ="ren"
QUELLE="auto"
KNOTEN_WARNUNG=0
while [[ $# -gt 0 ]]; do
    case $1 in
        --netz)
            NETZ="$2"
            shift 2
            ;;
        --quelle)
            QUELLE="$2"
            shift 2
            ;;
        --knoten-warnung)
            KNOTEN_WARNUNG=1
            shift
            ;;
        *)
            echo "❌ Unbekanntes Argument: $1 (erlaubt: --netz rvn|ren, --quelle auto|korrigiert|original, --knoten-warnung)"
            exit 1
            ;;
    esac
done
if [[ ! "$NETZ" =~ ^(rvn|ren)$ ]]; then
    echo "❌ Ungültiges Netz: $NETZ. Erlaubt sind: rvn, ren"
    exit 1
fi
if [[ ! "$QUELLE" =~ ^(auto|korrigiert|original)$ ]]; then
    echo "❌ Ungültige Quelle: $QUELLE. Erlaubt sind: auto, korrigiert, original"
    exit 1
fi

if [[ "$KNOTEN_WARNUNG" == 1 && "$NETZ" != "ren" ]]; then
    echo "❌ --knoten-warnung gibt es nur mit --netz ren"
    exit 1
fi

echo "🛤️  Netz-Verarbeitung gestartet (Netz: $NETZ)..."
echo ""

# Farben für die Ausgabe
GREEN='\033[0;32m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

if [[ "$NETZ" == "ren" ]]; then
    # REN+ direkt aus der Quelle übernehmen und prüfen
    KNOTEN_ARGS=()
    if [[ "$KNOTEN_WARNUNG" == 1 ]]; then
        KNOTEN_ARGS=(--virtuelle-knoten warnung)
    fi
    echo -e "${BLUE}[1/1]${NC} REN+ übernehmen und prüfen..."
    "$PYTHON" scripts/prepare_ren_netz.py --quelle "$QUELLE" ${KNOTEN_ARGS[@]+"${KNOTEN_ARGS[@]}"}
    echo -e "${GREEN}✓${NC} REN+ übernommen und geprüft"
    echo ""
else
    # 1. Knotenpunkt-IDs der Verbindungspunkte, Eingang von Schritt 3
    echo -e "${BLUE}[1/4]${NC} Knotenpunkt-IDs zuweisen..."
    "$PYTHON" scripts/assign_node_ids.py
    echo -e "${GREEN}✓${NC} Knotenpunkt-IDs zugewiesen"
    echo ""

    # 2. Virtuelle Knotenpunkte verarbeiten
    echo -e "${BLUE}[2/4]${NC} Virtuelle Knotenpunkte verarbeiten..."
    "$PYTHON" scripts/split_rvn_at_virtual_nodes.py --netz "$NETZ" --quelle "$QUELLE"
    echo -e "${GREEN}✓${NC} Virtuelle Knotenpunkte verarbeitet"
    echo ""

    # 3. Element-Nummern zuweisen
    echo -e "${BLUE}[3/4]${NC} Element-Nummern zuweisen..."
    "$PYTHON" scripts/assign_element_nr_to_rvn.py --netz "$NETZ"
    echo -e "${GREEN}✓${NC} Element-Nummern zugewiesen"
    echo ""

    # 4. Zielnetz mit Detailnetz anreichern
    echo -e "${BLUE}[4/4]${NC} Zielnetz mit Detailnetz anreichern..."
    "$PYTHON" scripts/enrich_rvn_with_detailnetz.py --netz "$NETZ"
    echo -e "${GREEN}✓${NC} Zielnetz mit Detailnetz angereichert"
    echo ""
fi

echo "🎉 Netz-Verarbeitung abgeschlossen!"
echo ""
echo "Nächster Schritt: ./execute_processing.sh --netz $NETZ"
