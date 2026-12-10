"""Tests for build_coverage.py: .venv/bin/python -m unittest mapillary-abdeckung/test_build_coverage.py"""
import sys
import unittest
from pathlib import Path

import geopandas as gpd
import pandas as pd
import shapely

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_coverage as bc  # noqa: E402


class TileMath(unittest.TestCase):
    def test_tile_contains_berlin_center(self):
        tiles = bc.tiles_for(shapely.Point(13.4, 52.52).buffer(1e-6), bc.ZOOM)
        self.assertEqual(len(tiles), 1)
        west, south, east, north = bc.tile_bounds(*tiles[0], bc.ZOOM)
        self.assertTrue(west <= 13.4 <= east and south <= 52.52 <= north)


class Coverage(unittest.TestCase):
    def setUp(self):
        self.ways = gpd.GeoDataFrame({'osm_id': [1, 2, 3]}, geometry=[
            shapely.LineString([(0, 0), (100, 0)]),        # fully along the pano sequence
            shapely.LineString([(0, 50), (100, 50)]),      # 70 m along a regular sequence
            shapely.LineString([(0, 500), (100, 500)]),    # no photos
        ], crs=bc.CRS)

    def sequences(self, pano_date, regular_date):
        return gpd.GeoDataFrame({
            'captured_at': pd.to_datetime([pano_date, regular_date], utc=True),
            'is_pano': [True, False],
        }, geometry=[shapely.LineString([(0, 2), (100, 2)]), shapely.LineString([(0, 52), (70, 52)])],
            crs=bc.CRS).to_crs('EPSG:4326')

    def test_threshold_and_variants(self):
        result = bc.coverage(self.ways, self.sequences('2025-05-01', '2025-05-01'),
                             pd.Timestamp('2024-01-01', tz='Europe/Berlin')).set_index('osm_id')
        self.assertEqual(result.loc[1, 'mapillary_coverage'], 'pano')
        self.assertEqual(result.loc[2, 'mapillary_coverage'], 'regular')
        self.assertNotIn(3, result.index)

    def test_photos_before_cutoff_do_not_count(self):
        result = bc.coverage(self.ways, self.sequences('2023-12-31', '2024-01-02'),
                             pd.Timestamp('2024-01-01', tz='Europe/Berlin')).set_index('osm_id')
        self.assertNotIn(1, result.index)
        self.assertIn(2, result.index)

    def test_below_sixty_percent_is_not_covered(self):
        seq = self.sequences('2025-05-01', '2025-05-01')
        seq.loc[1, 'geometry'] = gpd.GeoSeries([shapely.LineString([(0, 52), (50, 52)])], crs=bc.CRS).to_crs(
            'EPSG:4326').iloc[0]
        result = bc.coverage(self.ways, seq, pd.Timestamp('2024-01-01', tz='Europe/Berlin'))
        self.assertNotIn(2, result['osm_id'].tolist())


if __name__ == '__main__':
    unittest.main()
