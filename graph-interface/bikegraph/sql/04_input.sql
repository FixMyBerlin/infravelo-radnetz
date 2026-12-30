-- Schritt 0a: Eingang des Radnetz-Graphen direkt aus den TILDA-Tabellen, mit übersetzten Attributen (ersetzt
-- load_input.py, frühere Python-Fassung). Liest tilda-geo public.bikelanes, public.roads, public."roadsPathClasses" (je Zeile ein TILDA-Objekt,
-- Weg oder Seitenobjekt) und schreibt bikegraph.input_raw (n, trace_group, input_ref, geom_hex, attrs) für sql/05.
-- Die Übersetzung ist ein SQL-Port von translate_tilda_attributes (processing/scripts/
-- prepare_tilda_routing.py) samt has_traffic_sign, parse_width und collect_todo_attributes (processing/
-- helpers); Regeln, Texte und Reihenfolge wie dort. Änderungen an den Regeln müssen in beiden Fassungen erfolgen.
-- Abweichung vom Python-Weg, bewusst: ein fehlender Tag zählt wie in der ungeteilten Tabelle als "nan" (str(NaN));
-- load_input.py übersetzte in Blöcken zu 2000 Objekten, dort wurde ein Tag, der im ganzen Block fehlt, zu "" (betrifft
-- nur Texte mit dem Wert, am 2026-11-17 kein Objekt).
-- Wie load_input.py: Schlüssel mit ":" werden zu "_" (bei doppelten Schlüsseln gilt der spätere in jsonb-Reihenfolge:
-- "a_b" vor "a:b"); id, osm_id, osm_type aus den Spalten; Straßen und Wege ohne oneway-Tag gelten als oneway=no;
-- Ausgabewerte ganzzahlig ohne Nachkommastelle, Wahrheitswerte als Text True/False, leere Werte entfallen; ursprüngliche
-- Tags mit Präfix tilda_, ohne CONFIG_REMOVE_TILDA_ATTRIBUTES.
-- Schritte (psql-Variable schritt), damit graph.sh die Übersetzung auf mehrere Sitzungen verteilen kann (PostgreSQL rechnet
-- die Projektion mit Unterabfragen sonst nur im Leader):
--   vorbereiten  Hilfsfunktionen, leere Tabelle bikegraph.input_raw_ungeordnet
--   rechnen      Teil :teil von :teile (Objekte nach Hash der id verteilt) übersetzen und anhängen
--   abschluss    Nummer n in der Reihenfolge von load_input.py (Tabelle, dann id) -> bikegraph.input_raw
--   alles        alle drei nacheinander in einer Sitzung (Standard, teile = 1)
\if :{?schritt}
\else
\set schritt alles
\endif
\if :{?teile}
\else
\set teile 1
\endif
\if :{?teil}
\else
\set teil 0
\endif
SELECT :'schritt' IN ('alles', 'vorbereiten') AS s_vorbereiten, :'schritt' IN ('alles', 'rechnen') AS s_rechnen,
       :'schritt' IN ('alles', 'abschluss') AS s_abschluss \gset
-- Jede Sitzung rechnet allein (die Parallelität kommt aus graph.sh)
SET max_parallel_workers_per_gather = 0;

\if :s_vorbereiten
CREATE SCHEMA IF NOT EXISTS bikegraph;
DROP TABLE IF EXISTS bikegraph.input_raw_ungeordnet;
CREATE UNLOGGED TABLE bikegraph.input_raw_ungeordnet (reihe int, id text, gruppe text, geom_hex text, attrs jsonb);
-- oneway aus dem Routing: gilt, wo das Objekt kein eigenes hat (join_source_attributes)
DROP TABLE IF EXISTS bikegraph.input_oneway;
CREATE UNLOGGED TABLE bikegraph.input_oneway AS
SELECT DISTINCT ON (1, 2) tags ->> 'source_id' AS id,
       CASE tags ->> 'source_table' WHEN 'bikelanes' THEN 'bikelanes' WHEN 'roads' THEN 'streets' ELSE 'paths' END AS gruppe,
       tags -> 'oneway' AS oneway
FROM public.routing WHERE tags ->> 'oneway' IS NOT NULL ORDER BY 1, 2, id;
ALTER TABLE bikegraph.input_oneway ADD PRIMARY KEY (id, gruppe);
ANALYZE bikegraph.input_oneway;

-- Wert eines Tags wie str(row.get(k, "")) nach dem Umschreiben ":" -> "_": fehlend "nan", JSON-null "None",
-- Wahrheitswerte "True"/"False". k ist der Schlüssel mit "_", k2 dieselbe Schreibweise mit ":" (oder NULL).
CREATE OR REPLACE FUNCTION bikegraph.tr_wert(t jsonb, k text, k2 text DEFAULT NULL) RETURNS text
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT CASE jsonb_typeof(coalesce(t -> k, t -> k2))
               WHEN 'boolean' THEN CASE WHEN coalesce(t -> k, t -> k2)::boolean THEN 'True' ELSE 'False' END
               WHEN 'null' THEN 'None'
               ELSE coalesce(t ->> k, t ->> k2, 'nan') END
