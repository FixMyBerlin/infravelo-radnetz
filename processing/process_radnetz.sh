#!/usr/bin/env bash
set -euo pipefail

# =============================================================================
# Netz-Verarbeitung: das REN+ für das Map-Matching vorbereiten
# =============================================================================
# Ein Schritt, scripts/prepare_ren_netz.py. Übernimmt das REN+ mit Geometrie und element_nr aus der Quelle, dreht
# die G-Kanten, prüft gegen die aktiven virtuellen Knoten (geteilt wird dort nicht, nur in
# netzanpassungen/apply_app_result.py) und gegen den Netzvertrag (helpers/netz_vertrag.py).
# Das Radvorrangnetz entsteht als Teilnetz des REN+ am Ende von execute_processing.sh (scripts/export_rvn_teilnetz.py);
# den alten Zweig --netz rvn (Radvorrangnetz 2025 mit eigener Vorbereitung) gibt es seit 2026-12 nicht mehr.
#
# Verwendung: ./process_radnetz.sh [--netz ren] [--quelle auto|korrigiert|original] [--knoten-warnung]
#   --netz ren  REN+ (einziger Wert, nur für bestehende Aufrufe), Ausgabe in output/ren/
#   --quelle    Eingangsnetz. auto (Standard) nimmt ren_netz_korrigiert.gpkg
#               (App Netzanpassungen, netzanpassungen/apply_app_result.py), wenn die Datei existiert,
#               sonst das Original. korrigiert bricht ohne die Datei ab, original ignoriert sie.
#   --knoten-warnung  Nur zum Testen: Knoten mitten auf einer Kante nur melden statt abzubrechen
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
            echo "❌ Unbekanntes Argument: $1 (erlaubt: --netz ren, --quelle auto|korrigiert|original, --knoten-warnung)"
            exit 1
            ;;
    esac
done
if [[ "$NETZ" != "ren" ]]; then
    echo "❌ Ungültiges Netz: $NETZ. Erlaubt ist nur ren; das RVN entsteht in execute_processing.sh als Teilnetz des REN+"
    exit 1
fi
if [[ ! "$QUELLE" =~ ^(auto|korrigiert|original)$ ]]; then
    echo "❌ Ungültige Quelle: $QUELLE. Erlaubt sind: auto, korrigiert, original"
    exit 1
fi

echo "🛤️  Netz-Verarbeitung gestartet (Netz: $NETZ)..."
echo ""

# Farben für die Ausgabe
GREEN='\033[0;32m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# REN+ direkt aus der Quelle übernehmen und prüfen
KNOTEN_ARGS=()
if [[ "$KNOTEN_WARNUNG" == 1 ]]; then
    KNOTEN_ARGS=(--virtuelle-knoten warnung)
fi
echo -e "${BLUE}[1/1]${NC} REN+ übernehmen und prüfen..."
"$PYTHON" scripts/prepare_ren_netz.py --quelle "$QUELLE" ${KNOTEN_ARGS[@]+"${KNOTEN_ARGS[@]}"}
echo -e "${GREEN}✓${NC} REN+ übernommen und geprüft"
echo ""

echo "🎉 Netz-Verarbeitung abgeschlossen!"
echo ""
echo "Nächster Schritt: ./execute_processing.sh --netz $NETZ"
