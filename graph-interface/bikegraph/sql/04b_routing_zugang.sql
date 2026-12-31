-- Schritt 0a2: Fahrrad-Zugang aus dem TILDA-Routing an die Objekte von bikegraph.input_raw (nach sql/04, vor sql/05).
-- Wie processing/scripts/prepare_tilda_routing.py: routing_access_bicycle = access_bicycle der Routing-Kanten des Objekts
-- (public.routing, tags.source_id = input_ref), cycling_restriction: bei no, destination, private, customers, delivery,
-- permit, agricultural_or_forestry kommt "Radverkehr nicht erlaubt (access_bicycle=<Wert>)" zu nutz_beschr
-- (combine_nutz_beschr: neben einer vorhandenen Beschränkung mit "; ", sonst statt "keine").
-- Alle Routing-Kanten eines Objekts tragen denselben Wert (geprüft 2026-12-21: 0 gemischte von 10 912 Objekten mit
-- Beschränkung); sonst gilt der beschränkende Wert der längsten Kante.
\set ON_ERROR_STOP 1
BEGIN;
CREATE TEMP TABLE zugang ON COMMIT DROP AS
SELECT DISTINCT ON (r.tags->>'source_id') r.tags->>'source_id' AS input_ref, r.tags->>'access_bicycle' AS wert,
       (r.tags->>'access_bicycle') IN ('no', 'destination', 'private', 'customers', 'delivery', 'permit',
                                      'agricultural_or_forestry') AS beschr
FROM public.routing r
WHERE coalesce(r.tags->>'access_bicycle', '') <> ''
ORDER BY r.tags->>'source_id',
         ((r.tags->>'access_bicycle') IN ('no', 'destination', 'private', 'customers', 'delivery', 'permit',
                                         'agricultural_or_forestry')) DESC,
         (r.tags->>'length')::float DESC NULLS LAST;
CREATE INDEX ON zugang (input_ref);

UPDATE bikegraph.input_raw i
SET attrs = i.attrs || jsonb_build_object('routing_access_bicycle', z.wert)
       || CASE WHEN z.beschr THEN jsonb_build_object('nutz_beschr',
              CASE WHEN coalesce(i.attrs->>'nutz_beschr', 'keine') IN ('keine', '') THEN ''
                   ELSE (i.attrs->>'nutz_beschr') || '; ' END
              || 'Radverkehr nicht erlaubt (access_bicycle=' || z.wert || ')')
               ELSE '{}'::jsonb END
FROM zugang z
WHERE z.input_ref = i.input_ref
  AND NOT i.attrs ? 'routing_access_bicycle';  -- schon angewandt (erneuter Lauf ohne sql/04)
COMMIT;

SELECT count(*) FILTER (WHERE attrs ? 'routing_access_bicycle') AS mit_zugang,
       count(*) FILTER (WHERE attrs->>'nutz_beschr' LIKE '%Radverkehr nicht erlaubt%') AS radverkehr_nicht_erlaubt
FROM bikegraph.input_raw;
