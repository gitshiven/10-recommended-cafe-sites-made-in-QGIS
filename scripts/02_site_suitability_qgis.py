"""
Step 2 - Site-suitability analysis in QGIS (PyQGIS + Processing)
================================================================
Multi-criteria decision analysis (MCDA) on a grid of H3 hexagons (~0.74 km2 each).
Every hexagon is scored on four criteria measured inside a 1 km walking catchment
around its centre:

  demand      people living within 1 km                         (GHSL 100 m population)
  market_gap  people per existing café within 1 km              (higher = underserved)
  footfall    offices + 3 x colleges + 5 x malls within 1 km    (daytime crowd)
  transit     closeness to a Namma Metro station + bus-stop density

Each criterion is rescaled 0-1, weighted (config.json) and summed to a 0-100 score.
The top-scoring hexagons are then picked greedily with a minimum spacing between
sites, so the chain does not cannibalise its own outlets.

QGIS Processing algorithms used (same tools as Processing Toolbox in the desktop app):
  gdal:cliprasterbyextent, native:reprojectlayer, native:zonalstatisticsfb,
  native:centroids, native:buffer, native:countpointsinpolygon, native:joinbynearest,
  native:extractbyattribute, native:joinattributestable, native:fieldcalculator,
  native:retainfields

Output: data/processed/bengaluru_site_selection.gpkg
"""
import csv
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from qgis_env import start_qgis, stop_qgis  # noqa: E402

start_qgis()

