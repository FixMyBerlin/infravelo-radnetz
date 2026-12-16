-- Korrekturen am RVN 2026: Einbahn-Kreise schließen (Urteile aus abgleich_rvn_flaechen), angewandt nach 30_rvn_korrekturen.sql.
--
-- Fall: eine Fläche (Platz, Kreisel) soll ganz als Einbahn-Umlauf befahren werden, enthält aber einzelne beidrichtungs
-- Kanten. Diese werden Einbahn (verkehrsrichtung R) in der Richtung, die den Einbahn-Umlauf schließt.
--
-- Richtung ausdrücklich (Spalte richtung: entlang = in Linienrichtung, gegen = umgedreht), sonst aus der Kette der
-- Einbahn-Kanten (R oder G, beide: Linienrichtung = Fahrtrichtung):
--   entlang  eine Einbahn-Kante endet am Anfang (source) oder beginnt am Ende (target) -> Geometrie bleibt
--   gegen    eine Einbahn-Kante endet am Ende (target) oder beginnt am Anfang (source) -> Geometrie gedreht,
--            source/target und beginnt_bei_vp/endet_bei_vp getauscht
--   unklar   beides oder keins -> unverändert, gemeldet
-- Eine Seite genügt, damit zwei benachbarte Kanten dieser Liste (gemeinsamer Knoten ohne Einbahn-Kante) entschieden werden.
-- Ist eine Kante schon Einbahn oder fehlt sie, bleibt sie unverändert und wird gemeldet.
--
-- Ergebnis in abgleich_matching_rvn2026_korr (von 30 erzeugt; 30 baut das Schema neu, danach immer 31 laufen lassen).
-- Danach abgleich_rvn_flaechen neu bauen (40_rvn_flaechen.sql).
--
-- Lauf: processing/induction-matching/induktion.sh korrektur (nach 30_rvn_korrekturen.sql)

BEGIN;

DROP TABLE IF EXISTS abgleich_matching_rvn2026_korr.korrektur_einbahn_protokoll;
DROP TABLE IF EXISTS abgleich_matching_rvn2026_korr.korrektur_einbahn;

-- Urteile: eine Zeile je element_nr
CREATE TABLE abgleich_matching_rvn2026_korr.korrektur_einbahn (
  element_nr text PRIMARY KEY,
  datum date NOT NULL,
  quelle text NOT NULL,
  richtung text CHECK (richtung IN ('entlang', 'gegen'))  -- ausdrücklich (Urteil); leer: aus der Einbahn-Kette
);
INSERT INTO abgleich_matching_rvn2026_korr.korrektur_einbahn (element_nr, datum, quelle) VALUES
  ('47500025_47500024.02', '2026-12-16', 'rvn_flaechen'),
  ('47500022_47500027.02', '2026-12-16', 'rvn_flaechen'),
  ('51550012_51550007.01', '2026-12-16', 'rvn_flaechen'),
  ('41490039_41490060.03', '2026-12-16', 'rvn_flaechen'),
  ('48530005_48530041.01', '2026-12-16', 'rvn_flaechen'),
  ('48530040_48530005.01', '2026-12-16', 'rvn_flaechen'),
  ('48530006_48530036.03', '2026-12-16', 'rvn_flaechen'),
  ('47510005_47510022.01', '2026-12-16', 'rvn_flaechen'),
  ('47510021_47510005.01', '2026-12-16', 'rvn_flaechen'),
  ('54490001_54490014.01', '2026-12-16', 'rvn_flaechen');
-- Urteile mit ausdrücklicher Richtung (Umlaufsinn der Einbahn-Kanten der angrenzenden Flächen, geprüft 2026-12-17)
INSERT INTO abgleich_matching_rvn2026_korr.korrektur_einbahn (element_nr, datum, quelle, richtung) VALUES
  ('40530053_40530037.01', '2026-12-17', 'rvn_flaechen', 'entlang'),
  ('44520006_44520007.02', '2026-12-17', 'rvn_flaechen', 'entlang'),
  ('44520006_44530065.02', '2026-12-17', 'rvn_flaechen', 'gegen'),
  ('44530065_44530061.02', '2026-12-17', 'rvn_flaechen', 'gegen'),
  ('55570005_55570007.01', '2026-12-17', 'rvn_flaechen', 'gegen'),
  ('55560016_55570005.02', '2026-12-17', 'rvn_flaechen', 'gegen'),
  ('55570007_56570027.01', '2026-12-17', 'rvn_flaechen', 'gegen');