$$;
-- str(...).strip()
CREATE OR REPLACE FUNCTION bikegraph.tr_strip(v text) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT btrim(v, E' \t\n\r\f\v')
$$;
-- float(v) oder None
CREATE OR REPLACE FUNCTION bikegraph.tr_zahl(t jsonb, k text) RETURNS float8 LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT CASE WHEN jsonb_typeof(t -> k) = 'number' THEN (t ->> k)::float8
                WHEN jsonb_typeof(t -> k) = 'string'
                     AND t ->> k ~ '^\s*[-+]?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][-+]?[0-9]+)?\s*$' THEN (t ->> k)::float8 END
$$;
-- has_traffic_sign (helpers/traffic_signs.py): ein Teil des Werts (getrennt durch "," oder ";") ist das Zeichen z oder eine
-- Variante derselben Familie (241-30 gehört zu 241, das Ende-Zeichen 242.2 nicht zu 242); "DE:" ist überall erlaubt und nie
-- nötig, Werte in [...] und Freitext in "..." zählen nicht. z ist eine Konstante; die Funktionen werden eingebettet.
CREATE OR REPLACE FUNCTION bikegraph.tr_familie(z text) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT CASE WHEN z IN ('241', '241-30', '241-31') THEN '241(-3[01])?' WHEN z IN ('242', '242.1') THEN '242(\.1)?'
                WHEN z IN ('244', '244.1', '244.3') THEN '244(\.[13])?' WHEN z IN ('325', '325.1') THEN '325(\.1)?'
                WHEN z IN ('394', '394-50') THEN '394(-50)?' ELSE z END
$$;
CREATE OR REPLACE FUNCTION bikegraph.tr_teile(v text) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT regexp_replace(regexp_replace(coalesce(v, ''), '\[[^]]*\]|"[^"]*"|DE:|de:', '', 'g'), '^[^=]*traffic_sign[^=]*=', '')
$$;
CREATE OR REPLACE FUNCTION bikegraph.tr_zeichen(v text, z text) RETURNS boolean LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT bikegraph.tr_teile(v) ~ ('(^|[,;])\s*' || bikegraph.tr_familie(z) || '\s*([,;]|$)')
$$;
-- has_traffic_sign_with_modifier: Zusatzzeichen zusatz am Hauptzeichen z, also dahinter in derselben ";"-Gruppe und ohne ein
-- anderes Hauptzeichen (Nummer unter 1000) dazwischen
CREATE OR REPLACE FUNCTION bikegraph.tr_zeichen_mit(v text, z text, zusatz text) RETURNS boolean LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT bikegraph.tr_teile(v) ~ ('(^|[,;])\s*' || bikegraph.tr_familie(z) || '\s*(,(?!\s*[0-9]{1,3}([^0-9]|$))[^,;]*)*,\s*' || zusatz || '\s*([,;]|$)')
$$;
-- has_pflicht_sign: Z237, Z240 oder Z241
CREATE OR REPLACE FUNCTION bikegraph.tr_pflicht(v text) RETURNS boolean LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT bikegraph.tr_teile(v) ~ '(^|[,;])\s*(237|240|241(-3[01])?)\s*([,;]|$)'
$$;
-- determine_fuehrung für einen gemeinsamen Geh- und Radweg (footAndCyclewayShared) mit dem Schild v
CREATE OR REPLACE FUNCTION bikegraph.tr_gemeinsam(v text) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT CASE WHEN bikegraph.tr_zeichen(v, '240') THEN 'Gemeinsamer Geh- und Radweg mit Z240'
                WHEN bikegraph.tr_strip(v) = 'none' THEN 'Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze)'
                ELSE 'Radweg' END
$$;
-- round(w, 1) wie Python: auf dem exakten Binärwert, genau halbe Werte zur geraden Ziffer. Exakter Wert über den
-- ganzzahligen Teil und den Bruchteil mal 2^62 (für Werte ab 2^-10 ganzzahlig, also exakt in bigint); ein Ausdruck,
-- damit PostgreSQL die Funktion einbettet.
CREATE OR REPLACE FUNCTION bikegraph.tr_runde1(w float8) RETURNS numeric LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT (CASE WHEN ((floor(w)::numeric + ((w - floor(w)) * 4611686018427387904::float8)::bigint::numeric / 4611686018427387904) * 10)
                      - floor((floor(w)::numeric + ((w - floor(w)) * 4611686018427387904::float8)::bigint::numeric / 4611686018427387904) * 10) <> 0.5
                 THEN round((floor(w)::numeric + ((w - floor(w)) * 4611686018427387904::float8)::bigint::numeric / 4611686018427387904) * 10)
                 ELSE floor((floor(w)::numeric + ((w - floor(w)) * 4611686018427387904::float8)::bigint::numeric / 4611686018427387904) * 10)
                      + mod(floor((floor(w)::numeric + ((w - floor(w)) * 4611686018427387904::float8)::bigint::numeric / 4611686018427387904) * 10), 2) END) / 10
