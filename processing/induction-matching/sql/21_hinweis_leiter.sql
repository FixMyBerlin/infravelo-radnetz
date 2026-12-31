-- Leiter, die in Alternativen nicht vorkommen sollen: dieselben Klassen wie die Hinweise (sql/64_notes.sql: fussweg, treppe, gegen_einbahn), je Leiter und
-- Fahrtrichtung, unabhängig vom Lauf (induction.sh graph; fehlt die Tabelle, legt sie datensatz_a an).
-- Ausgang abgleich_graph_rvn2026.hinweis_leiter (kante, hin, type): hin = längs der Geometrie von g
--   footway | stairs  beide Richtungen, nur außerhalb von TILDA routing (Baustellen und Treppen in routing sind normale Wege); oneway = Fahrt gegen eine OSM-Einbahn (Richtung ohne faktor). Wie im Löser
--   (src/netz.rs) gelten Querungen mit oneway = implicit_yes als zweiseitig.
\set ON_ERROR_STOP 1
BEGIN;
DROP TABLE IF EXISTS abgleich_graph_rvn2026.hinweis_leiter;
CREATE TABLE abgleich_graph_rvn2026.hinweis_leiter AS
WITH imp AS MATERIALIZED (
    SELECT DISTINCT 'way/' || b.osm_id AS o FROM public.bikelanes b
    WHERE b.tags->>'category' = 'crossing' AND b.tags->>'oneway' = 'implicit_yes'
)
SELECT g.id AS kante, r.hin,
       CASE WHEN g.routing_id IS NULL AND g.highway IN ('footway', 'pedestrian') THEN 'footway'
            WHEN g.routing_id IS NULL AND g.highway IN ('steps', 'elevator') THEN 'stairs' ELSE 'oneway' END AS type
FROM abgleich_graph_rvn2026.g g CROSS JOIN (VALUES (true), (false)) r(hin)
WHERE (g.routing_id IS NULL AND g.highway IN ('footway', 'pedestrian', 'steps', 'elevator'))
   OR (CASE WHEN r.hin THEN g.faktor0 ELSE g.faktor1 END IS NULL AND (g.faktor0 IS NOT NULL OR g.faktor1 IS NOT NULL)
       AND NOT coalesce(g.objekt0 IN (SELECT o FROM imp), false) AND NOT coalesce(g.objekt1 IN (SELECT o FROM imp), false));
ALTER TABLE abgleich_graph_rvn2026.hinweis_leiter ADD PRIMARY KEY (kante, hin);
COMMIT;
