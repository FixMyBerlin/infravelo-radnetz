-- Lückensuche je Abschnitt (induktion.sh luecken): Stellen, an denen das RVN etwas verbindet, was im Leiternetz
-- (abgleich_graph_rvn2026.g) im Band um die RVN-Linie nicht verbunden ist. Deterministisch, ohne Induktion.
--
-- Abschnitt = Kette von RVN-Kanten zwischen Knoten mit Grad <> 2 (Grad = Zahl der Linienenden am Knoten; Kreuzungen,
-- Sackgassen). Richtung 0 = entlang der Kette ab ihrem Anfangsknoten (Digitalisierung des Abschnitts), 1 = dagegen.
-- Einbahn-Kanten (verkehrsrichtung R oder G; G ist gedreht, Linienrichtung = Fahrtrichtung) gibt es nur in ihrer
-- Richtung; ein Abschnitt hat nur die Richtungen, die alle seine Kanten erlauben.
--
-- Leiter im Band: die Kanten von g, auf das Band (band_m um den Abschnitt) zugeschnitten (ein Leiter, der das Band
-- verlässt, endet dort; Umwege außerhalb zählen nicht) und an den Rändern der Knotenscheiben geteilt.
-- Knotenscheiben: Kreis um den Anfangs- und den Endknoten mit Radius knoten_m, mindestens bis zugabe_m über den
-- nächsten offenen Leiter (faktor0 oder faktor1) hinaus, höchstens knoten_max_m. Liegt die RVN-Linie auf einer für den
-- Radverkehr gesperrten Fahrbahn (Ring am Großen Stern: Radweg 37–45 m vom RVN-Knoten), reicht die Scheibe bis zum
-- Radweg; sonst bleibt sie klein, damit kurze Lücken am Abschnittsende sichtbar bleiben. Saat = alle Leiterknoten in der
-- Scheibe (die Leiter sind am Scheibenrand geteilt).
-- Richtung r ist verbunden auf Stufe
--   1  gerichteter Weg von der Anfangs- zur Endscheibe (in Richtung r) nur über offene Richtungen (faktor0/faktor1)
--   2  ... auch gegen die Einbahn (offene Kanten in beide Richtungen)
--   3  ... auch über gesperrte Kanten und Zusatzkanten (Treppen, Erschließung, Baustellen; faktor NULL), beide Richtungen
-- befund: verbunden (Stufe 1), weich_einbahn (2), weich_gesperrt (3), hart (auf keiner Stufe; Lücke auch ohne Regeln).
-- Lage der Lücke (Stufe 1 bei weich, Stufe 3 bei hart): die Leiterstücke, die von der Anfangsseite erreichbar sind
-- (Richtung 0: von der Anfangsscheibe aus; Richtung 1: die die Anfangsscheibe erreichen), werden auf die Linie
-- projiziert; ab Station 0 so weit wie lückenlos überdeckt (Sprünge bis toleranz_m) = von_m. Ebenso von der Endseite
-- rückwärts = bis_m. von_m < bis_m: lage luecke (nicht überdeckt); sonst überlappen sich beide Seiten ohne Verbindung
-- (parallele Leiter, lage ueberlappung, Stück bis_m .. von_m).
--
-- Ausgang (Schema :schema, Standard abgleich_rvn_luecken):
--   abschnitt     je Abschnitt: Knoten, RVN-Kanten (rvn_ids, gegen = Kante gegen die Abschnittsrichtung), Richtungen, Geometrie
--   richtung      je Abschnitt und Richtung: stufe (1–3, NULL = keine), befund
--   luecke        je Lücke (befund <> verbunden): art (hart | weich), von_m / bis_m auf dem Abschnitt, lage, Geometrie
--   luecke_rvn    dieselben Stücke je RVN-Kante (von_m / bis_m in Digitalisierungsrichtung der RVN-Kante, ri_kante)
--   abschnitt_kante  Stationen der RVN-Kanten auf dem Abschnitt; parameter  Parameter des Laufs
-- psql-Variablen: schema, ref_schema (Standard abgleich_matching_rvn2026_korr), graph_schema (abgleich_graph_rvn2026),
--   band_m (60), knoten_m (25), knoten_max_m (50), zugabe_m (10), toleranz_m (5); Gebiet radius_m (0 = ganz Berlin), lon, lat (Abschnitte, die den Kreis
--   berühren; Topologie immer aus dem ganzen RVN).
\if :{?schema} \else \set schema abgleich_rvn_luecken \endif
\if :{?ref_schema} \else \set ref_schema abgleich_matching_rvn2026_korr \endif
\if :{?graph_schema} \else \set graph_schema abgleich_graph_rvn2026 \endif
\if :{?band_m} \else \set band_m 60 \endif
\if :{?knoten_m} \else \set knoten_m 25 \endif
\if :{?knoten_max_m} \else \set knoten_max_m 50 \endif
\if :{?zugabe_m} \else \set zugabe_m 10 \endif
\if :{?toleranz_m} \else \set toleranz_m 5 \endif
\if :{?radius_m} \else \set radius_m 0 \endif
\if :{?lon} \else \set lon 13.3501 \endif
\if :{?lat} \else \set lat 52.5145 \endif
SELECT :'schema' LIKE 'abgleich\_%' AS schema_ok \gset
\if :schema_ok \else
\echo 'schema muss mit abgleich_ beginnen'
\quit
\endif
\timing on

