"""OSM objects that say something about a junction, read from a PBF extract (needs `osmium`), in EPSG:25833."""

import geopandas as gpd
import osmium
import pandas as pd
import shapely

CRS = "EPSG:25833"
KEYS = {"highway", "crossing", "cycleway"}
STREETS = {"trunk", "trunk_link", "motorway_link", "primary", "primary_link", "secondary", "secondary_link",
           "tertiary", "tertiary_link", "residential", "unclassified", "living_street", "pedestrian"}
MAIN_STREETS = {"trunk", "primary", "secondary", "tertiary", "primary_link", "secondary_link"}


def is_signal(tags):
    return (tags.get("highway") == "traffic_signals" or tags.get("crossing") == "traffic_signals"
            or tags.get("crossing:signals") == "yes")


def is_bike_crossing(tags):
    if tags.get("highway") == "cycleway":
        return tags.get("cycleway") == "crossing"
    return (tags.get("highway") in ("path", "footway") and tags.get("bicycle") in ("yes", "designated")
            and "crossing" in (tags.get("path"), tags.get("footway")))


def is_middle_lane(tags):
    """A cycle lane between two car lanes, e.g. `cycleway:lanes=none|lane|none`."""
    return any(("|lane|" in value and key.startswith("cycleway") and "lanes" in key)
               or ("|designated|" in value and key.startswith("bicycle:lanes")) for key, value in tags.items())


def is_marked(tags):
    """Is the crossing marked? None when OSM does not say."""
    markings = tags.get("crossing:markings")
    if markings:
        return markings != "no"
    return {"unmarked": False, "marked": True}.get(tags.get("crossing"))


def is_red(tags):
    colour = tags.get("cycleway:surface:colour") or tags.get("surface:colour")
    return None if colour is None else "red" in colour


def read_osm(pbf):
    """{'signals', 'advanced_stops' (points), 'streets', 'middle_lanes', 'bike_crossings' (lines)}."""
    factory, rows = osmium.geom.WKBFactory(), []
    for obj in osmium.FileProcessor(str(pbf)).with_locations().with_filter(osmium.filter.KeyFilter(*KEYS)):
        if obj.is_relation():
            continue
        try:
            wkb = factory.create_point(obj) if obj.is_node() else factory.create_linestring(obj)
        except (RuntimeError, osmium.InvalidLocationError):  # way with one node or cut at the border
            continue
        rows.append((obj.is_node(), obj.id, dict(obj.tags), wkb))
    table = pd.DataFrame(rows, columns=["point", "osm_id", "tags", "wkb"])
    osm = gpd.GeoDataFrame(table.drop(columns="wkb"), geometry=shapely.from_wkb(table["wkb"]), crs=4326).to_crs(CRS)
    points, ways = osm[osm["point"]], osm[~osm["point"]]
    streets = ways[ways["tags"].map(lambda t: t.get("highway") in STREETS)]
    crossings = ways[ways["tags"].map(is_bike_crossing) & (ways.length < 60)]
    crossings = crossings[crossings.index.isin(
        gpd.sjoin(crossings[["geometry"]], streets[["geometry"]], predicate="intersects").index)]
    crossings = crossings.assign(marked=crossings["tags"].map(is_marked), red=crossings["tags"].map(is_red))
    # Red surface with crossing:markings=no contradicts itself in practice: treat the marking as unknown
    crossings.loc[crossings["marked"].eq(False) & crossings["red"].eq(True), "marked"] = None
    return {
        "signals": points[points["tags"].map(is_signal)],
        "advanced_stops": points[points["tags"].map(lambda t: t.get("cycleway") == "asl")],
        "streets": streets,
        "middle_lanes": ways[ways["tags"].map(is_middle_lane)],
        "bike_crossings": crossings,
    }


def within(features, nodes, radius):
    """One row per (feature, node) closer than `radius` metres, with the column `id` of the node."""
    circles = gpd.GeoDataFrame(nodes[["id"]], geometry=nodes.buffer(radius), crs=nodes.crs)
    return gpd.sjoin(features, circles, predicate="intersects")
