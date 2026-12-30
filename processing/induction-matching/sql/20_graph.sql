-- Netz der Wegsuche (induction.sh graph): die Kanten des Radnetz-Graphen (bikegraph.edges) im Umkreis :puffer_m um das RVN, mit
-- Objekt und Führungsform je Kante und Fahrtrichtung. faktor0/faktor1 = 1: Richtung offen, NULL: gesperrt. Kosten rechnet erst der
-- Matcher.
-- Jeder Weg in TILDA routing ist offen, in den Richtungen aus routing.oneway, wie im HMM von main: auch Baustellen, Wege mit
-- access_bicycle = no oder use_sidepath, Treppen und Inseln. Erkennbar bleiben sie: lifecycle (Baustelle, gesperrt, temporär, aus
-- routing) und zugang (access_bicycle).
-- TILDA routing sagt, was ein Weg ist: Form, Richtung, zugang, lifecycle und Wegart (highway = routing.road). Der OSM-Auszug liefert nur die
-- Topologie und die Verbindungswege (ohne routing-Zeile): deren Auswahl und Wegart (highway = OSM highway).
-- Führungsformen wie in TILDA; Schutzstreifen -> Radfahrstreifen (Haltestelle, unter 50 m) wandelt erst die Nachbearbeitung von main um.
-- Alles aus den TILDA-Tabellen, nichts gefaltet: Seitenobjekte (Radstreifen, Schutzstreifen, Busspuren) zählen auf der
-- Fahrbahn ihres Elternwegs in der Richtung, die TILDA angibt (bikegraph.side_objects aus routing side/oneway, fwd -> ri 0,
-- bwd -> ri 1); separate Radwege und Wege tragen ihr eigenes TILDA-Objekt (edges.routing_id).
-- Inseln außerhalb von TILDA routing entfernt: es bleibt die größte Zusammenhangskomponente der offenen Kanten (ungerichtet). Sonst beginnt und endet
-- eine Route über die virtuellen Kanten auf einer Insel, z. B. den Gehwegen in der Mitte des Großen Sterns, die nur über
-- Treppen in Tunneln erreichbar sind. Die Komponenten werden auf dem ganzen Netz bestimmt, erst danach wird auf den
-- Umkreis um das RVN beschränkt: ein Gebiet, das nur über Straßen außerhalb des Umkreises angebunden ist (z. B. das
-- Köpenicker Spreeufer am Spreetunnel mit Treppen), ist keine Insel.
-- Zusatzkanten, gesperrt und in zusatz gekennzeichnet (treppe, service): Treppen und Aufzüge und Erschließungsstraßen
-- (Netz D, highway=service, nicht privat oder gesperrt) außerhalb des TILDA-Routings. Die Inselprüfung entfernt sie nicht.
-- Baustellen ohne routing-Zeile fehlen im Netz.
-- Eingang: bikegraph.edges, side_objects, input_edges, osm_ways (graph.sh); abgleich_matching_rvn2026.reference_edges (RVN)
-- Ausgang: abgleich_graph_rvn2026.g
-- psql-Variablen: puffer_m (Standard 200)
\if :{?puffer_m} \else \set puffer_m 200 \endif
CREATE EXTENSION IF NOT EXISTS pgrouting;
DROP SCHEMA IF EXISTS abgleich_graph_rvn2026 CASCADE;
CREATE SCHEMA abgleich_graph_rvn2026;

-- Führungsform je TILDA-Objekt, vor/rueck in und gegen die Linienrichtung (verschieden bei Z240 nur in einer Richtung). Ein gemeinsamer
-- Geh- und Radweg ohne Schild heißt in TILDA und in der Ausgabe "Sonstige Wege", ist aber wie im HMM Radinfrastruktur; hier hat er
-- deshalb einen eigenen Namen (OHNE_SCHILD in src/formen.rs). Verbindungsstücke tragen in der Ausgabe die Form ihrer Quelle und
-- Gehwegquerungen "Kreuzungsweg"; für die Wegsuche sind sie wie im HMM keine Radinfrastruktur und heißen hier nach ihrer Art
CREATE TEMP TABLE fuehr_je_objekt AS
SELECT DISTINCT ON (i.input_ref) i.input_ref, n.vor, n.rueck
FROM bikegraph.input_edges i CROSS JOIN LATERAL (
    SELECT max(name) FILTER (WHERE r = 0) AS vor, max(name) FILTER (WHERE r = 1) AS rueck
    FROM (SELECT r, CASE WHEN f LIKE 'Sonstige Wege%' AND i.attrs->>'tilda_category' LIKE 'footAndCyclewayShared%'
                         THEN 'Gemeinsamer Geh- und Radweg ohne Schild'
                         WHEN i.attrs->>'tilda_category' = 'cyclewayLink' THEN '[TODO] Führung fehlt'
                         WHEN f = 'Kreuzungsweg' AND i.trace_group = 'paths' THEN 'Sonstige Wege (Gehwege, Wege durch Grünflächen, Plätze)'
                         ELSE f END AS name
          FROM (VALUES (0, coalesce(i.attrs->>'fuehr_forward', i.attrs->>'fuehr')), (1, coalesce(i.attrs->>'fuehr_backward', i.attrs->>'fuehr'))) v(r, f)) x) n
