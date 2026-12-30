#!/bin/bash
# induction.sh – RVN-Matching per Wegsuche längs θ in Ringen, Ketten und Kreuzungen (README.md): Eingänge bauen, rechnen.
#
#   processing/induction-matching/induction.sh <schritt> [argumente]
#
# Ganze Kette in einem Aufruf (wie processing/2_process_tilda.sh für das HMM; eigene Kette neben main):
#   alles [<schema>] [--ab <1-7>] [-- <argumente für lauf>]
#              1 bikegraph (graph-interface/bikegraph/graph.sh: TILDA-Eingang und Topologie in bikegraph.*),
#              2 rvn, 3 graph, 4 korrektur, 5 flaechen, 6 lauf <schema>, 7 Datensätze A/B/C
#              (datensaetze_abc.sh mit assemble, Konvertierung und Aggregation von main aus diesem Repo, Tabellen
#              b_main/c_main; dann datensatz_a und export). Standard-Schema
#              abgleich_rvn_induktion. Ergebnis: Dateien wie von main, siehe export. --ab 6 = nur neu rechnen (Eingänge
#              vom letzten Mal, solange TILDA-Stand und RVN gleich sind).
#              Voraussetzungen: Datenbank mit den tilda-geo-Tabellen (public.routing, roads, bikelanes, roadsPathClasses),
#              Datenbank aus .env (siehe unten); vorbereitetes REN+ von main (processing/process_radnetz.sh, Schritt 3 von 2_process_tilda.sh)
#              und die Knotenpunkte (knotenpunkte/merge_bewertungen.py, Schritt 4; oder KNOTENPUNKTE=<gpkg>).
#
# Schritte (in dieser Reihenfolge; jeder einzeln aufrufbar):
#   rvn        RVN aus dem vorbereiteten REN+ (RVN_FGB, Standard processing/output/ren/ren_netz_details_combined.fgb,
#              processing/process_radnetz.sh bzw. scripts/prepare_ren_netz.py von main), nur radverkehrsnetz =
#              Radvorrangnetz -> abgleich_matching_rvn2026 (sql/10_rvn.sql; Knoten 0,01 m)
#   graph      Leiternetz abgleich_graph_rvn2026 (sql/20_graph.sql) aus bikegraph.* (graph-interface/bikegraph/graph.sh)
#              und dem RVN (Umkreis)
#   korrektur  korrigiertes RVN abgleich_matching_rvn2026_korr (sql/30 Einbahn -> beidrichtungs, sql/31 Einbahn-Kreise)
#   flaechen   Flächen des korrigierten RVN, fehlende Kanten -> abgleich_rvn_flaechen (sql/40)
#   hmm        HMM/Viterbi von main zum Vergleich: Datensatz B (tilda-static-data STAND) -> abgleich_hmm.richtung
#              (für --hmm_tab; sql/50)
#   lauf <schema> [--radius_m R --lon X --lat Y]
#              Matcher bauen (cargo build --release) und rechnen -> <schema> (muss mit abgleich_ beginnen);
#              ohne --radius_m ganz Berlin
#   datensatz_a <schema>
#              TILDA-Wege der Lösung je einmal mit den Merkmalen hauptweg, befahrbar, verbindung, baustelle -> <schema>.datensatz_a (sql/63)
#   export <schema>
#              Lieferdateien mit den Namen von main -> processing/output/induction-matching/<schema>/:
#              matched_tilda_ways.fgb (A = datensatz_a), snapping_converted_bikelanes.fgb (B), aggregated_rvn_final.gpkg (C),
#              B und C mit in_gruenanlage (braucht gruenanlagen/output/gruenanlagen.gpkg wie main),
#              je dazu .geojson.gz (scripts/convert_to_geojson.py von main); nach Schritt 7 von alles; am Ende notes
#   notes <schema>
#              Hinweise zum Lauf -> <schema>.notes (sql/64, sql/65) und processing/output/induction-matching/<schema>/notes.fgb
#              (EPSG:25833) und notes.geojson (EPSG:4326), Ebene notes, Spalte art: luecke (Lücken als gerade Linie von Weg
#              zu Weg), fussweg (Wegstücke auf Fußwegen ohne Radzugang), baustelle (Baustellen), treppe (Treppen),
#              gegen_einbahn (gegen eine OSM-Einbahn; nur diese Wegstücke fehlen in datensatz_a), anschluss_fehlt (Radweg endet ohne
#              Anschluss; nur nach lauf mit --ind_rechnung true)
#   luecken [<schema>] [name=wert ...]
#              Lückensuche je Abschnitt (Zusammenhang des Leiternetzes im Band; sql/70)
#              -> abgleich_rvn_luecken (Standard); name=wert setzt psql-Variablen, z. B. radius_m=2500 lon=13.3501
#              lat=52.5145, knoten_m=45, ende_m=25, band_m=60
#
# Datenbank: .env im Projekt-Root (Vorlage .env.example, nicht im Repo) mit DATABASE_HOST, DATABASE_PORT (Standard 5432),
#   DATABASE_USER, DATABASE_NAME, DATABASE_PASSWORD wie in der .env von tilda-geo; dort auch OSM_PBF
#   (OSM-Auszug .osm.pbf für Schritt 1 von alles, zum TILDA-Stand passend) und bei Bedarf PY, RVN_FGB, KNOTENPUNKTE. Schon gesetzte Umgebungsvariablen gehen vor. Das Skript bildet daraus MATCHING_PG und PGPASSWORD, die
#   die Programme von main lesen (graph.sh, map-matching --pg); ist MATCHING_PG schon gesetzt, gilt es statt DATABASE_*.
#   ABGLEICH_PSQL (psql-Aufruf als ein String, z. B. "docker exec -i db psql -U postgres -d postgres") ersetzt nur psql;
#   alles, rvn und hmm brauchen die Verbindung selbst (ogr2ogr).
# Umgebung: OSM_PBF; RVN_FGB; PY (Python mit geopandas, Standard .venv im Projekt-Root); KNOTENPUNKTE; STATIC
#   (Checkout von tilda-static-data, Standard neben diesem Repo), STAND (Standard 7cc4a4e, Lauf vom 2026-12-14).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
SQL="$HERE/sql"

