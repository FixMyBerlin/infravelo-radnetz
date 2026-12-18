-- Schlanke Fassung von diff.<name>_diff für TILDA (diff_geo.sh schreibt sie als <name>_tilda.geojson).
-- Gegenüber der vollen Ausgabe: keine simplestyle-Felder; bei 'Attribute anders' je Attribut nur das Paar beider Seiten,
-- wenn sich die Werte unterscheiden (kein 'identisch'); bei 'nur in A' / 'nur in B' nur die Werte der Seite, die es gibt.
-- Was gleich ist, steht in den Datensätzen B und C selbst. Die Felder stehen in fester Reihenfolge (json, nicht jsonb).
-- Variablen wie 80_diff_geo.sql: pre_diff, col_*_a / col_*_b. Ausgabe: eine GeoJSON-FeatureCollection (WGS84) auf stdout.
\set ON_ERROR_STOP on
-- Wert der Seite A: fehlt bei 'nur in B', entfällt bei 'Attribute anders', wenn B 'identisch' ist
CREATE OR REPLACE FUNCTION pg_temp.wert_a(art text, a text, b text) RETURNS text LANGUAGE sql IMMUTABLE AS
$$ SELECT CASE WHEN a = 'fehlt' OR (art = 'Attribute anders' AND b = 'identisch') THEN NULL ELSE a END $$;
CREATE OR REPLACE FUNCTION pg_temp.wert_b(b text) RETURNS text LANGUAGE sql IMMUTABLE AS
$$ SELECT CASE WHEN b IN ('fehlt', 'identisch') THEN NULL ELSE b END $$;

SELECT json_build_object(
    'type', 'FeatureCollection',
    'features', coalesce(json_agg(json_build_object(
        'type', 'Feature',
        'properties', (
            SELECT json_object_agg(k, v ORDER BY n)
            FROM (VALUES
                (1, 'id', to_json(d.id)),
                (2, 'art', to_json(d.art)),
                (3, 'unterschied', to_json(d.unterschied)),
                (4, :'col_element_nr_a', to_json(d.:"col_element_nr_a")),
                (5, :'col_element_nr_b', to_json(d.:"col_element_nr_b")),
                (6, 'ri', to_json(d.ri)),
                (7, 'laenge_m', to_json(d.laenge_m)),
                (10, :'col_fuehr_a', to_json(pg_temp.wert_a(d.art, d.:"col_fuehr_a", d.:"col_fuehr_b"))),
                (11, :'col_fuehr_b', to_json(pg_temp.wert_b(d.:"col_fuehr_b"))),
                (12, :'col_breite_a', to_json(pg_temp.wert_a(d.art, d.:"col_breite_a", d.:"col_breite_b"))),
                (13, :'col_breite_b', to_json(pg_temp.wert_b(d.:"col_breite_b"))),
                (14, :'col_pflicht_a', to_json(pg_temp.wert_a(d.art, d.:"col_pflicht_a", d.:"col_pflicht_b"))),
                (15, :'col_pflicht_b', to_json(pg_temp.wert_b(d.:"col_pflicht_b"))),
                (16, :'col_ofm_a', to_json(pg_temp.wert_a(d.art, d.:"col_ofm_a", d.:"col_ofm_b"))),
                (17, :'col_ofm_b', to_json(pg_temp.wert_b(d.:"col_ofm_b"))),
                (18, :'col_farbe_a', to_json(pg_temp.wert_a(d.art, d.:"col_farbe_a", d.:"col_farbe_b"))),
                (19, :'col_farbe_b', to_json(pg_temp.wert_b(d.:"col_farbe_b"))),
                (20, :'col_protek_a', to_json(pg_temp.wert_a(d.art, d.:"col_protek_a", d.:"col_protek_b"))),
                (21, :'col_protek_b', to_json(pg_temp.wert_b(d.:"col_protek_b"))),
                (22, :'col_trennstreifen_a', to_json(pg_temp.wert_a(d.art, d.:"col_trennstreifen_a", d.:"col_trennstreifen_b"))),
                (23, :'col_trennstreifen_b', to_json(pg_temp.wert_b(d.:"col_trennstreifen_b"))),
                (24, :'col_nutz_beschr_a', to_json(pg_temp.wert_a(d.art, d.:"col_nutz_beschr_a", d.:"col_nutz_beschr_b"))),
                (25, :'col_nutz_beschr_b', to_json(pg_temp.wert_b(d.:"col_nutz_beschr_b"))),
                (26, :'col_verkehrsri_a', to_json(pg_temp.wert_a(d.art, d.:"col_verkehrsri_a", d.:"col_verkehrsri_b"))),
                (27, :'col_verkehrsri_b', to_json(pg_temp.wert_b(d.:"col_verkehrsri_b"))),
                (28, :'col_zustand_nach_osm_a', to_json(pg_temp.wert_a(d.art, d.:"col_zustand_nach_osm_a", d.:"col_zustand_nach_osm_b"))),
                (29, :'col_zustand_nach_osm_b', to_json(pg_temp.wert_b(d.:"col_zustand_nach_osm_b"))),
                (30, :'col_tempolimit_nach_osm_a', to_json(pg_temp.wert_a(d.art, d.:"col_tempolimit_nach_osm_a", d.:"col_tempolimit_nach_osm_b"))),
                (31, :'col_tempolimit_nach_osm_b', to_json(pg_temp.wert_b(d.:"col_tempolimit_nach_osm_b")))
            ) p(n, k, v)
            WHERE v::text <> 'null'),
        'geometry', ST_AsGeoJSON(ST_Transform(d.geom, 4326), 7)::json
    ) ORDER BY d.id), '[]'::json)
)
FROM diff.:"pre_diff" d;
