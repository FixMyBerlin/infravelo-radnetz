-- Alternativen ohne die Wegarten der Hinweise (induction.sh datensatz_a <schema>, vor sql/63; auch Eingang der Karte).
-- psql-Variable lauf: Schema eines Laufs (alternative, alternative_leiter, pfad, richtung).
-- Eingang außerdem: abgleich_graph_rvn2026.g, .hinweis_leiter (sql/21).
-- Ausgang :lauf.alternative_rein, ein Leiter je Zeile, nur was bleibt:
--   auf_weg   Leiter liegt auf dem Weg der Richtung oder einer Richtung derselben Fläche (die Karte zeigt ihn nicht)
--   gebrochen aus der Alternative wurde etwas entfernt
-- Regel: Leiter aus hinweis_leiter fallen weg. Verliert eine Alternative dadurch etwas, bleibt sie nur, wenn mehr als die Hälfte
-- ihres eigenen Stücks (Meter ohne auf_weg, vor dem Entfernen) übrig ist und im TILDA-Routing liegt (routing_id).
-- Danach fallen lose Stücke weg: Zusammenhangskomponenten aus Wegen und Alternativen, in denen kein Weg liegt (in der Suche nur über die
-- Stütze erreicht oder durch das Entfernen abgerissen). Bricht ab, wenn danach noch eine übrig ist.
\set ON_ERROR_STOP 1
BEGIN;
CREATE TEMP TABLE alt ON COMMIT DROP AS
SELECT l.rvn_id, l.ri, l.rang, l.anteil, l.kante, ST_Length(l.geom) AS m, g.routing_id IS NOT NULL AS im_routing, r.flaeche, l.geom,
       ST_LineLocatePoint(g.geom, ST_LineInterpolatePoint(l.geom, 0.3)) <= ST_LineLocatePoint(g.geom, ST_LineInterpolatePoint(l.geom, 0.6)) AS hin
FROM :"lauf".alternative_leiter l JOIN abgleich_graph_rvn2026.g g ON g.id = l.kante
LEFT JOIN :"lauf".richtung r USING (rvn_id, ri);
-- im Leiternetz doppelt vorhandene Leiter (gleiche Linie, auch gegenläufig) zählen als einer
CREATE TEMP TABLE eins ON COMMIT DROP AS
SELECT g.id AS kante, min(g.id) OVER (PARTITION BY ST_AsBinary(ST_Normalize(g.geom))) AS eins
FROM abgleich_graph_rvn2026.g g
WHERE g.id IN (SELECT kante FROM alt UNION SELECT kante FROM :"lauf".pfad WHERE kante IS NOT NULL);
CREATE TEMP TABLE weg ON COMMIT DROP AS
SELECT DISTINCT e.eins, p.rvn_id, p.ri, r.flaeche
FROM :"lauf".pfad p JOIN eins e USING (kante) LEFT JOIN :"lauf".richtung r USING (rvn_id, ri) WHERE p.regel IS DISTINCT FROM 'luecke';
CREATE INDEX ON weg (eins);
ANALYZE alt; ANALYZE eins; ANALYZE weg;
CREATE TEMP TABLE alt2 ON COMMIT DROP AS
SELECT a.*, h.type,
       EXISTS (SELECT 1 FROM weg w WHERE w.eins = e.eins AND (w.flaeche = a.flaeche OR (w.rvn_id = a.rvn_id AND w.ri = a.ri))) AS auf_weg
FROM alt a JOIN eins e USING (kante) LEFT JOIN abgleich_graph_rvn2026.hinweis_leiter h ON h.kante = a.kante AND h.hin = a.hin;
CREATE TEMP TABLE urteil ON COMMIT DROP AS
SELECT rvn_id, ri, rang, coalesce(bool_or(type IS NOT NULL) FILTER (WHERE NOT auf_weg), false) AS gebrochen,
       coalesce(sum(m) FILTER (WHERE NOT auf_weg), 0) AS m_eigen,
       coalesce(sum(m) FILTER (WHERE NOT auf_weg AND type IS NULL AND im_routing), 0) AS m_routing
