-- HMM/Viterbi-Ergebnis von main (tilda-static-data 7cc4a4e, Lauf vom 2026-12-14): Vergleichsbasis der Induktion (induction.sh hmm).
-- Eingang:
--   abgleich_hmm.datensatz_b  Datensatz B REN+ (infravelo-ren-datensatz-b-fortlaufend)
-- Nur das Radvorrangnetz (radverkehrsnetz = Radvorrangnetz): B ist fürs ganze REN+ geliefert.
-- Ausgang (Schema abgleich_hmm):
--   richtung        je element_nr und ri die Führungsform des HMM (Vergleich der Induktion, --hmm_tab): die Form mit den
--                   meisten Metern in B; "Kreuzungsweg" und "Kreuzungsweg (Konvertiert)" nur, wenn die Richtung keine
--                   andere Form hat. m = Meter dieser Form.
--                   "Radfahrstreifen (OSM:…)" (nach dem Matching umgewandelte Schutzstreifen) zählt als Schutzstreifen, wie im Weg.
BEGIN;
DROP TABLE IF EXISTS abgleich_hmm.richtung;
CREATE TABLE abgleich_hmm.richtung AS
WITH b AS (
    SELECT element_nr, ri::int AS ri, CASE WHEN fuehr LIKE 'Radfahrstreifen (OSM:%' THEN 'Schutzstreifen' ELSE fuehr END AS fuehr,
           sum(ST_Length(geom)) AS m
    FROM abgleich_hmm.datensatz_b WHERE radverkehrsnetz = 'Radvorrangnetz' GROUP BY 1, 2, 3
)
SELECT DISTINCT ON (element_nr, ri) element_nr, ri, fuehr, m
FROM b ORDER BY element_nr, ri, (fuehr LIKE 'Kreuzungsweg%'), m DESC, fuehr;
CREATE UNIQUE INDEX ON abgleich_hmm.richtung (element_nr, ri);
COMMIT;
