#!/bin/bash
# induktion.sh – RVN-Matching per Induktion + Stummelauflösung (README.md): Eingänge bauen, rechnen, Karte.
#
#   processing/induction-matching/induktion.sh <schritt> [argumente]
#
# Schritte (in dieser Reihenfolge; jeder einzeln aufrufbar):
#   rvn        RVN aus dem vorbereiteten REN+ (RVN_FGB, Standard processing/output/ren/ren_netz_details_combined.fgb,
#              processing/process_radnetz.sh bzw. scripts/prepare_ren_netz.py von main), nur radverkehrsnetz =
#              Radvorrangnetz -> abgleich_matching_rvn2026 (sql/10_rvn.sql; Knoten 0,01 m)
#   graph      Leiternetz abgleich_graph_rvn2026 (sql/20_graph.sql) aus bikegraph.* (graph-interface/bikegraph/graph.sh)
#              und dem RVN (Umkreis)
#   korrektur  korrigiertes RVN abgleich_matching_rvn2026_korr (sql/30 Einbahn -> beidrichtungs, sql/31 Einbahn-Kreise)
#   flaechen   Flächen des korrigierten RVN, fehlende Kanten -> abgleich_rvn_flaechen (sql/40)
#   hmm        HMM/Viterbi von main zum Vergleich: Datensätze B und C (tilda-static-data STAND) -> abgleich_hmm
#              (richtung für --hmm_tab, datensatz_c, b_osm_schnitte; sql/50)
#   lauf <schema> [--radius_m R --lon X --lat Y]
#              Matcher bauen (cargo build --release) und rechnen -> <schema> (muss mit abgleich_ beginnen);
#              ohne --radius_m ganz Berlin
#   karte <schema>
#              Martin-Ebenen aus dem Lauf -> abgleich_induktion_karte (sql/60; martin/induktion.yaml)
#   luecken [<schema>] [name=wert ...]
#              Lückensuche je Abschnitt (Zusammenhang des Leiternetzes im Band, ohne Induktion; sql/70)
#              -> abgleich_rvn_luecken (Standard); name=wert setzt psql-Variablen, z. B. radius_m=2500 lon=13.3501
#              lat=52.5145, knoten_m=45, ende_m=25, band_m=60
#
# Datenbank: ABGLEICH_PSQL (psql-Aufruf als ein String, z. B. "docker exec -i db psql -U postgres -d postgres") oder
#   psql "$MATCHING_PG" (libpq-Verbindung, Passwort über PGPASSWORD oder ~/.pgpass). rvn und hmm laden mit ogr2ogr und
#   brauchen MATCHING_PG.
# Umgebung: RVN_FGB; STATIC (tilda-static-data, Standard ~/Documents/tilda-static-data), STAND (Standard
#   7cc4a4e, Lauf vom 2026-12-14).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
SQL="$HERE/sql"

if [ -n "${ABGLEICH_PSQL:-}" ]; then
    read -r -a PSQL <<< "$ABGLEICH_PSQL"
elif [ -n "${MATCHING_PG:-}" ]; then
    PSQL=(psql "$MATCHING_PG")
else
    echo "ABGLEICH_PSQL oder MATCHING_PG fehlt" >&2; exit 1
fi
PSQL+=(-v ON_ERROR_STOP=1 -q -X -P pager=off)

sql() {  # sql <datei> [psql-argumente]: Datei über stdin (geht auch mit docker exec -i)
    local f="$1"; shift
    "${PSQL[@]}" "$@" < "$f" 2>&1 | { grep -v -e '^NOTICE' -e '^DETAIL' -e '^HINT' || true; }
}
pg() {
    [ -n "${MATCHING_PG:-}" ] || { echo "MATCHING_PG fehlt (ogr2ogr)" >&2; exit 1; }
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
    STATIC="${STATIC:-$HOME/Documents/tilda-static-data}"
    STAND="${STAND:-7cc4a4e}"
    TMP="$(mktemp -d)"
    trap 'rm -rf "$TMP"' EXIT
    lade() {  # lade <b|c> <tabelle> <fid-spalte> <geometrietyp>
        local f
        f="$(git -C "$STATIC" ls-tree -r --name-only "$STAND" | grep "infravelo-ren-datensatz-$1-fortlaufend/.*\.geojson\.gz$")"
        git -C "$STATIC" show "$STAND:$f" | gunzip > "$TMP/$1.geojson"
        ogr2ogr -f PostgreSQL "PG:$MATCHING_PG" "$TMP/$1.geojson" -overwrite -lco SCHEMA=abgleich_hmm -lco OVERWRITE=YES \
            -lco GEOMETRY_NAME=geom -lco FID="$3" -nln "$2" -nlt "$4" -t_srs EPSG:25833
        echo "   abgleich_hmm.$2 aus $STAND:$f"
    }
    echo "== HMM/Viterbi von main ($STAND)"
    "${PSQL[@]}" -c "CREATE SCHEMA IF NOT EXISTS abgleich_hmm"
    lade b datensatz_b ogc_fid MULTILINESTRING
    lade c datensatz_c id LINESTRING
    sql "$SQL/50_hmm.sql"
    ;;
lauf)
    [ $# -ge 1 ] || { echo "lauf <schema> [--radius_m R --lon X --lat Y]" >&2; exit 1; }
    ziel="$1"; shift
    case "$ziel" in abgleich_*) ;; *) echo "Schema muss mit abgleich_ beginnen: $ziel" >&2; exit 1 ;; esac
    (cd "$HERE" && cargo build --release -q)
    "$HERE/target/release/induction-matching" --schema "$ziel" ${@+"$@"}
    ;;
karte)
    [ $# -eq 1 ] || { echo "karte <schema>" >&2; exit 1; }
    echo "== Martin-Ebenen aus $1 -> abgleich_induktion_karte"
    sql "$SQL/60_karte.sql" -v lauf="$1"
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
    sed -n '2,30p' "$0" | sed 's/^# \{0,1\}//'
    [ -z "$schritt" ] || { echo "Unbekannter Schritt: $schritt" >&2; exit 1; }
    ;;
esac
