-- RVN als pgRouting-Kantentabelle (wie graph-interface/sql/01_reference.sql, eigenes Schema).
--
-- Eingang: abgleich_matching_rvn2026.reference_raw (induction.sh rvn: ogr2ogr aus dem vorbereiteten REN+,
--          processing/output/ren/ren_netz_details_combined.fgb, nur radverkehrsnetz = Radvorrangnetz)
-- Ausgang: abgleich_matching_rvn2026.reference_edges, abgleich_matching_rvn2026.reference_vertices
-- Braucht die Funktion bikegraph.normalize_match_key (graph-interface/bikegraph/sql/05_input.sql, Schritt bikegraph).
--
-- Knoten wie im Rust-Matching (src/network/mod.rs, cluster_points): Kantenenden, die transitiv
-- höchstens :node_tolerance_m auseinander liegen, sind ein Knoten. Nichts wird repariert.
-- Jeder Teil eines MultiLineStrings wird eine eigene Kante (wie im Matching).
-- Das Referenznetz ist für den Radverkehr in beiden Richtungen befahrbar: reverse_cost = cost.

BEGIN;

DROP TABLE IF EXISTS abgleich_matching_rvn2026.reference_edges CASCADE;
DROP TABLE IF EXISTS abgleich_matching_rvn2026.reference_vertices CASCADE;

CREATE TEMP TABLE ref_parts ON COMMIT DROP AS
SELECT row_number() OVER (ORDER BY r.ogc_fid, d.path) AS id,
       r.ogc_fid AS raw_fid,
       COALESCE(d.path[1], 1) AS part,
       d.geom::geometry(LineString, 25833) AS geom,
       r.element_nr, r.beginnt_bei_vp, r.endet_bei_vp, r.strassenname, r.verkehrsrichtung, r.radverkehrsnetz, r.routen_fernradweg, r.hauptverkehrsstrasse, r.kante_quelle, r.netz_aenderung
FROM abgleich_matching_rvn2026.reference_raw r
CROSS JOIN LATERAL ST_Dump(r.geom) d
WHERE r.element_nr IS NOT NULL
  AND ST_NPoints(d.geom) >= 2;

-- Kantenenden clustern (transitiv, wie Union-Find im Matching)
CREATE TEMP TABLE ref_ends ON COMMIT DROP AS
SELECT id AS edge_id, 'source' AS side, ST_StartPoint(geom) AS geom FROM ref_parts
UNION ALL
SELECT id, 'target', ST_EndPoint(geom) FROM ref_parts;

CREATE TEMP TABLE ref_clustered ON COMMIT DROP AS
SELECT edge_id, side, geom,
       ST_ClusterDBSCAN(geom, eps := :node_tolerance_m, minpoints := 1) OVER () AS cluster
FROM ref_ends;

-- Knoten an derselben Stelle mit verschiedenen Knoten-IDs (in der App Netzanpassungen getrennte Kanten: Weg über und unter
-- einer Brücke) bleiben getrennt, wie separate_levels im Rust-Matching. Eine Knoten-ID liegt an dem Punkt, an dem die meisten
-- ihrer Kanten zusammentreffen (die Lage entscheidet, gedrehte Kanten behalten ihre VP-Spalten). Bei Gleichstand mehrerer Kanten
-- scheiden die Punkte aus, an denen ein Nachbar liegt; bleibt mehr als einer, ist die Lage offen und die ID trennt nichts. Die ID mit den meisten Kanten behält den Punkt, jede weitere bekommt einen eigenen.
CREATE TEMP TABLE ref_named ON COMMIT DROP AS
SELECT DISTINCT p.id AS edge_id, v.vp
FROM ref_parts p CROSS JOIN LATERAL (VALUES (p.beginnt_bei_vp), (p.endet_bei_vp)) v(vp)
WHERE v.vp IS NOT NULL;

