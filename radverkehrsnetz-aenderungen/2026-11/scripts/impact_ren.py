#!/usr/bin/env python3
"""Estimate what a new release of the Radverkehrsnetz does to the REN+ and its nodes, without rerunning step 1.

Reads the edge status of diff_network.py, the current REN+ (ren-network/output/ren_netz.gpkg), the node
delivery (knotenpunkte/output/knotenpunkte_abgabe.gpkg) and, with --kv, the node ratings in the KV database
of the Knotenpunkte app (read only, as knotenpunkte/kv_ratings.py).

Rules:
- An REN+ edge drops out when its only source is the Radverkehrsnetz and the new release covers less than
  20 % of it within 3 m; it is cut when it covers 20 to 90 %.
- An edge changes its class only where it runs along a changed piece (at least half within 3 m of an edge
  whose status is not unchanged); the new class is the one of the new release within 8 m (the sources of the
  REN+ lie up to 8 m apart).
- A node drops out when all its edges drop out; its class is the highest class of its edges.
- Ends of new pieces outside the REN+ with no node within 5 m estimate the new nodes.

Usage (repository root, after diff_network.py):
  .venv/bin/python radverkehrsnetz-aenderungen/2026-11/scripts/impact_ren.py \
      --neu radverkehrsnetz-aenderungen/2026-11/data/radverkehrsnetz_wfs_2026-12-08.geojson --kv
"""
import argparse
import sys
from pathlib import Path

import geopandas as gpd
import pandas as pd
import shapely

HERE = Path(__file__).resolve().parent.parent
ROOT = HERE.parent.parent
RANK = {'Radvorrangnetz': 2, 'Radergänzungsnetz': 1, 'Kein Radverkehrsnetz vorhanden': 0}
CLASS_OF_RANK = {v: k for k, v in RANK.items()}


def coverage(g, area):
    return g.intersection(area).length / g.length if g.length else 1.0


def km(s):
    return round(s.sum() / 1000, 2)


def new_class(g, rvn, erg):
    a, b = coverage(g, rvn), coverage(g, erg)
    if a >= 0.5:
        return 'Radvorrangnetz'
    if a + b >= 0.5:
        return 'Radergänzungsnetz' if b >= a else 'Radvorrangnetz'
    return 'Kein Radverkehrsnetz vorhanden'