FROM alt2 GROUP BY 1, 2, 3;
DROP TABLE IF EXISTS :"lauf".alternative_rein;
CREATE TABLE :"lauf".alternative_rein AS
SELECT a.rvn_id, a.ri, a.rang, a.anteil, a.kante, round(a.m::numeric, 1) AS m, a.im_routing, a.auf_weg, u.gebrochen, a.geom
FROM alt2 a JOIN urteil u USING (rvn_id, ri, rang)
WHERE a.type IS NULL AND (NOT u.gebrochen OR u.m_routing > 0.5 * u.m_eigen);
CREATE INDEX ON :"lauf".alternative_rein (rvn_id, ri, rang);
CREATE TEMP TABLE wegkante ON COMMIT DROP AS SELECT DISTINCT kante FROM :"lauf".pfad WHERE kante IS NOT NULL AND regel IS DISTINCT FROM 'luecke';
CREATE TEMP TABLE kk ON COMMIT DROP AS
SELECT g.id, g.source, g.target, g.id IN (SELECT kante FROM wegkante) AS weg
FROM abgleich_graph_rvn2026.g g WHERE g.id IN (SELECT kante FROM wegkante UNION SELECT kante FROM :"lauf".alternative_rein);
CREATE TEMP TABLE komp ON COMMIT DROP AS
SELECT node, component FROM pgr_connectedComponents('SELECT id, source, target, 1::float8 AS cost, 1::float8 AS reverse_cost FROM kk');
CREATE TEMP TABLE lose ON COMMIT DROP AS
SELECT kk.id AS kante, k.component FROM kk JOIN komp k ON k.node = kk.source
WHERE k.component NOT IN (SELECT k2.component FROM kk w JOIN komp k2 ON k2.node = w.source WHERE w.weg);
UPDATE :"lauf".alternative_rein a SET gebrochen = true
WHERE (a.rvn_id, a.ri, a.rang) IN (SELECT x.rvn_id, x.ri, x.rang FROM :"lauf".alternative_rein x JOIN lose USING (kante));
DELETE FROM :"lauf".alternative_rein WHERE kante IN (SELECT kante FROM lose);
-- Prüfung, unabhängig neu gerechnet
CREATE TEMP TABLE pruef ON COMMIT DROP AS
WITH e AS (SELECT kk.* FROM kk LEFT JOIN (SELECT DISTINCT kante FROM :"lauf".alternative_rein) a ON a.kante = kk.id WHERE kk.weg OR a.kante IS NOT NULL),
     n AS (SELECT node, component FROM pgr_connectedComponents('SELECT id, source, target, 1::float8 AS cost, 1::float8 AS reverse_cost FROM kk WHERE weg OR id NOT IN (SELECT kante FROM lose)'))
SELECT n.component, bool_or(e.weg) AS weg, count(*) AS kanten FROM e JOIN n ON n.node = e.source GROUP BY 1;
DO $$ BEGIN IF EXISTS (SELECT 1 FROM pruef WHERE NOT weg) THEN RAISE EXCEPTION 'Alternativen ohne Verbindung zu einem Weg'; END IF; END $$;
SELECT 'lose Stücke entfernt: ' || count(DISTINCT component) || ' Komponenten, ' || round((sum(g.len) / 1000)::numeric, 1) || ' km; jetzt '
       || (SELECT count(*) FROM pruef) || ' Komponenten, davon ohne Weg ' || (SELECT count(*) FILTER (WHERE NOT weg) FROM pruef)
FROM lose JOIN abgleich_graph_rvn2026.g g ON g.id = lose.kante;
COMMENT ON TABLE :"lauf".alternative_rein IS 'Alternativen ohne Fußwege und Treppen außerhalb von TILDA routing, Fahrt gegen Einbahn, sql/62_alternativen.sql';
SELECT 'Alternativen mit eigenem Stück ' || count(*) || ', gebrochen ' || count(*) FILTER (WHERE gebrochen) || ', davon behalten '
       || count(*) FILTER (WHERE gebrochen AND m_routing > 0.5 * m_eigen) || ', verworfen ' || count(*) FILTER (WHERE gebrochen AND NOT m_routing > 0.5 * m_eigen)
FROM urteil WHERE m_eigen > 0;
SELECT 'entfernt ' || coalesce(type, '-') || ': ' || count(*) || ' Leiter, ' || round(sum(m)::numeric / 1000, 1) || ' km' FROM alt2 WHERE type IS NOT NULL AND NOT auf_weg GROUP BY type ORDER BY 1;
COMMIT;
