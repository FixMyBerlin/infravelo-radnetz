"""Tests for mapillary_coverage.py and the tile maths: .venv/bin/python -m unittest mapillary-abdeckung/test_mapillary_coverage.py"""
import sys
import unittest
from pathlib import Path

import geopandas as gpd
import pandas as pd
import shapely

sys.path.insert(0, str(Path(__file__).resolve().parent))
import download_sequences as ds  # noqa: E402
import mapillary_coverage as cv  # noqa: E402


class TileMath(unittest.TestCase):
    def test_tile_contains_berlin_center(self):
        tiles = ds.tiles_for(shapely.Point(13.4, 52.52).buffer(1e-6), ds.ZOOM)
        self.assertEqual(len(tiles), 1)
        west, south, east, north = ds.tile_bounds(*tiles[0], ds.ZOOM)
        self.assertTrue(west <= 13.4 <= east and south <= 52.52 <= north)


class Coverage(unittest.TestCase):
    def setUp(self):
        self.ways = gpd.GeoDataFrame({'osm_id': [1, 2, 3]}, geometry=[
            shapely.LineString([(0, 0), (100, 0)]),        # fully along the pano sequence
            shapely.LineString([(0, 50), (100, 50)]),      # 70 m along a regular sequence
            shapely.LineString([(0, 500), (100, 500)]),    # no photos
        ], crs=cv.CRS)

    def sequences(self, pano_date, regular_date):
        return gpd.GeoDataFrame({
            'captured_at': pd.to_datetime([pano_date, regular_date], utc=True),
            'is_pano': [True, False],
        }, geometry=[shapely.LineString([(0, 2), (100, 2)]), shapely.LineString([(0, 52), (70, 52)])],
            crs=cv.CRS).to_crs('EPSG:4326')

    def test_threshold_and_variants(self):
        result = cv.coverage(self.ways, self.sequences('2025-05-01', '2025-05-01'), '2024-01-01')
        self.assertEqual(result['mapillary_coverage'].tolist(), ['pano', 'regular', None])

    def test_photos_before_cutoff_do_not_count(self):
        result = cv.coverage(self.ways, self.sequences('2023-12-31', '2024-01-02'), '2024-01-01')
        self.assertEqual(result['mapillary_coverage'].tolist(), [None, 'regular', None])

    def test_below_sixty_percent_is_not_covered(self):
        seq = self.sequences('2025-05-01', '2025-05-01')
        # 40 m sequence plus 10 m buffer at the start: 50 of 100 m
        seq.loc[1, 'geometry'] = gpd.GeoSeries([shapely.LineString([(0, 52), (40, 52)])], crs=cv.CRS).to_crs(
            'EPSG:4326').iloc[0]
        result = cv.coverage(self.ways, seq, '2024-01-01')
        self.assertIsNone(result['mapillary_coverage'].iloc[1])


if __name__ == '__main__':
    unittest.main()