def rated_nodes():
    sys.path.insert(0, str(ROOT / 'knotenpunkte'))
    import kv_ratings
    ratings, state = kv_ratings.fetch_ratings()
    print('KV', state)
    return set(ratings[ratings.status == 'complete'].node_id.astype(str))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--neu', required=True)
    ap.add_argument('--alt', default=ROOT / 'data/netzquellen/radverkehrsnetz_2026-09-29.gpkg')
    ap.add_argument('--diff', default=HERE / 'output/diff.gpkg')
    ap.add_argument('--ren', default=ROOT / 'ren-network/output/ren_netz.gpkg')
    ap.add_argument('--knoten', default=ROOT / 'knotenpunkte/output/knotenpunkte_abgabe.gpkg')
    ap.add_argument('--touristisch', default=ROOT / 'data/netzquellen/touristisches_radnetz.gpkg')
    ap.add_argument('--kv', action='store_true', help='read the node ratings from the KV database')
    ap.add_argument('--out', default=HERE / 'output/impact.gpkg')
    a = ap.parse_args()

    old = gpd.read_file(a.alt).to_crs(25833)
    new = gpd.read_file(a.neu).to_crs(25833)
    alt_status = gpd.read_file(a.diff, layer='alt_status')
    neu_status = gpd.read_file(a.diff, layer='neu_status')
    ren = gpd.read_file(a.ren)
    kn = gpd.read_file(a.knoten)
    id_col = next(c for c in kn.columns if c.startswith('Knotenpunkt'))

    new_all = shapely.union_all(new.geometry.values).buffer(3)
    old_all = shapely.union_all(old.geometry.values).buffer(3)
    ren_all = shapely.union_all(ren.geometry.values).buffer(3)
    changed = shapely.union_all(list(alt_status[alt_status.status != 'gleich'].geometry.values)
                                + list(neu_status[neu_status.status != 'gleich/attribut'].geometry.values)).buffer(3)
    rvn8 = shapely.union_all(new[new.ist_radvorrangnetz == 'Radvorrangnetz'].geometry.values).buffer(8)
    erg8 = shapely.union_all(new[new.ist_radvorrangnetz == 'Ergänzungsnetz'].geometry.values).buffer(8)

    sources = ren.netz_quellen.fillna('')
    only_rvn = (sources == 'radverkehrsnetz') & (ren.quelle == 'radnetz')
    ren['abdeckung_neu'] = [coverage(g, new_all) for g in ren.geometry]
    ren['faellt_raus'] = only_rvn & (ren.abdeckung_neu < 0.2)
    ren['teilweise'] = only_rvn & ren.abdeckung_neu.between(0.2, 0.9, inclusive='left')
    along = pd.Series([coverage(g, changed) >= 0.5 for g in ren.geometry], index=ren.index)
    ren['klasse_neu'] = ren.radverkehrsnetz
    ren.loc[along, 'klasse_neu'] = [new_class(g, rvn8, erg8) for g in ren[along].geometry]
    ren['klasse_geaendert'] = ~ren.faellt_raus & (ren.klasse_neu != ren.radverkehrsnetz)

    tour = shapely.union_all(gpd.read_file(a.touristisch).to_crs(25833).geometry.values).buffer(15)
    ren['an_radfernweg'] = [coverage(g, tour) >= 0.5 for g in ren.geometry]
    entries = ren.eintrag_ids.fillna('') != ''

    print(f'REN+ {len(ren)} edges, {km(ren.laenge_m)} km')
    for col in ('faellt_raus', 'teilweise', 'klasse_geaendert'):
        s = ren[ren[col]]
        print(f'{col}: {len(s)} edges, {km(s.laenge_m)} km, 2025 delivered {(s.bearbeitet_2025 == "ja").sum()} '
              f'({km(s[s.bearbeitet_2025 == "ja"].laenge_m)} km), with app entries {(entries & ren[col]).sum()}, '
              f'along a Radfernweg {(ren[col] & ren.an_radfernweg).sum()}')
    print(ren[ren.klasse_geaendert].groupby(['radverkehrsnetz', 'klasse_neu']).agg(n=('laenge_m', 'size'), km=('laenge_m', km)))
    print('dropping out per district km', ren[ren.faellt_raus].groupby('bezirksnummer').laenge_m.sum().div(1000).round(2).to_dict())

    pieces = shapely.union_all(new.geometry.values).difference(old_all.union(ren_all))
    pieces = [p for p in shapely.get_parts(shapely.line_merge(pieces)) if p.length > 5]
    print(f'new outside the REN+: {len(pieces)} pieces, {round(sum(p.length for p in pieces) / 1000, 2)} km')
    print('new in the Radverkehrsnetz but already in the REN+ km',
          round(shapely.union_all(new.geometry.values).difference(old_all).intersection(ren_all).length / 1000, 2))

    ends = pd.concat([ren[['von_knoten', 'faellt_raus', 'radverkehrsnetz', 'klasse_neu']].rename(columns={'von_knoten': 'k'}),
                      ren[['bis_knoten', 'faellt_raus', 'radverkehrsnetz', 'klasse_neu']].rename(columns={'bis_knoten': 'k'})])
    ends['r_alt'] = ends.radverkehrsnetz.map(RANK)
    ends['r_neu'] = ends.klasse_neu.map(RANK).where(~ends.faellt_raus, -1)
    per_node = ends.groupby('k').agg(raus=('faellt_raus', 'all'), r_alt=('r_alt', 'max'), r_neu=('r_neu', 'max'))
    kn['k'] = kn[id_col].astype(str)
    kn = kn.merge(per_node, left_on='k', right_index=True, how='left')
    kn['raus'] = kn.raus.fillna(False).astype(bool)
    kn['kv_bewertet'] = kn.k.isin(rated_nodes()) if a.kv else False
    kn['klasse_alt'] = kn.r_alt.map(CLASS_OF_RANK)
    kn['klasse_neu'] = kn.r_neu.map(CLASS_OF_RANK)
    print(f'nodes {len(kn)}, dropping out {kn.raus.sum()}')
    print(kn[kn.raus].groupby(['bewertungsstand', 'kv_bewertet']).size())
    print('dropping out per district', kn[kn.raus].groupby('Bezirksnummer').size().to_dict())
    other = kn[~kn.raus & (kn.r_neu >= 0) & (kn.r_neu != kn.r_alt)]
    print(f'nodes with another class: {len(other)}')
    print(other.groupby(['klasse_alt', 'klasse_neu', 'bewertungsstand', 'kv_bewertet']).size())

    tree = shapely.STRtree(kn.geometry.values)
    loose = [shapely.Point(c) for p in pieces for c in (p.coords[0], p.coords[-1])
             if len(tree.query(shapely.Point(c), predicate='dwithin', distance=5)) == 0]
    print('ends of new pieces with no node within 5 m (estimate of new nodes)',
          len(shapely.get_parts(shapely.union_all(loose))) if loose else 0)

    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    ren[['element_nr', 'radverkehrsnetz', 'klasse_neu', 'faellt_raus', 'teilweise', 'klasse_geaendert', 'an_radfernweg',
         'netz_quellen', 'eintrag_ids', 'bearbeitet_2025', 'bezirksnummer', 'strassenname', 'laenge_m', 'geometry']
        ].to_file(a.out, layer='ren_kanten', driver='GPKG')
    kn[['k', 'bewertungsstand', 'kv_bewertet', 'raus', 'klasse_alt', 'klasse_neu', 'Bezirksnummer', 'geometry']
       ].to_file(a.out, layer='knoten', driver='GPKG')
    gpd.GeoDataFrame(geometry=pieces, crs=25833).to_file(a.out, layer='neu_nicht_im_ren', driver='GPKG')


if __name__ == '__main__':
    main()
