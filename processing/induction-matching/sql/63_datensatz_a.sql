-- Datensatz A der Induktion: jeder TILDA-Weg der Lösung einmal, mit Herkunft (induction.sh datensatz_a <schema>).
-- psql-Variable lauf: Schema eines Laufs (pfad, abschnitt, alternative_leiter, knoten_route)
-- und Hinweisen (notes, sql/64_notes.sql) und bereinigten Alternativen
-- (alternative_rein, sql/62_alternativen.sql), beide vorher.
-- Eingang außerdem: abgleich_graph_rvn2026.g (Leiternetz, TILDA-Weg je Fahrtrichtung), bikegraph.input_edges.
-- Ausgang :lauf.datensatz_a, eine Zeile je TILDA-Weg und Herkunft, mit vier Merkmalen:
--   hauptweg     true = irgendwo gewählt, false = nur Alternative
--   befahrbar    true = der Weg steht in TILDA routing
--   verbindung   true = nur aus der Lösung eines Knotens
--   baustelle    true = Baustelle (lifecycle construction, construction_no_access in TILDA routing)
--   Herkunft: es gilt die erste zutreffende: 1 Weg einer Kante (hauptweg), 2 Knotenroute (hauptweg, verbindung), 3 Alternative einer
--   Kante (keins). Ein Weg mit verschiedener Herkunft längs seiner Länge hat mehrere Zeilen.
--   tilda_id, data_source, fuehr, verkehrsri  wie A von main (matched_tilda_ways.fgb); NULL bei Leitern ohne TILDA-Weg (Verbindungen, Wege
--                außerhalb des Routings), dann eine Zeile je Leiter
--   lifecycle    aus TILDA routing: Baustelle, gesperrt, temporär; sonst NULL
--   laenge_m     Länge der Zeile, weg_m = Länge des ganzen TILDA-Wegs
--   gewonnen_m   Meter RVN-Linie, auf denen der Weg das Ergebnis liefert (Abschnitte des Laufs), beide Richtungen zusammen; ein Weg für
--                beide Richtungen zählt doppelt. 0 bei Knotenrouten und Alternativen. Bei main zählen die Meter gleicher Nachbarabschnitte
--                für einen Weg davon, hier jeder Weg nur seine eigenen
--   umweg_m      nur Alternativen: zusätzliche Meter gegenüber dem gewählten Weg (Länge, ohne Form und Abstand), der kleinste
--                Wert über alle Richtungen; 0 = gleich lang oder kürzer, NULL mit --ind_alt_bonus
-- Leiter zählen ganz, auch wenn der Weg einer Richtung am Ende geschnitten ist; Lückenstücke (Stützleiter) fehlen,
-- ebenso Wegstücke gegen die Einbahn in dieser Richtung. Gewählte Wege außerhalb von TILDA routing (Fußwege, Treppen) bleiben mit
-- befahrbar = false; Alternativen dieser Art fehlen (sql/62).
-- Wege in TILDA routing bleiben immer, auch Baustellen; lifecycle (construction, construction_no_access, blocked, temporary) nennt sie.
\set ON_ERROR_STOP 1
BEGIN;
-- Herkunft je Leiter und Fahrtrichtung (Linien aller Quellen in Fahrtrichtung)
CREATE TEMP TABLE a_teil ON COMMIT DROP AS
SELECT q.kante, q.klasse, q.umweg_m,
       ST_LineLocatePoint(g.geom, ST_StartPoint(q.geom)) <= ST_LineLocatePoint(g.geom, ST_EndPoint(q.geom)) AS hin
FROM (SELECT kante, 1 AS klasse, NULL::numeric AS umweg_m, geom FROM :"lauf".pfad WHERE kante IS NOT NULL
      UNION ALL SELECT kante, 2, NULL, geom FROM :"lauf".knoten_route WHERE kante IS NOT NULL
      UNION ALL SELECT kante, 3, umweg_m, geom FROM :"lauf".alternative_rein) q
JOIN abgleich_graph_rvn2026.g g ON g.id = q.kante;
-- gegen die Einbahn gehört nicht zur Weggeometrie (auch nicht als Alternative)
CREATE TEMP TABLE a_hinweis ON COMMIT DROP AS
SELECT DISTINCT n.kante,
       ST_LineLocatePoint(g.geom, ST_StartPoint(n.geom)) <= ST_LineLocatePoint(g.geom, ST_EndPoint(n.geom)) AS hin
