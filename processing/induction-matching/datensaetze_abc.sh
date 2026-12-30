#!/bin/bash
# Datensatz A, B und C aus einem Lauf, mit der Auslesung von main:
#   1  Intervalle (SQL): je Siegerabschnitt ein Intervall mit dem TILDA-Weg (bikegraph.input_edges über input_ref),
#      Stationen in Digitalisierungsrichtung wie in main (ri 1 gespiegelt) -> <SCHEMA>.intervalle
#      mit TEMPO_PARALLEL=an erhalten Wege ohne Tempo aus TILDA das der Straße an derselben Stelle der RVN-Linie
#      -> <SCHEMA>.tempo, .input_edges
#   2  assemble von main (liest nur aus PostGIS) -> <OUT>/network_enriched_hmm.fgb
#   3  Konvertierung von main (start_bikelane_conversion.py, Vorgabe) -> <OUT>/post/converted.fgb
#      (Datensatz B); braucht die Knotenpunkte (KNOTENPUNKTE: knotenpunkte_abgabe.gpkg;
#      leer = Vorgabe von main, MAIN/knotenpunkte/output/knotenpunkte_abgabe.gpkg) und die Bushaltestellen am Netz
#      (MAIN/processing/output/bus_stops_on_ren.fgb, scripts/prepare_bus_stops.py von main mit dem RVN als
#      ren-network/output/ren_netz.gpkg); mit KONVERTIERUNG=aus übersprungen, B ist dann die Ausgabe von assemble
#   4  Aggregation von main (aggregate_parallel.py) -> <OUT>/post/aggregated.gpkg (Datensatz C)
#   5  A (je TILDA-Weg gewonnen_m und Zahl der Abschnitte), B und C in <SCHEMA>: a_main, b_main, c_main
# Aufruf: datensaetze_abc.sh <SCHEMA> [<MAIN> [<OUT>]] (induction.sh alles ruft es als Schritt 7 auf)
#   SCHEMA  Schema des Induktionslaufs (abgleich_*); MAIN: Ordner mit processing/ und graph-interface/ von main und
#   gebautem Matcher (processing/map-matching/target/release/map-matching), Standard dieses Repo; OUT: Ausgabeordner,
#   Standard MAIN/processing/output/induction-matching/<SCHEMA>
# Umgebung: MATCHING_PG (libpq, ohne Passwort), PGPASSWORD, ABGLEICH_PSQL (psql-Befehl, Standard psql "$MATCHING_PG"),
#   PY (Python mit geopandas, Standard MAIN/.venv/bin/python), KNOTENPUNKTE (optional),
#   KONVERTIERUNG (Standard an; aus = ohne Konvertierung, nur als Vergleich),
#   TEMPO_PARALLEL (Standard aus; an = fehlendes Tempo von der parallelen Straße),
#   REFERENZ (Standard abgleich_matching_rvn2026_korr.reference_edges), JOBS (Standard 8)
set -euo pipefail
[ $# -ge 1 ] && [ $# -le 3 ] || { echo "Aufruf: $0 <SCHEMA> [<MAIN> [<OUT>]]" >&2; exit 2; }
SCHEMA="$1"
HIER="$(cd "$(dirname "$0")" && pwd)"
MAIN="$(cd "${2:-$HIER/../..}" && pwd)"
O="${3:-$MAIN/processing/output/induction-matching/$SCHEMA}"
mkdir -p "$O/post" "$O/logs"
OUT="$(cd "$O" && pwd)"
case "$SCHEMA" in abgleich_*) ;; *) echo "SCHEMA muss mit abgleich_ beginnen" >&2; exit 2 ;; esac
: "${MATCHING_PG:?MATCHING_PG fehlt}"
PY="${PY:-$MAIN/.venv/bin/python}"
command -v "$PY" > /dev/null || { echo "$PY fehlt (Python-Umgebung im Projekt-Root) oder PY setzen" >&2; exit 1; }
REFERENZ="${REFERENZ:-abgleich_matching_rvn2026_korr.reference_edges}"
JOBS="${JOBS:-8}"
KNOTENPUNKTE="${KNOTENPUNKTE:-}"
KONVERTIERUNG="${KONVERTIERUNG:-an}"
TEMPO_PARALLEL="${TEMPO_PARALLEL:-aus}"
case "$TEMPO_PARALLEL" in an|aus) ;; *) echo "TEMPO_PARALLEL: an oder aus" >&2; exit 2 ;; esac
PROC="$MAIN/processing"
MATCHER="$PROC/map-matching/target/release/map-matching"
if [ -n "${ABGLEICH_PSQL:-}" ]; then
    # shellcheck disable=SC2206
    PSQL=($ABGLEICH_PSQL)
