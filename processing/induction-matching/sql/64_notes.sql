-- Hinweise zum Lauf (induction.sh notes <schema>): Stellen, die eine Prüfung brauchen, eine Zeile je Stelle.
-- psql-Variable lauf: Schema eines Laufs (pfad, richtung, sprung). Eingang außerdem: abgleich_graph_rvn2026.g (Leiternetz), bikegraph.edges (OSM-Weg),
-- abgleich_rvn_flaechen.kanten (RVN mit Straßenname, Schritt flaechen).
-- Ausgang :lauf.notes, Spalte type:
--   support  Lücken als gerade Linie vom Ende des letzten zum Anfang des nächsten Wegs (Tabelle sprung), eine Zeile je Sprung, auch
--            über mehrere RVN-Kanten: rvn = alle Richtungen (id/ri), rvn_id und ri = die erste; nur_luecke = Weg dieser Richtung
--            nur aus Lücken
--   footway  Wegstücke auf Fußwegen ohne Radzugang (highway footway / pedestrian, nicht im
--            TILDA-Routing); osm_id, highway (in TILDA routing dessen road), pfad_form (Form des Wegstücks)
--   construction  Wegstücke auf Baustellen (lifecycle construction, construction_no_access aus TILDA routing)
--   blocked  gesperrte Wege (lifecycle blocked)
--   stairs   Wegstücke über Treppen und Aufzüge (highway steps / elevator, in TILDA routing footway_steps)
--   oneway   Wegstücke gegen eine OSM-Einbahn (pfad.gegen); pfad_form = Form der Einbahn in ihrer erlaubten Richtung
-- Ein Leiter kann unter mehreren type stehen (z. B. Baustelle gegen die Einbahn). In Datensatz A (sql/63, liest diese
-- Tabelle über kante) fehlen nur die Wegstücke gegen die Einbahn; Wege außerhalb von TILDA routing (footway, stairs) stehen dort mit
-- rideable = false.
-- Gemeinsam: type, rvn_id, ri, element_nr, strassenname, m; kante = Leiter (g.id) der Wegstücke, nicht in den Dateien; übrige Spalten nur bei ihrem type.
-- osm_node und ersparnis füllt erst sql/65_fehlende_anschluesse.sql (type missing_link).
\set ON_ERROR_STOP 1
BEGIN;
DROP TABLE IF EXISTS :"lauf".notes;
CREATE TABLE :"lauf".notes AS
WITH support AS (
    -- erste Richtung des Sprungs; rvn = alle
    SELECT split_part(s.rvn, '/', 1)::bigint AS rvn_id, split_part(split_part(s.rvn, ',', 1), '/', 2)::int AS ri, s.rvn, s.geom
    FROM :"lauf".sprung s
), alle AS (
    SELECT 'support'::text AS type, s.rvn_id, s.ri, s.rvn,
           NOT EXISTS (SELECT 1 FROM :"lauf".pfad q WHERE q.rvn_id = s.rvn_id AND q.ri = s.ri AND q.regel IS DISTINCT FROM 'luecke')
               AS nur_luecke,
           NULL::bigint AS kante, NULL::bigint AS osm_id, NULL::text AS highway, NULL::text AS pfad_form, s.geom
    FROM support s
    UNION ALL
    SELECT t.type, p.rvn_id, p.ri, NULL, NULL, p.kante, b.way_id, g.highway,
           CASE WHEN t.type = 'oneway' THEN coalesce(g.fuehr0, g.fuehr1, '-') ELSE coalesce(p.fuehr, '-') END, p.geom
    FROM :"lauf".pfad p JOIN abgleich_graph_rvn2026.g g ON g.id = p.kante JOIN bikegraph.edges b ON b.id = p.kante
    CROSS JOIN LATERAL (VALUES ('footway', g.highway IN ('footway', 'pedestrian') AND g.routing_id IS NULL),
                               ('construction', g.lifecycle LIKE 'construction%'), ('blocked', g.lifecycle = 'blocked'),
                               ('stairs', g.highway IN ('steps', 'elevator', 'footway_steps')),
                               ('oneway', p.gegen)) t(type, gilt)
    WHERE t.gilt AND p.regel IS DISTINCT FROM 'luecke' AND p.geom IS NOT NULL
)
SELECT row_number() OVER (ORDER BY a.type, a.rvn_id, a.ri, ST_Length(a.geom))::bigint AS id, a.type, a.rvn_id, a.ri, a.rvn,
       k.element_nr, k.strassenname, round(ST_Length(a.geom)::numeric, 1) AS m, a.nur_luecke, a.kante, a.osm_id, a.highway, a.pfad_form,
       NULL::bigint AS osm_node, NULL::numeric AS ersparnis, a.geom::geometry(LineString, 25833) AS geom
FROM alle a LEFT JOIN abgleich_rvn_flaechen.kanten k ON k.rvn_id = a.rvn_id
WHERE GeometryType(a.geom) = 'LINESTRING';
ALTER TABLE :"lauf".notes ADD PRIMARY KEY (id);
CREATE INDEX ON :"lauf".notes USING gist (geom);
COMMENT ON TABLE :"lauf".notes IS 'Hinweise (support, footway, construction, blocked, stairs, oneway), sql/64_notes.sql; missing_link aus sql/65_fehlende_anschluesse.sql';
COMMIT;
