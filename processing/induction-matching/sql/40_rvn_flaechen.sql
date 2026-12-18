-- Flächenanalyse des RVN (korrigiertes RVN abgleich_matching_rvn2026_korr, 30/31): Schema abgleich_rvn_flaechen.
--
-- Flächen = ST_Polygonize des planar genodeten Netzes (Kreuzungen ohne Knoten, z.B. Brücken, werden dabei genodet).
-- Einbahn-Kanten: verkehrsrichtung R oder G (G ist in prepare_ren_netz.py gedreht: Linienrichtung = Fahrtrichtung);
-- B und leer gelten als beide Richtungen.
-- Eine Fläche ist einrichtungs, wenn alle Kanten ihres Rands Einbahn-Kanten sind (getrennt erfasste Fahrbahnen),
-- sonst beidrichtungs. In einer beidrichtungs Fläche sperrt jede Einbahn-Kante am Rand eine Umlaufrichtung:
-- die sind in rvn_fehlende_kanten (eine Zeile je Kante und Fläche), außer die Kante liegt auf der anderen Seite an
-- einer einrichtungs Fläche (Kreisverkehr, Fahrbahnpaar): dann gehört sie dorthin.
--
-- Tabellen:
--   stuecke             genodete Stücke mit Fläche links/rechts und RVN-Kante
--   flaechen            Flächen mit typ (einrichtung | beidrichtung) und Zahl der Einbahn-Kanten
--   kanten, einbahn     ganzes RVN und nur die Einbahn-Kanten (Martin: rvn)
--   rvn_fehlende_kanten Einbahn-Kanten am Rand beidrichtungs Flächen, nicht an einer einrichtungs Fläche (Martin: rvn_missing)
-- Lauf: processing/induction-matching/induktion.sh flaechen

DROP SCHEMA IF EXISTS abgleich_rvn_flaechen CASCADE;
CREATE SCHEMA abgleich_rvn_flaechen;

-- Endpunkte auf die Knoten (reference_vertices) gesetzt: 10_rvn.sql nodet mit 1 cm Toleranz, Endpunkte liegen teils
-- einige mm daneben, und ST_Polygonize schließt dort sonst keinen Ring.
CREATE TABLE abgleich_rvn_flaechen.kanten AS
SELECT e.id AS rvn_id, e.element_nr, e.strassenname, e.verkehrsrichtung,
       coalesce(e.verkehrsrichtung IN ('R', 'G'), false) AS einbahn,
       ST_SetPoint(ST_SetPoint(e.geom, 0, vs.geom), ST_NPoints(e.geom) - 1, vt.geom) AS geom
FROM abgleich_matching_rvn2026_korr.reference_edges e
JOIN abgleich_matching_rvn2026_korr.reference_vertices vs ON vs.id = e.source
JOIN abgleich_matching_rvn2026_korr.reference_vertices vt ON vt.id = e.target;
ALTER TABLE abgleich_rvn_flaechen.kanten ALTER COLUMN geom TYPE geometry(LineString, 25833);
CREATE INDEX ON abgleich_rvn_flaechen.kanten USING gist (geom);

-- Planar genodet (doppelte Geometrien fallen zusammen)
CREATE TABLE abgleich_rvn_flaechen.netz_stuecke AS
SELECT row_number() OVER () AS id, (d).geom
FROM (SELECT ST_Dump(ST_UnaryUnion(ST_Collect(geom))) AS d FROM abgleich_rvn_flaechen.kanten) s;
CREATE INDEX ON abgleich_rvn_flaechen.netz_stuecke USING gist (geom);

CREATE TABLE abgleich_rvn_flaechen.flaechen AS
SELECT row_number() OVER (ORDER BY ST_XMin(geom), ST_YMin(geom)) AS id, geom
FROM (SELECT (ST_Dump(ST_Polygonize(geom))).geom AS geom FROM abgleich_rvn_flaechen.netz_stuecke) p;
ALTER TABLE abgleich_rvn_flaechen.flaechen ADD PRIMARY KEY (id);
CREATE INDEX ON abgleich_rvn_flaechen.flaechen USING gist (geom);