case "${1:-}" in ""|-h|--help) sed -n '2,/^set /p' "$0" | grep '^#' | sed 's/^# \{0,1\}//'; exit 0 ;; esac

# .env im Projekt-Root: nur die eigenen Namen lesen (dort stehen auch andere Geheimnisse), nichts davon ausführen
if [ -f "$REPO/.env" ]; then
    while IFS= read -r zeile || [ -n "$zeile" ]; do
        case "$zeile" in *=*) ;; *) continue ;; esac
        name="$(printf '%s' "${zeile%%=*}" | tr -d '[:space:]')"
        case "$name" in DATABASE_HOST|DATABASE_PORT|DATABASE_USER|DATABASE_NAME|DATABASE_PASSWORD|OSM_PBF|PY|RVN_FGB|KNOTENPUNKTE) ;; *) continue ;; esac
        [ -z "${!name:-}" ] || continue
        wert="$(printf '%s' "${zeile#*=}" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'\$/\1/")"
        case "$wert" in "~/"*) wert="$HOME/${wert#??}" ;; esac
        [ -z "$wert" ] || export "$name=$wert"
    done < "$REPO/.env"
fi
if [ -z "${MATCHING_PG:-}" ] && [ -n "${DATABASE_HOST:-}" ] && [ -n "${DATABASE_USER:-}" ] && [ -n "${DATABASE_NAME:-}" ]; then
    export MATCHING_PG="host=$DATABASE_HOST port=${DATABASE_PORT:-5432} dbname=$DATABASE_NAME user=$DATABASE_USER"
    if [ -n "${DATABASE_PASSWORD:-}" ]; then export PGPASSWORD="$DATABASE_PASSWORD"; fi
fi
DB_FEHLT="Datenbank fehlt: DATABASE_HOST, DATABASE_USER, DATABASE_NAME, DATABASE_PASSWORD in $REPO/.env eintragen (Vorlage .env.example)"

if [ -n "${ABGLEICH_PSQL:-}" ]; then
    read -r -a PSQL <<< "$ABGLEICH_PSQL"
elif [ -n "${MATCHING_PG:-}" ]; then
    PSQL=(psql "$MATCHING_PG")
else
    echo "$DB_FEHLT" >&2; exit 1
fi
PSQL+=(-v ON_ERROR_STOP=1 -q -X -P pager=off)

