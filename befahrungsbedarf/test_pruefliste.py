#!/usr/bin/env python3
"""Tests for the comparison with the review list: .venv/bin/python -m unittest befahrungsbedarf/test_pruefliste.py"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import LineString, mapping

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build  # noqa: E402
import pruefliste  # noqa: E402

CRS = build.CRS


def frame(rows):
    return gpd.GeoDataFrame(rows, geometry='geometry', crs=CRS)


def write_list(path, entries, mcp=False):
    """Saves entries (status, line in CRS) like the TILDA download, or like the MCP answer with mcp=True."""
    lines = gpd.GeoSeries([line for _, line in entries], crs=CRS).to_crs('EPSG:4326')
    features = []
    for number, ((status, _), line) in enumerate(zip(entries, lines), start=1):
        props = ({'id': number, 'status': status, 'source': 'UPLOAD', 'data': {}} if mcp
                 else {'tilda_reviewEntryId': number, 'tilda_status': status, 'tilda_source': 'UPLOAD'})
        features.append({'type': 'Feature', 'id': number, 'geometry': mapping(line), 'properties': props})
    collection = {'type': 'FeatureCollection', 'features': features}
    path.write_text(json.dumps({'featureCollection': collection} if mcp else collection))


class LoadReviewListTest(unittest.TestCase):
    def test_both_formats(self):
        entries = [('OK', LineString([(0, 0), (100, 0)])), ('PROBLEM', LineString([(0, 50), (100, 50)]))]
        with tempfile.TemporaryDirectory() as tmp:
            for mcp in (False, True):
                path = Path(tmp) / f'pruefliste_{mcp}.geojson'
                write_list(path, entries, mcp=mcp)
                loaded = pruefliste.load_review_list(path, CRS)
                self.assertEqual(loaded['status'].tolist(), ['OK', 'PROBLEM'])
                self.assertEqual(loaded['entry_id'].tolist(), [1, 2])
                self.assertAlmostEqual(loaded.geometry.iloc[0].length, 100, delta=0.5)


class MatchWaysTest(unittest.TestCase):
    def test_covered_ways_and_status(self):
        entries = frame([
            {'entry_id': 1, 'status': 'OK', 'source': 'UPLOAD', 'geometry': LineString([(0, 0), (100, 0)])},
            {'entry_id': 2, 'status': 'PROBLEM', 'source': 'MANUAL', 'geometry': LineString([(0, 100), (100, 100)])},
        ])
        ways = frame([
            {'id': 'a', 'geometry': LineString([(10, 1), (90, 1)])},     # on entry 1
            {'id': 'b', 'geometry': LineString([(10, 12), (90, 12)])},   # other side of the street: not covered
            {'id': 'c', 'geometry': LineString([(60, 100), (160, 100)])},  # 40 % on entry 2: not covered
            {'id': 'd', 'geometry': LineString([(20, 99), (80, 99)])},   # on entry 2
            {'id': 'e', 'geometry': LineString([(0, 500), (100, 500)])},  # far away
        ], ).set_index(pd.Index([10, 11, 12, 13, 14]))
        result = pruefliste.match_ways(ways, entries)
        self.assertEqual(result.index.tolist(), [10, 11, 12, 13, 14])
        self.assertEqual(result['pruefliste_status'].tolist(),
                         ['Erledigt / Obsolet', None, None, 'Zu befahren', None])
        self.assertAlmostEqual(result.loc[12, 'anteil_pruefliste'], 0.45, delta=0.01)
        self.assertEqual(result.loc[14, 'anteil_pruefliste'], 0)

    def test_status_of_longest_overlap(self):
        entries = frame([
            {'entry_id': 1, 'status': 'OPEN', 'source': 'UPLOAD', 'geometry': LineString([(0, 0), (30, 0)])},
            {'entry_id': 2, 'status': 'OK', 'source': 'UPLOAD', 'geometry': LineString([(30, 0), (100, 0)])},
        ])
        ways = frame([{'id': 'a', 'geometry': LineString([(0, 0), (100, 0)])}])
        self.assertEqual(pruefliste.match_ways(ways, entries)['pruefliste_status'].tolist(), ['Erledigt / Obsolet'])

    def test_empty_inputs(self):
        ways = frame([{'id': 'a', 'geometry': LineString([(0, 0), (100, 0)])}])
        empty = frame({'entry_id': [], 'status': [], 'source': [], 'geometry': []})
        self.assertIsNone(pruefliste.match_ways(ways, empty)['pruefliste_status'].iloc[0])


class NachtragGrundTest(unittest.TestCase):
    def test_from_quelle_then_history_then_default(self):
        network = frame([
            {'element_nr': '1_2.01', 'quelle': 'neu_gezeichnet', 'geometry': LineString([(0, 0), (100, 0)])},
            {'element_nr': '3_4.01', 'quelle': 'radnetz', 'geometry': LineString([(0, 200), (100, 200)])},
            {'element_nr': '5_6.01', 'quelle': 'radnetz', 'geometry': LineString([(0, 400), (100, 400)])},
        ])
        with tempfile.TemporaryDirectory() as tmp:
            history = Path(tmp) / 'kanten.csv'
            history.write_text('element_nr,im_netz_bis,aenderung,aenderung_seit\n'
                               '1_2.01,,neu,2026-12-08\n3_4.01,,neu,2026-12-08\n5_6.01,,neu,2026-09-29\n')
            original = build.netz_aenderung.KANTEN_CSV
            build.netz_aenderung.KANTEN_CSV = history
            original_stand = build.netz_aenderung.standard_stand
            build.netz_aenderung.standard_stand = lambda: '2026-12-08'
            try:
                lines = frame([{'geometry': LineString([(0, 5), (100, 5)])},
                               {'geometry': LineString([(0, 205), (100, 205)])},
                               {'geometry': LineString([(0, 395), (100, 395)])}])
                grund = build.nachtrag_grund(lines, network)
            finally:
                build.netz_aenderung.KANTEN_CSV = original
                build.netz_aenderung.standard_stand = original_stand
        self.assertEqual(grund.tolist(), ['Radroute, neu gezeichnet', 'Neu im Radverkehrsnetz', 'bestehendes Netz'])



class MatchConverted(unittest.TestCase):
    """A centerline track drawn as its own way, beside the line of an entry (street 100, right side at y=4)."""

    def setUp(self):
        self.entries = frame({'entry_id': [5990], 'status': ['OK'], 'source': ['UPLOAD'], 'osm_ids': ['100;101'],
                              'geometry': [LineString([(0, 4), (200, 4)])]})

    def derived(self, *offsets):
        """Derived ways of the current export, already moved to their street side."""
        return frame({'id': [f'way/100/cycleway/{n}' for n in range(len(offsets))],
                      'geometry': [LineString([(0, y), (200, y)]) for y in offsets]})

    def ways(self, category, offset=12, way_id='way/900'):
        return frame({'id': [way_id], 'category': [category], 'geometry': [LineString([(0, offset), (200, offset)])]})

    def match(self, ways, derived=None):
        return pruefliste.match_converted(ways, self.derived() if derived is None else derived, self.entries).iloc[0]

    def test_side_path_beside_entry_is_ignored_with_reason(self):
        reason = self.match(self.ways('footAndCyclewaySegregated_adjoining'))
        self.assertIn('Eintrag 5990 (Erledigt / Obsolet)', reason)

    def test_other_side_still_derived_is_ignored(self):
        self.assertIsNotNone(self.match(self.ways('cycleway_adjoining'), self.derived(-4)))

    def test_derived_way_on_same_side_is_not_converted(self):
        self.assertIsNone(self.match(self.ways('cycleway_adjoining'), self.derived(4)))

    def test_way_without_side_path_category_stays(self):
        self.assertIsNone(self.match(self.ways('bicycleRoad')))
        self.assertIsNone(self.match(self.ways(None)))

    def test_far_away_stays(self):
        self.assertIsNone(self.match(self.ways('cycleway_adjoining', offset=40)))

    def test_other_street_side_stays(self):
        self.assertIsNone(self.match(self.ways('cycleway_adjoining', offset=-8)))

    def test_derived_candidate_is_not_matched(self):
        self.assertIsNone(self.match(self.ways('cycleway_adjoining', way_id='way/101/cycleway/right')))

    def test_entry_without_streets_is_skipped(self):
        self.entries['osm_ids'] = [None]
        self.assertIsNone(self.match(self.ways('cycleway_adjoining')))


class BusLaneTest(unittest.TestCase):
    """The bus lane rule on the columns load_ways() delivers."""

    def beside(self, **signs):
        base = dict.fromkeys(build.WAY_COLUMNS) | {'osm_id': 1, 'geometry': LineString([(0, 0), (100, 0)])}
        rows = [base | {'id': 'way/1/cycleway/right', 'category': 'sharedBusLaneBusWithBike'},
                base | {'id': 'way/1/sidepath/right', 'category': 'cycleway_adjoining'} | signs]
        return build.find_ways_beside_bus_lane(frame(rows)[build.WAY_COLUMNS]).tolist()

    def test_cycleway_without_a_sign_loses(self):
        self.assertEqual(self.beside(), [False, True])
        self.assertEqual(self.beside(traffic_sign='none'), [False, True])

    def test_signed_cycleway_stays(self):
        for signs in ({'traffic_sign': 'DE:241-31'}, {'traffic_sign_forward': 'DE:240'},
                      {'traffic_sign_backward': 'DE:237'}):
            self.assertEqual(self.beside(**signs), [False, False], signs)


if __name__ == '__main__':
    unittest.main()