DROP SCHEMA IF EXISTS :"schema" CASCADE;
CREATE SCHEMA :"schema";
CREATE TABLE :"schema".parameter AS
SELECT :'ref_schema'::text AS ref_schema, :'graph_schema'::text AS graph_schema, :band_m::float8 AS band_m,
       :knoten_m::float8 AS knoten_m, :knoten_max_m::float8 AS knoten_max_m, :zugabe_m::float8 AS zugabe_m,
       :toleranz_m::float8 AS toleranz_m, :radius_m::float8 AS radius_m, :lon::float8 AS lon, :lat::float8 AS lat, now() AS zeit;

-- RVN-Kanten mit Endpunkten auf den Knoten (10_rvn.sql nodet mit 1 cm, Endpunkte liegen teils einige mm daneben)
CREATE TEMP TABLE rvn AS
SELECT e.id, e.source, e.target, e.element_nr, coalesce(e.verkehrsrichtung IN ('R', 'G'), false) AS einbahn,
       ST_SetPoint(ST_SetPoint(e.geom, 0, vs.geom), ST_NPoints(e.geom) - 1, vt.geom) AS geom
FROM :"ref_schema".reference_edges e
JOIN :"ref_schema".reference_vertices vs ON vs.id = e.source
JOIN :"ref_schema".reference_vertices vt ON vt.id = e.target;
-- Linienenden je Knoten (ende 0 = source, 1 = target) und Grad
CREATE TEMP TABLE ende AS
SELECT source AS knoten, id AS kante, 0 AS ende FROM rvn UNION ALL SELECT target, id, 1 FROM rvn;
CREATE INDEX ON ende (knoten);
CREATE TEMP TABLE grad AS SELECT knoten, count(*) AS grad FROM ende GROUP BY 1;
CREATE INDEX ON grad (knoten);
ANALYZE rvn, ende, grad;

