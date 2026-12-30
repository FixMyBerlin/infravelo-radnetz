-- pg_temp.zusammenhang(abfrage): welche Knoten hängen zusammen? Wie pgr_connectedComponents von pgRouting, gleiche Ausgabe.
-- abfrage liefert source und target je Kante (ungerichtet). component = kleinste Knoten-ID der Gruppe.
-- Union-Find: die Knoten bekommen Nummern 1..n in der Reihenfolge ihrer IDs. chef[k] zeigt auf einen kleineren Knoten derselben
-- Gruppe, der kleinste auf sich selbst. Jede Kante hängt die Gruppe mit dem größeren Chef unter die andere.
-- Gilt nur für die Sitzung; induction.sh lädt die Datei vor jedem Skript.
CREATE OR REPLACE FUNCTION pg_temp.zusammenhang(abfrage text) RETURNS TABLE (node bigint, component bigint) LANGUAGE plpgsql AS $$
DECLARE
    chef int[];
    a int;
    b int;
BEGIN
    EXECUTE 'CREATE TEMP TABLE zh_kante AS SELECT source::bigint AS s, target::bigint AS t FROM (' || abfrage || ') q';
    CREATE TEMP TABLE zh_knoten AS
    SELECT id, row_number() OVER (ORDER BY id)::int AS nr FROM (SELECT s FROM zh_kante UNION SELECT t FROM zh_kante) x(id);
    ANALYZE zh_kante, zh_knoten;
    chef := ARRAY(SELECT nr FROM zh_knoten ORDER BY nr);
    FOR a, b IN SELECT ks.nr, kt.nr FROM zh_kante JOIN zh_knoten ks ON ks.id = s JOIN zh_knoten kt ON kt.id = t LOOP
        WHILE chef[a] <> a LOOP chef[a] := chef[chef[a]]; a := chef[a]; END LOOP;
        WHILE chef[b] <> b LOOP chef[b] := chef[chef[b]]; b := chef[b]; END LOOP;
        IF a < b THEN chef[b] := a; ELSE chef[a] := b; END IF;
    END LOOP;
    -- von klein nach groß: der Chef hat seinen eigenen, kleinsten Chef schon
    FOR k IN 1 .. cardinality(chef) LOOP chef[k] := chef[chef[k]]; END LOOP;
    RETURN QUERY SELECT k.id, c.id FROM unnest(chef) WITH ORDINALITY u(c, nr) JOIN zh_knoten k ON k.nr = u.nr JOIN zh_knoten c ON c.nr = u.c;
    DROP TABLE zh_kante, zh_knoten;
END $$;
