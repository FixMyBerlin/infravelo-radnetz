#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
update_assignment.py
--------------------------------------------------------------------
REGELMÄSSIGER LAUF: Überträgt die Zuteilung auf das aktuelle Netz, ohne sie neu
zu schneiden.

Die Zuteilung steht in zwei eingecheckten Tabellen:
- assignment.csv      je Kante lfd_nr, element_nr, account, plr_id, aufgenommen
- assignment_plr.csv  je LOR-Planungsraum der Account; daraus entstehen die Gebiete

1. Jede Kante des aktuellen Kartierungsnetzes bekommt über ihre element_nr die
   lfd_nr, den Account und den Planungsraum (damit den Bezirk) aus assignment.csv.
   Zeilen ohne element_nr werden über Anfangs- und Endpunkt wiedergefunden.
2. Neue Kanten bekommen den Account ihres Planungsraums und eine neue lfd_nr hinter
   der höchsten. Sie werden in assignment.csv aufgenommen, damit ihre Nummer beim
   nächsten Lauf gleich bleibt.
   Fehlt die element_nr einer Zeile im Netz, weil ein neuer Stand des Radverkehrsnetzes
   die Kante umbenannt oder geteilt hat (netzstaende/kanten.csv), behält der Nachfolger
   die lfd_nr (bei Teilung das längste Stück; die anderen Stücke bekommen eine neue
   lfd_nr mit vorgaenger_lfd_nr, ihre Erledigt-Markierung erben sie). Die Zeile in
   assignment.csv bekommt die neue element_nr.
   Eine neue Kante, die ganz (mind. 95 % innerhalb 3 m) auf einer Kante der letzten Ausgabe
   (output/zuteilung_netz_basis.geojson) liegt, die nicht
   mehr im Netz ist, bekommt deren lfd_nr als vorgaenger_lfd_nr und erbt so ihre Erledigt-Markierung: eine Kante,
   die die App geteilt oder umbenannt hat und die netzstaende/kanten.csv nicht kennt. vorgaenger_lfd_nr bleibt in
   assignment.csv stehen und gilt bei jedem Lauf.
3. Kanten außerhalb Berlins (Mittelpunkt außerhalb der Bezirke) gehören zum Gebiet
   Umland: Planungsraum ist die Zusatzfläche ihres Bezirks aus
   data/Berlin Bezirke Zusatzflächen.gpkg (plr_id umland_<Bezirksnummer>), beschnitten auf
   500 m um Berlin (UMLAND_BUFFER_M); Kanten weiter draußen kommen zur nächsten Zusatzfläche.
   Der Account steht wie bei den PLR in assignment_plr.csv. Die lfd_nr bleibt.
4. Kanten aus assignment.csv, die nicht mehr im Netz sind, fehlen in der Ausgabe;
   ihre Nummer wird nicht wieder vergeben.
5. Bearbeitungsstand aus dem Editor, Statistik und Ausgabe wie bei der Ersterfassung
   (assignment_output.py).

Gebiete, Accounts und die Nummern vorhandener Kanten ändern sich dabei nie.

Aufruf (im Projekt-Root):
    .venv/bin/python mapping-zuteilung/update_assignment.py
    .venv/bin/python mapping-zuteilung/update_assignment.py --dry-run   # assignment.csv nicht ändern