-- Ketten: von jedem Knoten mit Grad <> 2 über jede anliegende Kante, weiter über Knoten mit Grad 2. Reine Kreise (alle
-- Knoten Grad 2) beginnen an ihrer kleinsten Kante. Jede Kette wird von beiden Enden gefunden; es bleibt die, deren
-- erste Kante die kleinere ID hat (eine Kante: die in Linienrichtung).
CREATE TEMP TABLE start AS
SELECT e.knoten, e.kante, e.ende FROM ende e JOIN grad g ON g.knoten = e.knoten WHERE g.grad <> 2;
CREATE TEMP TABLE kette AS
WITH RECURSIVE w(start_knoten, erste, start_gegen, kante, gegen, nach, nr, kanten) AS (
    SELECT s.knoten, s.kante, s.ende = 1, s.kante, s.ende = 1, CASE WHEN s.ende = 0 THEN r.target ELSE r.source END, 1, ARRAY[s.kante]
    FROM start s JOIN rvn r ON r.id = s.kante
    UNION ALL
    SELECT w.start_knoten, w.erste, w.start_gegen, n.kante, n.ende = 1, CASE WHEN n.ende = 0 THEN r.target ELSE r.source END, w.nr + 1,
           w.kanten || n.kante
    FROM w JOIN grad g ON g.knoten = w.nach AND g.grad = 2
    JOIN ende n ON n.knoten = w.nach AND n.kante <> w.kante
    JOIN rvn r ON r.id = n.kante
    WHERE NOT n.kante = ANY (w.kanten)
)
SELECT * FROM w;
-- Kreise ohne Knoten mit Grad <> 2
CREATE TEMP TABLE rest AS SELECT r.* FROM rvn r WHERE NOT EXISTS (SELECT 1 FROM kette k WHERE k.kante = r.id);
\echo 'Kanten in reinen Kreisen'
SELECT count(*) AS kanten FROM rest;
INSERT INTO kette
WITH RECURSIVE komp AS (
    SELECT c.node, c.component FROM pgr_connectedComponents('SELECT id, source, target, 1.0 AS cost, 1.0 AS reverse_cost FROM rest') c
), anfang AS (
    SELECT DISTINCT ON (k.component) r.id, r.source, r.target FROM rest r JOIN komp k ON k.node = r.source ORDER BY k.component, r.id
), w(start_knoten, erste, start_gegen, kante, gegen, nach, nr, kanten) AS (
    SELECT a.source, a.id, false, a.id, false, a.target, 1, ARRAY[a.id] FROM anfang a
    UNION ALL
    SELECT w.start_knoten, w.erste, w.start_gegen, n.kante, n.ende = 1, CASE WHEN n.ende = 0 THEN r.target ELSE r.source END, w.nr + 1,
           w.kanten || n.kante
    FROM w JOIN ende n ON n.knoten = w.nach AND n.kante <> w.kante JOIN rest r ON r.id = n.kante
    WHERE NOT n.kante = ANY (w.kanten)
)
SELECT * FROM w;
-- vollständige Ketten (letztes Glied); jede Kette ist zweimal da (von beiden Enden): es bleibt die, deren erste Kante
-- die kleinere ID hat als die letzte, bei einer Kante die in Linienrichtung
CREATE TEMP TABLE kette_voll AS
SELECT DISTINCT ON (start_knoten, erste, start_gegen) * FROM kette ORDER BY start_knoten, erste, start_gegen, nr DESC;
DELETE FROM kette_voll k WHERE NOT (k.erste < k.kante OR (k.erste = k.kante AND NOT k.start_gegen));
CREATE TEMP TABLE abschnitt_id AS
SELECT row_number() OVER (ORDER BY erste, start_knoten) AS abschnitt, start_knoten, erste, start_gegen, nach AS end_knoten,
       nr AS glieder
FROM kette_voll;
CREATE TEMP TABLE glied AS
SELECT a.abschnitt, k.nr, k.kante, k.gegen
FROM abschnitt_id a JOIN kette k ON k.start_knoten = a.start_knoten AND k.erste = a.erste AND k.start_gegen = a.start_gegen
                     AND k.nr <= a.glieder;