-- Je Stück: Punkte 5 cm links und rechts der Mitte (in Stückrichtung) und die Fläche, in der sie liegen.
-- Eine Fläche mit Loch enthält den Punkt nicht, wenn er im Loch liegt: ST_Contains passt.
CREATE TABLE abgleich_rvn_flaechen.stuecke AS
WITH m AS (
  SELECT s.id, s.geom,
         ST_LineInterpolatePoint(s.geom, 0.5) AS p,
         ST_Azimuth(ST_LineInterpolatePoint(s.geom, 0.49), ST_LineInterpolatePoint(s.geom, 0.51)) AS az
  FROM abgleich_rvn_flaechen.netz_stuecke s
), lr AS (
  SELECT id, geom,
         ST_Translate(p, 0.05 * sin(az - pi() / 2), 0.05 * cos(az - pi() / 2)) AS p_links,
         ST_Translate(p, 0.05 * sin(az + pi() / 2), 0.05 * cos(az + pi() / 2)) AS p_rechts
  FROM m
)
SELECT lr.id, lr.geom,
       (SELECT f.id FROM abgleich_rvn_flaechen.flaechen f WHERE ST_Contains(f.geom, lr.p_links) LIMIT 1) AS flaeche_links,
       (SELECT f.id FROM abgleich_rvn_flaechen.flaechen f WHERE ST_Contains(f.geom, lr.p_rechts) LIMIT 1) AS flaeche_rechts
FROM lr;

-- Stück -> RVN-Kanten (eine Kante kann durch Nodung in mehrere Stücke zerfallen; deckungsgleiche Kanten teilen ein
-- Stück). gleich = Stückrichtung ist Kantenrichtung (= Fahrtrichtung der Einbahn-Kante).
CREATE TABLE abgleich_rvn_flaechen.stueck_kante AS
SELECT s.id AS stueck_id, k.rvn_id, k.einbahn,
       ST_LineLocatePoint(k.geom, ST_StartPoint(s.geom)) < ST_LineLocatePoint(k.geom, ST_EndPoint(s.geom)) AS gleich
FROM abgleich_rvn_flaechen.stuecke s
JOIN abgleich_rvn_flaechen.kanten k
  ON k.geom && ST_Expand(s.geom, 0.02) AND ST_Covers(ST_Buffer(k.geom, 0.02), s.geom);

-- Kante-Fläche: Fläche links der Fahrtrichtung -> Umlauf gegen den Uhrzeigersinn möglich, im Uhrzeigersinn gesperrt.
-- Ein Stück, das auf beiden Seiten an derselben Fläche liegt (Stich in die Fläche), sperrt beide Seiten nicht
-- als Umlaufrichtung und zählt hier nicht.
CREATE TABLE abgleich_rvn_flaechen.kante_flaeche AS
SELECT sk.rvn_id, sk.einbahn, x.flaeche_id,
       CASE WHEN x.links = sk.gleich THEN 'uhrzeigersinn' ELSE 'gegen_uhrzeigersinn' END AS gesperrt,
       sum(ST_Length(s.geom)) AS rand_m
FROM abgleich_rvn_flaechen.stueck_kante sk
JOIN abgleich_rvn_flaechen.stuecke s ON s.id = sk.stueck_id
CROSS JOIN LATERAL (VALUES (s.flaeche_links, true), (s.flaeche_rechts, false)) x(flaeche_id, links)
WHERE x.flaeche_id IS NOT NULL
  AND s.flaeche_links IS DISTINCT FROM s.flaeche_rechts
GROUP BY 1, 2, 3, 4;

ALTER TABLE abgleich_rvn_flaechen.flaechen
  ADD COLUMN typ text, ADD COLUMN kanten int, ADD COLUMN einbahn_kanten int,
  ADD COLUMN gesperrt text, ADD COLUMN umfang_m numeric, ADD COLUMN flaeche_m2 numeric;
UPDATE abgleich_rvn_flaechen.flaechen f
SET typ = CASE WHEN a.einbahn = a.kanten THEN 'einrichtung' ELSE 'beidrichtung' END,
    kanten = a.kanten, einbahn_kanten = a.einbahn, gesperrt = a.gesperrt,
    umfang_m = round(ST_Perimeter(f.geom)::numeric, 1), flaeche_m2 = round(ST_Area(f.geom)::numeric)
