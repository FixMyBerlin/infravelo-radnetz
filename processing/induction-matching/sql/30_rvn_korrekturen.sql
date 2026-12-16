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
-- Lauf: processing/induction-matching/induktion.sh korrektur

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
  art text NOT NULL,            -- beidrichtung
  datum date NOT NULL,
  quelle text NOT NULL
);
INSERT INTO abgleich_matching_rvn2026_korr.korrektur (element_nr, art, datum, quelle) VALUES
  ('46510030_46510031.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('41530048_41530049.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('42530040_42530001.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('43530026_43530027.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('44530025_44530064.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('46550047_46550049.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('45540018_45540017.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('45540042_45550012.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('47550018_47560001.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('48520012_48520025.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('48510010_48510048.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('48510005_48510006.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('48510006_48510042.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('50510007_50510010.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('52530007_52520040.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('51550007_51550008.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('55560007_56560038.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('57590029_57590028.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('40450020_40450004.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('34540004_34540005.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('42490066_42490030.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('42490004_42490029.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('42510060_42510083.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('42500084_42500077.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('42490029_42490066.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('41530049_41530022.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('46520017_46520044.03', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('50530046_50530048.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('57590030_57590029.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('58460026_58460025.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('57470032_57470033.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('38500031_38500030.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('42500032_42500040.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('42510079_42510060.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('42510083_42510068.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('43600018_43600032.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('42590045_42590005.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('34540002_34540004.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('34540005_34530005.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('45460014_45460051.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('44450014_45460013.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('45460013_45460001.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('44460001_45460001.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('43600011_43600018.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('43600033_43600032.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('48640054_48640048.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('48640061_48640047.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('46660001_46650001.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('42630016_42630029.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('45460013_45460014.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('45460051_45460015.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('48490009_48490010.03', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('48490008_48490009.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('42500040_42500084.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('0161_38520014.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('38530040_38530001.03', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('38530027_38530025.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('53480002_53480011.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('53470054_53470052.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('54480009_54480056.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('50530048_50540035.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('38520014_38530027.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('53480011_54480009.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('53480007_53480002.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('53470046_53470054.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('55500060_55500082.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('58460025_58460024.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('57470033_58470010.03', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('55500035_55500060.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('45540003_45540018.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('46550059_46550047.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('46550049_46550031.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('38480017_38480008.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('38500033_38500031.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('48640057_48640054.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('56540008_56540055.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('53470052_53480007.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('54480056_54480010.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('54500003_55500035.03', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('58460024_58460022.02', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('56540055_57540055.01', 'beidrichtung', '2026-12-16', 'rvn_fehlende_kanten'),
  ('49520011_49520012.04', 'beidrichtung', '2026-12-17', 'rvn_oneways'),
  ('32540042_32540003.01', 'beidrichtung', '2026-12-17', 'rvn_oneways');

-- Protokoll je Urteil: geaendert | schon_beidrichtung | fehlt
CREATE TABLE abgleich_matching_rvn2026_korr.korrektur_protokoll AS
SELECT k.element_nr, k.art, e.id AS rvn_id, e.verkehrsrichtung AS vorher,
       CASE WHEN e.id IS NULL THEN 'fehlt'
            WHEN coalesce(e.verkehrsrichtung IN ('R', 'G'), false) THEN 'geaendert'
            ELSE 'schon_beidrichtung' END AS ergebnis
FROM abgleich_matching_rvn2026_korr.korrektur k
LEFT JOIN abgleich_matching_rvn2026_korr.reference_edges e ON e.element_nr = k.element_nr;

UPDATE abgleich_matching_rvn2026_korr.reference_edges e
SET verkehrsrichtung = 'B'
FROM abgleich_matching_rvn2026_korr.korrektur_protokoll p
WHERE p.rvn_id = e.id AND p.art = 'beidrichtung' AND p.ergebnis = 'geaendert';

DO $$
DECLARE r record;
BEGIN
  FOR r IN SELECT * FROM abgleich_matching_rvn2026_korr.korrektur_protokoll WHERE ergebnis <> 'geaendert' ORDER BY element_nr LOOP
    RAISE NOTICE 'RVN-Korrektur nicht angewandt: % (%): %', r.element_nr, coalesce(r.vorher, '-'), r.ergebnis;
  END LOOP;
END $$;

COMMIT;

SELECT ergebnis, count(*) FROM abgleich_matching_rvn2026_korr.korrektur_protokoll GROUP BY 1 ORDER BY 1;