else
    PSQL=(psql "$MATCHING_PG")
fi
sql() { "${PSQL[@]}" -X -q -v ON_ERROR_STOP=1 "$@"; }

echo "== 1. Intervalle aus $SCHEMA.abschnitt"
sql <<EOF
DROP TABLE IF EXISTS $SCHEMA.intervalle;
CREATE TABLE $SCHEMA.intervalle AS
SELECT row_number() OVER (ORDER BY a.rvn_id, a.ri, a.von) AS ord, a.rvn_id AS ref_id, a.ri,
       CASE WHEN a.ri = 0 THEN a.von ELSE ST_Length(r.geom) - a.bis END::float8 AS from_m,
       CASE WHEN a.ri = 0 THEN a.bis ELSE ST_Length(r.geom) - a.von END::float8 AS to_m,
       i.id AS input_id, 0.0::float8 AS score, 1 AS n_obs, 0 AS mirrored, a.fuehr AS fuehr_induktion
FROM $SCHEMA.abschnitt a
JOIN $REFERENZ r ON r.id = a.rvn_id
JOIN bikegraph.input_edges i ON i.input_ref = a.objekt
WHERE a.objekt IS NOT NULL;
EOF
sql -At -c "SELECT '   '||count(*)||' Intervalle, '||round(sum(to_m - from_m)/1000)||' km' FROM $SCHEMA.intervalle"

# TEMPO_PARALLEL=an: Tempo der Fahrbahn für Radwege und Wege ohne Tempo aus TILDA: Straße an derselben Stelle der RVN-Linie (Station des Wegs nach θ),
# höchstens 20 m von ihr und 30° gegen sie gedreht; nicht für Fahrradstraßen u. ä., die selbst Fahrbahn sind; je Weg das Tempo mit den meisten Stellen. Quelle: rvn_parallel_road
EINGANG="bikegraph.input_edges"
sql -c "DROP VIEW IF EXISTS $SCHEMA.input_edges" -c "DROP TABLE IF EXISTS $SCHEMA.tempo"
if [ "$TEMPO_PARALLEL" = "an" ]; then
echo "   Tempo über die Lage am RVN"
EINGANG="$SCHEMA.input_edges"
sql <<EOF
CREATE TABLE $SCHEMA.tempo AS
SELECT DISTINCT ON (input_id) input_id, tempo, count(*) AS stellen, round(avg(abstand)::numeric, 1) AS abstand_m
FROM (
    SELECT p.input_id, s.tempo, s.abstand
    FROM (SELECT v.input_id, ST_LineInterpolatePoint(r.geom, x.t) AS punkt,
                 ST_Azimuth(ST_LineInterpolatePoint(r.geom, greatest(0, x.t - 1 / ST_Length(r.geom))),
                            ST_LineInterpolatePoint(r.geom, least(1, x.t + 1 / ST_Length(r.geom)))) AS winkel
          FROM $SCHEMA.intervalle v
          JOIN bikegraph.input_edges i ON i.id = v.input_id AND i.trace_group <> 'streets' AND i.attrs->>'tilda_maxspeed' IS NULL
               AND coalesce(i.attrs->>'tilda_category', '') !~ '^(bicycleRoad|sharedMotorVehicleLane|pedestrianArea)'
          JOIN $REFERENZ r ON r.id = v.ref_id
          CROSS JOIN LATERAL (SELECT greatest(1, ceil((v.to_m - v.from_m) / 10))::int AS n) k
          CROSS JOIN LATERAL (SELECT least(1, greatest(0, (v.from_m + (j - 0.5) * (v.to_m - v.from_m) / k.n) / ST_Length(r.geom))) AS t
                              FROM generate_series(1, k.n) j) x) p
    CROSS JOIN LATERAL (
        SELECT e.attrs->>'tilda_maxspeed' AS tempo, ST_Distance(e.geom, p.punkt) AS abstand
        FROM bikegraph.input_edges e
        CROSS JOIN LATERAL (SELECT ST_LineLocatePoint(e.geom, p.punkt) AS t, 1 / ST_Length(e.geom) AS m) l
        WHERE e.trace_group = 'streets' AND e.attrs->>'tilda_maxspeed' IS NOT NULL AND ST_DWithin(e.geom, p.punkt, 20)
          AND abs(cos(p.winkel - ST_Azimuth(ST_LineInterpolatePoint(e.geom, greatest(0, l.t - l.m)),
                                            ST_LineInterpolatePoint(e.geom, least(1, l.t + l.m))))) > cos(radians(30))
        ORDER BY abstand, e.id LIMIT 1) s
) q
GROUP BY input_id, tempo ORDER BY input_id, stellen DESC, abstand_m, tempo;
CREATE VIEW $SCHEMA.input_edges AS
SELECT i.id, i.source, i.target, i.cost, i.reverse_cost, i.trace_group, i.match_key, i.input_ref, i.geom,
       CASE WHEN t.tempo IS NULL THEN i.attrs
            ELSE i.attrs || jsonb_build_object('tilda_maxspeed', t.tempo, 'tilda_maxspeed_source', 'rvn_parallel_road') END AS attrs