sql() {  # sql <datei> [psql-argumente]: Datei über stdin (geht auch mit docker exec -i), davor die Funktion zusammenhang()
    local f="$1"; shift
    cat "$SQL/00_zusammenhang.sql" "$f" | "${PSQL[@]}" "$@" 2>&1 | { grep -v -e '^NOTICE' -e '^DETAIL' -e '^HINT' || true; }
}
pg() {
    [ -n "${MATCHING_PG:-}" ] || { echo "$DB_FEHLT" >&2; exit 1; }
}
hat() {  # hat <schema> <tabelle> ...: alle Tabellen da?
    local s="$1" t; shift
    for t in "$@"; do
        [ "$("${PSQL[@]}" -At -c "SELECT to_regclass('$s.$t') IS NOT NULL")" = t ] || return 1
    done
}
hinweise() {  # hinweise <schema>: Tabelle notes; anschluss_fehlt nur mit der Rechnung je Weg
    sql "$SQL/64_notes.sql" -v lauf="$1"
    if hat "$1" rechnung; then
        sql "$SQL/65_fehlende_anschluesse.sql" -v lauf="$1"
    else
        echo "   ohne anschluss_fehlt: $1.rechnung fehlt (lauf mit --ind_rechnung true)" >&2
    fi
}
schema_ok() {
    case "$1" in abgleich_*) ;; *) echo "Schema muss mit abgleich_ beginnen: $1" >&2; exit 1 ;; esac
    case "$1" in *[!a-z0-9_]*) echo "Schema nur aus a-z, 0-9 und _: $1" >&2; exit 1 ;; esac
}

schritt="${1:-}"
[ $# -gt 0 ] && shift
case "$schritt" in
rvn)
    pg
    FGB="${RVN_FGB:-$REPO/processing/output/ren/ren_netz_details_combined.fgb}"
    [ -f "$FGB" ] || { echo "Fehlt: $FGB" >&2; exit 1; }
    echo "== RVN aus $FGB"
    "${PSQL[@]}" -c "CREATE SCHEMA IF NOT EXISTS abgleich_matching_rvn2026"
    ogr2ogr -f PostgreSQL "PG:$MATCHING_PG" "$FGB" -nln abgleich_matching_rvn2026.reference_raw -overwrite \
        -where "radverkehrsnetz = 'Radvorrangnetz'" \
        -lco GEOMETRY_NAME=geom -lco FID=ogc_fid -lco SPATIAL_INDEX=NONE -lco LAUNDER=NO
    sql "$SQL/10_rvn.sql" -v node_tolerance_m=0.01
    "${PSQL[@]}" -At -c "SELECT 'Kanten ' || count(*) || ', Einbahn ' || count(*) FILTER (WHERE verkehrsrichtung IN ('R', 'G'))
                         FROM abgleich_matching_rvn2026.reference_edges"
    echo "Danach: graph (Umkreis um das RVN), korrektur, flaechen"
    ;;
graph)
    echo "== Leiternetz abgleich_graph_rvn2026"
    sql "$SQL/20_graph.sql"
    sql "$SQL/21_hinweis_leiter.sql"
    "${PSQL[@]}" -At -c "SELECT 'Kanten ' || count(*) FROM abgleich_graph_rvn2026.g"
    ;;
korrektur)
    echo "== korrigiertes RVN abgleich_matching_rvn2026_korr"
    sql "$SQL/30_rvn_korrekturen.sql"
    sql "$SQL/31_rvn_einbahn_kreise.sql"
    ;;
flaechen)
    echo "== Flächen abgleich_rvn_flaechen"
    sql "$SQL/40_rvn_flaechen.sql"
    ;;