FROM (
  SELECT flaeche_id, count(DISTINCT rvn_id)::int AS kanten,
         count(DISTINCT rvn_id) FILTER (WHERE einbahn)::int AS einbahn,
         -- welche Umlaufrichtungen durch Einbahn-Kanten gesperrt sind
         CASE count(DISTINCT gesperrt) FILTER (WHERE einbahn)
           WHEN 0 THEN 'keine' WHEN 2 THEN 'beide' ELSE min(gesperrt) FILTER (WHERE einbahn) END AS gesperrt
  FROM abgleich_rvn_flaechen.kante_flaeche GROUP BY 1
) a
WHERE a.flaeche_id = f.id;

-- Ergebnis: Einbahn-Kanten am Rand beidrichtungs Flächen, die an keiner einrichtungs Fläche liegen (Kreisverkehre
-- und Fahrbahnpaare sind damit draußen). Je Kante und Fläche eine Zeile; die Geometrie ist die ganze RVN-Kante,
-- gedreht: sie zeigt die fehlende Gegenrichtung.
-- andere_seite: Typ der Fläche auf der anderen Seite der Kante (beidrichtung, aussen = Netzrand).
CREATE TABLE abgleich_rvn_flaechen.rvn_fehlende_kanten AS
SELECT row_number() OVER (ORDER BY kf.rvn_id, kf.flaeche_id) AS id,
       kf.rvn_id, k.element_nr, k.strassenname, k.verkehrsrichtung, kf.flaeche_id, kf.gesperrt,
       f.kanten AS flaeche_kanten, f.einbahn_kanten AS flaeche_einbahn_kanten,
       coalesce((SELECT string_agg(DISTINCT coalesce(f2.typ, 'aussen'), ',')
                 FROM abgleich_rvn_flaechen.stueck_kante sk
                 JOIN abgleich_rvn_flaechen.stuecke s ON s.id = sk.stueck_id
                 LEFT JOIN abgleich_rvn_flaechen.flaechen f2
                   ON f2.id = CASE WHEN s.flaeche_links = kf.flaeche_id THEN s.flaeche_rechts ELSE s.flaeche_links END
                 WHERE sk.rvn_id = kf.rvn_id
                   AND kf.flaeche_id IN (s.flaeche_links, s.flaeche_rechts)), 'aussen') AS andere_seite,
       round(kf.rand_m::numeric, 1) AS rand_m,
       round(ST_Length(k.geom)::numeric, 1) AS laenge_m,
       ST_Reverse(k.geom) AS geom  -- gedreht: Linienrichtung = fehlende Richtung
FROM abgleich_rvn_flaechen.kante_flaeche kf
JOIN abgleich_rvn_flaechen.flaechen f ON f.id = kf.flaeche_id AND f.typ = 'beidrichtung'
JOIN abgleich_rvn_flaechen.kanten k ON k.rvn_id = kf.rvn_id
WHERE kf.einbahn
  -- Kanten einer einrichtungs Fläche (Kreisverkehr, Fahrbahnpaar) gehören dorthin und fehlen nicht
  AND NOT EXISTS (SELECT 1 FROM abgleich_rvn_flaechen.kante_flaeche kf2
                  JOIN abgleich_rvn_flaechen.flaechen f2 ON f2.id = kf2.flaeche_id AND f2.typ = 'einrichtung'
                  WHERE kf2.rvn_id = kf.rvn_id);
ALTER TABLE abgleich_rvn_flaechen.rvn_fehlende_kanten ADD PRIMARY KEY (id);
ALTER TABLE abgleich_rvn_flaechen.rvn_fehlende_kanten ALTER COLUMN geom TYPE geometry(LineString, 25833);
CREATE INDEX ON abgleich_rvn_flaechen.rvn_fehlende_kanten USING gist (geom);

-- Für Martin: ganzes RVN und nur die Einbahn-Kanten (Linienrichtung = Fahrtrichtung)
ALTER TABLE abgleich_rvn_flaechen.kanten ADD PRIMARY KEY (rvn_id);
CREATE TABLE abgleich_rvn_flaechen.einbahn AS SELECT * FROM abgleich_rvn_flaechen.kanten WHERE einbahn;
ALTER TABLE abgleich_rvn_flaechen.einbahn ADD PRIMARY KEY (rvn_id);
CREATE INDEX ON abgleich_rvn_flaechen.einbahn USING gist (geom);

ANALYZE abgleich_rvn_flaechen.kanten;
ANALYZE abgleich_rvn_flaechen.einbahn;
ANALYZE abgleich_rvn_flaechen.flaechen;
ANALYZE abgleich_rvn_flaechen.rvn_fehlende_kanten;
