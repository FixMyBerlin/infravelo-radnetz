#!/bin/bash
# 2_process_tilda.sh
#
# Komplette Prozessierung TILDA -> REN+ mit den neusten TILDA-Daten in einem Aufruf:
#   1. ../data/download_tilda.sh processing        TILDA-Exporte und Routing-Export laden
#   2. scripts/prepare_tilda_routing.py   Routing-Netz mit den TILDA-Attributen verbinden und übersetzen
#                                         (Ausgabe nur in output/logs/prepare_tilda_routing_*.log)
#   3. ./process_radnetz.sh               REN+ für das Matching vorbereiten
#   4. ../knotenpunkte/merge_bewertungen.py  Knotenliste mit den Bewertungen der Knotenpunkt-App aus deren
#                                         KV-Datenbank (knotenpunkte_abgabe.gpkg, für die Kreuzungswege)
#   5. ./execute_processing.sh            HMM-Map-Matching, Schutzstreifen, Aggregation auf dem korrigierten
#                                         Netz, dann Rückmatching von B und C auf ren_netz.gpkg und die
#                                         RVN-Teilnetz-Dateien (nur Radvorrangnetz, bisherige RVN-Namen)
#   6. scripts/convert_to_geojson.py      GeoJSON der Datensätze A, B, C, auch die .geojson.gz des RVN-Teilnetzes
#   7. ./run_validation.sh                Validierung je Abgabe (rvn, abgabe2, abgabe3) und des REN+
#   8. ../befahrungsbedarf/download_pruefliste.py und build.py  Befahrungsbedarf aus Datensatz B und dem
#                                         Mapillary-Fotostand, Abgleich mit der Prüfliste „Foto-Befahrung“;
#                                         meldet am Ende, wie viele Strecken mit Befahrungsbedarf der Prüfliste „Foto-Befahrung“ fehlen
# Bricht beim ersten Fehler ab. Schlägt nur die Validierung oder der Befahrungsbedarf fehl, liegen alle
# Lieferdateien trotzdem vor; ein Fehler im Befahrungsbedarf ist nur eine Warnung und ändert den Exit-Code nicht.
# Im Terminal zeigt die unterste Zeile den laufenden Schritt mit Spinner, Zeit und geschätzter Restzeit
# (../tools/status_line.sh); diese Zeile landet nie in einem Log (> datei, | tee).
# Am Ende (auch nach einem Abbruch) fasst eine Tabelle jeden Schritt mit Dauer, Vergleich zum letzten Lauf
# und Anteil sowie die Gesamtstatistik zusammen; sie steht im Log.
# Schritt 2 entfällt, wenn seine Ausgaben neuer sind als die TILDA-Dateien und der Code der Übersetzung
# (prepare_tilda_routing.py und die genutzten helpers/), also wenn heute nichts Neues geladen wurde.
# Schritt 4 fragt erst die KV-Datenbank, ob sich seit dem letzten Abgleich Bewertungen geändert haben
# (merge_bewertungen.py --pruefen, eine kleine Anfrage). Wenn ja, fragt das Skript im Terminal, ob es sie
# übernehmen soll (Enter = ja); ohne Terminal übernimmt es sie. Ohne knotenpunkte_abgabe.gpkg oder mit einer
# neueren Knotenliste läuft der Abgleich ohne Rückfrage. Ohne Verbindung zur KV-Datenbank bricht der Lauf ab.
#
# Voraussetzung: ein Lauf von ../1_build_ren_netz.sh (ren-network/output/ren_netz*.gpkg,
# netzanpassungen/output/virtuelle_knoten.gpkg; er baut auch die Knotenliste für Schritt 4,
# knotenpunkte/build_knotenpunkte.py). Das Kopieren nach tilda-static-data
# (./3_publish_ergebnisse_tilda.sh, Datensatz B und C) bleibt ein eigener Schritt von Hand.
#
# Verwendung (von überall):
#   processing/2_process_tilda.sh                  # mit Download, außer er lief heute schon (TILDA rechnet nachts neu)
#   processing/2_process_tilda.sh --neu-laden      # Download auch, wenn heute schon geladen
#   processing/2_process_tilda.sh --ohne-download  # mit den vorhandenen Dateien in data-raw-tilda/ und der
#                                                  # gespeicherten Prüfliste
#   processing/2_process_tilda.sh --neu-uebersetzen  # Schritt 2 auch, wenn seine Ausgaben aktuell sind
#   processing/2_process_tilda.sh --clean-cache    # an execute_processing.sh durchgereicht

set -euo pipefail