hmm)
    pg
    STATIC="${STATIC:-$REPO/../tilda-static-data}"
    [ -d "$STATIC" ] || { echo "$STATIC fehlt (Checkout von tilda-static-data neben dem Repo) oder STATIC setzen" >&2; exit 1; }
    STAND="${STAND:-7cc4a4e}"
    TMP="$(mktemp -d)"
    trap 'rm -rf "$TMP"' EXIT
    echo "== HMM/Viterbi von main ($STAND)"
    "${PSQL[@]}" -c "CREATE SCHEMA IF NOT EXISTS abgleich_hmm"
    f="$(git -C "$STATIC" ls-tree -r --name-only "$STAND" | grep "infravelo-ren-datensatz-b-fortlaufend/.*\.geojson\.gz$")"
    git -C "$STATIC" show "$STAND:$f" | gunzip > "$TMP/b.geojson"
    ogr2ogr -f PostgreSQL "PG:$MATCHING_PG" "$TMP/b.geojson" -overwrite -lco SCHEMA=abgleich_hmm -lco OVERWRITE=YES \
        -lco GEOMETRY_NAME=geom -lco FID=ogc_fid -nln datensatz_b -nlt MULTILINESTRING -t_srs EPSG:25833
    echo "   abgleich_hmm.datensatz_b aus $STAND:$f"
    sql "$SQL/50_hmm.sql"
    ;;
lauf)
    [ $# -ge 1 ] || { echo "lauf <schema> [--radius_m R --lon X --lat Y]" >&2; exit 1; }
    ziel="$1"; shift
    case "$ziel" in abgleich_*) ;; *) echo "Schema muss mit abgleich_ beginnen: $ziel" >&2; exit 1 ;; esac
    (cd "$HERE" && cargo build --release -q)
    "$HERE/target/release/induction-matching" --schema "$ziel" ${@+"$@"}
    ;;
