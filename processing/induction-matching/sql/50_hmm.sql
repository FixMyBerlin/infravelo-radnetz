-- HMM/Viterbi-Ergebnis von main (tilda-static-data 7cc4a4e, Lauf vom 2026-12-14): Vergleichsbasis der Induktion (induction.sh hmm).
-- Eingang:
--   abgleich_hmm.datensatz_b  Datensatz B REN+ (infravelo-ren-datensatz-b-fortlaufend)
--   abgleich_hmm.datensatz_c  Datensatz C REN+ (infravelo-ren-datensatz-c-fortlaufend), wie geliefert
--   public.routing            TILDA-Routing (OSM 2026-12-13), Geometrie der gewonnenen Wege
-- Nur das Radvorrangnetz (radverkehrsnetz = Radvorrangnetz, wie export_rvn_teilnetz.py und filterRvn.ts): B und C
-- sind fürs ganze REN+ geliefert, das RVN ist daraus gefiltert.
-- Ausgang (Schema abgleich_hmm):
--   richtung        je element_nr und ri die Führungsform des HMM (Vergleich der Induktion, --hmm_tab): die Form mit den
--                   meisten Metern in B; "Kreuzungsweg" und "Kreuzungsweg (Konvertiert)" nur, wenn die Richtung keine
--                   andere Form hat. m = Meter dieser Form.
--                   "Radfahrstreifen (OSM:…)" (nach dem Matching umgewandelte Schutzstreifen) zählt als Schutzstreifen, wie im Weg.
--   richtung_c      ebenso, aber umgewandelte Schutzstreifen als Radfahrstreifen: Vergleich für Datensatz C
--   b_osm_schnitte  je Zeile von B und gewonnenem Weg (tilda_ids, ";"-getrennt; eine Zeile von B fasst
--                   aufeinanderfolgende Intervalle mit gleichen Attributen zusammen) das Stück des Wegs, auf das
--                   Anfang und Ende der Zeile projizieren (ST_LineLocatePoint), in Fahrtrichtung der Zeile (ri)
--                   ausgerichtet. Geometrie wie im Matching: Mittellinie des Routing-Wegs, Seitenwege
--                   (…/cycleway/left|right) ohne Versatz (versatz_m = Tag offset, nur zur Info).
--                   Spalten aus B: b_id (ogc_fid), element_nr, ri, Attribute; je Weg: tilda_id, weg_nr / n_wege
--                   (Stelle in tilda_ids), kategorie (Routing), osm_m, rvn_m (Länge der B-Zeile),
--                   abstand_m (größter Abstand eines Punkts des Stücks, alle 5 m, zur B-Zeile; einseitig, weil
--                   eine zusammengefasste Zeile länger ist als jedes ihrer Stücke; groß = Projektion fraglich).
--                   Ohne Stück bleiben Zeilen ohne Gewinner (kein Match) und Wege, die im Routing fehlen.
--   datensatz_c     auf das Radvorrangnetz gekürzt
BEGIN;
DROP TABLE IF EXISTS abgleich_hmm.richtung;
CREATE TABLE abgleich_hmm.richtung AS
WITH b AS (
    SELECT element_nr, ri::int AS ri, CASE WHEN fuehr LIKE 'Radfahrstreifen (OSM:%' THEN 'Schutzstreifen' ELSE fuehr END AS fuehr,
           sum(ST_Length(geom)) AS m
    FROM abgleich_hmm.datensatz_b WHERE radverkehrsnetz = 'Radvorrangnetz' GROUP BY 1, 2, 3
)
SELECT DISTINCT ON (element_nr, ri) element_nr, ri, fuehr, m
FROM b ORDER BY element_nr, ri, (fuehr LIKE 'Kreuzungsweg%'), m DESC, fuehr;
CREATE UNIQUE INDEX ON abgleich_hmm.richtung (element_nr, ri);
DROP TABLE IF EXISTS abgleich_hmm.richtung_c;
CREATE TABLE abgleich_hmm.richtung_c AS
WITH b AS (
    SELECT element_nr, ri::int AS ri, CASE WHEN fuehr LIKE 'Radfahrstreifen (OSM:%' THEN 'Radfahrstreifen' ELSE fuehr END AS fuehr,
           sum(ST_Length(geom)) AS m
    FROM abgleich_hmm.datensatz_b WHERE radverkehrsnetz = 'Radvorrangnetz' GROUP BY 1, 2, 3
)
SELECT DISTINCT ON (element_nr, ri) element_nr, ri, fuehr, m
FROM b ORDER BY element_nr, ri, (fuehr LIKE 'Kreuzungsweg%'), m DESC, fuehr;
CREATE UNIQUE INDEX ON abgleich_hmm.richtung_c (element_nr, ri);
DROP TABLE IF EXISTS abgleich_hmm.b_osm_schnitte;