CREATE TABLE :"schema".abschnitt AS
WITH g AS (
    SELECT gl.*, r.element_nr, r.einbahn, CASE WHEN gl.gegen THEN ST_Reverse(r.geom) ELSE r.geom END AS geom
    FROM glied gl JOIN rvn r ON r.id = gl.kante
)
SELECT a.abschnitt, a.start_knoten, a.end_knoten,
       array_agg(g.kante ORDER BY g.nr) AS rvn_ids, array_agg(g.gegen ORDER BY g.nr) AS gegen,
       array_agg(g.element_nr ORDER BY g.nr) AS element_nrs,
       -- Einbahn entlang der Abschnittsrichtung erlaubt nur 0, dagegen nur 1
       NOT bool_or(g.einbahn AND g.gegen) AS ri0, NOT bool_or(g.einbahn AND NOT g.gegen) AS ri1,
       ST_MakeLine(g.geom ORDER BY g.nr) AS geom
FROM abschnitt_id a JOIN g ON g.abschnitt = a.abschnitt GROUP BY a.abschnitt, a.start_knoten, a.end_knoten;
ALTER TABLE :"schema".abschnitt ADD PRIMARY KEY (abschnitt), ADD COLUMN laenge_m float8, ADD COLUMN im_gebiet boolean;
UPDATE :"schema".abschnitt SET laenge_m = ST_Length(geom),
    im_gebiet = :radius_m = 0 OR ST_DWithin(geom, ST_Transform(ST_SetSRID(ST_MakePoint(:lon, :lat), 4326), 25833), :radius_m);
CREATE INDEX ON :"schema".abschnitt USING gist (geom);
-- Stationen der RVN-Kanten auf dem Abschnitt
CREATE TABLE :"schema".abschnitt_kante AS
SELECT gl.abschnitt, gl.nr, gl.kante AS rvn_id, gl.gegen,
       coalesce(sum(ST_Length(r.geom)) OVER (PARTITION BY gl.abschnitt ORDER BY gl.nr ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING), 0) AS von_m,
       sum(ST_Length(r.geom)) OVER (PARTITION BY gl.abschnitt ORDER BY gl.nr) AS bis_m
FROM glied gl JOIN rvn r ON r.id = gl.kante;
\echo 'Abschnitte (im Gebiet), Richtungen, RVN-Kanten'
SELECT count(*) AS abschnitte, count(*) FILTER (WHERE im_gebiet) AS im_gebiet,
       sum(ri0::int + ri1::int) FILTER (WHERE im_gebiet) AS richtungen,
       count(*) FILTER (WHERE im_gebiet AND NOT ri0 AND NOT ri1) AS ohne_richtung,
       (SELECT count(*) FROM glied) AS rvn_kanten, (SELECT count(*) FROM rvn) AS rvn_kanten_gesamt
FROM :"schema".abschnitt;

-- Band und Knotenscheiben
CREATE TEMP TABLE band AS
WITH x AS (
    SELECT a.abschnitt, a.laenge_m, a.geom AS linie, ST_Buffer(a.geom, :band_m) AS band,
           ST_StartPoint(a.geom) AS p0, ST_EndPoint(a.geom) AS p1,
           greatest(:knoten_m, least(:knoten_max_m, coalesce(d0.d + :zugabe_m, :knoten_m)))::float8 AS r0,
           greatest(:knoten_m, least(:knoten_max_m, coalesce(d1.d + :zugabe_m, :knoten_m)))::float8 AS r1
    FROM :"schema".abschnitt a
    -- Abstand zum nächsten offenen Leiter (NULL: keiner in knoten_max_m -> knoten_m)
    LEFT JOIN LATERAL (SELECT min(ST_Distance(g.geom, ST_StartPoint(a.geom))) AS d FROM :"graph_schema".g g
                       WHERE (g.faktor0 IS NOT NULL OR g.faktor1 IS NOT NULL)
                         AND ST_DWithin(g.geom, ST_StartPoint(a.geom), :knoten_max_m)) d0 ON true
    LEFT JOIN LATERAL (SELECT min(ST_Distance(g.geom, ST_EndPoint(a.geom))) AS d FROM :"graph_schema".g g
                       WHERE (g.faktor0 IS NOT NULL OR g.faktor1 IS NOT NULL)
                         AND ST_DWithin(g.geom, ST_EndPoint(a.geom), :knoten_max_m)) d1 ON true
    WHERE a.im_gebiet AND (a.ri0 OR a.ri1)
)
SELECT x.*, ST_Collect(ST_Boundary(ST_Buffer(x.p0, x.r0)), ST_Boundary(ST_Buffer(x.p1, x.r1))) AS scheibenrand FROM x;
CREATE INDEX ON band USING gist (band);
ALTER TABLE :"schema".abschnitt ADD COLUMN scheibe_a_m float8, ADD COLUMN scheibe_b_m float8;
UPDATE :"schema".abschnitt a SET scheibe_a_m = round(b.r0::numeric, 1), scheibe_b_m = round(b.r1::numeric, 1)
FROM band b WHERE b.abschnitt = a.abschnitt;
ANALYZE band;

