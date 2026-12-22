-- Martin-Ebenen (martin/induktion.yaml) aus einem Lauf der Induktion (induktion.sh karte <schema>).
-- psql-Variable lauf: Schema des Laufs (pfad, hmm, alternative, verbindung).
-- Eingang außerdem: abgleich_graph_rvn2026.g (Leiternetz), abgleich_matching_rvn2026_korr.reference_edges (RVN).
-- Ausgang (Schema abgleich_induktion_karte):
--   induction_path          je Richtung und Führungsform des Wegs die Wegstücke (pfad_form), mit der Hauptform der
--                           Richtung, der HMM-Form und gleich_hmm
--   induction_alternatives  Alternativen je Richtung (rang, gewicht, anteil)
--   induction_gaps          Brüche als Punkte:
--                             getrennt   aufeinanderfolgende Richtungen (verbindung), deren Wege sich nicht berühren
--                                        (nicht direkt, kein gemeinsamer Leiter, > 0,5 m); Punkt = Mitte der kürzesten
--                                        Verbindungslinie, abstand_m = deren Länge
--                             ohne_pfad  Richtung ohne Weg; Punkt = Mitte der RVN-Kante
--                           luecke_key laufübergreifend aus den RVN-Nummern, Richtung = Ziel-Verknüpfungspunkt
--                           (ri 0 -> endet_bei_vp, ri 1 -> beginnt_bei_vp): getrennt <element_nr_a>><vp_a>|<element_nr_b>><vp_b>,
--                           ohne_pfad <element_nr>><vp>; id = 60 bit aus md5(luecke_key) (Martin braucht eine Zahl)
--   osm_*                   Leiter der Induktion nach Klasse (Widerstand je Meter wie im Leitwert, --ind_strasse_fak 2):
--                             osm_bike_infra    Radinfrastruktur (1)
--                             osm_roads         Fahrbahnen ohne highway=service (2)
--                             osm_service_ways  highway=service: Fahrbahn (2), Erschließung außerhalb des Routings
--                                               (#service 1,5) und gesperrt (#gesperrt 30)
--                             osm_footways      highway footway / pedestrian ohne Radinfrastruktur (2)
--                             osm_paths         übrige Wege ohne Radinfrastruktur (path, track, …; 2)
--                             osm_other         Treppen (3), Baustellen (3), übrige gesperrte Kanten (30)
--                           Geometrie in Fahrtrichtung bei Einbahn; kern_bonus = Kante aus dem TILDA-Routing
\set ON_ERROR_STOP 1
BEGIN;
CREATE SCHEMA IF NOT EXISTS abgleich_induktion_karte;
DROP TABLE IF EXISTS abgleich_induktion_karte.induction_path, abgleich_induktion_karte.induction_alternatives,
    abgleich_induktion_karte.induction_gaps, abgleich_induktion_karte.leiter, abgleich_induktion_karte.osm_bike_infra,
    abgleich_induktion_karte.osm_roads, abgleich_induktion_karte.osm_service_ways, abgleich_induktion_karte.osm_footways,
    abgleich_induktion_karte.osm_paths, abgleich_induktion_karte.osm_other;

CREATE TABLE abgleich_induktion_karte.induction_path AS
SELECT row_number() OVER (ORDER BY p.rvn_id, p.ri, coalesce(p.fuehr, '-'))::bigint AS id, p.rvn_id, p.ri, h.element_nr,
       coalesce(p.fuehr, '-') AS pfad_form, h.fuehr AS hauptform, h.hmm, coalesce(h.gleich, false) AS gleich_hmm,
       round(sum(p.m)) AS m, ST_Multi(ST_Collect(p.geom))::geometry(MultiLineString, 25833) AS geom
FROM :"lauf".pfad p JOIN :"lauf".hmm h USING (rvn_id, ri)
GROUP BY p.rvn_id, p.ri, h.element_nr, coalesce(p.fuehr, '-'), h.fuehr, h.hmm, h.gleich;

CREATE TABLE abgleich_induktion_karte.induction_alternatives AS
SELECT row_number() OVER (ORDER BY rvn_id, ri, rang)::bigint AS id, rvn_id, ri, rang, gewicht, anteil, m, hauptform, geom
FROM :"lauf".alternative;

CREATE TABLE abgleich_induktion_karte.induction_gaps AS
WITH pg AS (SELECT rvn_id, ri, array_agg(kante) AS kanten, ST_Collect(geom) AS g FROM :"lauf".pfad GROUP BY 1, 2),
br AS (
    SELECT 'getrennt'::text AS art, v.rvn_a, v.ri_a, v.rvn_b, v.ri_b, v.art AS verbindung, v.gleiche_flaeche,
           ST_ShortestLine(a.g, b.g) AS l
    FROM :"lauf".verbindung v
    JOIN pg a ON a.rvn_id = v.rvn_a AND a.ri = v.ri_a
    JOIN pg b ON b.rvn_id = v.rvn_b AND b.ri = v.ri_b
    WHERE NOT (v.art = 'direkt' OR a.kanten && b.kanten OR ST_DWithin(a.g, b.g, 0.5))
    UNION ALL
    SELECT 'ohne_pfad', h.rvn_id, h.ri, NULL, NULL, NULL, NULL, NULL
    FROM :"lauf".hmm h WHERE h.fuehr IS NULL
)
SELECT ('x' || substr(md5(k.luecke_key), 1, 15))::bit(60)::bigint AS id, k.luecke_key, br.art, br.rvn_a, br.ri_a,
       ea.element_nr AS element_nr_a, br.rvn_b, br.ri_b, eb.element_nr AS element_nr_b, br.verbindung, br.gleiche_flaeche,
       round(ST_Length(br.l)::numeric, 1) AS abstand_m,
       CASE WHEN br.art = 'getrennt' THEN ST_LineInterpolatePoint(br.l, 0.5)
            ELSE ST_LineInterpolatePoint(ea.geom, 0.5) END::geometry(Point, 25833) AS geom
FROM br
JOIN abgleich_matching_rvn2026_korr.reference_edges ea ON ea.id = br.rvn_a
LEFT JOIN abgleich_matching_rvn2026_korr.reference_edges eb ON eb.id = br.rvn_b
CROSS JOIN LATERAL (
    SELECT ea.element_nr || '>' || CASE WHEN br.ri_a = 0 THEN ea.endet_bei_vp ELSE ea.beginnt_bei_vp END
           || coalesce('|' || eb.element_nr || '>' || CASE WHEN br.ri_b = 0 THEN eb.endet_bei_vp ELSE eb.beginnt_bei_vp END, '')
           AS luecke_key
) k;

-- Leiter mit Klasse (typ) und Widerstand je Meter
CREATE TEMP TABLE leiter ON COMMIT DROP AS
WITH g AS (
    SELECT g.*, (faktor0 IS NULL AND faktor1 IS NULL) AS nr,
           CASE WHEN faktor0 IS NOT NULL THEN coalesce(fuehr0, '') ELSE coalesce(fuehr1, '') END AS f_h,
           CASE WHEN faktor0 IS NOT NULL THEN CASE WHEN faktor1 IS NOT NULL THEN coalesce(fuehr1, '') END END AS f_r
    FROM abgleich_graph_rvn2026.g g WHERE len > 0
), k AS (
    SELECT g.*, (f_h = ANY (ARRAY['Radfahrstreifen', 'Radfahrstreifen mit Linienverkehr frei (Z237 mit Z1026-32)',
        E'Bussonderfahrstreifen mit Radverkehr frei (Z245 mit Z1022‐10)', 'Geschützter Radfahrstreifen', 'Schutzstreifen',
        'Fahrradstraße /-zone (Z 244)', 'Radweg', 'Gemeinsamer Geh- und Radweg mit Z240',
        'Gehweg mit Zusatzzeichen "Radverkehr frei" (Z239 mit Z1022-10)', 'Fußgängerzone "Radverkehr frei" (Z242 mit Z1022-10)',
        'Kreuzungsweg', '[TODO] Klärung notwendig'])) AS rad
    FROM g
)
SELECT id::bigint AS id,
       CASE WHEN nr THEN 'unbequem' WHEN rad THEN 'radinfra'
            WHEN f_h = 'Mischverkehr mit motorisiertem Verkehr' OR (herkunft = 'fahrbahn' AND f_h NOT LIKE 'Sonstige Wege%') THEN 'strasse'
            ELSE 'fussweg' END AS typ,
       CASE WHEN nr THEN '#' || coalesce(zusatz, 'gesperrt') WHEN f_h = '' THEN 'Keine Radinfrastruktur vorhanden' ELSE f_h END AS form,
       CASE WHEN nr THEN CASE zusatz WHEN 'service' THEN 1.5 WHEN 'treppe' THEN 3.0 WHEN 'baustelle' THEN 3.0 ELSE 30.0 END
            WHEN rad THEN 1.0 ELSE 2.0 END::numeric AS widerstand_m,
       (NOT nr AND f_r IS NULL) AS einbahn, herkunft, highway, routing_id IS NOT NULL AS kern_bonus, round(len::numeric, 1) AS m,
       CASE WHEN faktor0 IS NULL AND faktor1 IS NOT NULL THEN ST_Reverse(geom) ELSE geom END::geometry(LineString, 25833) AS geom
FROM k;

CREATE TABLE abgleich_induktion_karte.osm_bike_infra AS SELECT * FROM leiter WHERE typ = 'radinfra';
CREATE TABLE abgleich_induktion_karte.osm_service_ways AS SELECT * FROM leiter
    WHERE highway = 'service' AND (typ = 'strasse' OR form IN ('#service', '#gesperrt'));
CREATE TABLE abgleich_induktion_karte.osm_roads AS SELECT * FROM leiter WHERE typ = 'strasse' AND highway IS DISTINCT FROM 'service';
CREATE TABLE abgleich_induktion_karte.osm_footways AS SELECT * FROM leiter WHERE typ = 'fussweg' AND highway IN ('footway', 'pedestrian');
CREATE TABLE abgleich_induktion_karte.osm_paths AS SELECT * FROM leiter
    WHERE typ = 'fussweg' AND highway IS DISTINCT FROM 'footway' AND highway IS DISTINCT FROM 'pedestrian';
CREATE TABLE abgleich_induktion_karte.osm_other AS SELECT * FROM leiter
    WHERE typ = 'unbequem' AND NOT (highway = 'service' AND form IN ('#service', '#gesperrt'));

ALTER TABLE abgleich_induktion_karte.induction_gaps ADD UNIQUE (luecke_key);
COMMENT ON TABLE abgleich_induktion_karte.induction_path IS :'lauf';
COMMIT;

DO $$ DECLARE t text; BEGIN
FOREACH t IN ARRAY ARRAY['induction_path', 'induction_alternatives', 'induction_gaps', 'osm_bike_infra', 'osm_roads',
                         'osm_service_ways', 'osm_footways', 'osm_paths', 'osm_other'] LOOP
    EXECUTE format('ALTER TABLE abgleich_induktion_karte.%I ADD PRIMARY KEY (id)', t);
    EXECUTE format('CREATE INDEX ON abgleich_induktion_karte.%I USING gist (geom)', t);
END LOOP; END $$;

SELECT 'induction_path' AS tabelle, count(*) FROM abgleich_induktion_karte.induction_path
UNION ALL SELECT 'induction_alternatives', count(*) FROM abgleich_induktion_karte.induction_alternatives
UNION ALL SELECT 'induction_gaps ' || art, count(*) FROM abgleich_induktion_karte.induction_gaps GROUP BY art
UNION ALL SELECT 'osm_bike_infra', count(*) FROM abgleich_induktion_karte.osm_bike_infra
UNION ALL SELECT 'osm_roads', count(*) FROM abgleich_induktion_karte.osm_roads
UNION ALL SELECT 'osm_service_ways', count(*) FROM abgleich_induktion_karte.osm_service_ways
UNION ALL SELECT 'osm_footways', count(*) FROM abgleich_induktion_karte.osm_footways
UNION ALL SELECT 'osm_paths', count(*) FROM abgleich_induktion_karte.osm_paths
UNION ALL SELECT 'osm_other', count(*) FROM abgleich_induktion_karte.osm_other;
