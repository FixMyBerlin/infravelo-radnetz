-- Schritt 0a3: Verbindungsstücke (tilda_category = cyclewayLink) übernehmen die Werte des Wegs, von dem sie kommen (nach sql/04b, vor
-- sql/05). Wie inherit_link_attributes in processing/scripts/prepare_tilda_routing.py; Änderungen dort auch hier.
-- Quelle ist der beste Weg, der an einem Knoten anschließt (link_source_rank): Radweg, Geh- und Radweg oder freigegebener Gehweg, dann
-- [TODO], Sonstige Wege, Kreuzungsweg, Radinfrastruktur auf der Fahrbahn, Fahrbahn; bei gleichem Rang das längste Stück zwischen zwei
-- Knoten. Aneinanderhängende Verbindungsstücke zählen als eines. Knoten = Stützpunkt mehrerer Wege in public.routing oder Endpunkt.
-- Eigen bleiben ID, verkehrsri, nutz_beschr, Tempo, Kommentar und tilda_category. Ohne Anschluss bleibt "[TODO] Führung fehlt".
\set ON_ERROR_STOP 1
BEGIN;
CREATE TEMP TABLE weg ON COMMIT DROP AS
SELECT row_number() OVER () AS nr, r.tags->>'source_id' AS input_ref,
       CASE r.tags->>'source_table' WHEN 'bikelanes' THEN 'bikelanes' WHEN 'roads' THEN 'streets' ELSE 'paths' END AS trace_group,
       r.tags->>'source_table' = 'bikelanes' AND r.tags->>'category' = 'cyclewayLink' AS link, r.geom
FROM public.routing r;
CREATE INDEX ON weg USING gist (geom);
ANALYZE weg;
-- Wege an den Verbindungsstücken und ihre Stützpunkte; für die Zahl der Wege je Punkt auch deren Nachbarn
CREATE TEMP TABLE nah ON COMMIT DROP AS
SELECT DISTINCT w.nr FROM weg l JOIN weg w ON w.geom && l.geom AND ST_Intersects(w.geom, l.geom) WHERE l.link;
CREATE TEMP TABLE umfeld ON COMMIT DROP AS
SELECT DISTINCT w.nr FROM nah n JOIN weg a USING (nr) JOIN weg w ON w.geom && a.geom;
CREATE TEMP TABLE punkt ON COMMIT DROP AS
SELECT w.nr, d.path[1] AS i, ST_NPoints(w.geom) AS n, ST_AsBinary(d.geom) AS p
FROM umfeld u JOIN weg w USING (nr) CROSS JOIN LATERAL ST_DumpPoints(w.geom) d;
CREATE TEMP TABLE knoten ON COMMIT DROP AS
SELECT p FROM punkt GROUP BY p HAVING count(DISTINCT nr) > 1 OR bool_or(i IN (1, n));
CREATE INDEX ON knoten (p);
ANALYZE punkt, knoten;
-- Stücke zwischen zwei Knoten
CREATE TEMP TABLE stueck ON COMMIT DROP AS
SELECT k.nr, k.p AS a, lead(k.p) OVER w AS b, k.i AS von, lead(k.i) OVER w AS bis
FROM (SELECT p.nr, p.i, p.p FROM punkt p JOIN nah USING (nr) JOIN knoten USING (p)) k
WINDOW w AS (PARTITION BY k.nr ORDER BY k.i);
DELETE FROM stueck WHERE b IS NULL;
-- Gruppen aneinanderhängender Verbindungsstücke: kleinste erreichbare Nummer
CREATE TEMP TABLE linkpunkt ON COMMIT DROP AS
SELECT DISTINCT s.nr, x.p FROM stueck s JOIN weg w USING (nr) CROSS JOIN LATERAL (VALUES (s.a), (s.b)) x(p) WHERE w.link;
CREATE TEMP TABLE gruppe ON COMMIT DROP AS
WITH RECURSIVE nachbar AS (SELECT DISTINCT x.nr AS a, y.nr AS b FROM linkpunkt x JOIN linkpunkt y USING (p)),
erreicht AS (SELECT a AS nr, b FROM nachbar UNION SELECT e.nr, n.b FROM erreicht e JOIN nachbar n ON n.a = e.b)
SELECT nr, min(b) AS gruppe FROM erreicht GROUP BY nr;
CREATE TEMP TABLE quelle ON COMMIT DROP AS
SELECT DISTINCT ON (g.gruppe) g.gruppe, i.attrs
FROM gruppe g JOIN linkpunkt l USING (nr)
JOIN stueck s ON s.a = l.p OR s.b = l.p
JOIN weg w ON w.nr = s.nr AND NOT w.link
JOIN bikegraph.input_raw i ON i.input_ref = w.input_ref AND i.trace_group = w.trace_group
CROSS JOIN LATERAL (SELECT i.attrs->>'fuehr' AS f) f
CROSS JOIN LATERAL (
    SELECT CASE WHEN w.trace_group = 'streets' THEN 5
                WHEN w.input_ref LIKE '%/cycleway/%' THEN 4
                WHEN f.f IN ('Radweg', 'Gemeinsamer Geh- und Radweg mit Z240', 'Gehweg mit Zusatzzeichen "Radverkehr frei" (Z239 mit Z1022-10)',
                             'Fußgängerzone "Radverkehr frei" (Z242 mit Z1022-10)')
                     OR (f.f LIKE 'Sonstige Wege%' AND i.attrs->>'tilda_category' LIKE 'footAndCyclewayShared%') THEN 0
                WHEN f.f LIKE '[TODO]%' THEN 1
                WHEN f.f LIKE 'Sonstige Wege%' THEN 2
                WHEN f.f = 'Kreuzungsweg' THEN 3
                ELSE 4 END AS rang) r
CROSS JOIN LATERAL (
    SELECT round(ST_Length(ST_Transform(ST_MakeLine(d.geom ORDER BY d.path), 25833))::numeric, 1) AS laenge
    FROM ST_DumpPoints(w.geom) d WHERE d.path[1] BETWEEN s.von AND s.bis) m
ORDER BY g.gruppe, r.rang, m.laenge DESC, w.input_ref COLLATE "C";
\echo 'Verbindungsstücke mit Werten ihrer Quelle'
WITH erbe AS (SELECT ARRAY['fuehr', 'pflicht', 'breite', 'ofm', 'farbe', 'protek', 'trennstreifen', 'tilda_traffic_sign', 'tilda_traffic_sign_forward',
                           'tilda_traffic_sign_backward', 'tilda_width_source', 'tilda_surface', 'tilda_smoothness', 'tilda_smoothness_source'] AS namen),
neu AS (
    UPDATE bikegraph.input_raw i
    SET attrs = (i.attrs - e.namen - ARRAY['fuehr_forward', 'fuehr_backward', 'pflicht_forward', 'pflicht_backward'])
                || coalesce((SELECT jsonb_object_agg(k, q.attrs->k) FROM unnest(e.namen) k WHERE q.attrs ? k), '{}'::jsonb)
    FROM erbe e, gruppe g JOIN weg w USING (nr) JOIN quelle q USING (gruppe)
    WHERE i.input_ref = w.input_ref AND i.trace_group = 'bikelanes'
    RETURNING 1)
SELECT count(*) AS uebernommen, (SELECT count(*) FROM weg WHERE link) AS verbindungsstuecke FROM neu;
COMMIT;