FROM :"lauf".notes n JOIN abgleich_graph_rvn2026.g g ON g.id = n.kante WHERE n.art = 'gegen_einbahn';
DELETE FROM a_teil t USING a_hinweis h WHERE h.kante = t.kante AND h.hin = t.hin;
ANALYZE a_teil;

-- im Leiternetz doppelt vorhandene Leiter (gleiche Linie, auch gegenläufig): nur der mit der kleinsten Nummer
CREATE TEMP TABLE a_eins ON COMMIT DROP AS
SELECT g.id AS kante, min(g.id) OVER (PARTITION BY ST_AsBinary(ST_Normalize(g.geom))) AS eins
FROM (SELECT DISTINCT kante FROM a_teil) t JOIN abgleich_graph_rvn2026.g g ON g.id = t.kante;
ANALYZE a_eins;

-- je Leiter und TILDA-Weg die beste Herkunft; gegen die Einbahn (Richtung ohne Weg) gilt der Weg der anderen Richtung
CREATE TEMP TABLE a_leiter ON COMMIT DROP AS
SELECT e.eins AS kante, o.tilda_id, min(t.klasse) AS klasse, min(t.umweg_m) AS umweg_m
FROM a_teil t
JOIN a_eins e ON e.kante = t.kante
JOIN abgleich_graph_rvn2026.g g ON g.id = t.kante
CROSS JOIN LATERAL (SELECT CASE WHEN t.hin THEN coalesce(g.objekt0, g.objekt1) ELSE coalesce(g.objekt1, g.objekt0) END AS tilda_id) o
GROUP BY 1, 2;
ANALYZE a_leiter;

DROP TABLE IF EXISTS :"lauf".datensatz_a;
CREATE TABLE :"lauf".datensatz_a AS
SELECT row_number() OVER (ORDER BY z.tilda_id, z.klasse, z.kante)::bigint AS id, z.tilda_id, i.trace_group AS data_source,
       i.attrs->>'fuehr' AS fuehr, w.tags->>'lifecycle' AS lifecycle,
       CASE WHEN i.id IS NOT NULL THEN CASE WHEN i.reverse_cost < 0 THEN 'Einrichtungsverkehr' ELSE 'Zweirichtungsverkehr' END END AS verkehrsri,
       z.klasse <= 2 AS hauptweg, z.befahrbar, z.klasse = 2 AS verbindung,
       coalesce(w.tags->>'lifecycle' LIKE 'construction%', false) AS baustelle,
       CASE WHEN z.klasse = 3 THEN z.umweg_m END AS umweg_m, round(ST_Length(z.geom)::numeric, 1) AS laenge_m,
       round(ST_Length(i.geom)::numeric, 1) AS weg_m, CASE WHEN z.klasse = 1 THEN round(coalesce(s.m, 0)::numeric, 1) ELSE 0 END AS gewonnen_m, z.geom
FROM (SELECT l.tilda_id, l.klasse, min(l.kante) AS kante, min(l.umweg_m) AS umweg_m, bool_or(g.routing_id IS NOT NULL) AS befahrbar,
             ST_Multi(ST_LineMerge(ST_Collect(g.geom ORDER BY g.id)))::geometry(MultiLineString, 25833) AS geom
      FROM a_leiter l JOIN abgleich_graph_rvn2026.g g ON g.id = l.kante
      GROUP BY l.tilda_id, l.klasse, CASE WHEN l.tilda_id IS NULL THEN l.kante END) z
LEFT JOIN bikegraph.input_edges i ON i.input_ref = z.tilda_id
LEFT JOIN public.routing w ON w.id = z.tilda_id
LEFT JOIN (SELECT objekt, sum(bis - von) AS m FROM :"lauf".abschnitt GROUP BY objekt) s ON s.objekt = z.tilda_id;
ALTER TABLE :"lauf".datensatz_a ADD PRIMARY KEY (id);
CREATE INDEX ON :"lauf".datensatz_a USING gist (geom);
COMMENT ON TABLE :"lauf".datensatz_a IS 'TILDA-Wege der Lösung mit den Merkmalen hauptweg, befahrbar, verbindung, baustelle, sql/63_datensatz_a.sql';
COMMIT;
