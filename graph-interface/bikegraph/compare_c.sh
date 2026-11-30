#!/bin/bash
# compare_c.sh – fallweiser Vergleich zweier Ergebnisse (Datensatz C, aggregated.gpkg) gegen die OSM-Daten.
#
#   MATCHING_PG=… PGPASSWORD=… ./graph-interface/bikegraph/compare_c.sh <baseline.gpkg> <kandidat.gpkg> <faelle.csv>
#
# Lädt beide nach bikegraph.c_base / bikegraph.c_cand, bewertet jede Kanten-Richtung mit anderer Führungsform
# (sql/70_compare_c.sql) und schreibt die Fälle mit Urteil, Kennzahlen und Lage (lat/lon, TILDA-Link) als CSV.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BASE="$1"; CAND="$2"; CSV="$3"
: "${MATCHING_PG:?MATCHING_PG fehlt}"
# Datensatz C (eine Ebene mit beiden Richtungen; ältere Dateien: hinrichtung, gegenrichtung) -> Tabelle, alle Ebenen
lade_c() {
    local mode=(-overwrite -lco GEOMETRY_NAME=geom)
    while IFS= read -r layer; do
        ogr2ogr -f PostgreSQL "PG:$MATCHING_PG" "$1" "$layer" -nln "$2" "${mode[@]}" -nlt MULTILINESTRING -t_srs EPSG:25833
        mode=(-append)
    done < <(ogrinfo -ro -q "$1" | sed -n 's/^[0-9]*: \(.*\) (.*)$/\1/p; s/^[0-9]*: \([^(]*\)$/\1/p')
}
lade_c "$BASE" bikegraph.c_base
lade_c "$CAND" bikegraph.c_cand
psql "$MATCHING_PG" -v ON_ERROR_STOP=1 -q -P pager=off -v base=bikegraph.c_base -v cand=bikegraph.c_cand \
    -v out=bikegraph.c_faelle -v lage_m=20 -f "$SCRIPT_DIR/sql/70_compare_c.sql"
psql "$MATCHING_PG" -v ON_ERROR_STOP=1 -q -c "\copy (SELECT *, 'http://127.0.0.1:5173/regionen/infravelo?map=18/' || round(lat::numeric, 5) || '/' || round(lon::numeric, 5) AS lokal FROM bikegraph.c_faelle ORDER BY urteil, m DESC) TO '$CSV' WITH CSV HEADER"
echo "$CSV"