CREATE TEMP TABLE ref_moved ON COMMIT DROP AS
WITH counted AS (
    SELECT n.vp, c.cluster, count(DISTINCT n.edge_id) AS edges
    FROM ref_named n JOIN ref_clustered c USING (edge_id)
    GROUP BY n.vp, c.cluster
), ranked AS (
    SELECT *, rank() OVER (PARTITION BY vp ORDER BY edges DESC) AS place FROM counted
), clear AS (
    SELECT vp, min(cluster) AS cluster, min(edges) AS edges FROM ranked WHERE place = 1 GROUP BY vp HAVING count(*) = 1
), settled AS (
    SELECT r.vp, min(r.cluster) AS cluster, min(r.edges) AS edges
    FROM ranked r
    WHERE r.place = 1 AND r.edges > 1 AND NOT EXISTS (SELECT 1 FROM clear WHERE clear.vp = r.vp)
      AND NOT EXISTS (
        SELECT 1 FROM ref_named own JOIN ref_named other USING (edge_id) JOIN clear ON clear.vp = other.vp
        WHERE own.vp = r.vp AND other.vp <> r.vp AND clear.cluster = r.cluster)
    GROUP BY r.vp HAVING count(*) = 1
), located AS (
    SELECT * FROM clear UNION ALL SELECT * FROM settled
), numbered AS (
    SELECT *, row_number() OVER (PARTITION BY cluster ORDER BY edges DESC, vp COLLATE "C" DESC) AS at_place FROM located
)
SELECT vp, cluster, (SELECT max(cluster) FROM ref_clustered) + row_number() OVER (ORDER BY cluster, at_place) AS new_cluster
FROM numbered WHERE at_place > 1;

UPDATE ref_clustered c SET cluster = m.new_cluster
FROM ref_moved m JOIN ref_named n USING (vp)
WHERE c.edge_id = n.edge_id AND c.cluster = m.cluster;

-- Knoten-IDs stabil nach der kleinsten Kante im Cluster vergeben; Lage = erster Punkt (wie im Matching)
CREATE TABLE abgleich_matching_rvn2026.reference_vertices AS
SELECT row_number() OVER (ORDER BY min_edge, min_side) AS id, cluster, geom
FROM (
    SELECT DISTINCT ON (cluster) cluster, edge_id AS min_edge, side AS min_side,
           geom::geometry(Point, 25833) AS geom
    FROM ref_clustered
    ORDER BY cluster, edge_id, side DESC  -- 'source' vor 'target'
) v;
ALTER TABLE abgleich_matching_rvn2026.reference_vertices ADD PRIMARY KEY (id);

CREATE TABLE abgleich_matching_rvn2026.reference_edges AS
SELECT p.id,
       s.id AS source,
       t.id AS target,
       ST_Length(p.geom) AS cost,
       ST_Length(p.geom) AS reverse_cost,
       bikegraph.normalize_match_key(p.strassenname) AS match_key,
       p.geom,
       p.element_nr, p.part, p.beginnt_bei_vp, p.endet_bei_vp, p.strassenname, p.verkehrsrichtung, p.radverkehrsnetz, p.routen_fernradweg, p.hauptverkehrsstrasse, p.kante_quelle, p.netz_aenderung
FROM ref_parts p
JOIN ref_clustered cs ON cs.edge_id = p.id AND cs.side = 'source'
JOIN ref_clustered ct ON ct.edge_id = p.id AND ct.side = 'target'
JOIN abgleich_matching_rvn2026.reference_vertices s ON s.cluster = cs.cluster
JOIN abgleich_matching_rvn2026.reference_vertices t ON t.cluster = ct.cluster;

ALTER TABLE abgleich_matching_rvn2026.reference_vertices DROP COLUMN cluster;
ALTER TABLE abgleich_matching_rvn2026.reference_edges ADD PRIMARY KEY (id);
CREATE INDEX ON abgleich_matching_rvn2026.reference_edges (source);
CREATE INDEX ON abgleich_matching_rvn2026.reference_edges (target);
CREATE INDEX ON abgleich_matching_rvn2026.reference_edges (element_nr);
CREATE INDEX ON abgleich_matching_rvn2026.reference_edges USING gist (geom);
CREATE INDEX ON abgleich_matching_rvn2026.reference_vertices USING gist (geom);

COMMENT ON TABLE abgleich_matching_rvn2026.reference_edges IS
  'Referenznetz im pgRouting-Format (id, source, target, cost, reverse_cost; Meter, EPSG:25833). Ein Datensatz je Teil eines MultiLineStrings. Für den Radverkehr in beiden Richtungen: reverse_cost = cost.';
COMMENT ON COLUMN abgleich_matching_rvn2026.reference_edges.match_key IS 'Normalisierter Straßenname, Vergleichsschlüssel für die Emission (optional).';

COMMIT;
