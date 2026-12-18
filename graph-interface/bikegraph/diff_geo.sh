#!/usr/bin/env bash
# diff_geo.sh – geometrischer Vergleich zweier Datensätze B oder C, unabhängig von element_nr und der Teilung der Kanten
# (sql/80_diff_geo.sql). Für Vergleiche über RVN-Stände hinweg, in denen Kanten umbenannt oder anders geteilt sind
# (z. B. Lieferung 2025 gegen einen Lauf von heute).
#
#   MATCHING_PG=… PGPASSWORD=… ./graph-interface/bikegraph/diff_geo.sh <a> <b> <name> [<ausgabe-ordner>]
#
#   <a>, <b>   Datensatz B oder C, jedes OGR-Format; .gz wird über /vsigzip gelesen. Alle Ebenen der Datei werden geladen
#              (Datensatz C bis 2026-11: hinrichtung, gegenrichtung). Nötige Spalten: element_nr, ri, fuehr, pflicht, breite, ofm,
#              farbe, protek, trennstreifen, nutz_beschr. Dazu verglichen, wenn beide Seiten sie haben: verkehrsri,
#              zustand_nach_osm, tempolimit_nach_osm (Datensatz B und C; fehlt eine auf einer Seite, wird sie nicht verglichen;
#              Shapefile-Namen auf 10 Zeichen gekürzt, z. B. zustand_na und tempolimit, werden erkannt).
#   <name>     a-z, 0-9, _; Tabellen diff.<name>_*, Dateien <name>.*
#
# Umgebung: LABEL_A, LABEL_B (Namen der Seiten in Text und Spalten, Standard a und b), SAMPLE_M (Stücklänge, Standard 5),
# TOL_M (Abstand zum Gegenstück, Standard 2), MAX_WINKEL (Richtungsabweichung in Grad, Standard 45),
# BREITE_MISCH (Standard 0: eine andere Breite gilt nicht als Änderung, wenn beide Seiten Mischverkehr mit motorisiertem
# Verkehr sind, weil dort 2026 die Fahrbahnbreite neu eingetragen ist; 1: auch dort vergleichen),
# MIN_M (Mindestlänge eines Abschnitts in Metern, Standard 50: kürzere Abschnitte fehlen in allen Ausgaben).
#
# Verfahren: beide Datensätze in Stücke von SAMPLE_M m mit Fahrtrichtung (ri 0 in Digitalisierungsrichtung, ri 1
# umgekehrt); je Stück das nächste Stück der anderen Seite bis TOL_M m mit höchstens MAX_WINKEL Grad Richtungsabweichung.
# Gepaarte Stücke werden in den acht Attributen und, soweit beide Seiten sie haben, in verkehrsri, zustand_nach_osm und
# tempolimit_nach_osm verglichen (Breite als Zahl, 2 = 2.0), gleiche Nachbarstücke je Kante und
# Richtung von A zu Abschnitten zusammengefasst.
#
# Ausgang (Ordner): <name>.geojson (WGS84, simplestyle-Farben: orange Attribute anders, rot nur in A, blau nur in B;
# für Placemark, geojson.io), <name>.gpkg (EPSG:25833), <name>_tilda.geojson (für TILDA: ohne simplestyle-Felder, je
# Abschnitt nur die Attribute, die sich unterscheiden; sql/81_diff_geo_tilda.sql), <name>_zusammenfassung.csv,
# <name>_unterschiede.csv (km je Unterschied). Tabellen diff.<name>_stuecke, _paare, _diff, _zusammenfassung.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
[ $# -ge 3 ] || { sed -n '2,30p' "$0" >&2; exit 1; }
A="$1"; B="$2"; NAME="$3"; DIR="${4:-.}"
LABEL_A="${LABEL_A:-a}"; LABEL_B="${LABEL_B:-b}"
SAMPLE_M="${SAMPLE_M:-5}"; TOL_M="${TOL_M:-2}"; MAX_WINKEL="${MAX_WINKEL:-45}"; BREITE_MISCH="${BREITE_MISCH:-0}"; MIN_M="${MIN_M:-50}"
[[ "$MIN_M" =~ ^[0-9]+$ ]] || { echo "MIN_M nur ganze Meter" >&2; exit 1; }
case "$BREITE_MISCH" in 0) BREITE_MISCH_SQL=false ;; 1) BREITE_MISCH_SQL=true ;; *) echo "BREITE_MISCH nur 0 oder 1" >&2; exit 1 ;; esac
[[ "$NAME" =~ ^[a-z_][a-z0-9_]*$ ]] || { echo "Name nur a-z, 0-9, _" >&2; exit 1; }
for l in "$LABEL_A" "$LABEL_B"; do [[ "$l" =~ ^[a-z0-9_]+$ ]] || { echo "LABEL_A/LABEL_B nur a-z, 0-9, _" >&2; exit 1; }; done
[ "$LABEL_A" != "$LABEL_B" ] || { echo "LABEL_A und LABEL_B müssen verschieden sein" >&2; exit 1; }
: "${MATCHING_PG:?MATCHING_PG fehlt}"
mkdir -p "$DIR"
PSQL=(psql "$MATCHING_PG" -v ON_ERROR_STOP=1 -q -P pager=off)
"${PSQL[@]}" -c "CREATE SCHEMA IF NOT EXISTS diff"