"""

import argparse
import logging
import shutil
import sys
from datetime import date
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

sys.path.append(str(Path(__file__).resolve().parent.parent / 'netzstaende'))
import kanten_historie  # noqa: E402
from assign_accounts import LOR_PATH, NETWORK_PATH, START_DISTRICT, attach_plr, build_areas, district_order
from assignment_output import (ASSIGNMENT_PATH, CRS_METRIC, OUTPUT_DIR, PLR_ASSIGNMENT_PATH, assignment_rows,
                               endpoints, read_assignment, write_assignment, write_outputs)

# Eine Kante ohne element_nr gilt als dieselbe wie eine Zeile der Tabelle, wenn
# Anfangs- und Endpunkt (in beliebiger Richtung) höchstens so weit entfernt liegen
MATCH_DISTANCE_M = 3
# Relations of netzstaende/kanten.csv in which the successors lie on the old edge, so its lfd_nr (and its done mark)
# carries over
INHERITING_RELATIONS = (kanten_historie.UMBENANNT, kanten_historie.GETEILT, kanten_historie.GEKUERZT)

# A new edge inherits the done mark of an edge of the last output that is gone from the network only when it lies
# completely on that edge: at least LIES_ON_SHARE of it within LIES_ON_BUFFER_M (the output is simplified by 1 m and
# rounded). That is an edge split or renamed in the app or by a release that netzstaende/kanten.csv does not know.
# Anything less stays open: a done mark must never cover a stretch nobody checked. The edges of the last
# output come from BASE_OUTPUT_PATH: a copy of the output that a run writes only when assignment.csv holds all its
# edges, so a --dry-run with new edges does not take the gone edges away before the run that records them.
OUTPUT_PATH = OUTPUT_DIR / 'zuteilung_netz.geojson'
BASE_OUTPUT_PATH = OUTPUT_DIR / 'zuteilung_netz_basis.geojson'
LIES_ON_BUFFER_M = 3
LIES_ON_SHARE = 0.95

# Gebiet außerhalb Berlins: je Bezirk mit Außengrenze eine Zusatzfläche als Planungsraum
DISTRICTS_PATH = Path(__file__).resolve().parent.parent / 'data' / 'Berlin Bezirke.gpkg'
EXTENSIONS_PATH = Path(__file__).resolve().parent.parent / 'data' / 'Berlin Bezirke Zusatzflächen.gpkg'
UMLAND_BEZIRK = 'Umland (außerhalb Berlins)'
UMLAND_PLR_PREFIX = 'umland_'
# The Umland areas reach only this far beyond the Berlin boundary, like the marked area of the region in TILDA.
# Edges further out still go to the nearest Umland area.
UMLAND_BUFFER_M = 500

logging.basicConfig(stream=sys.stdout, level=logging.INFO,
                    format='%(asctime)s - %(levelname)s - %(message)s')


def match_endpoints(edges: gpd.GeoDataFrame, rows: pd.DataFrame) -> pd.Series:
    """Rückgabe: je Kante die lfd_nr der Zeile mit den nächsten Endpunkten, sonst fehlend. Jede Zeile höchstens einmal."""
    starts = rows[['anfang_x', 'anfang_y']].to_numpy()
    ends = rows[['ende_x', 'ende_y']].to_numpy()
    candidates = []
    for index, (start_x, start_y, end_x, end_y) in zip(edges.index, endpoints(edges.geometry)):
        start, end = np.array([start_x, start_y]), np.array([end_x, end_y])
        forward = np.maximum(np.hypot(*(starts - start).T), np.hypot(*(ends - end).T))
        backward = np.maximum(np.hypot(*(starts - end).T), np.hypot(*(ends - start).T))
        distance = np.minimum(forward, backward)
        candidates += [(distance[position], index, position)
                       for position in np.flatnonzero(distance <= MATCH_DISTANCE_M)]
    matched, used = {}, set()
    for _, index, position in sorted(candidates):
        if index in matched or position in used:
            continue
        matched[index] = rows['lfd_nr'].iloc[position]
        used.add(position)
    return pd.Series(matched, dtype='Int64').reindex(edges.index)


def follow_history(network: gpd.GeoDataFrame, assignment: pd.DataFrame) -> int:
    """Zeilen, deren element_nr ein neuer Stand des Radverkehrsnetzes umbenannt oder geteilt hat
    (netzstaende/kanten.csv): der erste Nachfolger (das längste Stück) bekommt die lfd_nr, weitere Nachfolger
    vorgaenger_lfd_nr. Die Zeile in `assignment` bekommt die neue element_nr. Rückgabe: Zahl dieser Zeilen."""
    history = kanten_historie.read_history()
    if not history:
        return 0
    position = {number: index for index, number in network['element_nr'].items() if isinstance(number, str)}
    present = set(position)
    changed = []
    for row_index, row in assignment[assignment['element_nr'].notna()].iterrows():
        if row['element_nr'] in present:
            continue
        relation, successors = kanten_historie.successors(history, row['element_nr'])
        # Only where the new lines lie on the old one: a line joined to others is mapped anew
        if relation not in INHERITING_RELATIONS:
            continue
        successors = [number for number in successors if number in present]
        free = [number for number in successors if pd.isna(network.at[position[number], 'lfd_nr'])]
        if not free:
            continue
        first, *others = free
        network.at[position[first], 'lfd_nr'] = row['lfd_nr']
        assignment.at[row_index, 'element_nr'] = first
        for number in others:
            network.at[position[number], 'vorgaenger_lfd_nr'] = row['lfd_nr']
        changed.append(f"lfd_nr {row['lfd_nr']}: {row['element_nr']} → {first} ({relation})"
                       + (f", Stücke {others} mit vorgaenger_lfd_nr" if others else ""))
    if changed:
        logging.info(f"Über netzstaende/kanten.csv wiedergefunden: {len(changed)}")
        for line in changed:
            logging.info(f"  {line}")
    return len(changed)


def joined_successors() -> set:
    """element_nr that netzstaende/kanten.csv names as successor of an edge joined to others or otherwise not
    inheriting: such an edge is mapped anew, as in follow_history."""
    history = kanten_historie.read_history() or {}
    return {number for row in history.values()
            if row.get('im_netz_bis') and (row.get('beziehung') or '') not in INHERITING_RELATIONS
            for number in (row.get('nachfolger') or '').split('; ') if number}


def predecessors_from_previous_output(network: gpd.GeoDataFrame, new_index: pd.Index) -> int:
    """New edges that lie on an edge of the last output that is gone from the network get its lfd_nr as
    vorgaenger_lfd_nr, so they inherit its done mark. Rückgabe: Zahl dieser Kanten."""
    path = BASE_OUTPUT_PATH if BASE_OUTPUT_PATH.exists() else OUTPUT_PATH
    if not path.exists() or new_index.empty:
        return 0
    previous = gpd.read_file(path, columns=['lfd_nr']).to_crs(CRS_METRIC)
    gone = previous[~previous['lfd_nr'].isin(network['lfd_nr'])]
    excluded = joined_successors()
    found, partial = [], []
    for index in new_index:
        if pd.notna(network.at[index, 'vorgaenger_lfd_nr']) or network.at[index, 'element_nr'] in excluded:
            continue
        line = network.at[index, 'geometry']
        candidates = gone[gone.dwithin(line, LIES_ON_BUFFER_M)]
        if candidates.empty:
            continue
        shares = candidates.geometry.buffer(LIES_ON_BUFFER_M).intersection(line).length / line.length
        if shares.max() >= LIES_ON_SHARE:
            predecessor = int(candidates.loc[shares.idxmax(), 'lfd_nr'])
            network.at[index, 'vorgaenger_lfd_nr'] = predecessor
            found.append(f"lfd_nr {network.at[index, 'lfd_nr']} ({network.at[index, 'element_nr']}) "
                         f"liegt auf lfd_nr {predecessor}")
        elif shares.max() > 0.1:
            partial.append(f"lfd_nr {network.at[index, 'lfd_nr']} ({network.at[index, 'element_nr']}) liegt zu "
                           f"{shares.max():.0%} auf lfd_nr {int(candidates.loc[shares.idxmax(), 'lfd_nr'])}")
    if partial:
        logging.warning(f"Nur teilweise auf einer verschwundenen Kante, bleiben offen (prüfen, ob von Hand "
                        f"vorgaenger_lfd_nr in assignment.csv): {len(partial)}")
        for line in partial:
            logging.warning(f"  {line}")
    if found:
        logging.info(f"Vorgänger aus der letzten Ausgabe: {len(found)}")
        for line in found:
            logging.info(f"  {line}")
    return len(found)


def umland_plr(lor: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Die Zusatzflächen außerhalb Berlins als Planungsräume des Bezirks UMLAND_BEZIRK, Spalten wie lor."""
    extensions = gpd.read_file(EXTENSIONS_PATH).to_crs(CRS_METRIC)
    berlin = gpd.read_file(DISTRICTS_PATH).to_crs(CRS_METRIC).geometry.union_all()
    extensions['geometry'] = extensions.geometry.intersection(berlin.buffer(UMLAND_BUFFER_M))
    extensions = extensions[~extensions.geometry.is_empty]
    number = extensions['gem'].str[-2:]
    # bez in den LOR-Daten: "12 - Reinickendorf"
    districts = lor['bez'].drop_duplicates()
    district_name = pd.Series(districts.str[5:].values, index=districts.str[:2].values)
    return gpd.GeoDataFrame({
        'plr_id': UMLAND_PLR_PREFIX + number,
        'plr_name': 'Umland ' + number.map(district_name).fillna(number),
        'bez': UMLAND_BEZIRK,
    }, geometry=extensions.geometry.values, crs=CRS_METRIC)