-- Leiterstücke: g auf das Band zugeschnitten, an den Scheibenrändern geteilt, in Richtung der Kante (u -> v = ri 0)
CREATE TEMP TABLE teil AS
WITH roh AS (
    SELECT b.abschnitt, g.id AS kante, g.source, g.target, g.faktor0, g.faktor1, g.geom AS kgeom, (d).geom AS geom
    FROM band b JOIN :"graph_schema".g g ON ST_Intersects(g.geom, b.band)
    CROSS JOIN LATERAL ST_Dump(ST_Split(ST_CollectionExtract(ST_Intersection(g.geom, b.band), 2), b.scheibenrand)) d
), lage AS (
    SELECT r.*, ST_LineLocatePoint(r.kgeom, ST_StartPoint(r.geom)) AS fa, ST_LineLocatePoint(r.kgeom, ST_EndPoint(r.geom)) AS fb
    FROM roh r WHERE GeometryType(r.geom) = 'LINESTRING' AND ST_Length(r.geom) > 0
), gerichtet AS (
    SELECT l.abschnitt, l.kante, l.source, l.target, l.faktor0, l.faktor1, l.kgeom,
           least(l.fa, l.fb) AS fa, greatest(l.fa, l.fb) AS fb,
           CASE WHEN l.fa > l.fb THEN ST_Reverse(l.geom) ELSE l.geom END AS geom
    FROM lage l
)
SELECT x.abschnitt, x.kante, x.faktor0, x.faktor1,
       -- Knoten: Knoten von g an den Kantenenden, sonst künstlich (negativ, je Kante und Lage auf der Kante)
       CASE WHEN ST_DWithin(ST_StartPoint(x.geom), ST_StartPoint(x.kgeom), 0.001) THEN x.source
            ELSE -(x.kante * 10000000 + round(x.fa * 1000000)::bigint) END AS u,
       CASE WHEN ST_DWithin(ST_EndPoint(x.geom), ST_EndPoint(x.kgeom), 0.001) THEN x.target
            ELSE -(x.kante * 10000000 + round(x.fb * 1000000)::bigint) END AS v,
       x.geom
FROM gerichtet x;
-- Stationen der Stücke auf der Linie (Anfang, Mitte, Ende projiziert)
ALTER TABLE teil ADD COLUMN lo float8, ADD COLUMN hi float8;
UPDATE teil t SET lo = b.laenge_m * least(ST_LineLocatePoint(b.linie, ST_StartPoint(t.geom)),
                                         ST_LineLocatePoint(b.linie, ST_LineInterpolatePoint(t.geom, 0.5)),
                                         ST_LineLocatePoint(b.linie, ST_EndPoint(t.geom))),
                  hi = b.laenge_m * greatest(ST_LineLocatePoint(b.linie, ST_StartPoint(t.geom)),
                                            ST_LineLocatePoint(b.linie, ST_LineInterpolatePoint(t.geom, 0.5)),
                                            ST_LineLocatePoint(b.linie, ST_EndPoint(t.geom)))
FROM band b WHERE b.abschnitt = t.abschnitt;
CREATE INDEX ON teil (abschnitt);
ANALYZE teil;
\echo 'Leiterstücke im Band'
SELECT count(*) AS stuecke, round(sum(ST_Length(geom))::numeric / 1000) AS km FROM teil;

