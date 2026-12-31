#!/bin/bash
# graph.sh – Radnetz-Graph: Eingang (TILDA-Objekte mit übersetzten Attributen) und Topologie (README.md).
#
#   MATCHING_PG="host=… port=… dbname=… user=…" PGPASSWORD=… OSM_PBF=<auszug.osm.pbf> ./graph-interface/bikegraph/graph.sh
#
# Teil von processing/induction-matching/induction.sh alles; das liest Datenbank und OSM_PBF aus .env im Projekt-Root.
#
# Voraussetzung in derselben Datenbank: tilda-geo public.routing, public.roads, public.bikelanes, public."roadsPathClasses".
# Danach: processing/induction-matching/induction.sh graph.
#
# Umgebungsvariablen:
#   OSM_PBF     OSM-Auszug für die Knotenlisten (nötig außer mit SKIP_OSM=true); muss zum Datenstand der TILDA-Tabellen
#               passen. SKIP_OSM=true behält die Knotenlisten aus dem letzten Lauf.
# Optional:
#   SKIP_INPUT  true: Eingang (bikegraph.input_edges) aus dem letzten Lauf behalten
#   JOBS        parallele Sitzungen der Eingangsübersetzung (Standard 8)
#
# Schritte:
#   0. Eingang    sql/04, sql/05          je TILDA-Objekt (Weg oder Seitenobjekt) eine Zeile mit übersetzten Attributen
#                                         -> bikegraph.input_edges
#   1. Topologie  osm_nodes.py, sql/20    ein Graph aller highway-Wege aus den OSM-Knotenlisten; Netz und Richtungen aus
#                                         public.routing -> bikegraph.edges, tilda, side_objects
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
JOBS="${JOBS:-8}"

: "${MATCHING_PG:?MATCHING_PG fehlt}"
if [ "${SKIP_OSM:-false}" != true ]; then
    : "${OSM_PBF:?OSM_PBF fehlt (OSM-Auszug .osm.pbf, Vorlage .env.example)}"
    [ -f "$OSM_PBF" ] || { echo "OSM_PBF: Datei fehlt: $OSM_PBF" >&2; exit 1; }
fi
PSQL=(psql "$MATCHING_PG" -v ON_ERROR_STOP=1 -q -P pager=off)
T=$(date +%s.%N)
# tick <Schritt>: Dauer seit dem letzten tick
tick() { local n; n=$(date +%s.%N); printf "   [%5.1f s] %s\n" "$(echo "$n - $T" | bc)" "$1"; T=$n; }

if [ "${SKIP_INPUT:-false}" != true ]; then
    echo "== 0. Eingang aus den TILDA-Tabellen"
    # Übersetzung auf JOBS Sitzungen verteilt (sql/04: vorbereiten, rechnen je Teil, abschluss)
    "${PSQL[@]}" -v schritt=vorbereiten -f "$SCRIPT_DIR/sql/04_input.sql" 2>&1 | grep -v NOTICE || true
    pids=()
    for ((i = 0; i < JOBS; i++)); do
        "${PSQL[@]}" -v schritt=rechnen -v teil="$i" -v teile="$JOBS" -f "$SCRIPT_DIR/sql/04_input.sql" &
        pids+=($!)
    done
    for p in "${pids[@]}"; do wait "$p" || { echo "sql/04: ein Teil ist fehlgeschlagen" >&2; exit 1; }; done
    "${PSQL[@]}" -v schritt=abschluss -f "$SCRIPT_DIR/sql/04_input.sql" 2>&1 | grep -v NOTICE
    # Fahrrad-Zugang aus dem TILDA-Routing (routing_access_bicycle, nutz_beschr wie cycling_restriction von main)
    "${PSQL[@]}" -f "$SCRIPT_DIR/sql/04b_routing_zugang.sql" 2>&1 | grep -v NOTICE
    # Verbindungsstücke (cyclewayLink) übernehmen die Werte des Wegs, von dem sie kommen
    "${PSQL[@]}" -f "$SCRIPT_DIR/sql/04c_verbindungsstuecke.sql" 2>&1 | grep -v NOTICE
    "${PSQL[@]}" -f "$SCRIPT_DIR/sql/05_input.sql" 2>&1 | grep -v NOTICE
    tick "0 Eingang"
fi
if [ "${SKIP_OSM:-false}" != true ]; then
    echo "== 1. Topologie: Knotenlisten aus $OSM_PBF"
    python3 "$SCRIPT_DIR/osm_nodes.py" "$OSM_PBF" | "${PSQL[@]}" 2>&1 | grep -v NOTICE || true
    tick "1 Knotenlisten"
fi
echo "== 1. Topologie: Gesamtgraph"
"${PSQL[@]}" -f "$SCRIPT_DIR/sql/20_topology.sql" 2>&1 | grep -v NOTICE
tick "20 Topologie"