-- Widerspruch zu 130 (dort beidrichtung, hier Einbahn) bricht ab
DO $$
DECLARE n int;
BEGIN
  SELECT count(*) INTO n FROM abgleich_matching_rvn2026_korr.korrektur_einbahn k
  JOIN abgleich_matching_rvn2026_korr.korrektur b USING (element_nr);
  IF n > 0 THEN RAISE EXCEPTION 'RVN-Korrektur: % element_nr sowohl beidrichtung (130) als auch einbahn (131)', n; END IF;
END $$;

-- Protokoll je Urteil: richtung entlang | gegen | unklar; ergebnis geaendert | schon_einbahn | unklar | fehlt
CREATE TABLE abgleich_matching_rvn2026_korr.korrektur_einbahn_protokoll AS
WITH o AS (SELECT id, source, target FROM abgleich_matching_rvn2026_korr.reference_edges WHERE verkehrsrichtung IN ('R', 'G')),
k AS (
  SELECT k.element_nr, k.richtung AS urteil, e.id AS rvn_id, e.verkehrsrichtung AS vorher,
         EXISTS (SELECT 1 FROM o WHERE o.target = e.source AND o.id <> e.id)
           OR EXISTS (SELECT 1 FROM o WHERE o.source = e.target AND o.id <> e.id) AS kette_entlang,
         EXISTS (SELECT 1 FROM o WHERE o.target = e.target AND o.id <> e.id)
           OR EXISTS (SELECT 1 FROM o WHERE o.source = e.source AND o.id <> e.id) AS kette_gegen
  FROM abgleich_matching_rvn2026_korr.korrektur_einbahn k
  LEFT JOIN abgleich_matching_rvn2026_korr.reference_edges e ON e.element_nr = k.element_nr)
SELECT element_nr, rvn_id, vorher, urteil,
       CASE WHEN kette_entlang AND NOT kette_gegen THEN 'entlang'
            WHEN kette_gegen AND NOT kette_entlang THEN 'gegen' ELSE 'unklar' END AS kette,
       coalesce(urteil, CASE WHEN kette_entlang AND NOT kette_gegen THEN 'entlang'
                             WHEN kette_gegen AND NOT kette_entlang THEN 'gegen' ELSE 'unklar' END) AS richtung,
       CASE WHEN rvn_id IS NULL THEN 'fehlt'
            WHEN coalesce(vorher IN ('R', 'G'), false) THEN 'schon_einbahn'
            WHEN urteil IS NULL AND kette_entlang = kette_gegen THEN 'unklar'
            ELSE 'geaendert' END AS ergebnis
FROM k;

-- Ausdrückliche Richtung gegen eine eindeutige Einbahn-Kette bricht ab
DO $$
DECLARE n int;
BEGIN
  SELECT count(*) INTO n FROM abgleich_matching_rvn2026_korr.korrektur_einbahn_protokoll
  WHERE urteil IS NOT NULL AND kette <> 'unklar' AND kette <> urteil;
  IF n > 0 THEN RAISE EXCEPTION 'RVN-Korrektur (einbahn): % Urteile gegen die Richtung der Einbahn-Kette', n; END IF;
END $$;

UPDATE abgleich_matching_rvn2026_korr.reference_edges e
SET verkehrsrichtung = 'R',
    geom = CASE WHEN p.richtung = 'gegen' THEN ST_Reverse(e.geom) ELSE e.geom END,
    source = CASE WHEN p.richtung = 'gegen' THEN e.target ELSE e.source END,
    target = CASE WHEN p.richtung = 'gegen' THEN e.source ELSE e.target END,
    beginnt_bei_vp = CASE WHEN p.richtung = 'gegen' THEN e.endet_bei_vp ELSE e.beginnt_bei_vp END,
    endet_bei_vp = CASE WHEN p.richtung = 'gegen' THEN e.beginnt_bei_vp ELSE e.endet_bei_vp END
FROM abgleich_matching_rvn2026_korr.korrektur_einbahn_protokoll p
WHERE p.rvn_id = e.id AND p.ergebnis = 'geaendert';

DO $$
DECLARE r record;
BEGIN
  FOR r IN SELECT * FROM abgleich_matching_rvn2026_korr.korrektur_einbahn_protokoll WHERE ergebnis <> 'geaendert' ORDER BY element_nr LOOP
    RAISE NOTICE 'RVN-Korrektur (einbahn) nicht angewandt: % (%): %', r.element_nr, coalesce(r.vorher, '-'), r.ergebnis;
  END LOOP;
END $$;

COMMIT;

SELECT ergebnis, richtung, count(*) FROM abgleich_matching_rvn2026_korr.korrektur_einbahn_protokoll GROUP BY 1, 2 ORDER BY 1, 2;