alles)
    ziel="abgleich_rvn_induktion"; ab=1; lauf_args=()
    case "${1:-}" in abgleich_*) ziel="$1"; shift ;; esac
    while [ $# -gt 0 ]; do
        case "$1" in
            --ab) ab="$2"; shift 2 ;;
            --) shift; lauf_args=("$@"); break ;;
            *) echo "alles [<schema>] [--ab <1-7>] [-- <argumente für lauf>]: $1" >&2; exit 1 ;;
        esac
    done
    case "$ab" in [1-7]) ;; *) echo "--ab: 1 bis 7" >&2; exit 1 ;; esac
    schema_ok "$ziel"
    pg
    PY="${PY:-$REPO/.venv/bin/python}"
    KP="${KNOTENPUNKTE:-$REPO/knotenpunkte/output/knotenpunkte_abgabe.gpkg}"
    FGB="${RVN_FGB:-$REPO/processing/output/ren/ren_netz_details_combined.fgb}"
    # Voraussetzungen vor dem ersten Schritt prüfen, nicht erst mittendrin
    if ! psql -w "$MATCHING_PG" -X -At -c "SELECT 1" > /dev/null 2>&1; then
        echo "Keine Verbindung zur Datenbank ($MATCHING_PG): DATABASE_* in $REPO/.env prüfen" >&2; exit 1
    fi
    fehlt=""
    for w in ogr2ogr cargo; do command -v "$w" > /dev/null || fehlt="$fehlt\n  $w fehlt"; done
    if [ "$ab" -gt 1 ] && [ "$ab" -le 6 ] && ! hat bikegraph edges input_edges; then
        fehlt="$fehlt\n  bikegraph.* fehlt: ohne --ab oder mit --ab 1 starten"
    elif [ "$ab" -gt 5 ] && [ "$ab" -le 6 ] && ! hat abgleich_graph_rvn2026 g; then
        fehlt="$fehlt\n  abgleich_graph_rvn2026.g fehlt: mit --ab 2 starten"
    fi
    if [ "$ab" -eq 7 ] && ! hat "$ziel" abschnitt alternative_leiter knoten_route; then
        fehlt="$fehlt\n  Lauf $ziel fehlt: mit --ab 6 starten"
    fi
    if [ "$ab" -le 1 ] && [ "$("${PSQL[@]}" -At -c "SELECT to_regclass('public.routing') IS NOT NULL")" != t ]; then
        fehlt="$fehlt\n  public.routing (tilda-geo) fehlt in der Datenbank"
    fi
    if [ "$ab" -le 1 ] && [ "${SKIP_OSM:-false}" != true ]; then
        if [ -z "${OSM_PBF:-}" ]; then
            fehlt="$fehlt\n  OSM_PBF fehlt: OSM-Auszug (.osm.pbf) in $REPO/.env eintragen (Vorlage .env.example)"
        elif [ ! -f "$OSM_PBF" ]; then
            fehlt="$fehlt\n  OSM_PBF: Datei $OSM_PBF fehlt"
        fi
    fi
    if [ "$ab" -le 2 ] && [ ! -f "$FGB" ]; then
        fehlt="$fehlt\n  $FGB fehlt: processing/process_radnetz.sh (Schritt 3 von 2_process_tilda.sh) oder RVN_FGB"
    fi
    if [ "$ab" -le 7 ]; then
        [ -f "$KP" ] || fehlt="$fehlt\n  $KP fehlt: knotenpunkte/merge_bewertungen.py (Schritt 4 von 2_process_tilda.sh) oder KNOTENPUNKTE"
        [ -x "$PY" ] || fehlt="$fehlt\n  $PY fehlt (Python-Umgebung im Projekt-Root, processing/README.md) oder PY"
        if [ ! -f "$REPO/ren-network/output/ren_netz.gpkg" ] && [ ! -f "$REPO/processing/output/bus_stops_on_ren.fgb" ]; then
            fehlt="$fehlt\n  Bushaltestellen: ren-network/output/ren_netz.gpkg (1_build_ren_netz.sh) oder processing/output/bus_stops_on_ren.fgb fehlt"
        fi
    fi
    if [ -n "$fehlt" ]; then printf "Voraussetzungen fehlen:%b\n" "$fehlt" >&2; exit 1; fi
    t0=$(date +%s)
    tick() { echo "   ($1 nach $(( $(date +%s) - t0 )) s)"; }
    [ "$ab" -le 1 ] && { echo "=== 1 bikegraph"; "$REPO/graph-interface/bikegraph/graph.sh"; tick 1; }
    [ "$ab" -le 2 ] && { echo "=== 2 rvn"; "$0" rvn; tick 2; }
    [ "$ab" -le 3 ] && { echo "=== 3 graph"; "$0" graph; tick 3; }
    [ "$ab" -le 4 ] && { echo "=== 4 korrektur"; "$0" korrektur; tick 4; }
    [ "$ab" -le 5 ] && { echo "=== 5 flaechen"; "$0" flaechen; tick 5; }
    [ "$ab" -le 6 ] && { echo "=== 6 lauf $ziel"; "$0" lauf "$ziel" ${lauf_args[@]+"${lauf_args[@]}"}; tick 6; }
    if [ "$ab" -le 7 ]; then
        echo "=== 7 Datensätze A/B/C"
        (cd "$REPO/processing/map-matching" && cargo build --release -q)
        # Bushaltestellen am REN+ wie Schritt 3 von execute_processing.sh (OSM-Cache); ohne REN+ die vorhandene Datei
        if [ -f "$REPO/ren-network/output/ren_netz.gpkg" ]; then
            (cd "$REPO/processing" && "$PY" scripts/prepare_bus_stops.py)
        else
            echo "   ren-network/output/ren_netz.gpkg fehlt: vorhandene processing/output/bus_stops_on_ren.fgb"
        fi
        KNOTENPUNKTE="$KP" PY="$PY" "$HERE/datensaetze_abc.sh" "$ziel" "$REPO"
        "$0" datensatz_a "$ziel"
        PY="$PY" "$0" export "$ziel"
        tick 7
    fi
    echo "Fertig: $ziel, Datensätze unter processing/output/induction-matching/$ziel"
    ;;
