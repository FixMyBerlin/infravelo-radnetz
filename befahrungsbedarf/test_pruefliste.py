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

    def test_newest_list_skips_old_way_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ('pruefliste_2026-10-01.geojson', 'pruefliste_2026-12-09.geojson',
                         'pruefliste_wege_2026-12-31.geojson'):
                (Path(tmp) / name).write_text('{}')
            self.assertEqual(pruefliste.newest_list(Path(tmp)).name, 'pruefliste_2026-12-09.geojson')
            self.assertIsNone(pruefliste.newest_list(Path(tmp) / 'missing'))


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
    """A centerline track drawn as its own way, beside the derived line of an earlier upload."""

    def setUp(self):
        crs = build.CRS
        self.entries = gpd.GeoDataFrame({'entry_id': [5990], 'status': ['OK'], 'source': ['UPLOAD'],
                                         'osm_ids': ['100;101']},
                                        geometry=[LineString([(0, 4), (200, 4)])], crs=crs)
        self.upload_ways = gpd.GeoDataFrame(
            {'id': ['way/100/cycleway/right', 'way/100'], 'osm_id': [100, 100],
             'category': ['cycleway_adjoining', None], 'offset': [-4, None]},
            geometry=[LineString([(0, 4), (200, 4)]), LineString([(0, 0), (200, 0)])], crs=crs)

    def ways(self, category, offset=12, way_id='way/900'):
        return gpd.GeoDataFrame({'id': [way_id], 'category': [category]},
                                geometry=[LineString([(0, offset), (200, offset)])], crs=build.CRS)

    def test_same_class_is_ignored_with_reason(self):
        reason = pruefliste.match_converted(self.ways('footAndCyclewaySegregated_adjoining'),
                                            self.upload_ways, self.entries, set()).iloc[0]
        self.assertIn('way/100/cycleway/right', reason)
        self.assertIn('5990 (Erledigt / Obsolet)', reason)

    def test_other_class_stays_candidate(self):
        self.assertIsNone(pruefliste.match_converted(self.ways('footwayBicycleYes_adjoining'),
                                                     self.upload_ways, self.entries, set()).iloc[0])

    def test_way_without_bike_category_stays_candidate(self):
        self.assertIsNone(pruefliste.match_converted(self.ways(None), self.upload_ways, self.entries, set()).iloc[0])

    def test_far_away_stays_candidate(self):
        self.assertIsNone(pruefliste.match_converted(self.ways('cycleway_adjoining', offset=40),
                                                     self.upload_ways, self.entries, set()).iloc[0])

    def test_other_street_side_stays_candidate(self):
        self.assertIsNone(pruefliste.match_converted(self.ways('cycleway_adjoining', offset=-8),
                                                     self.upload_ways, self.entries, set()).iloc[0])

    def test_derived_way_still_in_export_is_not_converted(self):
        self.assertIsNone(pruefliste.match_converted(self.ways('cycleway_adjoining'), self.upload_ways, self.entries,
                                                     {'way/100/cycleway/right'}).iloc[0])

    def test_derived_candidate_is_not_matched(self):
        ways = self.ways('cycleway_adjoining', way_id='way/101/cycleway/right')
        self.assertIsNone(pruefliste.match_converted(ways, self.upload_ways, self.entries, set()).iloc[0])


if __name__ == '__main__':
    unittest.main()