CREATE TABLE abgleich_hmm.b_osm_schnitte AS
WITH b AS (
    SELECT ogc_fid AS b_id, element_nr, ri, strassenname, radverkehrsnetz, fuehr, pflicht, breite, ofm, protek, data_source,
           hmm_regel, hmm_konfidenz, hmm_kandidaten, tilda_id AS b_tilda_id, tilda_ids, ST_GeometryN(geom, 1) AS g
    FROM abgleich_hmm.datensatz_b
    WHERE tilda_ids IS NOT NULL AND tilda_ids <> '' AND radverkehrsnetz = 'Radvorrangnetz'
), w AS (
    SELECT b.*, x.tilda_id, x.weg_nr::int AS weg_nr, count(*) OVER (PARTITION BY b.b_id)::int AS n_wege
    FROM b, unnest(string_to_array(b.tilda_ids, ';')) WITH ORDINALITY AS x(tilda_id, weg_nr)
), p AS (
    SELECT w.*, r.tags->>'category' AS kategorie, (r.tags->>'offset')::numeric AS versatz_m, rg,
           ST_LineLocatePoint(rg, ST_StartPoint(w.g)) AS f1, ST_LineLocatePoint(rg, ST_EndPoint(w.g)) AS f2
    FROM w JOIN public.routing r ON r.id = w.tilda_id
    CROSS JOIN LATERAL (SELECT ST_Transform(r.geom, 25833) AS rg) t
), s AS (
    SELECT p.*, ST_LineSubstring(rg, least(f1, f2), greatest(f1, f2)) AS stueck
    FROM p WHERE f1 <> f2
)
SELECT row_number() OVER (ORDER BY element_nr, ri, b_id, weg_nr)::bigint AS id, b_id, element_nr, ri, strassenname,
       radverkehrsnetz, fuehr, pflicht, breite, ofm, protek, data_source, hmm_regel, hmm_konfidenz, hmm_kandidaten,
       tilda_id, tilda_id = b_tilda_id AS haupt_weg, weg_nr, n_wege, kategorie, versatz_m,
       round(ST_Length(stueck)::numeric, 1) AS osm_m, round(ST_Length(g)::numeric, 1) AS rvn_m,
       round((SELECT max(ST_Distance(d.geom, g)) FROM ST_DumpPoints(ST_Segmentize(stueck, 5)) d)::numeric, 1) AS abstand_m,
       -- in Fahrtrichtung: ri 0 entlang der RVN-Linie, ri 1 dagegen
       (CASE WHEN (f1 < f2) = (ri = 0) THEN stueck ELSE ST_Reverse(stueck) END)::geometry(LineString, 25833) AS geom
FROM s;

ALTER TABLE abgleich_hmm.b_osm_schnitte ADD PRIMARY KEY (id);
CREATE INDEX ON abgleich_hmm.b_osm_schnitte USING gist (geom);

DELETE FROM abgleich_hmm.datensatz_c WHERE radverkehrsnetz IS DISTINCT FROM 'Radvorrangnetz';
ALTER TABLE abgleich_hmm.datensatz_c ALTER COLUMN geom TYPE geometry(LineString, 25833);
CREATE INDEX IF NOT EXISTS datensatz_c_geom_idx ON abgleich_hmm.datensatz_c USING gist (geom);
COMMIT;
ANALYZE abgleich_hmm.b_osm_schnitte, abgleich_hmm.datensatz_c;

-- Abdeckung (RVN): Zeilen von B mit Gewinner, davon mit Stück; Wege ohne Routing-Geometrie
WITH b AS (SELECT ogc_fid, x.id FROM abgleich_hmm.datensatz_b, unnest(string_to_array(tilda_ids, ';')) x(id)
           WHERE tilda_ids <> '' AND radverkehrsnetz = 'Radvorrangnetz')
SELECT count(DISTINCT b.ogc_fid) AS b_zeilen_mit_gewinner,
       (SELECT count(DISTINCT b_id) FROM abgleich_hmm.b_osm_schnitte) AS b_zeilen_mit_stueck,
       count(*) AS paare_b_weg, (SELECT count(*) FROM abgleich_hmm.b_osm_schnitte) AS stuecke,
       count(*) FILTER (WHERE r.id IS NULL) AS paare_ohne_routing
FROM b LEFT JOIN public.routing r ON r.id = b.id;
SELECT width_bucket(abstand_m, 0, 50, 5) AS abstand_klasse_10m, count(*), round(sum(osm_m) / 1000, 1) AS km
FROM abgleich_hmm.b_osm_schnitte GROUP BY 1 ORDER BY 1;
SELECT 'richtung' AS tabelle, count(*) FROM abgleich_hmm.richtung
UNION ALL SELECT 'datensatz_c', count(*) FROM abgleich_hmm.datensatz_c
UNION ALL SELECT 'b_osm_schnitte', count(*) FROM abgleich_hmm.b_osm_schnitte;