datensatz_a)
    [ $# -eq 1 ] || { echo "datensatz_a <schema>" >&2; exit 1; }
    schema_ok "$1"
    if ! hat "$1" abschnitt alternative_leiter knoten_route; then
        echo "$1: Tabellen abschnitt/alternative_leiter/knoten_route fehlen, erst induction.sh lauf" >&2; exit 1
    fi
    hat abgleich_rvn_flaechen kanten || { echo "abgleich_rvn_flaechen fehlt: erst induction.sh flaechen" >&2; exit 1; }
    # Wegstücke der Hinweise fehlen in A, daher notes vorher neu
    hinweise "$1"
    hat abgleich_graph_rvn2026 hinweis_leiter || sql "$SQL/21_hinweis_leiter.sql"
    echo "== Alternativen ohne Wegarten der Hinweise -> $1.alternative_rein"
    sql "$SQL/62_alternativen.sql" -v lauf="$1"
    echo "== Datensatz A mit Herkunft -> $1.datensatz_a"
    sql "$SQL/63_datensatz_a.sql" -v lauf="$1"
    "${PSQL[@]}" -At -F ' | ' -c "SELECT 'hauptweg ' || hauptweg, 'befahrbar ' || befahrbar, 'verbindung ' || verbindung, 'baustelle ' || baustelle, count(*) || ' Zeilen', round(sum(laenge_m) / 1000, 1) || ' km'
                                  FROM $1.datensatz_a GROUP BY hauptweg, befahrbar, verbindung, baustelle ORDER BY hauptweg DESC, befahrbar DESC, verbindung, baustelle"
    ;;
export)
    [ $# -eq 1 ] || { echo "export <schema>" >&2; exit 1; }
    schema_ok "$1"
    PY="${PY:-$REPO/.venv/bin/python}"
    OUT="$REPO/processing/output/induction-matching/$1"
    B="$OUT/post/converted.fgb"; C="$OUT/post/aggregated.gpkg"
    [ -x "$PY" ] || { echo "$PY fehlt (Python-Umgebung im Projekt-Root) oder PY setzen" >&2; exit 1; }
    for f in "$B" "$C"; do
        [ -f "$f" ] || { echo "$f fehlt: erst induction.sh alles $1 --ab 7" >&2; exit 1; }
    done
    GRUEN="$REPO/gruenanlagen/output/gruenanlagen.gpkg"
    [ -f "$GRUEN" ] || { echo "$GRUEN fehlt (Grünanlagen für in_gruenanlage): im Projekt-Root $PY data/download_inputs.py" >&2; exit 1; }
    hat "$1" datensatz_a || "$0" datensatz_a "$1"
    echo "== Lieferdateien -> $OUT"
    TMP="$(mktemp -d)"
    trap 'rm -rf "$TMP"' EXIT
    # A über CSV mit festen Typen: geht auch, wenn die Datenbank nur über ABGLEICH_PSQL erreichbar ist
    "${PSQL[@]}" -c "COPY (SELECT tilda_id, data_source, fuehr, verkehrsri, hauptweg::int, befahrbar::int, verbindung::int, baustelle::int, umweg_m, laenge_m, weg_m, gewonnen_m,
                                  ST_AsText(geom) AS wkt FROM $1.datensatz_a ORDER BY id) TO STDOUT (FORMAT csv, HEADER)" > "$TMP/a.csv"
    echo '"String","String","String","String","Integer(Boolean)","Integer(Boolean)","Integer(Boolean)","Integer(Boolean)","Real","Real","Real","Real","WKT"' > "$TMP/a.csvt"
    ogr2ogr -f FlatGeobuf "$TMP/matched_tilda_ways.fgb" "$TMP/a.csv" -oo EMPTY_STRING_AS_NULL=YES -oo KEEP_GEOM_COLUMNS=NO \
        -a_srs EPSG:25833 -nlt MULTILINESTRING -nln gematchte_wege
    # B und C ohne hmm_*: die Felder schreibt der Schritt von main immer, hier gibt es nur einen Kandidaten. GPKG, weil sich
    # FlatGeobuf nicht ändern lässt
    ogr2ogr -f GPKG "$TMP/b.gpkg" "$B" -nln converted
    ogr2ogr -f GPKG "$TMP/aggregated_rvn_final.gpkg" "$C" -nln aggregated_rvn_final
    for f in hmm_konfidenz hmm_regel hmm_kandidaten; do
        ogrinfo -q "$TMP/b.gpkg" -sql "ALTER TABLE converted DROP COLUMN $f"
        ogrinfo -q "$TMP/aggregated_rvn_final.gpkg" -sql "ALTER TABLE aggregated_rvn_final DROP COLUMN $f"
    done
    ogr2ogr -f FlatGeobuf "$TMP/snapping_converted_bikelanes.fgb" "$TMP/b.gpkg" -nln converted
    # in_gruenanlage in B und C mit der Funktion von main (dort Schritt 5)
    "$PY" -c 'import sys; sys.path.insert(0, sys.argv[1] + "/scripts"); import flag_gruenanlagen as f