ogr_pfad() { case "$1" in *.gz) echo "/vsigzip/$1" ;; *) echo "$1" ;; esac; }

# Spalten, die es nicht in jedem Datensatz gibt (Datensatz B und C, Lieferung 2025 ohne die beiden `_nach_osm`): nur
# verglichen, wenn beide Seiten sie haben. Sonst stünde bei jedem Abschnitt „leer → Wert“.
OPTIONAL_ATTRIBUTES="verkehrsri zustand_nach_osm tempolimit_nach_osm"

# feld_name <felder> <spalte>: Name der Spalte in der Ebene, genau (Groß- und Kleinschreibung egal) oder, wie ein Shapefile
# sie kürzt, auf die ersten 10 Zeichen; leer, wenn es sie nicht gibt
feld_name() {
    local treffer
    treffer="$(printf '%s\n' "$1" | awk -v n="$2" 'tolower($0) == tolower(n) { print; exit }')"
    [ -n "$treffer" ] || treffer="$(printf '%s\n' "$1" | awk -v n="${2:0:10}" 'tolower($0) == tolower(n) { print; exit }')"
    printf '%s' "$treffer"
}

# lade <datei> <tabelle> <seite>: alle Ebenen, nur die verglichenen Spalten, als Text. Setzt HAT_<seite>_<spalte> auf 1,
# wenn jede Ebene die optionale Spalte hat, sonst 0.
lade() {
    local src; src="$(ogr_pfad "$1")"
    local erste=1 attr
    "${PSQL[@]}" -c "DROP TABLE IF EXISTS diff.$2"
    for attr in $OPTIONAL_ATTRIBUTES; do eval "HAT_$3_$attr=1"; done
    while IFS= read -r layer; do
        local mode=(-overwrite); [ $erste = 1 ] || mode=(-append)
        local felder extra=""
        felder="$(ogrinfo -ro -so -nomd -nocount -noextent "$src" "$layer" 2>/dev/null \
            | sed -n -E 's/^([^ :]+): (String|Integer|Integer64|Real|Date|Time|DateTime|Binary|[A-Za-z0-9]*List)( .*)?$/\1/p')"
        for attr in $OPTIONAL_ATTRIBUTES; do
            local feld; feld="$(feld_name "$felder" "$attr")"
            if [ -n "$feld" ]; then extra+=", CAST(\"$feld\" AS character(254)) AS $attr"; else eval "HAT_$3_$attr=0"; fi
        done
        ogr2ogr -f PostgreSQL "PG:$MATCHING_PG" "$src" -nln "diff.$2" "${mode[@]}" -nlt MULTILINESTRING -t_srs EPSG:25833 \
            -lco GEOMETRY_NAME=geom -lco SPATIAL_INDEX=NONE -dialect OGRSQL -sql "SELECT CAST(element_nr AS character(254)) AS element_nr,
              CAST(ri AS integer) AS ri, CAST(fuehr AS character(254)) AS fuehr, CAST(pflicht AS character(254)) AS pflicht,
              CAST(breite AS character(254)) AS breite, CAST(ofm AS character(254)) AS ofm, CAST(farbe AS character(254)) AS farbe,
              CAST(protek AS character(254)) AS protek, CAST(trennstreifen AS character(254)) AS trennstreifen,
              CAST(nutz_beschr AS character(254)) AS nutz_beschr$extra FROM \"$layer\""
        erste=0
    done < <(ogrinfo -ro -q "$src" | sed -n 's/^[0-9]*: \(.*\) (.*)$/\1/p; s/^[0-9]*: \([^(]*\)$/\1/p')
    # fehlende Spalten leer anlegen, damit das SQL für alle Datensätze gleich ist
    for attr in $OPTIONAL_ATTRIBUTES; do
        eval "[ \"\$HAT_$3_$attr\" = 1 ]" || "${PSQL[@]}" -c "ALTER TABLE diff.$2 ADD COLUMN IF NOT EXISTS $attr character varying(254)"
    done
}