SCRIPT="$(realpath "$0")"
cd "$(dirname "$SCRIPT")"
PYTHON="${PYTHON:-$(cd .. && pwd)/.venv/bin/python}"
DOWNLOAD=true
DOWNLOAD_ARGS=()
FORCE_TRANSLATE=false
EXECUTE_ARGS=()

while [[ $# -gt 0 ]]; do
    case $1 in
        --ohne-download) DOWNLOAD=false; shift ;;
        --neu-laden) DOWNLOAD_ARGS+=(--neu); shift ;;
        --neu-uebersetzen) FORCE_TRANSLATE=true; shift ;;
        --clean-cache) EXECUTE_ARGS+=(--clean-cache); shift ;;
        -h|--help) sed -n '4,43p' "$SCRIPT" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "❌ Unbekanntes Argument: $1 (erlaubt: --ohne-download, --neu-laden, --neu-uebersetzen, --clean-cache)" >&2; exit 1 ;;
    esac
done

if [[ ! -x "$PYTHON" ]]; then
    echo "❌ Python nicht gefunden: $PYTHON (.venv anlegen, siehe README.md)" >&2
    exit 1
fi

ROOT="$(cd .. && pwd)"
# Statuszeile ganz unten im Terminal (tools/status_line.sh): Spinner, Schritt, Zeiten, Restzeit aus dem
# letzten Lauf. Sie geht nur nach /dev/tty, ein Log dieses Skripts (> datei, | tee) bleibt frei davon.
source "$ROOT/tools/status_line.sh"
STEPS_TOTAL=8
status_init 2_process_tilda "$STEPS_TOTAL"
# Gibt die Skript-Datei eines Aufrufs (erstes Argument mit Endung .sh oder .py) relativ zum Projekt aus
script_file() {
    local arg
    for arg in "$@"; do
        if [[ "$arg" == *.sh || "$arg" == *.py ]]; then
            # Pfad relativ zum Projekt ohne realpath --relative-to (das gibt es nur bei GNU, nicht unter macOS)
            local abs
            abs="$(cd "$(dirname "$arg")" && pwd)/$(basename "$arg")"
            echo "Datei: ${abs#"$ROOT"/}"
            return
        fi
    done
}

# Zusammenfassung am Ende: eine Zeile je Schritt (Nummer|Bezeichnung|Dauer in s oder -|letzte Dauer oder -|Status)
SUMMARY=()
summary_add() {  # Nummer, Bezeichnung, Dauer, Status (ok, Warnung, übersprungen, FEHLER)
    SUMMARY+=("$1|$2|$3|${_SL_LAST[$1]:--}|$4")
}
print_summary() {
    local line no label secs last state sum=0 ran=0 skipped=0 failed=0 pct cmp
    echo ""
    echo "=== Zusammenfassung"
    printf '%-4s %-28s %9s %9s %7s  %s\n' "Nr." "Schritt" "Dauer" "zuletzt" "Anteil" "Status"
    for line in "${SUMMARY[@]}"; do
        IFS='|' read -r no label secs last state <<<"$line"
        [[ "$secs" =~ ^[0-9]+$ ]] && sum=$((sum + secs))
    done
    for line in "${SUMMARY[@]}"; do
        IFS='|' read -r no label secs last state <<<"$line"
        if [[ "$secs" =~ ^[0-9]+$ ]]; then
            pct=$(( sum > 0 ? 100 * secs / sum : 0 ))
            secs=$(status_fmt "$secs"); pct="$pct %"
        else
            secs="-"; pct="-"
        fi
        [[ "$last" =~ ^[0-9]+$ ]] && last=$(status_fmt "$last")
        case "$state" in
            ok) ran=$((ran + 1)); state="✓" ;;
            FEHLER) failed=$((failed + 1)); state="❌ fehlgeschlagen" ;;
            Warnung) ran=$((ran + 1)); state="⚠️  Warnung" ;;
            *) skipped=$((skipped + 1)); state="⏭ $state" ;;
        esac
        printf '%-4s %-28s %9s %9s %7s  %s\n' "$no." "$label" "$secs" "$last" "$pct" "$state"
    done
    echo "Gesamt: $(status_fmt "$(status_elapsed)") Laufzeit, davon $(status_fmt "$sum") in Schritten" \
         "($ran ausgeführt, $skipped übersprungen, $failed fehlgeschlagen von $STEPS_TOTAL)"
}

