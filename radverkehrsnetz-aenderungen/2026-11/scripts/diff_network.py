#!/usr/bin/env python3
"""Compare two releases of the Berlin Radverkehrsnetz (Geoportal layer radverkehrsnetz:radverkehrsnetz).

Each old edge is matched to the new release, first by identical geometry (1 cm grid), then by how much
of it the new network covers within TOL_M. gisid is a row counter of the WFS and is never used as a key.

Output (GeoPackage):
  alt_status  old edges with status gleich | attribut: <fields> | entfernt | teilweise entfernt |
              geometrie neu geschnitten, the new values and the district
  neu_status  new edges with status gleich/attribut | neu | teilweise neu | geometrie neu geschnitten

Usage (repository root):
  .venv/bin/python radverkehrsnetz-aenderungen/2026-11/scripts/diff_network.py \
      --alt data/netzquellen/radverkehrsnetz_2026-09-29.gpkg \
      --neu radverkehrsnetz-aenderungen/2026-11/data/radverkehrsnetz_wfs_2026-12-08.geojson
"""
import argparse
from pathlib import Path

import geopandas as gpd
import pandas as pd
import shapely
from shapely import set_precision

HERE = Path(__file__).resolve().parent.parent
ROOT = HERE.parent.parent
TOL_M = 1.0
FIELDS = ('elem_nr', 'ist_radvorrangnetz', 'existenz')


def load(path):
    d = gpd.read_file(path).to_crs(25833)
    for c in FIELDS:
        d[c] = d[c].fillna('')
    d['key'] = [shapely.to_wkb(shapely.normalize(set_precision(g, 0.01))) for g in d.geometry]
    d['len_m'] = d.length
    return d


def coverage(g, area):
    return g.intersection(area).length / g.length if g.length else 1.0


def add_district(d, districts, name_col):
    pts = gpd.GeoDataFrame(geometry=d.geometry.interpolate(0.5, normalized=True), crs=25833)
    j = gpd.sjoin(pts, districts[[name_col, 'geometry']], how='left', predicate='within')
    d['bezirk'] = j[~j.index.duplicated()][name_col]


def km(s):
    return round(s.sum() / 1000, 2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--alt', default=ROOT / 'data/netzquellen/radverkehrsnetz_2026-09-29.gpkg')
    ap.add_argument('--neu', required=True)
    ap.add_argument('--bezirke', default=ROOT / 'data/Berlin Bezirke.gpkg')
    ap.add_argument('--out', default=HERE / 'output/diff.gpkg')
    a = ap.parse_args()

    o, n = load(a.alt), load(a.neu)
    by_key = n.groupby('key').indices
    o['n_idx'] = [int(by_key[k][0]) if k in by_key else -1 for k in o['key']]
    matched = set(o.n_idx[o.n_idx >= 0])
    n['exact'] = [i in matched for i in range(len(n))]

    new_all = shapely.union_all(n.geometry.values).buffer(TOL_M)
    old_all = shapely.union_all(o.geometry.values).buffer(TOL_M)

    rows = []
    for _, r in o.iterrows():
        if r.n_idx >= 0:
            m = n.iloc[r.n_idx]
            changed = [c for c in FIELDS if r[c] != m[c]]
            status = 'attribut: ' + ', '.join(changed) if changed else 'gleich'
            rows.append((status, m.ist_radvorrangnetz, m.existenz, m.elem_nr, 1.0))
        else:
            c = coverage(r.geometry, new_all)
            status = 'entfernt' if c < 0.05 else 'geometrie neu geschnitten' if c > 0.95 else 'teilweise entfernt'
            rows.append((status, None, None, None, c))
    o[['status', 'rvn_neu', 'existenz_neu', 'elem_nr_neu', 'abdeckung_neu']] = pd.DataFrame(rows, index=o.index)

    status_new = []
    for _, r in n.iterrows():
        if r.exact:
            status_new.append(('gleich/attribut', 1.0))
            continue
        c = coverage(r.geometry, old_all)
        status_new.append(('neu' if c < 0.05 else 'geometrie neu geschnitten' if c > 0.95 else 'teilweise neu', c))
    n[['status', 'abdeckung_alt']] = pd.DataFrame(status_new, index=n.index)

    districts = gpd.read_file(a.bezirke).to_crs(25833)
    name_col = 'name' if 'name' in districts.columns else [c for c in districts.columns if c != 'geometry'][0]
    add_district(o, districts, name_col)
    add_district(n, districts, name_col)

    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    o.drop(columns=['key', 'n_idx']).to_file(a.out, layer='alt_status', driver='GPKG')
    n.drop(columns=['key', 'exact']).to_file(a.out, layer='neu_status', driver='GPKG')

    pd.set_option('display.width', 200)
    print(f'old {len(o)} edges, new {len(n)} edges')
    print(o.groupby('status').agg(n=('len_m', 'size'), km=('len_m', km)))
    print(n.groupby('status').agg(n=('len_m', 'size'), km=('len_m', km)))
    changed = o[o.status.str.startswith('attribut')]
    print(changed.groupby(['ist_radvorrangnetz', 'rvn_neu', 'status']).agg(n=('len_m', 'size'), km=('len_m', km)))
    rvn = 'Radvorrangnetz'
    old_rvn = shapely.union_all(o[o.ist_radvorrangnetz == rvn].geometry.values)
    new_rvn = shapely.union_all(n[n.ist_radvorrangnetz == rvn].geometry.values)
    print('Netz entfernt km', round(shapely.union_all(o.geometry.values).difference(new_all).length / 1000, 2))
    print('Netz neu km', round(shapely.union_all(n.geometry.values).difference(old_all).length / 1000, 2))
    print('neu Radvorrangnetz km', round(new_rvn.difference(old_rvn.buffer(TOL_M)).length / 1000, 2))
    print('nicht mehr Radvorrangnetz km', round(old_rvn.difference(new_rvn.buffer(TOL_M)).length / 1000, 2))
    print('Radvorrangnetz km alt/neu', km(o[o.ist_radvorrangnetz == rvn].len_m), km(n[n.ist_radvorrangnetz == rvn].len_m))


if __name__ == '__main__':
    main()