echo "== Laden: A ($LABEL_A) $A"
lade "$A" "${NAME}_a" A
echo "== Laden: B ($LABEL_B) $B"
lade "$B" "${NAME}_b" B
VERGLEICH_VARS=()
for attr in $OPTIONAL_ATTRIBUTES; do
    eval "hat_a=\$HAT_A_$attr; hat_b=\$HAT_B_$attr"
    if [ "$hat_a" = 1 ] && [ "$hat_b" = 1 ]; then
        VERGLEICH_VARS+=(-v "vergleich_$attr=true")
    else
        VERGLEICH_VARS+=(-v "vergleich_$attr=false")
        echo "   $attr nicht verglichen: fehlt in $([ "$hat_a" = 1 ] || echo "A ($LABEL_A)")$([ "$hat_a" = 1 ] || [ "$hat_b" = 1 ] || echo " und ")$([ "$hat_b" = 1 ] || echo "B ($LABEL_B)")"
    fi
done

echo "== Vergleich (Stücke ${SAMPLE_M} m, Gegenstück bis ${TOL_M} m, Richtung bis ${MAX_WINKEL}°, Breite im Mischverkehr: $([ "$BREITE_MISCH" = 1 ] && echo verglichen || echo ignoriert), Abschnitte ab ${MIN_M} m)"
vars=(-v a="diff.${NAME}_a" -v b="diff.${NAME}_b" -v pre_stuecke="${NAME}_stuecke" -v pre_paare="${NAME}_paare"
      -v pre_diff="${NAME}_diff" -v pre_zusammenfassung="${NAME}_zusammenfassung"
      -v sample_m="$SAMPLE_M" -v tol_m="$TOL_M" -v max_winkel="$MAX_WINKEL" -v breite_misch="$BREITE_MISCH_SQL" -v min_m="$MIN_M" -v label_a="$LABEL_A" -v label_b="$LABEL_B"
      "${VERGLEICH_VARS[@]}")
for c in element_nr fuehr breite pflicht ofm farbe protek trennstreifen nutz_beschr $OPTIONAL_ATTRIBUTES; do
    vars+=(-v "col_${c}_a=${c}_${LABEL_A}" -v "col_${c}_b=${c}_${LABEL_B}")
done
"${PSQL[@]}" "${vars[@]}" -f "$HERE/sql/80_diff_geo.sql" 2>&1 | { grep -v NOTICE || true; }

echo "== Ausgabe nach $DIR"
rm -f "$DIR/$NAME.geojson" "$DIR/$NAME.gpkg" "$DIR/${NAME}_tilda.geojson"
ogr2ogr -f GeoJSON "$DIR/$NAME.geojson" "PG:$MATCHING_PG" "diff.${NAME}_diff" -t_srs EPSG:4326 -lco COORDINATE_PRECISION=6 \
    -lco RFC7946=YES -nln "$NAME"
ogr2ogr -f GPKG "$DIR/$NAME.gpkg" "PG:$MATCHING_PG" "diff.${NAME}_diff" -nln "$NAME"
"${PSQL[@]}" -A -t "${vars[@]}" -f "$HERE/sql/81_diff_geo_tilda.sql" > "$DIR/${NAME}_tilda.geojson"
"${PSQL[@]}" -c "\\copy (SELECT * FROM diff.${NAME}_zusammenfassung) TO '$DIR/${NAME}_zusammenfassung.csv' WITH CSV HEADER"
"${PSQL[@]}" -c "\\copy (SELECT art, unterschied, count(*) AS abschnitte, round(sum(laenge_m) / 1000, 2) AS km FROM diff.${NAME}_diff GROUP BY 1, 2 ORDER BY 4 DESC) TO '$DIR/${NAME}_unterschiede.csv' WITH CSV HEADER"
echo "== $NAME (A: $LABEL_A, B: $LABEL_B)"
"${PSQL[@]}" -c "SELECT * FROM diff.${NAME}_zusammenfassung"
"${PSQL[@]}" -c "SELECT unterschied, count(*) AS abschnitte, round(sum(laenge_m) / 1000, 2) AS km FROM diff.${NAME}_diff WHERE art = 'Attribute anders' GROUP BY 1 ORDER BY 3 DESC LIMIT 15"
