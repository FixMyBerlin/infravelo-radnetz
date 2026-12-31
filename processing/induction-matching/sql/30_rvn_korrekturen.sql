-- Korrekturen am RVN 2026 (Urteile aus rvn_fehlende_kanten), angewandt vor allen Algorithmen.
--
-- Quelle bleibt unverändert: abgleich_matching_rvn2026 (reference_edges, reference_vertices).
-- Ergebnis: abgleich_matching_rvn2026_korr mit denselben Tabellen und den Korrekturen; die Algorithmen laufen mit
--   --ref_schema abgleich_matching_rvn2026_korr
-- Danach abgleich_rvn_flaechen neu bauen (40_rvn_flaechen.sql), damit rvn / rvn_missing passen.
--
-- Korrektur "beidrichtung": Einbahn-Kante (verkehrsrichtung R oder G) wird beidrichtungs (B). Die Geometrie bleibt;
-- G-Kanten sind schon in Fahrtrichtung gedreht (prepare_ren_netz.py), für B ist die Linienrichtung beliebig.
-- Ist eine Kante schon beidrichtungs oder fehlt sie, bleibt alles unverändert und sie wird gemeldet.
--
-- Korrektur "doppelt": Kante entfällt, weil dieselbe Linie noch einmal im Netz liegt (gleiche Knoten, höchstens 0,1 m Abstand). Beide zusammen
-- bilden sonst eine Fläche ohne Inhalt, und der Straßenzug daneben verliert seinen Weg. Gibt es die zweite Kante nicht mehr, bleibt
-- sie und wird gemeldet (nicht_mehr_doppelt).
--
-- Lauf: processing/induction-matching/induction.sh korrektur

BEGIN;

DROP SCHEMA IF EXISTS abgleich_matching_rvn2026_korr CASCADE;
CREATE SCHEMA abgleich_matching_rvn2026_korr;

CREATE TABLE abgleich_matching_rvn2026_korr.reference_edges AS SELECT * FROM abgleich_matching_rvn2026.reference_edges;
ALTER TABLE abgleich_matching_rvn2026_korr.reference_edges ADD PRIMARY KEY (id);
CREATE INDEX ON abgleich_matching_rvn2026_korr.reference_edges USING gist (geom);
CREATE INDEX ON abgleich_matching_rvn2026_korr.reference_edges (element_nr);

CREATE TABLE abgleich_matching_rvn2026_korr.reference_vertices AS SELECT * FROM abgleich_matching_rvn2026.reference_vertices;
ALTER TABLE abgleich_matching_rvn2026_korr.reference_vertices ADD PRIMARY KEY (id);
CREATE INDEX ON abgleich_matching_rvn2026_korr.reference_vertices USING gist (geom);

-- Urteile: eine Zeile je element_nr
CREATE TABLE abgleich_matching_rvn2026_korr.korrektur (
  element_nr text PRIMARY KEY,
  art text NOT NULL,            -- beidrichtung | doppelt
  datum date NOT NULL,
  quelle text NOT NULL
);
INSERT INTO abgleich_matching_rvn2026_korr.korrektur (element_nr, art, datum, quelle) VALUES
  ('44530025_44530064.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('40450020_40450004.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('42490004_42490029.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('42500084_42500077.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('42500032_42500040.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('42630016_42630029.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('48490009_48490010.03', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('48490008_48490009.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('42500040_42500084.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  -- Gründerstraße, 3,3 m, dieselbe Linie wie 58420001_0707.02
  ('0707_58420001.01', 'doppelt', '2026-12-29', 'parallele_kanten.csv');

-- Protokoll je Urteil: geaendert | schon_beidrichtung | nicht_mehr_doppelt | fehlt
CREATE TABLE abgleich_matching_rvn2026_korr.korrektur_protokoll AS
SELECT k.element_nr, k.art, e.id AS rvn_id, e.verkehrsrichtung AS vorher,
       CASE WHEN e.id IS NULL THEN 'fehlt'
            WHEN k.art = 'doppelt' THEN
                CASE WHEN EXISTS (SELECT 1 FROM abgleich_matching_rvn2026_korr.reference_edges z
                                  WHERE z.id <> e.id AND least(z.source, z.target) = least(e.source, e.target)
                                    AND greatest(z.source, z.target) = greatest(e.source, e.target)
                                    AND ST_HausdorffDistance(z.geom, e.geom) <= 0.1) THEN 'geaendert' ELSE 'nicht_mehr_doppelt' END
            WHEN coalesce(e.verkehrsrichtung IN ('R', 'G'), false) THEN 'geaendert'
            ELSE 'schon_beidrichtung' END AS ergebnis
FROM abgleich_matching_rvn2026_korr.korrektur k
LEFT JOIN abgleich_matching_rvn2026_korr.reference_edges e ON e.element_nr = k.element_nr;

UPDATE abgleich_matching_rvn2026_korr.reference_edges e
SET verkehrsrichtung = 'B'
FROM abgleich_matching_rvn2026_korr.korrektur_protokoll p
WHERE p.rvn_id = e.id AND p.art = 'beidrichtung' AND p.ergebnis = 'geaendert';
DELETE FROM abgleich_matching_rvn2026_korr.reference_edges e USING abgleich_matching_rvn2026_korr.korrektur_protokoll p
WHERE p.rvn_id = e.id AND p.art = 'doppelt' AND p.ergebnis = 'geaendert';

DO $$
DECLARE r record;
BEGIN
  FOR r IN SELECT * FROM abgleich_matching_rvn2026_korr.korrektur_protokoll WHERE ergebnis <> 'geaendert' ORDER BY element_nr LOOP
    RAISE NOTICE 'RVN-Korrektur nicht angewandt: % (%): %', r.element_nr, coalesce(r.vorher, '-'), r.ergebnis;
  END LOOP;
END $$;

COMMIT;

SELECT art, ergebnis, count(*) FROM abgleich_matching_rvn2026_korr.korrektur_protokoll GROUP BY 1, 2 ORDER BY 1, 2;