import processing  # noqa: E402
from qgis.core import (  # noqa: E402
    QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCoordinateTransformContext,
    QgsFeature, QgsField, QgsProject, QgsRasterLayer, QgsVectorFileWriter, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QMetaType  # noqa: E402

CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
A = CFG["analysis"]
W = CFG["weights"]
IN_GPKG = ROOT / "data" / "processed" / "bengaluru_inputs.gpkg"
OUT_GPKG = ROOT / "data" / "processed" / "bengaluru_site_selection.gpkg"
GHSL_TIF = ROOT / "data" / "processed" / "population_ghsl_raw_100m.tif"
FACTOR_TIF = ROOT / "data" / "processed" / "ward_correction_factor_100m.tif"
POP_TIF = ROOT / "data" / "processed" / "population_2025_dasymetric_100m.tif"
CRS = QgsCoordinateReferenceSystem(CFG["project"]["analysis_crs"])


def log(msg):
    print(f"[02_analysis] {msg}", flush=True)


def load(layer_name):
    lyr = QgsVectorLayer(f"{IN_GPKG}|layername={layer_name}", layer_name, "ogr")
    if not lyr.isValid():
        sys.exit(f"Could not open layer {layer_name} in {IN_GPKG}")
    return lyr


def run(alg, params):
    params.setdefault("OUTPUT", "TEMPORARY_OUTPUT")
    return processing.run(alg, params)["OUTPUT"]


def calc(layer, name, expression, ftype=0, length=12, precision=4):
    """Field calculator (native:fieldcalculator). ftype 0=decimal, 1=integer, 2=text."""
    return run("native:fieldcalculator", {
        "INPUT": layer, "FIELD_NAME": name, "FIELD_TYPE": ftype,
        "FIELD_LENGTH": length, "FIELD_PRECISION": precision, "FORMULA": expression,
    })


def minmax(expr):
    """QGIS expression that rescales `expr` to 0-1 using layer-wide aggregates."""
    return (f"({expr} - minimum({expr})) / "
            f"nullif(maximum({expr}) - minimum({expr}), 0)")


def save(layer, name, first=False):
    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName = "GPKG"
    opts.layerName = name
    opts.actionOnExistingFile = (QgsVectorFileWriter.CreateOrOverwriteFile if first
                                 else QgsVectorFileWriter.CreateOrOverwriteLayer)
    err, msg, *_ = QgsVectorFileWriter.writeAsVectorFormatV3(
        layer, str(OUT_GPKG), QgsProject.instance().transformContext(), opts)
    if err != QgsVectorFileWriter.NoError:
        sys.exit(f"Writing {name} failed: {msg}")


def join_fields(target, source, fields, key="h3"):
    """Attribute join on an id field (native:joinattributestable)."""
    return run("native:joinattributestable", {
        "INPUT": target, "FIELD": key, "INPUT_2": source, "FIELD_2": key,
        "FIELDS_TO_COPY": fields, "METHOD": 1, "DISCARD_NONMATCHING": False, "PREFIX": "",
    })


def zonal_sum(polygons, raster, prefix, key="h3"):
    """Sum raster cells inside each polygon. Polygons are reprojected to the raster's
    equal-area Mollweide CRS first, so the count is not distorted."""
    in_raster_crs = run("native:reprojectlayer", {"INPUT": polygons, "TARGET_CRS": raster.crs()})
    stats = run("native:zonalstatisticsfb", {"INPUT": in_raster_crs, "INPUT_RASTER": raster,
                                             "RASTER_BAND": 1, "COLUMN_PREFIX": prefix,
                                             "STATISTICS": [1]})  # 1 = sum
    return join_fields(polygons, stats, [f"{prefix}sum"], key)


def main():
    hexes = load("h3_grid")
    city = load("city_boundary")

    # 0. Population surface (dasymetric correction of GHSL with Census ward totals) ----
    #    GHSL's 100 m grid puts ~86,000 people/km2 in Malleswaram but only ~1,700 in
    #    Koramangala: its census inputs are misallocated between parts of the city.
    #    Fix: keep GHSL's fine-scale *pattern* inside each ward, but set every ward's
    #    total from the Census: 2011 count + 1.4 x its 2001-2011 change (linear trend to
    #    2025, floored at 80% of 2011), then scaled so the city adds up to GHSL's 2025
    #    total. Wards that were booming keep growing; the stagnant old core does not.
    raw_tif = next((ROOT / "data" / "raw").glob("GHS_POP_*.tif"))
    raw = QgsRasterLayer(str(raw_tif), "ghsl_raw")
    ext = QgsCoordinateTransform(city.crs(), raw.crs(), QgsProject.instance()) \
        .transformBoundingBox(city.extent()).buffered(3000)
    projwin = f"{ext.xMinimum()},{ext.xMaximum()},{ext.yMinimum()},{ext.yMaximum()} [{raw.crs().authid()}]"
    processing.run("gdal:cliprasterbyextent", {"INPUT": raw, "PROJWIN": projwin,
                                                "OPTIONS": "COMPRESS=DEFLATE", "DATA_TYPE": 6,
                                                "OUTPUT": str(GHSL_TIF)})
    ghsl = QgsRasterLayer(str(GHSL_TIF), "ghsl_clip")

    wards = zonal_sum(load("wards"), ghsl, "ghsl_", key="ward_no")
    years = (2025 - 2011) / 10
    wards = calc(wards, "pop_trend",
                 f'max("pop_2011" + {years} * ("pop_2011" - "pop_2001"), 0.8 * "pop_2011")', precision=0)
    wards = calc(wards, "pop_2025_est",
                 'round("pop_trend" / sum("pop_trend") * sum("ghsl_sum"))', ftype=1, precision=0)
    wards = calc(wards, "factor", '"pop_2025_est" / nullif("ghsl_sum", 0)', precision=6)
    wards = calc(wards, "density_2025", 'round("pop_2025_est" / "area_km2")', ftype=1, precision=0)
    total_2025 = sum(f["pop_2025_est"] for f in wards.getFeatures())
    trend_total = sum(f["pop_trend"] for f in wards.getFeatures())
    log(f"Ward trend projection {trend_total:,.0f} vs GHSL 2025 control total {total_2025:,} "
        f"({total_2025 / trend_total - 1:+.1%})")

    g = ghsl.extent()
    processing.run("gdal:rasterize", {
        "INPUT": run("native:reprojectlayer", {"INPUT": wards, "TARGET_CRS": ghsl.crs()}),
        "FIELD": "factor", "UNITS": 1, "WIDTH": ghsl.rasterUnitsPerPixelX(),
        "HEIGHT": ghsl.rasterUnitsPerPixelY(),
        "EXTENT": f"{g.xMinimum()},{g.xMaximum()},{g.yMinimum()},{g.yMaximum()} [{ghsl.crs().authid()}]",
        "INIT": 0, "DATA_TYPE": 5, "OUTPUT": str(FACTOR_TIF),
    })
    processing.run("gdal:rastercalculator", {
        "INPUT_A": str(GHSL_TIF), "BAND_A": 1, "INPUT_B": str(FACTOR_TIF), "BAND_B": 1,
        "FORMULA": "maximum(A, 0) * B", "RTYPE": 5, "NO_DATA": -1,
        "OPTIONS": "COMPRESS=DEFLATE", "OUTPUT": str(POP_TIF),
    })
    pop = QgsRasterLayer(str(POP_TIF), "population_2025")

    hexes = zonal_sum(hexes, ghsl, "ghsl_")
    hexes = zonal_sum(hexes, pop, "pop_")
    hexes = calc(hexes, "pop_ghsl_raw", 'round(coalesce("ghsl_sum", 0))', ftype=1, precision=0)
    hexes = calc(hexes, "population", 'round(coalesce("pop_sum", 0))', ftype=1, precision=0)
    hexes = calc(hexes, "density_km2", 'round("population" / "area_km2")', ftype=1, precision=0)
    log(f"population on grid: {sum(f['population'] for f in hexes.getFeatures()):,}")

    poi = {n: load(n) for n in ["cafes", "offices", "education", "malls", "bus_stops"]}
    metro = load("metro_stations")
    localities = load("localities")
    log(f"{hexes.featureCount()} hexagons, {poi['cafes'].featureCount()} cafés")

    # 1. Hexagon centres and 1 km catchments ------------------------------------
    centres = run("native:centroids", {"INPUT": hexes, "ALL_PARTS": False})
    catch = run("native:buffer", {"INPUT": centres, "DISTANCE": A["catchment_radius_m"],
                                  "SEGMENTS": 24, "DISSOLVE": False})

    # 2. Count competitors and footfall generators inside each catchment ---------
    for name, lyr in poi.items():
        catch = run("native:countpointsinpolygon",
                    {"POLYGONS": catch, "POINTS": lyr, "FIELD": f"n_{name}"})
        log(f"counted {name}")

    # 3. Population living inside each 1 km catchment (zonal statistics on the raster)
    catch = zonal_sum(catch, pop, "catch_")

    # 4. Distance to the nearest metro station and nearest named locality -------
    near_metro = run("native:joinbynearest", {
        "INPUT": centres, "INPUT_2": metro, "FIELDS_TO_COPY": ["name"],
        "DISCARD_NONMATCHING": False, "PREFIX": "metro_", "NEIGHBORS": 1,
    })
    near_metro = calc(near_metro, "metro_dist_m", '"distance"', ftype=1, precision=0)
    near_place = run("native:joinbynearest", {
        "INPUT": centres, "INPUT_2": localities, "FIELDS_TO_COPY": ["name"],
        "DISCARD_NONMATCHING": False, "PREFIX": "locality_", "NEIGHBORS": 1,
    })
    # Well-known area names (OSM place=suburb, e.g. Koramangala, Indiranagar) for labels
    suburbs = run("native:extractbyattribute", {"INPUT": localities, "FIELD": "subtype",
                                                "OPERATOR": 0, "VALUE": "suburb"})
    near_place = run("native:joinbynearest", {
        "INPUT": near_place, "INPUT_2": suburbs, "FIELDS_TO_COPY": ["name"],
        "DISCARD_NONMATCHING": False, "PREFIX": "area_", "NEIGHBORS": 1,
    })

    # 5. Bring everything back onto the hexagon polygons -------------------------
    count_fields = [f"n_{n}" for n in poi] + ["catch_sum"]
    grid = run("native:joinattributestable", {
        "INPUT": hexes, "FIELD": "h3", "INPUT_2": catch, "FIELD_2": "h3",
        "FIELDS_TO_COPY": count_fields, "METHOD": 1, "DISCARD_NONMATCHING": False, "PREFIX": "",
    })
    grid = run("native:joinattributestable", {
        "INPUT": grid, "FIELD": "h3", "INPUT_2": near_metro, "FIELD_2": "h3",
        "FIELDS_TO_COPY": ["metro_name", "metro_dist_m"], "METHOD": 1,
        "DISCARD_NONMATCHING": False, "PREFIX": "",
    })
    grid = run("native:joinattributestable", {
        "INPUT": grid, "FIELD": "h3", "INPUT_2": near_place, "FIELD_2": "h3",
        "FIELDS_TO_COPY": ["locality_name", "area_name"], "METHOD": 1,
        "DISCARD_NONMATCHING": False, "PREFIX": "",
    })

    # 6. Indicators (Field Calculator) -------------------------------------------
    fw = A["footfall_weights"]
    cap = A["metro_distance_cap_m"]
    grid = calc(grid, "catch_pop", 'round(coalesce("catch_sum", 0))', ftype=1, precision=0)
    grid = calc(grid, "footfall_raw",
                f'{fw["offices"]}*"n_offices" + {fw["education"]}*"n_education" + {fw["malls"]}*"n_malls"')
    grid = calc(grid, "people_per_cafe", '"catch_pop" / ("n_cafes" + 1)', precision=1)
    grid = calc(grid, "metro_access", f'max(0, 1 - "metro_dist_m" / {cap})')
    grid = calc(grid, "eligible", f'if("catch_pop" >= {A["min_catchment_population"]}, 1, 0)', ftype=1)

    # 7. Rescale each criterion to 0-1 (log for long-tailed counts) --------------
    grid = calc(grid, "s_demand", minmax('"catch_pop"'))
    grid = calc(grid, "s_market_gap", minmax('ln(1 + "people_per_cafe")'))
    grid = calc(grid, "s_footfall", minmax('ln(1 + "footfall_raw")'))
    grid = calc(grid, "s_bus", minmax('ln(1 + "n_bus_stops")'))
    grid = calc(grid, "s_transit", '0.7 * "metro_access" + 0.3 * "s_bus"')

    # 8. Weighted overlay -> 0-100 suitability score -----------------------------
    grid = calc(grid, "score",
                f'round(100 * ({W["demand"]}*"s_demand" + {W["market_gap"]}*"s_market_gap" + '
                f'{W["footfall"]}*"s_footfall" + {W["transit"]}*"s_transit"), 1)', precision=1)
    grid = calc(grid, "score_class",
                "CASE WHEN \"eligible\" = 0 THEN 'Below demand threshold' "
                "WHEN \"score\" >= 70 THEN 'Top tier (70+)' WHEN \"score\" >= 60 THEN 'Strong (60-70)' "
                "WHEN \"score\" >= 50 THEN 'Average (50-60)' ELSE 'Weak (<50)' END", ftype=2, length=30)

    # keep a tidy attribute table
    keep = ["h3", "area_km2", "pop_ghsl_raw", "population", "density_km2", "catch_pop", "n_cafes", "n_offices", "n_education",
            "n_malls", "n_bus_stops", "footfall_raw", "people_per_cafe", "metro_name", "metro_dist_m",
            "locality_name", "area_name", "eligible", "s_demand", "s_market_gap", "s_footfall", "s_transit",
            "score", "score_class"]
    grid = run("native:retainfields", {"INPUT": grid, "FIELDS": keep})

    # 9. Rank and pick the top sites with a minimum spacing ----------------------
    feats = sorted((f for f in grid.getFeatures() if f["eligible"] == 1),
                   key=lambda f: f["score"], reverse=True)
    rank_of = {f["h3"]: i + 1 for i, f in enumerate(feats)}
    grid = calc(grid, "rank", "0", ftype=1)  # placeholder field, filled below
    grid.startEditing()
    idx = grid.fields().indexOf("rank")
    for f in grid.getFeatures():
        grid.changeAttributeValue(f.id(), idx, rank_of.get(f["h3"]))
    grid.commitChanges()

    picked = []
    for f in feats:
        pt = f.geometry().centroid()
        if all(pt.distance(p.geometry().centroid()) >= A["min_site_spacing_m"] for p in picked):
            picked.append(f)
        if len(picked) == A["top_n_sites"]:
            break

    sites = QgsVectorLayer(f"Point?crs={CRS.authid()}", "recommended_sites", "memory")
    pr = sites.dataProvider()
    site_fields = [("site_rank", QMetaType.Type.Int), ("label", QMetaType.Type.QString),
                   ("area", QMetaType.Type.QString), ("locality", QMetaType.Type.QString),
                   ("score", QMetaType.Type.Double), ("city_rank", QMetaType.Type.Int),
                   ("catch_pop", QMetaType.Type.Int), ("n_cafes", QMetaType.Type.Int),
                   ("people_per_cafe", QMetaType.Type.Double), ("n_offices", QMetaType.Type.Int),
                   ("n_education", QMetaType.Type.Int), ("n_malls", QMetaType.Type.Int),
                   ("metro_name", QMetaType.Type.QString), ("metro_dist_m", QMetaType.Type.Int),
                   ("h3", QMetaType.Type.QString), ("lat", QMetaType.Type.Double),
                   ("lon", QMetaType.Type.Double)]
    pr.addAttributes([QgsField(n, t) for n, t in site_fields])
    sites.updateFields()
    to_wgs = QgsCoordinateTransform(CRS, QgsCoordinateReferenceSystem("EPSG:4326"),
                                    QgsProject.instance())
    rows = []
    for i, f in enumerate(picked, start=1):
        pt = f.geometry().centroid()
        ll = to_wgs.transform(pt.asPoint())
        area, loc = f["area_name"] or "", f["locality_name"] or ""
        label = area if (not loc or loc == area) else f"{loc}, {area}"
        row = {"site_rank": i, "label": label, "area": area, "locality": loc, "score": f["score"],
               "city_rank": rank_of[f["h3"]], "catch_pop": int(f["catch_pop"]), "n_cafes": int(f["n_cafes"]),
               "people_per_cafe": f["people_per_cafe"], "n_offices": int(f["n_offices"]),
               "n_education": int(f["n_education"]), "n_malls": int(f["n_malls"]),
               "metro_name": f["metro_name"], "metro_dist_m": f["metro_dist_m"], "h3": f["h3"],
               "lat": round(ll.y(), 6), "lon": round(ll.x(), 6),
               "street_view_url": "https://www.google.com/maps/@?api=1&map_action=pano&viewpoint="
                                  f"{ll.y():.6f},{ll.x():.6f}"}
        feat = QgsFeature(sites.fields())
        feat.setGeometry(pt)
        feat.setAttributes([row[n] for n, _ in site_fields])
        pr.addFeature(feat)
        rows.append(row)
    sites.updateExtents()
    catchments = run("native:buffer", {"INPUT": sites, "DISTANCE": A["catchment_radius_m"],
                                       "SEGMENTS": 36, "DISSOLVE": False})

    # 10. Write one analysis-ready GeoPackage -------------------------------------
    save(grid, "hex_suitability", first=True)
    save(sites, "recommended_sites")
    save(catchments, "site_catchments")
    save(wards, "wards_population")
    for name in ["city_boundary", "cafes", "metro_stations", "offices", "education", "malls",
                 "bus_stops", "localities"]:
        save(load(name), name)

    out_csv = ROOT / "outputs" / "tables" / "recommended_sites.csv"
    with open(out_csv, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    log(f"{len(feats)} eligible hexagons scored; top {len(rows)} sites:")
    for r in rows:
        log(f"  #{r['site_rank']:>2} {r['label']:<38} score {r['score']:>5}  "
            f"pop {r['catch_pop']:>7,}  cafés {r['n_cafes']:>3}  metro {r['metro_dist_m']:>5} m")
    log(f"Done -> {OUT_GPKG.relative_to(ROOT)}")


if __name__ == "__main__":
    try:
        main()
    finally:
        stop_qgis()