ORDER BY i.input_ref, i.id;
CREATE INDEX ON fuehr_je_objekt (input_ref);
-- Seitenobjekte je Fahrbahnkante und Richtung (TILDA: Elternweg und Seite)
CREATE TEMP TABLE seite AS
SELECT e.id AS kante, d.ri, min(s.routing_id) AS input_ref
FROM bikegraph.side_objects s JOIN bikegraph.edges e ON e.way_id = s.way_id,
     (VALUES (0), (1)) d(ri)
WHERE (d.ri = 0 AND s.fwd) OR (d.ri = 1 AND s.bwd) GROUP BY 1, 2;
CREATE INDEX ON seite (kante, ri);
-- Kanten des ganzen Netzes ohne Treppen u. ä. (für die Inseln), davon die im Umkreis um das RVN
CREATE TEMP TABLE alle AS
SELECT e.id FROM bikegraph.edges e
WHERE e.len > 0 AND (e.routing_id IS NOT NULL OR coalesce(e.highway, '') NOT IN ('proposed', 'corridor', 'platform', 'construction'));
CREATE INDEX ON alle (id);
CREATE TEMP TABLE nah AS
SELECT DISTINCT a.id FROM alle a JOIN bikegraph.edges e ON e.id = a.id JOIN abgleich_matching_rvn2026.reference_edges r ON ST_DWithin(e.geom, r.geom, :puffer_m);
CREATE INDEX ON nah (id);
ANALYZE alle, nah;

CREATE TABLE abgleich_graph_rvn2026.g AS
WITH art AS (
    SELECT e.*, s0.input_ref AS seite0, s1.input_ref AS seite1, o.tags->>'access_bicycle' AS zugang,
           coalesce(o.tags->>'road', e.highway) AS wegart,
           -- in routing alles außer Radwegen, Gehwegen und Wegen
           CASE WHEN e.routing_id IS NULL THEN e.herkunft = 'fahrbahn' ELSE o.tags->>'road' !~ '^(cycleway|footway|path$|track$)' END AS strasse
    FROM alle JOIN bikegraph.edges e ON e.id = alle.id
    LEFT JOIN public.routing o ON o.id = e.routing_id
    LEFT JOIN seite s0 ON s0.kante = e.id AND s0.ri = 0
    LEFT JOIN seite s1 ON s1.kante = e.id AND s1.ri = 1
), richtung AS (
    SELECT a.*, d.ri,
           CASE WHEN d.ri = 0 THEN a.way_fwd ELSE a.way_bwd END AS weg_offen,
           CASE WHEN d.ri = 0 THEN a.seite0 ELSE a.seite1 END AS seite_obj
    FROM art a, (VALUES (0), (1)) d(ri)
), bewertet AS (
    SELECT r.*,
           CASE WHEN r.seite_obj IS NOT NULL OR (r.weg_offen AND (r.routing_id IS NOT NULL OR NOT r.strasse)) THEN 1 END AS faktor,
           -- Gegenrichtung eines Einrichtungsradwegs: gesperrt, aber mit Objekt und Form; die einer Einbahnstraße ohne
           CASE WHEN r.seite_obj IS NOT NULL THEN r.seite_obj WHEN r.weg_offen OR NOT r.strasse THEN r.routing_id END AS objekt
    FROM richtung r
)
-- routing_id auch dort, wo nur ein Streifen in routing steht, nicht die Fahrbahn
SELECT b0.id, b0.source, b0.target, b0.len, b0.wegart AS highway, coalesce(b0.routing_id, b0.seite0, b0.seite1) AS routing_id, b0.lifecycle, b0.zugang,
       b0.faktor AS faktor0, b1.faktor AS faktor1, b0.objekt AS objekt0, b1.objekt AS objekt1,
       f0.vor AS fuehr0, f1.rueck AS fuehr1, b0.geom
FROM bewertet b0 JOIN bewertet b1 ON b1.id = b0.id AND b1.ri = 1
LEFT JOIN fuehr_je_objekt f0 ON f0.input_ref = b0.objekt LEFT JOIN fuehr_je_objekt f1 ON f1.input_ref = b1.objekt
WHERE b0.ri = 0;
ALTER TABLE abgleich_graph_rvn2026.g ADD PRIMARY KEY (id);