flaechen = f.gruenanlagen.lies_flaechen(sys.argv[2])
for pfad in sys.argv[3:]: f.flagge_datei(pfad, flaechen)' \
        "$REPO/processing" "$GRUEN" "$TMP/snapping_converted_bikelanes.fgb" "$TMP/aggregated_rvn_final.gpkg"
    # GeoJSON (WGS84, .gz) mit dem Skript von main, samt dessen Prüfung der Netzattribute; erst danach alles ersetzen
    for f in matched_tilda_ways.fgb snapping_converted_bikelanes.fgb aggregated_rvn_final.gpkg; do
        (cd "$REPO/processing" && "$PY" scripts/convert_to_geojson.py --input "$TMP/$f" --output "$TMP/${f%.*}.geojson") \
            > "$TMP/geojson.log" 2>&1 || { cat "$TMP/geojson.log" >&2; exit 1; }
        [ -f "$TMP/${f%.*}.geojson.gz" ] || { cat "$TMP/geojson.log" >&2; echo "GeoJSON zu $f fehlt" >&2; exit 1; }
    done
    for f in matched_tilda_ways.fgb snapping_converted_bikelanes.fgb aggregated_rvn_final.gpkg \
             matched_tilda_ways.geojson.gz snapping_converted_bikelanes.geojson.gz aggregated_rvn_final.geojson.gz; do
        mv -f "$TMP/$f" "$OUT/$f"
        echo "   $f"
    done
    "$0" notes "$1"
    ;;
notes)
    [ $# -eq 1 ] || { echo "notes <schema>" >&2; exit 1; }
    schema_ok "$1"
    hat "$1" pfad richtung sprung || { echo "$1: Lauf fehlt (pfad, richtung, sprung)" >&2; exit 1; }
    hat abgleich_rvn_flaechen kanten || { echo "abgleich_rvn_flaechen fehlt: erst induction.sh flaechen" >&2; exit 1; }
    OUT="$REPO/processing/output/induction-matching/$1"
    mkdir -p "$OUT"
    echo "== Hinweise -> $1.notes, $OUT/notes.fgb, notes.geojson"
    hinweise "$1"
    NT="$(mktemp -d)"
    # über CSV mit festen Typen wie Datensatz A (geht auch nur mit ABGLEICH_PSQL)
    "${PSQL[@]}" -c "COPY (SELECT art, rvn_id, ri, rvn, element_nr, strassenname, laenge_m, nur_luecke::int, osm_id, tilda_road, osm_highway, fuehr, osm_node, ersparnis,
                                  ST_AsText(geom) AS wkt FROM $1.notes ORDER BY id) TO STDOUT (FORMAT csv, HEADER)" \
        > "$NT/notes.csv"
    echo '"String","Integer64","Integer","String","String","String","Real","Integer(Boolean)","Integer64","String","String","String","Integer64","Real","WKT"' \
        > "$NT/notes.csvt"
    ogr2ogr -f FlatGeobuf "$NT/notes.fgb" "$NT/notes.csv" -oo EMPTY_STRING_AS_NULL=YES -oo KEEP_GEOM_COLUMNS=NO \
        -a_srs EPSG:25833 -nlt LINESTRING -nln notes
    ogr2ogr -f GeoJSON "$NT/notes.geojson" "$NT/notes.fgb" -t_srs EPSG:4326 -lco RFC7946=YES -nln notes
    mv -f "$NT/notes.fgb" "$OUT/notes.fgb"
    mv -f "$NT/notes.geojson" "$OUT/notes.geojson"
    rm -rf "$NT"
    "${PSQL[@]}" -At -F ' | ' -c "SELECT art, count(*) || ' Stellen', round(sum(laenge_m) / 1000, 1) || ' km' FROM $1.notes GROUP BY art ORDER BY art"
    ;;
luecken)
    ziel="abgleich_rvn_luecken"
    case "${1:-}" in abgleich_*) ziel="$1"; shift ;; esac
    vars=()
    for a in ${@+"$@"}; do
        case "$a" in *=*) vars+=(-v "$a") ;; *) echo "luecken [<schema>] [name=wert ...]: $a" >&2; exit 1 ;; esac
    done
    echo "== Lückensuche je Abschnitt -> $ziel"
    sql "$SQL/70_luecken.sql" -v schema="$ziel" ${vars[@]+"${vars[@]}"} | { grep -v '^Time:' || true; }
    ;;
*)
    sed -n '2,/^set /p' "$0" | grep '^#' | sed 's/^# \{0,1\}//'
    [ -z "$schritt" ] || { echo "Unbekannter Schritt: $schritt" >&2; exit 1; }
    ;;
esac