def outside_berlin(network: gpd.GeoDataFrame, umland: gpd.GeoDataFrame) -> pd.Series:
    """plr_id der Zusatzfläche für Kanten, deren Mittelpunkt außerhalb Berlins liegt, sonst leer."""
    berlin = gpd.read_file(DISTRICTS_PATH).to_crs(CRS_METRIC).geometry.union_all()
    midpoints = network.geometry.interpolate(0.5, normalized=True)
    outside = ~midpoints.within(berlin)
    result = pd.Series(pd.NA, index=network.index, dtype=object)
    if outside.any():
        joined = gpd.sjoin_nearest(gpd.GeoDataFrame(geometry=midpoints[outside], crs=CRS_METRIC),
                                   umland[['plr_id', 'geometry']], how='left')
        result[outside] = joined[~joined.index.duplicated()]['plr_id']
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0],
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--simplify', type=float, default=1.0,
                        help='Toleranz der Vereinfachung in Metern (Standard: 1.0)')
    parser.add_argument('--dry-run', action='store_true',
                        help='Ausgabe schreiben, assignment.csv aber nicht ändern')
    args = parser.parse_args()

    assignment, plr_account = read_assignment()
    lor = gpd.read_file(LOR_PATH).to_crs(CRS_METRIC)
    network = gpd.read_file(NETWORK_PATH).to_crs(CRS_METRIC)
    # Kartierungs-Netz: Kanten, die 2025 schon bearbeitet wurden oder in der App ausgeschlossen sind, entfallen
    network = network[(network['bearbeitet_2025'] != 'ja') & (network['ausgeschlossen'] != 'ja')].reset_index(drop=True)
    network = network.drop(columns='lfd_nr')
    if network['element_nr'].dropna().duplicated().any():
        raise SystemExit('element_nr ist im Netz nicht eindeutig')

    # Erst über die element_nr; was so nicht passt, über die Endpunkte der Zeilen ohne element_nr
    # (auch Kanten, die inzwischen eine element_nr haben)
    with_number = assignment.dropna(subset=['element_nr']).set_index('element_nr')['lfd_nr']
    network['lfd_nr'] = network['element_nr'].map(with_number).astype('Int64')
    network['vorgaenger_lfd_nr'] = pd.array([pd.NA] * len(network), dtype='Int64')
    renumbered = follow_history(network, assignment)
    unmatched = network['lfd_nr'].isna()
    without_number = assignment[assignment['element_nr'].isna()]
    network.loc[unmatched, 'lfd_nr'] = match_endpoints(network[unmatched], without_number)
    known = network['lfd_nr'].notna()
    by_lfd_nr = assignment.set_index('lfd_nr')
    network['account'] = network['lfd_nr'].map(by_lfd_nr['account'])
    network['plr_id'] = network['lfd_nr'].map(by_lfd_nr['plr_id'])

    # Neue Kanten: Planungsraum am Mittelpunkt, dessen Account, neue Nummer
    new = network[~known].sort_values('element_nr', na_position='last', kind='stable')
    highest = int(assignment['lfd_nr'].max())
    network.loc[new.index, 'lfd_nr'] = range(highest + 1, highest + 1 + len(new))
    network.loc[new.index, 'plr_id'] = attach_plr(new[['geometry']], lor)['plr_id']
    network.loc[new.index, 'account'] = network.loc[new.index, 'plr_id'].map(plr_account)
    network['lfd_nr'] = network['lfd_nr'].astype(int)
    # Predecessors written by earlier runs stay, so their pieces keep inheriting the done mark
    earlier = network['lfd_nr'].map(by_lfd_nr['vorgaenger_lfd_nr']).astype('Int64')
    network['vorgaenger_lfd_nr'] = network['vorgaenger_lfd_nr'].fillna(earlier)
    predecessors_from_previous_output(network, new.index)

    # Kanten außerhalb Berlins gehören zum Umland, auch wenn assignment.csv sie einem PLR in Berlin zuordnet
    umland = umland_plr(lor)
    umland_id = outside_berlin(network, umland)
    moved = umland_id.notna() & (network['plr_id'] != umland_id)
    account_before = network['account'].copy()
    network.loc[umland_id.notna(), 'plr_id'] = umland_id[umland_id.notna()]
    network.loc[umland_id.notna(), 'account'] = umland_id[umland_id.notna()].map(plr_account)
    moved_known = network[moved & known]
    if len(moved_known):
        changes = zip(moved_known['lfd_nr'], account_before[moved_known.index], moved_known['account'])
        logging.info(f"{len(moved_known)} Kanten außerhalb Berlins ins Umland verschoben: "
                     f"{', '.join(f'lfd_nr {n} ({before} → {after})' for n, before, after in changes)}")
        rows = assignment['lfd_nr'].isin(moved_known['lfd_nr'])
        by_number = moved_known.set_index('lfd_nr')
        assignment.loc[rows, 'plr_id'] = assignment.loc[rows, 'lfd_nr'].map(by_number['plr_id'])
        assignment.loc[rows, 'account'] = assignment.loc[rows, 'lfd_nr'].map(by_number['account'])
    berlin_lor = lor
    lor = pd.concat([lor, umland[umland['plr_id'].isin(network['plr_id'])]], ignore_index=True)
    without_account = network['account'].isna()
    if without_account.any():
        raise SystemExit(f"Planungsraum ohne Account in {PLR_ASSIGNMENT_PATH.name}: "
                         f"{sorted(network.loc[without_account, 'plr_id'].unique())}")

    plr = lor.set_index('plr_id')
    network['plr_name'] = network['plr_id'].map(plr['plr_name'])
    network['bezirk'] = network['plr_id'].map(plr['bez'])
    if network['bezirk'].isna().any():
        raise SystemExit(f"Planungsraum fehlt in den LOR-Daten: "
                         f"{sorted(network.loc[network['bezirk'].isna(), 'plr_id'].unique())}")
    order = district_order(berlin_lor, START_DISTRICT)
    order[UMLAND_BEZIRK] = max(order.values()) + 1
    network['reihenfolge'] = network['bezirk'].map(order)
    new = network.loc[new.index]

    gone =assignment[~assignment['lfd_nr'].isin(network['lfd_nr'])]
    logging.info(f"{known.sum()} Kanten wie zugeteilt, {len(new)} neu, "
                 f"{len(gone)} aus {ASSIGNMENT_PATH.name} nicht mehr im Netz")
    for _, row in new.iterrows():
        logging.info(f"  neu: lfd_nr {row['lfd_nr']} ({row['element_nr']}, {row['strassenname']}) → "
                     f"{row['account']}, {row['bezirk']}")
    if len(gone):
        logging.info(f"  nicht mehr im Netz: lfd_nr {', '.join(map(str, sorted(gone['lfd_nr'])[:30]))}"
                     f"{' …' if len(gone) > 30 else ''}")

    if (len(new) or renumbered or len(moved_known)) and not args.dry_run:
        write_assignment(pd.concat([assignment, assignment_rows(new, date.today().isoformat())]), plr_account)
        logging.info(f"{len(new)} neue Kanten aufgenommen, {renumbered} Zeilen mit neuer element_nr, "
                     f"{len(moved_known)} ins Umland verschoben: "
                     f"{ASSIGNMENT_PATH} (committen!)")

    lor['account'] = lor['plr_id'].map(plr_account)
    chain = assignment.dropna(subset=['vorgaenger_lfd_nr'])
    predecessor_of = dict(zip(chain['lfd_nr'].astype(int).astype(str), chain['vorgaenger_lfd_nr'].astype(int).astype(str)))
    write_outputs(network, build_areas(lor, args.simplify), args.simplify, predecessor_of)
    # The base for the next run: only an output whose edges are all in assignment.csv
    if not (args.dry_run and len(new)):
        shutil.copyfile(OUTPUT_PATH, BASE_OUTPUT_PATH)
    elif BASE_OUTPUT_PATH.exists() or OUTPUT_PATH.exists():
        logging.info(f"--dry-run mit neuen Kanten: {BASE_OUTPUT_PATH.name} bleibt für den nächsten Lauf")


if __name__ == '__main__':
    main()