$$;
-- collect_todo_attributes(include_missing=True) für einen Textwert: leer, "nan", "None"/"none", "[TODO]" oder "fehlt"
CREATE OR REPLACE FUNCTION bikegraph.tr_fehlt(v text) RETURNS boolean LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT v IS NULL OR bikegraph.tr_strip(v) IN ('', 'nan', 'None', 'none') OR strpos(lower(v), '[todo]') > 0 OR strpos(lower(v), 'fehlt') > 0
$$;
-- Ausgabewert wie plain() in load_input.py: ganzzahlige Zahlen ohne Nachkommastelle, Wahrheitswerte als Text.
-- Übrige Zahlen ohne nachgestellte Nullen (tr_runde1 liefert 1.5000000000000000, Python 1.5); die Zahl wird
-- als Text weitergereicht und landet so in Datensatz B und C.
CREATE OR REPLACE FUNCTION bikegraph.tr_ausgabe(v jsonb) RETURNS jsonb LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT CASE jsonb_typeof(v)
               WHEN 'boolean' THEN to_jsonb(CASE WHEN v::boolean THEN 'True' ELSE 'False' END)
               WHEN 'number' THEN CASE WHEN (v #>> '{}')::numeric = trunc((v #>> '{}')::numeric)
                                       THEN to_jsonb(trunc((v #>> '{}')::numeric))
                                       ELSE to_jsonb(trim_scale((v #>> '{}')::numeric)) END
               ELSE v END
$$;

\endif

\if :s_rechnen
INSERT INTO bikegraph.input_raw_ungeordnet (reihe, id, gruppe, geom_hex, attrs)
WITH quelle AS (
    -- Reihenfolge wie load_input.py: Tabelle, dann id
    SELECT 1 AS reihe, 'bikelanes'::text AS gruppe, id, osm_id, osm_type, coalesce(tags, '{}'::jsonb) AS t, meta, geom FROM public.bikelanes
    UNION ALL SELECT 2, 'streets', id, osm_id, osm_type, coalesce(tags, '{}'::jsonb), meta, geom FROM public.roads
    UNION ALL SELECT 3, 'paths', id, osm_id, osm_type, coalesce(tags, '{}'::jsonb), meta, geom FROM public."roadsPathClasses"
),
teil AS MATERIALIZED (  -- sonst rechnet PostgreSQL t in jedem Feld neu
    SELECT q.reihe, q.gruppe, q.id, q.osm_id, q.osm_type, q.meta, q.geom,
           CASE WHEN q.t ->> 'oneway' IS NULL AND n.oneway IS NOT NULL THEN q.t || jsonb_build_object('oneway', n.oneway)
                -- lane_implicit_oneway_to_yes: Spuren auf der Fahrbahn
                WHEN q.gruppe = 'bikelanes' AND q.t ->> 'oneway' = 'implicit_yes' AND q.id LIKE '%/cycleway/%'
                     AND coalesce(q.t ->> 'category', '') !~ '_adjoining|_isolated'
                THEN q.t || '{"oneway": "yes"}' ELSE q.t END AS t
    FROM quelle q
    LEFT JOIN bikegraph.input_oneway n ON n.id = q.id AND n.gruppe = q.gruppe
    WHERE mod(abs(hashtextextended(q.id, 0)), :teile) = :teil
),
felder AS (
    SELECT q.reihe, q.gruppe, q.id, q.osm_id, q.osm_type, q.t, ST_Transform(q.geom, 25833) AS g,
           (coalesce(q.meta ->> 'updated_at', q.t ->> 'updated_at'))::float8 AS stand,
           -- oneway; Straßen und Wege ohne Wert: "no" (load_input.py)
           CASE WHEN q.gruppe <> 'bikelanes' AND coalesce(q.t ->> 'oneway', '') = '' THEN 'no'
                ELSE bikegraph.tr_strip(bikegraph.tr_wert(q.t, 'oneway')) END AS o,
           bikegraph.tr_strip(bikegraph.tr_wert(q.t, 'oneway_bicycle', 'oneway:bicycle')) AS ob,
           bikegraph.tr_strip(bikegraph.tr_wert(q.t, 'category')) AS cat,
           bikegraph.tr_wert(q.t, 'traffic_sign') AS ts,
           bikegraph.tr_wert(q.t, 'traffic_sign_forward', 'traffic_sign:forward') AS ts_vor,
           bikegraph.tr_wert(q.t, 'traffic_sign_backward', 'traffic_sign:backward') AS ts_rueck,
           lower(bikegraph.tr_strip(bikegraph.tr_wert(q.t, 'surface'))) AS surf,
           -- geschliffenes Kopfsteinpflaster, GROUND_SETT_HINT in prepare_tilda_routing.py
           strpos(coalesce(bikegraph.tr_wert(q.t, 'description'), ''), 'TILDA_sett_grinding') > 0 AS geschliffen,
           lower(bikegraph.tr_strip(bikegraph.tr_wert(q.t, 'surface_color', 'surface:color'))) AS farbwert,
           lower(bikegraph.tr_strip(bikegraph.tr_wert(q.t, 'separation_left', 'separation:left'))) AS sep_l,
           lower(bikegraph.tr_strip(bikegraph.tr_wert(q.t, 'separation_right', 'separation:right'))) AS sep_r,
           lower(bikegraph.tr_strip(bikegraph.tr_wert(q.t, 'traffic_mode_left', 'traffic_mode:left'))) AS tm_l,
           lower(bikegraph.tr_strip(bikegraph.tr_wert(q.t, 'traffic_mode_right', 'traffic_mode:right'))) AS tm_r,
           lower(bikegraph.tr_wert(q.t, 'marking_left', 'marking:left')) AS mk_l,
           lower(bikegraph.tr_wert(q.t, 'marking_right', 'marking:right')) AS mk_r,
           bikegraph.tr_zahl(q.t, CASE WHEN q.t ? 'buffer_left' THEN 'buffer_left' ELSE 'buffer:left' END) AS buf_l,
           bikegraph.tr_zahl(q.t, CASE WHEN q.t ? 'buffer_right' THEN 'buffer_right' ELSE 'buffer:right' END) AS buf_r,
           coalesce(bikegraph.tr_zahl(q.t, CASE WHEN q.t ? 'width_effective' THEN 'width_effective' ELSE 'width:effective' END),
                    bikegraph.tr_zahl(q.t, 'width')) AS w,
           lower(bikegraph.tr_strip(bikegraph.tr_wert(q.t, 'lifecycle'))) AS lc
    FROM teil q
),
schilder AS (
    SELECT f.*, coalesce(bikegraph.tr_strip(f.ts), '') NOT IN ('', 'nan', 'None') AS allgemein,
           starts_with(f.cat, 'footAndCyclewayShared') AND (bikegraph.tr_zeichen(f.ts_vor, '240') OR bikegraph.tr_zeichen(f.ts_rueck, '240')) AS je_richtung
    FROM felder f
),
gelesen AS (
    SELECT f.*,
           -- determine_verkehrsri
           CASE WHEN f.gruppe = 'bikelanes' THEN
                    CASE WHEN f.o = 'yes' THEN 'Einrichtungsverkehr'
                         WHEN f.o IN ('no', 'car_not_bike', 'assumed_no') THEN 'Zweirichtungsverkehr'
                         WHEN f.o = 'implicit_yes' THEN 'Einrichtungsverkehr'
                         WHEN f.o IN ('', 'None', 'none') THEN '[TODO] Fehlender Wert: oneway=' || f.o
                         ELSE '[TODO] Fehlerhafter Wert: oneway=' || f.o END
                ELSE
                    CASE WHEN f.o IN ('', 'None', 'none', 'nil') THEN 'Zweirichtungsverkehr'
                         WHEN f.ob = 'no' THEN 'Zweirichtungsverkehr'
                         WHEN f.o IN ('yes', 'yes_dual_carriageway') THEN 'Einrichtungsverkehr'
                         WHEN f.o = 'no' THEN 'Zweirichtungsverkehr'
                         ELSE '[TODO] Fehlerhafter Wert: oneway=' || f.o END
           END AS verkehrsri,
           -- determine_fuehrung
           CASE WHEN f.cat = 'crossing' OR coalesce(f.t ->> 'road', '') LIKE '%\_crossing' THEN 'Kreuzungsweg'
                WHEN f.gruppe = 'streets' THEN 'Mischverkehr mit motorisiertem Verkehr'
                WHEN f.gruppe = 'paths' THEN 'Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze)'
                WHEN f.cat IN ('cyclewayOnHighway_exclusive', 'cyclewayOnHighwayBetweenLanes') THEN 'Radfahrstreifen'
                WHEN f.cat = 'sharedBusLaneBikeWithBus' THEN 'Radfahrstreifen mit Linienverkehr frei (Z237 mit Z1026-32)'
                WHEN f.cat = 'sharedBusLaneBusWithBike' THEN 'Bussonderfahrstreifen mit Radverkehr frei (Z245 mit Z1022‐10)'
                WHEN f.cat = 'cyclewayOnHighwayProtected' THEN 'Geschützter Radfahrstreifen'
                WHEN f.cat = 'cyclewayOnHighway_advisory' THEN 'Schutzstreifen'
                WHEN f.cat IN ('bicycleRoad', 'bicycleRoad_vehicleDestination') THEN 'Fahrradstraße /-zone (Z 244)'
                WHEN starts_with(f.cat, 'footAndCyclewayShared') THEN bikegraph.tr_gemeinsam(f.ts)
                WHEN starts_with(f.cat, 'footAndCyclewaySegregated') OR starts_with(f.cat, 'cycleway_adjoining') THEN 'Radweg'
                WHEN f.cat = 'cycleway_isolated' THEN 'Radweg'
                WHEN starts_with(f.cat, 'footwayBicycleYes') THEN
                    CASE WHEN bikegraph.tr_zeichen_mit(f.ts, '239', '1022-10')
                         THEN 'Gehweg mit Zusatzzeichen "Radverkehr frei" (Z239 mit Z1022-10)'
                         ELSE 'Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze)' END
                WHEN f.cat = 'pedestrianAreaBicycleYes'
                     AND bikegraph.tr_zeichen_mit(f.ts, '242', '1022-10') THEN 'Fußgängerzone "Radverkehr frei" (Z242 mit Z1022-10)'
                WHEN f.cat = 'sharedMotorVehicleLane' THEN 'Mischverkehr mit motorisiertem Verkehr'
                WHEN f.cat = 'pedestrianAreaBicycleYes' THEN 'Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze)'
                WHEN f.cat = 'needsClarification' THEN '[TODO] Klärung notwendig'
                ELSE '[TODO] Führung fehlt' END AS fuehr_weg,
           -- determine_pflicht_by_direction: traffic_sign gilt für beide Richtungen, _forward und _backward nur für ihre; nie auf Straßen
           f.gruppe <> 'streets' AND (bikegraph.tr_pflicht(f.ts) OR bikegraph.tr_pflicht(f.ts_vor)) AS pflicht_vor,
           f.gruppe <> 'streets' AND (bikegraph.tr_pflicht(f.ts) OR bikegraph.tr_pflicht(f.ts_rueck)) AS pflicht_rueck,
           -- determine_fuehrung_by_direction: Z240 in traffic_sign:forward oder :backward gilt nur in dieser Richtung; die andere folgt
           -- traffic_sign oder, ohne diesen Tag, ihrem eigenen Schild. NULL: keine Schilder je Richtung
           CASE WHEN f.je_richtung THEN bikegraph.tr_gemeinsam(CASE WHEN f.allgemein AND NOT bikegraph.tr_zeichen(f.ts_vor, '240') THEN f.ts ELSE f.ts_vor END) END AS fuehr_vor,
           CASE WHEN f.je_richtung THEN bikegraph.tr_gemeinsam(CASE WHEN f.allgemein AND NOT bikegraph.tr_zeichen(f.ts_rueck, '240') THEN f.ts ELSE f.ts_rueck END) END AS fuehr_rueck,
           -- parse_width(width_effective, sonst width): 0 und Fehlendes ergeben keinen Wert
           CASE WHEN coalesce(f.w, 0) <> 0 THEN bikegraph.tr_runde1(f.w) END AS breite,
           -- determine_ofm, gleich wie MAPPING_OFM_SURFACE in prepare_tilda_routing.py
           -- (Großstein: https://github.com/FixMyBerlin/private-issues/issues/3961)
           CASE WHEN f.surf IN ('', 'nan') THEN 'NICHT-GEFUNDEN'
                WHEN f.surf = 'none' THEN '[TODO] Fehlt'
                WHEN f.surf = 'asphalt' THEN 'Asphalt'
                WHEN f.surf IN ('concrete', 'concrete:plates', 'concrete:lanes') THEN 'Beton (Platte etc.)'
                WHEN f.surf IN ('paving_stones', 'mosaic_sett', 'small_sett', 'bricks')
                     THEN 'Gepflastert (Berliner Platte, Mosaik, Kleinstein...)'
                WHEN f.geschliffen AND f.surf IN ('large_sett', 'sett', 'stone')
                     THEN 'Gepflastert (Berliner Platte, Mosaik, Kleinstein...)'
                WHEN f.surf IN ('large_sett', 'sett', 'stone') THEN 'Kopfsteinpflaster / Großstein'
                WHEN f.surf IN ('unpaved', 'ground', 'grass', 'sand', 'compacted', 'fine_gravel', 'pebblestone', 'gravel') THEN 'Ungebunden'
                ELSE 'Sonstige' END AS ofm,
           -- determine_farbe
           f.farbwert IN ('red', 'green') AS farbe,
           -- determine_protek: nur geschützte Radfahrstreifen; erst links, dann rechts
           CASE WHEN f.cat <> 'cyclewayOnHighwayProtected' THEN 'Ohne'
                ELSE coalesce(
                    CASE WHEN f.tm_l = 'parking' AND strpos(f.mk_l, 'barred_area') > 0 THEN 'Ruhender Verkehr (mit Sperrfläche)'
                         WHEN f.sep_l = 'bollard' THEN 'Poller (auf Sperrfläche)'
                         WHEN f.sep_l = 'bump' THEN 'Schwellen (auf Sperrfläche)'
                         WHEN f.sep_l IN ('vertical_panel', 'flex_post') THEN 'Leitboys (flexibel, auf Breitstrich, ohne Sperrfläche)'
                         WHEN f.sep_l IN ('planter', 'guard_rail', 'fence', 'jersey_barrier') THEN 'Sonstige (z.B. Pflanzkübel, Leitplanke)'
                         WHEN f.sep_l = 'no' THEN 'Ohne' END,
                    CASE WHEN f.tm_r = 'parking' AND strpos(f.mk_r, 'barred_area') > 0 THEN 'Ruhender Verkehr (mit Sperrfläche)'
                         WHEN f.sep_r = 'bollard' THEN 'Poller (auf Sperrfläche)'
                         WHEN f.sep_r = 'bump' THEN 'Schwellen (auf Sperrfläche)'
                         WHEN f.sep_r IN ('vertical_panel', 'flex_post') THEN 'Leitboys (flexibel, auf Breitstrich, ohne Sperrfläche)'
                         WHEN f.sep_r IN ('planter', 'guard_rail', 'fence', 'jersey_barrier') THEN 'Sonstige (z.B. Pflanzkübel, Leitplanke)'
                         WHEN f.sep_r = 'no' THEN 'Ohne' END,
                    'Protektionstyp nicht bekannt') END AS protek,
           -- determine_trennstreifen
           CASE WHEN starts_with(lower(f.cat), 'bicycleroad') THEN
                    CASE WHEN (f.tm_l = 'parking' AND (f.buf_l > 0 OR strpos(bikegraph.tr_strip(f.mk_l), 'dashed_line') > 0
                                                       OR strpos(bikegraph.tr_strip(f.mk_l), 'solid_line') > 0))
                           OR (f.tm_r = 'parking' AND (f.buf_r > 0 OR strpos(bikegraph.tr_strip(f.mk_r), 'dashed_line') > 0
                                                       OR strpos(bikegraph.tr_strip(f.mk_r), 'solid_line') > 0)) THEN 'ja'
                         WHEN f.tm_l = 'parking' OR f.tm_r = 'parking' THEN 'nein'
                         ELSE 'entfällt' END
                WHEN f.tm_r <> 'parking' THEN 'entfällt'
                WHEN f.buf_r >= 0.6 THEN 'ja'
                ELSE 'nein' END AS trennstreifen,
           CASE WHEN f.lc IN ('construction', 'construction_no_access') THEN 'Baustelle'
                WHEN f.lc = 'temporary' THEN 'temporärer Infrastruktur' END AS kommentar_art
    FROM schilder f
),
-- fuehr und pflicht des Wegs; je Richtung nur, wo sich beide unterscheiden (dann fuehr mit Z240, pflicht = ja). Bei
-- Einrichtungsverkehr zählt nur die Linienrichtung
regeln AS (
    SELECT g.*,
           CASE WHEN g.fuehr_vor IS NULL THEN g.fuehr_weg WHEN g.verkehrsri = 'Einrichtungsverkehr' OR g.fuehr_vor LIKE '%Z240' THEN g.fuehr_vor
                ELSE g.fuehr_rueck END AS fuehr,
           g.verkehrsri <> 'Einrichtungsverkehr' AND g.fuehr_vor <> g.fuehr_rueck AS fuehr_verschieden,
           g.pflicht_vor OR (g.verkehrsri <> 'Einrichtungsverkehr' AND g.pflicht_rueck) AS pflicht,
           g.verkehrsri <> 'Einrichtungsverkehr' AND g.pflicht_vor <> g.pflicht_rueck AS pflicht_verschieden
    FROM gelesen g
),
fertig AS (
    SELECT r.*,
           -- determine_nutz_beschr (nach der Führung)
           CASE WHEN r.fuehr = 'Mischverkehr mit motorisiertem Verkehr' THEN 'keine'
                WHEN strpos(r.ts, 'Gehwegschäden') > 0 OR strpos(r.ts, 'Radwegschäden') > 0 OR strpos(r.ts, 'Geh- und Radwegschäden') > 0
                THEN 'Schadensschild/StVO Zusatzeichen (Straßenschäden, Gehwegschäden, Radwegschäden)'
                ELSE 'keine' END AS nutz_beschr
    FROM regeln r
),
-- add_maxspeed_attributes: Tempo der Fahrbahn und seine Quelle. Straßen: eigene Werte; Radwege: das eigene maxspeed (Rad und
-- Kfz im selben Raum: Fahrradstraße, Busspur, Fußgängerzone; liest die Python-Fassung nicht), sonst parent_maxspeed, sonst
-- adjoining_maxspeed; Wege: adjoining_maxspeed. Das zweite Tempo (nachts, je Richtung) haben Straßen selbst und Radwege mit eigenem
-- oder parent_maxspeed von ihrer Straße (vorne in der id), die Richtung umgedreht, wenn der Radweg gegen deren Linie läuft
tempo AS (
    SELECT f.*, m.tempo, m.tempo_quelle, z.tempo2, z.tempo2_art, z.tempo2_richtung
    FROM fertig f
    CROSS JOIN LATERAL (
        SELECT CASE WHEN f.gruppe = 'streets' THEN nullif(f.t -> 'maxspeed', 'null')
                    WHEN f.gruppe = 'bikelanes' THEN coalesce(nullif(f.t -> 'maxspeed', 'null'), nullif(f.t -> 'parent_maxspeed', 'null'),
                                                                 nullif(f.t -> 'adjoining_maxspeed', 'null'))
                    ELSE nullif(f.t -> 'adjoining_maxspeed', 'null') END AS tempo,
               CASE WHEN f.gruppe = 'streets' THEN f.t ->> 'maxspeed_source'
                    WHEN f.gruppe = 'bikelanes' AND f.t ->> 'maxspeed' IS NOT NULL THEN 'maxspeed'
                    WHEN f.gruppe = 'bikelanes' AND f.t ->> 'parent_maxspeed' IS NOT NULL THEN 'parent_maxspeed'
                    WHEN f.t ->> 'adjoining_maxspeed' IS NOT NULL THEN 'adjoining_maxspeed' END AS tempo_quelle
    ) m
    LEFT JOIN public.roads s ON f.gruppe = 'bikelanes' AND m.tempo_quelle IN ('maxspeed', 'parent_maxspeed')
         AND s.id = substring(f.id from '^way/[0-9]+') AND s.tags ->> 'maxspeed_conditional_category' IS NOT NULL
    LEFT JOIN LATERAL (
        SELECT ST_LineLocatePoint(l.sg, ST_LineInterpolatePoint(f.g, 0.75)) - ST_LineLocatePoint(l.sg, ST_LineInterpolatePoint(f.g, 0.25)) AS vor
        FROM (SELECT ST_Transform(s.geom, 25833) AS sg) l
        WHERE s.tags ->> 'maxspeed_conditional_direction' IN ('forward', 'backward')
    ) l ON true
    LEFT JOIN LATERAL (
        SELECT q.t2 -> 'maxspeed_conditional' AS tempo2, q.t2 ->> 'maxspeed_conditional_category' AS tempo2_art,
               CASE WHEN l.vor < 0 THEN CASE q.t2 ->> 'maxspeed_conditional_direction' WHEN 'forward' THEN 'backward' ELSE 'forward' END
                    ELSE q.t2 ->> 'maxspeed_conditional_direction' END AS tempo2_richtung
        FROM (SELECT CASE WHEN f.gruppe = 'streets' THEN f.t ELSE s.tags END AS t2) q
        WHERE l.vor IS DISTINCT FROM 0  -- Richtung nicht bestimmbar: kein zweites Tempo
    ) z ON true
),
ausgabe AS (
SELECT x.reihe, x.id, x.gruppe,
       encode(ST_AsBinary(x.g), 'hex') AS geom_hex,
       -- ursprüngliche Tags mit Präfix tilda_ und ":" -> "_", ohne id, osm_id, osm_type, oneway (kommen eigens),
       -- CONFIG_REMOVE_TILDA_ATTRIBUTES und Namen der RVN-Attribute; Werte wie plain(). Als Text zusammengesetzt und einmal
       -- gelesen (dreimal schneller als jsonb_object_agg); bei doppelten Schlüsseln gilt beim Lesen der letzte, in der
       -- Reihenfolge von jsonb_each ("a_b" nach "a:b") wie das dict in load_input.py
       coalesce((SELECT ('{' || string_agg(to_json('tilda_' || replace(j.key, ':', '_'))::text || ':' ||
                     CASE jsonb_typeof(j.value)
                          WHEN 'boolean' THEN CASE WHEN j.value::boolean THEN '"True"' ELSE '"False"' END
                          WHEN 'number' THEN CASE WHEN j.value::text ~ '^-?[0-9]+\.0+$' THEN split_part(j.value::text, '.', 1)
                                                  ELSE j.value::text END
                          ELSE j.value::text END, ',') || '}')::jsonb
                 FROM jsonb_each(x.t) j
                 WHERE jsonb_typeof(j.value) <> 'null'
                   AND replace(j.key, ':', '_') NOT IN (
                       'id', 'osm_id', 'osm_type', 'oneway',
                       'lit', 'description', 'maxspeed_name_ref', 'maxspeed_confidence', 'maxspeed_details',
                       -- eigens gebildet (tempo): maxspeed, maxspeed_source und das zweite Tempo
                       'maxspeed', 'maxspeed_source', 'parent_maxspeed', 'adjoining_maxspeed', 'maxspeed_conditional',
                       'maxspeed_conditional_category', 'maxspeed_conditional_direction',
                       'mapillary_coverage', 'bridge', 'tunnel', 'todos', 'updated_age', 'updated_at', 'surface_confidence',
                       'surface_source', 'smoothness_confidence', 'length', 'offset', '_parent_highway',
                       'pflicht', 'breite', 'ofm', 'farbe', 'protek', 'trennstreifen', 'nutz_beschr', 'fuehr', 'verkehrsri',
                       'Länge', 'Kommentar')), '{}'::jsonb)
       -- id, osm_id, osm_type aus den Spalten; oneway nach der Ergänzung (Straßen und Wege ohne Wert: "no")
       || jsonb_strip_nulls(jsonb_build_object('tilda_id', x.id, 'tilda_osm_id', x.osm_id, 'tilda_osm_type', x.osm_type,
              'tilda_oneway', CASE WHEN x.gruppe <> 'bikelanes' AND coalesce(x.t ->> 'oneway', '') = '' THEN to_jsonb('no'::text)
                                   WHEN jsonb_typeof(x.t -> 'oneway') = 'null' THEN NULL
                                   ELSE bikegraph.tr_ausgabe(x.t -> 'oneway') END,
              'tilda_maxspeed', bikegraph.tr_ausgabe(x.tempo), 'tilda_maxspeed_source', x.tempo_quelle,
              'tilda_maxspeed_conditional', bikegraph.tr_ausgabe(x.tempo2),
              'tilda_maxspeed_conditional_category', x.tempo2_art, 'tilda_maxspeed_conditional_direction', x.tempo2_richtung))
       || jsonb_strip_nulls(jsonb_build_object(
              'verkehrsri', x.verkehrsri, 'fuehr', x.fuehr, 'pflicht', CASE WHEN x.pflicht THEN 'True' ELSE 'False' END,
              'fuehr_forward', CASE WHEN x.fuehr_verschieden THEN x.fuehr_vor END, 'fuehr_backward', CASE WHEN x.fuehr_verschieden THEN x.fuehr_rueck END,
              'pflicht_forward', CASE WHEN x.pflicht_verschieden THEN CASE WHEN x.pflicht_vor THEN 'True' ELSE 'False' END END,
              'pflicht_backward', CASE WHEN x.pflicht_verschieden THEN CASE WHEN x.pflicht_rueck THEN 'True' ELSE 'False' END END,
              'breite', bikegraph.tr_ausgabe(to_jsonb(x.breite)), 'ofm', x.ofm, 'farbe', CASE WHEN x.farbe THEN 'True' ELSE 'False' END,
              'protek', x.protek, 'trennstreifen', x.trennstreifen, 'nutz_beschr', x.nutz_beschr,
              'Länge', round(ST_Length(x.g)::numeric, 1),  -- Meter, auf 10 cm gerundet
              -- determine_kommentar: Baustelle oder temporäre Markierung, dazu die fehlenden Attribute in der Reihenfolge
              -- von CONFIG_ATTRIBUTES_TODO_CHECK (Pflicht und Farbe sind nie leer). array_to_string überspringt NULL; die
              -- Namen werden mit "<Text>; " verbunden und "<Text>" angehängt, ohne fehlendes Attribut bleibt nur "<Text>" (nullif)
              'Kommentar', CASE WHEN x.kommentar_art IS NOT NULL THEN
                  CASE WHEN x.kommentar_art = 'Baustelle' THEN 'Derzeit Baustelle (Stand '
                            || coalesce(to_char(to_timestamp(x.stand) AT TIME ZONE 'Europe/Berlin', 'DD.MM.YYYY'), 'unbekannt') || ')'
                       ELSE 'Temporäre Markierungen zum Erhebungszeitpunkt' END
                  || coalesce('; ' || nullif(array_to_string(ARRAY[
                      CASE WHEN x.breite IS NULL THEN 'Breite' END,
                      CASE WHEN bikegraph.tr_fehlt(x.ofm) THEN 'Ofm' END,
                      CASE WHEN bikegraph.tr_fehlt(x.protek) THEN 'Protek' END,
                      CASE WHEN bikegraph.tr_fehlt(x.trennstreifen) THEN 'Trennstreifen' END,
                      CASE WHEN bikegraph.tr_fehlt(x.nutz_beschr) THEN 'Nutz_beschr' END,
                      CASE WHEN bikegraph.tr_fehlt(x.fuehr) THEN 'Fuehr' END,
                      CASE WHEN bikegraph.tr_fehlt(x.verkehrsri) THEN 'Verkehrsri' END], ' Attribut fehlt aufgrund von ' || x.kommentar_art || '; ')
                      || ' Attribut fehlt aufgrund von ' || x.kommentar_art, ' Attribut fehlt aufgrund von ' || x.kommentar_art), '') END)) AS attrs
FROM tempo x
)
SELECT reihe, id, gruppe, geom_hex, attrs FROM ausgabe;
\endif

\if :s_abschluss
BEGIN;
DROP TABLE IF EXISTS bikegraph.input_raw;
CREATE TABLE bikegraph.input_raw AS
SELECT row_number() OVER (ORDER BY a.reihe, a.id) AS n, a.gruppe AS trace_group, a.id AS input_ref, a.geom_hex, a.attrs
FROM bikegraph.input_raw_ungeordnet a;
DROP TABLE bikegraph.input_raw_ungeordnet;
DROP TABLE bikegraph.input_oneway;
COMMIT;
SELECT trace_group, count(*) AS objekte FROM bikegraph.input_raw GROUP BY 1 ORDER BY 1;
\endif
