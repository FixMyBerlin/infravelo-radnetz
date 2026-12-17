#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
aerial_sheet.py
--------------------------------------------------------------------
Contact sheet of nodes on the aerial image 2026 (public WMS of Berlin) to look at a sample of the check list.
Magenta = node, yellow = signal of the Open Data. Needs Pillow.

USAGE: python knotenpunkte/osm_check/aerial_sheet.py <node id> … [--out sheet.png] [--nodes …] [--lsa …]
"""

import argparse
import io
import urllib.parse
import urllib.request
from pathlib import Path

import geopandas as gpd
from compare_attributes import LSA_PATH, OUTPUT_DIR
from PIL import Image, ImageDraw
from rated_nodes import NODE_ID, NODES_PATH

WMS_URL = "https://gdi.berlin.de/services/wms/truedop_2026"
HALF_WIDTH, PIXELS, COLUMNS = 38, 460, 4  # metres, pixels, images per row


def aerial(point):
    bounds = (point.x - HALF_WIDTH, point.y - HALF_WIDTH, point.x + HALF_WIDTH, point.y + HALF_WIDTH)
    query = urllib.parse.urlencode({
        "service": "WMS", "version": "1.3.0", "request": "GetMap", "layers": "truedop_2026", "styles": "",
        "crs": "EPSG:25833", "bbox": ",".join(f"{v:.1f}" for v in bounds), "width": PIXELS, "height": PIXELS,
        "format": "image/png"})
    with urllib.request.urlopen(f"{WMS_URL}?{query}", timeout=60) as response:
        return Image.open(io.BytesIO(response.read())).convert("RGB"), bounds


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("ids", nargs="+")
    parser.add_argument("--nodes", type=Path, default=NODES_PATH)
    parser.add_argument("--lsa", type=Path, default=LSA_PATH)
    parser.add_argument("--out", type=Path, default=OUTPUT_DIR / "aerial_sheet.png")
    args = parser.parse_args()
    nodes, signals = gpd.read_file(args.nodes).set_index(NODE_ID).geometry, gpd.read_file(args.lsa)
    sheet = Image.new("RGB", (PIXELS * COLUMNS, PIXELS * -(-len(args.ids) // COLUMNS)))
    for index, node_id in enumerate(args.ids):
        image, (west, south, east, north) = aerial(nodes[node_id])
        draw, scale = ImageDraw.Draw(image), PIXELS / (2 * HALF_WIDTH)
        for points, colour in ((signals.cx[west:east, south:north].geometry, "yellow"), ([nodes[node_id]], "magenta")):
            for p in points:
                x, y = (p.x - west) * scale, (north - p.y) * scale
                draw.ellipse([x - 6, y - 6, x + 6, y + 6], outline=colour, width=3)
        draw.text((6, 6), node_id, fill="white", stroke_width=2, stroke_fill="black")
        sheet.paste(image, (PIXELS * (index % COLUMNS), PIXELS * (index // COLUMNS)))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(args.out)


if __name__ == "__main__":
    main()