-- Pfeile je Stück mit Stufe; modus vor = (von, nach), rueck = umgedreht
CREATE TEMP TABLE pfeil AS
SELECT abschnitt, u AS von, v AS nach, CASE WHEN faktor0 IS NOT NULL THEN 1 WHEN faktor1 IS NOT NULL THEN 2 ELSE 3 END AS stufe, lo, hi FROM teil
UNION ALL
SELECT abschnitt, v, u, CASE WHEN faktor1 IS NOT NULL THEN 1 WHEN faktor0 IS NOT NULL THEN 2 ELSE 3 END, lo, hi FROM teil;
CREATE TEMP TABLE pfeil_m AS
SELECT abschnitt, 'vor'::text AS modus, von, nach, stufe, lo, hi FROM pfeil
UNION ALL SELECT abschnitt, 'rueck', nach, von, stufe, lo, hi FROM pfeil WHERE stufe = 1;
CREATE INDEX ON pfeil_m (abschnitt, modus, von);
ANALYZE pfeil_m;

-- Saat: Leiterknoten in den Scheiben (seite a = Anfangsknoten, b = Endknoten)
CREATE TEMP TABLE scheibe AS
SELECT DISTINCT t.abschnitt, s.seite, p.knoten
FROM teil t JOIN band b ON b.abschnitt = t.abschnitt
CROSS JOIN LATERAL (VALUES (t.u, ST_StartPoint(t.geom)), (t.v, ST_EndPoint(t.geom))) p(knoten, geom)
CROSS JOIN LATERAL (VALUES ('a', b.p0, b.r0), ('b', b.p1, b.r1)) s(seite, mitte, radius)
WHERE ST_DWithin(p.geom, s.mitte, s.radius + 0.01);
CREATE INDEX ON scheibe (abschnitt, seite, knoten);
ANALYZE scheibe;

-- Erreichbarkeit (Breitensuche aller Abschnitte zugleich): Stufe 1 gerichtet vor- und rückwärts, Stufe 2 und 3
-- ungerichtet (Pfeile in beide Richtungen da)
CREATE TEMP TABLE erreicht AS
WITH RECURSIVE r(abschnitt, seite, modus, stufe, knoten) AS (
    SELECT s.abschnitt, s.seite, m.modus, m.stufe, s.knoten
    FROM scheibe s, (VALUES ('vor', 1), ('rueck', 1), ('vor', 2), ('vor', 3)) m(modus, stufe)
    UNION
    SELECT r.abschnitt, r.seite, r.modus, r.stufe, p.nach
    FROM r JOIN pfeil_m p ON p.abschnitt = r.abschnitt AND p.modus = r.modus AND p.von = r.knoten AND p.stufe <= r.stufe
)
SELECT * FROM r;
CREATE INDEX ON erreicht (abschnitt, seite, modus, stufe, knoten);
ANALYZE erreicht;

-- Befund je Richtung: Richtung 0 von a nach b, Richtung 1 von b nach a
CREATE TABLE :"schema".richtung AS
WITH ziel AS (     -- kleinste Stufe, auf der die Saat einer Seite die Scheibe der anderen erreicht
    SELECT e.abschnitt, e.seite, min(e.stufe) AS stufe
    FROM erreicht e JOIN scheibe z ON z.abschnitt = e.abschnitt AND z.knoten = e.knoten AND z.seite <> e.seite
    WHERE e.modus = 'vor' GROUP BY 1, 2
), ri AS (
    SELECT a.abschnitt, d.ri FROM :"schema".abschnitt a JOIN band b ON b.abschnitt = a.abschnitt,
         (VALUES (0), (1)) d(ri)
    WHERE (d.ri = 0 AND a.ri0) OR (d.ri = 1 AND a.ri1)
)
SELECT ri.abschnitt, ri.ri, z.stufe,
       CASE z.stufe WHEN 1 THEN 'verbunden' WHEN 2 THEN 'weich_einbahn' WHEN 3 THEN 'weich_gesperrt' ELSE 'hart' END AS befund