-- Zusatzkanten: gesperrt
ALTER TABLE abgleich_graph_rvn2026.g ADD COLUMN zusatz text;
UPDATE abgleich_graph_rvn2026.g SET faktor0 = NULL, faktor1 = NULL, zusatz = 'treppe'
WHERE highway IN ('steps', 'elevator') AND routing_id IS NULL;
UPDATE abgleich_graph_rvn2026.g g SET zusatz = 'service'
FROM bikegraph.edges e LEFT JOIN bikegraph.osm_ways o ON o.way_id = e.way_id
WHERE e.id = g.id AND g.routing_id IS NULL AND g.highway = 'service' AND e.netz = 'D' AND g.faktor0 IS NULL AND g.faktor1 IS NULL
  AND coalesce(o.tags->>'access', '') NOT IN ('private', 'no') AND coalesce(o.tags->>'bicycle', '') <> 'no';

-- Verbindungswege, ausdrücklich für den Radverkehr freigegeben (OSM bicycle=yes oder designated, nicht access/bicycle=private): offen
-- in den Richtungen, die OSM erlaubt (way_fwd/way_bwd, mit Einbahnregeln), auch ohne TILDA-Objekt, z. B.
-- Feuerwehrzufahrten am Ende gesperrter Straßen (Courbièrestraße / An der Urania). Keine Zusatzkante mehr. Treppen und Aufzüge bleiben Zusatzkanten (nicht fahrbar).
-- Nur ganz gesperrte Kanten: eine Kante, die in einer Richtung offen ist (Einrichtungsradweg laut TILDA), bekommt die
-- Gegenrichtung nicht aus OSM.
UPDATE abgleich_graph_rvn2026.g g SET
    faktor0 = CASE WHEN e.way_fwd THEN 1 END,
    faktor1 = CASE WHEN e.way_bwd THEN 1 END,
    zusatz = NULL
FROM bikegraph.edges e JOIN bikegraph.osm_ways o ON o.way_id = e.way_id
WHERE e.id = g.id AND g.routing_id IS NULL AND g.faktor0 IS NULL AND g.faktor1 IS NULL AND (e.way_fwd OR e.way_bwd)
  AND o.tags->>'bicycle' IN ('yes', 'designated') AND coalesce(o.tags->>'access', '') <> 'private'
  AND coalesce(g.highway, '') NOT IN ('steps', 'elevator');

-- Inseln entfernen: alles außer der größten Zusammenhangskomponente der offenen Kanten
CREATE TEMP TABLE komp AS
SELECT * FROM pgr_connectedComponents('SELECT id, source, target, 1.0 AS cost, 1.0 AS reverse_cost FROM abgleich_graph_rvn2026.g WHERE faktor0 IS NOT NULL OR faktor1 IS NOT NULL');
CREATE INDEX ON komp (node);
CREATE TEMP TABLE haupt AS SELECT node FROM komp WHERE component = (SELECT component FROM komp GROUP BY 1 ORDER BY count(*) DESC LIMIT 1);
CREATE INDEX ON haupt (node);
\echo 'Inseln entfernt (ganzes Netz, davon im Umkreis um das RVN)'
WITH weg AS (DELETE FROM abgleich_graph_rvn2026.g g WHERE g.zusatz IS NULL AND g.routing_id IS NULL AND NOT EXISTS (SELECT 1 FROM haupt h WHERE h.node = g.source) RETURNING g.id, g.len)
SELECT count(*) AS kanten, round(sum(len)::numeric / 1000, 1) AS km,
       count(*) FILTER (WHERE id IN (SELECT id FROM nah)) AS kanten_umkreis,
       round(coalesce(sum(len) FILTER (WHERE id IN (SELECT id FROM nah)), 0)::numeric / 1000, 1) AS km_umkreis FROM weg;
-- erst jetzt auf den Umkreis um das RVN beschränken
DELETE FROM abgleich_graph_rvn2026.g g WHERE NOT EXISTS (SELECT 1 FROM nah n WHERE n.id = g.id);
CREATE INDEX ON abgleich_graph_rvn2026.g USING gist (geom);
ANALYZE abgleich_graph_rvn2026.g;

\echo 'Routing-Graph'
SELECT count(*) AS kanten, round(sum(len)::numeric / 1000) AS km,
       count(*) FILTER (WHERE faktor0 IS NULL AND faktor1 IS NULL) AS gesperrt,
       count(*) FILTER (WHERE zusatz = 'treppe') AS zusatz_treppe, count(*) FILTER (WHERE zusatz = 'service') AS zusatz_service,
       count(*) FILTER (WHERE lifecycle LIKE 'construction%') AS baustelle
FROM abgleich_graph_rvn2026.g;