step() {
    local no=$1 name=$2 label="$1. $2" rc=0
    shift 2
    echo ""
    echo "=== $label"
    script_file "$@"
    status_step_begin "$no" "$label"
    "$@" || rc=$?
    if (( rc != 0 )); then
        summary_add "$no" "$name" "$(status_step_elapsed)" FEHLER
        status_cleanup
        print_summary >&2
        exit "$rc"
    fi
    summary_add "$no" "$name" "$(status_step_elapsed)" ok
    status_step_end
    echo "✓ $label ($(status_fmt "$STATUS_STEP_SECS"))"
}

if [[ "$DOWNLOAD" == true ]]; then
    step 1 "TILDA-Daten laden" ../data/download_tilda.sh ${DOWNLOAD_ARGS[@]+"${DOWNLOAD_ARGS[@]}"} processing
else
    echo "=== 1. TILDA-Daten laden: übersprungen (--ohne-download)"
    summary_add 1 "TILDA-Daten laden" - "übersprungen (--ohne-download)"
fi
[[ -f data-raw-tilda/tilda_export.json ]] && echo "Datenstände: $(cat data-raw-tilda/tilda_export.json)"

# Schritt 2 ist aktuell, wenn jede Ausgabe neuer ist als jede Eingabe (TILDA-Dateien und Code der Übersetzung)
TRANSLATE_INPUTS=(
    data-raw-tilda/bikelanes.fgb data-raw-tilda/roads.fgb data-raw-tilda/roadsPathClasses.fgb
    "data/TILDA Routing Berlin.gpkg" scripts/prepare_tilda_routing.py
    helpers/construction_comments.py helpers/globals.py helpers/netz.py helpers/progressbar.py
    helpers/traffic_signs.py helpers/width_parser.py
)
TRANSLATE_OUTPUTS=(output/TILDA-routing-ren/"TILDA Routing "{Bikelanes,Streets,Paths}" Translated.fgb")
translation_up_to_date() {
    local out in
    for out in "${TRANSLATE_OUTPUTS[@]}"; do
        [[ -f "$out" ]] || return 1
        for in in "${TRANSLATE_INPUTS[@]}"; do
            [[ "$in" -nt "$out" ]] && return 1
        done
    done
    return 0
}

if [[ "$FORCE_TRANSLATE" == false ]] && translation_up_to_date; then
    echo ""
    echo "=== 2. TILDA-Routing vorbereiten: übersprungen, Ausgaben in output/TILDA-routing-ren/ sind aktuell (--neu-uebersetzen erzwingt)"
    summary_add 2 "TILDA-Routing vorbereiten" - "übersprungen (Ausgaben aktuell)"
else
    # Die vielen Zeilen dieses Schritts (Übersetzung, Fortschritt, Warnungen) gehen nur in die Log-Datei
    mkdir -p output/logs
    PREPARE_LOG="output/logs/prepare_tilda_routing_$(date +%Y%m%d_%H%M%S).log"
    echo ""
    echo "=== 2. TILDA-Routing vorbereiten"
    echo "Datei: processing/scripts/prepare_tilda_routing.py"
    echo "📝 Log-Datei: processing/$PREPARE_LOG"
    status_step_begin 2 "2. TILDA-Routing vorbereiten"
    if "$PYTHON" scripts/prepare_tilda_routing.py > "$PREPARE_LOG" 2>&1; then
        summary_add 2 "TILDA-Routing vorbereiten" "$(status_step_elapsed)" ok
        status_step_end
        echo "✓ 2. TILDA-Routing vorbereiten ($(status_fmt "$STATUS_STEP_SECS"))"
    else
        summary_add 2 "TILDA-Routing vorbereiten" "$(status_step_elapsed)" FEHLER
        status_cleanup
        echo "❌ 2. TILDA-Routing vorbereiten fehlgeschlagen, letzte Zeilen aus $PREPARE_LOG:" >&2
        tail -n 30 "$PREPARE_LOG" >&2
        print_summary >&2
        exit 1
    fi
fi
step 3 "Zielnetz vorbereiten" ./process_radnetz.sh

