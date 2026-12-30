-- Hinweise anschluss_fehlt (induction.sh notes <schema>, nur mit Tabelle rechnung aus --ind_rechnung true): Stellen, an denen ein
-- Radweg im Netz endet und ein Anschluss dort den Radweg günstiger machen würde als den gewählten Weg. Ein Verdacht, kein Fehler.
-- psql-Variable lauf: Schema eines Laufs (pfad, notes, rechnung). Eingang außerdem: abgleich_graph_rvn2026.g, abgleich_rvn_flaechen.kanten.
--   1. Ende: am Knoten hängt genau ein Leiter abseits der Fahrbahn mit Radführung, keine Fahrbahn, keine Radquerung;
--      und kein gewählter Weg fährt dort vom Radweg weiter (sonst ist er angeschlossen, z. B. an Parkwege).
--      Radwege ohne Führungsform ([TODO]) zählen nicht: meist kurze Verbindungsstücke, also selbst der Anschluss.
--   2. Kosten: günstigster Umweg über diesen Leiter (rechnung) ohne seine Lücken und Wegstücke abseits der Radwege ist nicht teurer als
--      das ersetzte Stück; stattdessen zählt der neue Anschluss mit seiner Länge.
--   3. ersparnis (Kostenmeter, geschätzt, zum Sortieren): der Unterschied aus 2., aber neben den weggelassenen Stücken fährt man weiter auf
--      dem gewählten Weg, je Meter zu seinen mittleren Kosten ohne Aufpreis. 0 = wohl kein Vorteil. Filtert nicht: das träfe auch echte Fälle.
-- Ausgang: Zeilen art = anschluss_fehlt in :lauf.notes, je Knoten die Richtung mit der größten Ersparnis. geom = vom Ende zum nächsten Punkt des
-- gewählten Wegs (Skizze), osm_id = Weg des Radwegs, osm_node = Knoten des Endes, fuehr = Führungsform des Radwegs.
\set ON_ERROR_STOP 1
BEGIN;
SET LOCAL client_min_messages = warning;
DELETE FROM :"lauf".notes WHERE art = 'anschluss_fehlt';
CREATE TEMP TABLE leiter ON COMMIT DROP AS
SELECT g.id, g.source, g.target, g.routing_id, g.geom, f.form,
       CASE WHEN g.highway IN ('primary', 'secondary', 'tertiary', 'residential', 'unclassified', 'living_street', 'bicycle_road', 'service_road',
                               'residential_priority_road', 'primary_link', 'secondary_link', 'tertiary_link', 'trunk', 'busway') THEN 'fahrbahn'
            WHEN g.highway LIKE '%crossing%' AND (g.highway LIKE 'cycleway%' OR f.form LIKE 'Kreuzungsweg%') THEN 'radquerung'
            WHEN g.highway NOT LIKE '%crossing%' AND f.form IS NOT NULL THEN 'radweg' END AS art
FROM abgleich_graph_rvn2026.g g
CROSS JOIN LATERAL (SELECT min(x) AS form FROM unnest(ARRAY[g.fuehr0, g.fuehr1]) x
                    WHERE x <> '' AND x !~ '^(Sonstige|Mischverkehr|Keine|Fußg|gegen|\[TODO\])') f;
CREATE TEMP TABLE ende ON COMMIT DROP AS
SELECT k.knoten, min(k.id) FILTER (WHERE k.art = 'radweg') AS kante
FROM (SELECT source AS knoten, id, art FROM leiter UNION ALL SELECT target, id, art FROM leiter) k
GROUP BY k.knoten
HAVING count(*) FILTER (WHERE k.art = 'radweg') = 1 AND count(*) FILTER (WHERE k.art IN ('fahrbahn', 'radquerung')) = 0;
CREATE TEMP TABLE fund ON COMMIT DROP AS
SELECT DISTINCT ON (e.knoten) e.knoten, l.id AS kante, l.routing_id, l.form, r.rvn_id, r.ri, o.kosten - r.mehr AS hoechstens,
       o.meter * w.je_meter AS daneben,
       CASE WHEN l.source = e.knoten THEN ST_StartPoint(l.geom) ELSE ST_EndPoint(l.geom) END AS p
FROM ende e
JOIN leiter l ON l.id = e.kante
JOIN :"lauf".rechnung r ON r.kante = e.kante AND NOT r.gewaehlt AND r.mehr IS NOT NULL
CROSS JOIN LATERAL (
    SELECT coalesce(sum((u->>'laenge')::numeric + (u->>'abstand')::numeric + (u->>'klasse')::numeric + (u->>'aufpreis')::numeric), 0) AS kosten,
           coalesce(sum((u->>'laenge')::numeric), 0) AS meter
    FROM jsonb_array_elements(r.umweg) u WHERE u->>'form' ~ '^(Lücke|OSM außerhalb|Sonstige)') o
CROSS JOIN LATERAL (
    SELECT coalesce(sum((g->>'laenge')::numeric + (g->>'abstand')::numeric + (g->>'klasse')::numeric)
                    / nullif(sum((g->>'laenge')::numeric), 0), 0) AS je_meter
    FROM jsonb_array_elements(r.weg) g) w
WHERE o.kosten >= r.mehr
  AND NOT EXISTS (SELECT 1 FROM :"lauf".pfad p JOIN :"lauf".pfad q USING (rvn_id, ri) JOIN leiter w ON w.id = q.kante
                  WHERE p.kante = e.kante AND q.kante <> e.kante AND e.knoten IN (w.source, w.target)
                    AND p.regel IS DISTINCT FROM 'luecke' AND q.regel IS DISTINCT FROM 'luecke')
ORDER BY e.knoten, o.kosten - r.mehr DESC, r.rvn_id, r.ri;
INSERT INTO :"lauf".notes (id, art, rvn_id, ri, element_nr, strassenname, laenge_m, kante, osm_id, tilda_road, osm_highway, fuehr, osm_node, ersparnis, geom)
SELECT (SELECT coalesce(max(id), 0) FROM :"lauf".notes) + row_number() OVER (ORDER BY e.ersparnis DESC, f.hoechstens DESC, f.knoten),
       'anschluss_fehlt', f.rvn_id, f.ri, k.element_nr, k.strassenname, round(ST_Length(z.geom)::numeric, 1), f.kante,
       substring(f.routing_id FROM '^way/(\d+)')::bigint,
       CASE WHEN g.routing_id IS NOT NULL THEN g.highway END, CASE WHEN g.routing_id IS NULL THEN g.highway END, f.form, f.knoten, e.ersparnis, z.geom
FROM fund f
JOIN abgleich_graph_rvn2026.g g ON g.id = f.kante
CROSS JOIN LATERAL (
    -- nächster Punkt des gewählten Wegs der Richtung; berührt er das Ende, fehlt kein Anschluss
    SELECT ST_ShortestLine(f.p, q.geom)::geometry(LineString, 25833) AS geom
    FROM :"lauf".pfad q WHERE q.rvn_id = f.rvn_id AND q.ri = f.ri AND q.geom IS NOT NULL
    ORDER BY f.p <-> q.geom LIMIT 1) z
CROSS JOIN LATERAL (SELECT greatest(round((f.hoechstens - f.daneben - ST_Length(z.geom))::numeric, 1), 0) AS ersparnis) e
LEFT JOIN abgleich_rvn_flaechen.kanten k ON k.rvn_id = f.rvn_id
WHERE f.hoechstens >= ST_Length(z.geom) AND ST_Length(z.geom) >= 1;
COMMIT;