FROM bikegraph.input_edges i LEFT JOIN $SCHEMA.tempo t ON t.input_id = i.id;
EOF
sql -At -c "SELECT '   '||count(*)||' Wege mit Tempo der Straße am RVN' FROM $SCHEMA.tempo"
fi

echo "== 2. assemble (main)"
(cd "$PROC" && "$MATCHER" --pg assemble --set paths.root="\"$PROC\"" --set postgres.input_edges="$EINGANG" \
    --set postgres.reference_edges="$REFERENZ" --set postgres.intervals="$SCHEMA.intervalle" \
    --set paths.output_dir="\"$OUT\"" > "$OUT/logs/assemble.log" 2>&1)
B="$OUT/network_enriched_hmm.fgb"

echo "== 3. Konvertierung (main)"
if [ "$KONVERTIERUNG" != "aus" ]; then
    KP_ARG=()
    [ -n "$KNOTENPUNKTE" ] && KP_ARG=(--knotenpunkte "$KNOTENPUNKTE")
    (cd "$PROC" && "$PY" start_bikelane_conversion.py --input "$B" --output "$OUT/post/converted.fgb" \
        ${KP_ARG[@]+"${KP_ARG[@]}"} > "$OUT/logs/conv.log" 2>&1)
    B="$OUT/post/converted.fgb"
else
    echo "   übersprungen (KONVERTIERUNG=aus): B = Ausgabe von assemble"
fi

echo "== 4. Aggregation (main)"
(cd "$PROC" && "$PY" "$MAIN/graph-interface/bikegraph/aggregate_parallel.py" --input "$B" \
    --output "$OUT/post/aggregated.gpkg" --jobs "$JOBS" > "$OUT/logs/agg.log" 2>&1)

echo "== 5. A, B, C nach $SCHEMA"
PG="PG:$MATCHING_PG"
ogr2ogr -f PostgreSQL "$PG" "$B" -nln "$SCHEMA.b_main" -lco GEOMETRY_NAME=geom -overwrite -nlt PROMOTE_TO_MULTI -t_srs EPSG:25833
ogr2ogr -f PostgreSQL "$PG" "$OUT/post/aggregated.gpkg" -nln "$SCHEMA.c_main" -lco GEOMETRY_NAME=geom -overwrite -t_srs EPSG:25833
sql <<EOF
DROP TABLE IF EXISTS $SCHEMA.a_main;
CREATE TABLE $SCHEMA.a_main AS
SELECT i.input_ref AS tilda_id, i.trace_group AS data_source, i.attrs->>'fuehr' AS fuehr, ST_Length(i.geom) AS laenge_m,
       w.gewonnen_m, w.abschnitte, i.geom
FROM (SELECT input_id, sum(to_m - from_m) AS gewonnen_m, count(*) AS abschnitte FROM $SCHEMA.intervalle GROUP BY 1) w
JOIN bikegraph.input_edges i ON i.id = w.input_id;
EOF
sql -At -c "SELECT '   A '||(SELECT count(*) FROM $SCHEMA.a_main)||' Wege | B '||(SELECT count(*) FROM $SCHEMA.b_main)||' Abschnitte | C '||(SELECT count(*) FROM $SCHEMA.c_main)||' Richtungskanten'"
echo "   -> $OUT"