# Schritt 4: Bewertungen der Knotenpunkt-App nur übernehmen, wenn sich etwas geändert hat (Exit-Codes siehe
# merge_bewertungen.py: 0 aktuell, 10 Bewertungen geändert, 11 Abgleich nötig)
RATINGS_RC=0
RATINGS_MSG="$("$PYTHON" ../knotenpunkte/merge_bewertungen.py --pruefen)" || RATINGS_RC=$?
case $RATINGS_RC in
    0)
        echo ""
        echo "=== 4. Knotenbewertungen übernehmen: übersprungen, $RATINGS_MSG"
        summary_add 4 "Knotenbewertungen übernehmen" - "übersprungen (aktuell)"
        ;;
    10|11)
        echo ""
        echo "Knotenbewertungen: $RATINGS_MSG"
        ANSWER=j
        if [[ $RATINGS_RC -eq 10 ]] && { : < /dev/tty; } 2>/dev/null; then
            read -r -p "Bewertungen jetzt übernehmen? [J/n] " ANSWER < /dev/tty || ANSWER=j
        fi
        case "$ANSWER" in
            n|N|nein|Nein)
                echo "=== 4. Knotenbewertungen übernehmen: übersprungen, knotenpunkte_abgabe.gpkg bleibt auf dem alten Stand"
                summary_add 4 "Knotenbewertungen übernehmen" - "übersprungen (alter Stand behalten)"
                ;;
            *) step 4 "Knotenbewertungen übernehmen" "$PYTHON" ../knotenpunkte/merge_bewertungen.py ;;
        esac
        ;;
    *)
        echo "❌ Knotenbewertungen: Prüfung fehlgeschlagen (Exit-Code $RATINGS_RC)" >&2
        summary_add 4 "Knotenbewertungen übernehmen" - FEHLER
        status_cleanup
        print_summary >&2
        exit "$RATINGS_RC"
        ;;
esac
step 5 "Hauptverarbeitung" ./execute_processing.sh ${EXECUTE_ARGS[@]+"${EXECUTE_ARGS[@]}"}
step 6 "GeoJSON-Export" "$PYTHON" scripts/convert_to_geojson.py

echo ""
echo "=== 7. Validierung"
script_file ./run_validation.sh
status_step_begin 7 "7. Validierung"
VALIDATION_OK=true
# Das ganze REN+ und je Abgabe: rvn = Abgabe 1 (Radvorrangnetz), abgabe2/abgabe3 nach data/Berlin Bezirke.gpkg
VALIDATION_RC=0
# ren zuletzt: show, diff und history nehmen ohne Angabe den neuesten Lauf
for teilnetz in rvn abgabe2 abgabe3 ren; do
    echo "--- Validierung --teilnetz $teilnetz"
    ./run_validation.sh --teilnetz "$teilnetz" || VALIDATION_RC=1
done
if [[ "$VALIDATION_RC" == 0 ]]; then
    summary_add 7 "Validierung" "$(status_step_elapsed)" ok
    status_step_end
    echo "✓ 7. Validierung ($(status_fmt "$STATUS_STEP_SECS"))"
else
    VALIDATION_OK=false
    summary_add 7 "Validierung" "$(status_step_elapsed)" FEHLER
    status_step_end
    echo "❌ Validierung mit Fehlern (Ausgaben liegen trotzdem vor, Details oben)" >&2
fi

# Befahrungsbedarf: braucht Datensatz B aus Schritt 5; ein Fehler bricht die Lieferung nicht ab
echo ""
echo "=== 8. Befahrungsbedarf"
status_step_begin 8 "8. Befahrungsbedarf"
BEFAHRUNG_LOG="$(mktemp -t befahrung.XXXXXX)"
BEFAHRUNG_OK=true
# Ohne neue Prüfliste rechnet build.py mit der gespeicherten (download_pruefliste.py warnt dann nur)
if [[ "$DOWNLOAD" == true ]]; then
    "$PYTHON" ../befahrungsbedarf/download_pruefliste.py || true
fi
if "$PYTHON" ../befahrungsbedarf/build.py | tee "$BEFAHRUNG_LOG"; then
    summary_add 8 "Befahrungsbedarf" "$(status_step_elapsed)" ok
else
    BEFAHRUNG_OK=false
    summary_add 8 "Befahrungsbedarf" "$(status_step_elapsed)" Warnung
fi
status_step_end
BEFAHRUNG_HINT="$(tail -n 1 "$BEFAHRUNG_LOG")"
rm -f "$BEFAHRUNG_LOG"

if [[ "$VALIDATION_OK" == false ]]; then
    status_cleanup
    print_summary >&2
else
    print_summary
fi
echo ""
if [[ "$BEFAHRUNG_OK" == true ]]; then
    echo "$BEFAHRUNG_HINT"
else
    echo "⚠️  Befahrungsbedarf fehlgeschlagen (Details oben unter 8.), die Lieferdateien sind davon nicht betroffen"
fi
[[ "$VALIDATION_OK" == true ]] || exit 1
echo "Fertig in $(status_fmt "$(status_elapsed)"). Kopie nach tilda-static-data von Hand: ./3_publish_ergebnisse_tilda.sh"