FROM ri LEFT JOIN ziel z ON z.abschnitt = ri.abschnitt AND z.seite = CASE WHEN ri.ri = 0 THEN 'a' ELSE 'b' END;
ALTER TABLE :"schema".richtung ADD PRIMARY KEY (abschnitt, ri);

-- Lage: Überdeckung der Linie von der Anfangsseite (ab 0) und von der Endseite (ab Länge rückwärts)
CREATE TEMP TABLE gesucht AS
SELECT r.abschnitt, r.ri, CASE WHEN r.stufe IS NULL THEN 3 ELSE 1 END AS stufe,
       CASE WHEN r.stufe IS NULL THEN 'vor' WHEN r.ri = 0 THEN 'vor' ELSE 'rueck' END AS modus_a,
       CASE WHEN r.stufe IS NULL THEN 'vor' WHEN r.ri = 0 THEN 'rueck' ELSE 'vor' END AS modus_b
FROM :"schema".richtung r WHERE r.befund <> 'verbunden';
CREATE TEMP TABLE abdeckung AS
WITH stueck AS (   -- überdeckte Stücke: Pfeil der Stufe, dessen Anfang erreicht ist
    SELECT q.abschnitt, q.ri, s.seite, p.lo, p.hi, b.laenge_m
    FROM gesucht q JOIN band b ON b.abschnitt = q.abschnitt
    CROSS JOIN LATERAL (VALUES ('a', q.modus_a), ('b', q.modus_b)) s(seite, modus)
    JOIN erreicht e ON e.abschnitt = q.abschnitt AND e.seite = s.seite AND e.modus = s.modus AND e.stufe = q.stufe
    JOIN pfeil_m p ON p.abschnitt = q.abschnitt AND p.modus = s.modus AND p.von = e.knoten AND p.stufe <= q.stufe
), lauf AS (       -- Station von der jeweiligen Seite aus
    SELECT abschnitt, ri, seite, x.lo, x.hi
    FROM stueck CROSS JOIN LATERAL (SELECT CASE WHEN seite = 'a' THEN lo ELSE laenge_m - hi END AS lo,
                                           CASE WHEN seite = 'a' THEN hi ELSE laenge_m - lo END AS hi) x
), vorher AS (
    SELECT l.*, max(l.hi) OVER (PARTITION BY abschnitt, ri, seite ORDER BY lo, hi ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS vmax
    FROM lauf l
)
SELECT abschnitt, ri, seite,
       coalesce(min(coalesce(vmax, 0)) FILTER (WHERE lo > coalesce(vmax, 0) + :toleranz_m), max(hi)) AS reicht_m
FROM vorher GROUP BY 1, 2, 3;

CREATE TABLE :"schema".luecke AS
WITH x AS (
    SELECT q.abschnitt, q.ri, CASE WHEN q.stufe = 3 THEN 'hart' ELSE 'weich' END AS art, r.befund, b.laenge_m,
           least(coalesce(aa.reicht_m, 0), b.laenge_m) AS von_a,
           greatest(b.laenge_m - coalesce(ab.reicht_m, 0), 0) AS bis_b
    FROM gesucht q JOIN band b ON b.abschnitt = q.abschnitt JOIN :"schema".richtung r ON r.abschnitt = q.abschnitt AND r.ri = q.ri
    LEFT JOIN abdeckung aa ON aa.abschnitt = q.abschnitt AND aa.ri = q.ri AND aa.seite = 'a'
    LEFT JOIN abdeckung ab ON ab.abschnitt = q.abschnitt AND ab.ri = q.ri AND ab.seite = 'b'
), y AS (
    SELECT x.*, CASE WHEN von_a < bis_b THEN 'luecke' ELSE 'ueberlappung' END AS lage_art,
           least(von_a, bis_b) AS von_m, greatest(von_a, bis_b) AS bis_m
    FROM x
)
SELECT y.abschnitt, y.ri, y.art, y.befund, y.lage_art,
       CASE WHEN y.von_m <= 1 AND y.bis_m >= y.laenge_m - 1 THEN 'ganz' WHEN y.von_m <= 1 THEN 'anfang'
            WHEN y.bis_m >= y.laenge_m - 1 THEN 'ende' ELSE 'mitte' END AS lage,
       round(y.von_m::numeric, 1) AS von_m, round(y.bis_m::numeric, 1) AS bis_m, round((y.bis_m - y.von_m)::numeric, 1) AS m,
       a.element_nrs,
       -- Geometrie mindestens 10 m (Überlappung der Länge 0: beide Seiten reichen bis an dieselbe Stelle)
       ST_LineSubstring(a.geom, greatest(0, least(y.von_m, (y.von_m + y.bis_m) / 2 - 5)) / y.laenge_m,
                                least(y.laenge_m, greatest(y.bis_m, (y.von_m + y.bis_m) / 2 + 5)) / y.laenge_m) AS geom,
       ST_Transform(ST_LineInterpolatePoint(a.geom, (y.von_m + y.bis_m) / 2 / y.laenge_m), 4326) AS punkt_wgs84
FROM y JOIN :"schema".abschnitt a ON a.abschnitt = y.abschnitt;
CREATE INDEX ON :"schema".luecke USING gist (geom);

-- je RVN-Kante (Stationen in Digitalisierungsrichtung der Kante)
CREATE TABLE :"schema".luecke_rvn AS
WITH l AS (       -- wie die Geometrie: mindestens 10 m
    SELECT l.*, greatest(0, least(l.von_m, (l.von_m + l.bis_m) / 2 - 5)) AS gv,
           least(a.laenge_m, greatest(l.bis_m, (l.von_m + l.bis_m) / 2 + 5)) AS gb
    FROM :"schema".luecke l JOIN :"schema".abschnitt a ON a.abschnitt = l.abschnitt
), s AS (
    SELECT l.abschnitt, l.ri, l.art, l.befund, l.lage_art, k.rvn_id, k.gegen, k.bis_m - k.von_m AS len,
           greatest(l.gv, k.von_m) - k.von_m AS v, least(l.gb, k.bis_m) - k.von_m AS b
    FROM l JOIN :"schema".abschnitt_kante k ON k.abschnitt = l.abschnitt
    WHERE l.gv < k.bis_m AND l.gb > k.von_m
)
-- (Stücke unter 10 m auf 10 m verlängert wie die Geometrie in luecke)
SELECT s.rvn_id, r.element_nr, s.abschnitt,
       -- Richtung bezogen auf die RVN-Kante
       CASE WHEN s.gegen THEN 1 - s.ri ELSE s.ri END AS ri_kante, s.art, s.befund, s.lage_art,
       round((CASE WHEN s.gegen THEN s.len - s.b ELSE s.v END)::numeric, 1) AS von_m,
       round((CASE WHEN s.gegen THEN s.len - s.v ELSE s.b END)::numeric, 1) AS bis_m,
       ST_LineSubstring(r.geom, greatest(0, least(1, (CASE WHEN s.gegen THEN s.len - s.b ELSE s.v END) / s.len)),
                                greatest(0, least(1, (CASE WHEN s.gegen THEN s.len - s.v ELSE s.b END) / s.len))) AS geom
FROM s JOIN rvn r ON r.id = s.rvn_id WHERE s.b > s.v;

\echo 'Richtungen nach Befund'
SELECT befund, count(*) AS richtungen, count(DISTINCT abschnitt) AS abschnitte FROM :"schema".richtung GROUP BY 1 ORDER BY 1;
\echo 'Lücken nach Art und Lage'
SELECT art, lage_art, count(*) AS luecken, round(sum(m)) AS m FROM :"schema".luecke GROUP BY 1, 2 ORDER BY 1, 2;
