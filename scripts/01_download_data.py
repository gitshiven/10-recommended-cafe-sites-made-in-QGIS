"""
Step 1 - Data acquisition
=========================
Downloads and prepares every input layer for the Bengaluru café site-selection study.

  * City boundary          - OpenStreetMap relation (Overpass API)
  * Analysis grid          - Uber H3 hexagons, resolution 8 (~0.74 km2 each)
  * Population             - GHSL GHS-POP R2023A, epoch 2025, 100 m grid (EU JRC)
  * Ward population        - BBMP's 198 wards (2009 delimitation) from Datameet, joined to
                             Census 2011 ward populations (Wikipedia ward list). Step 2
                             uses them to correct the GHSL grid (dasymetric mapping).
  * Competitors & drivers  - OpenStreetMap POIs (cafés, offices, colleges, malls,
                             metro stations, bus stops, locality names)

Vectors are reprojected to UTM zone 43N (EPSG:32643) so distances are in metres,
and written to one GeoPackage: data/processed/bengaluru_inputs.gpkg

Run with a normal Python 3 environment:  python scripts/01_download_data.py
"""
from __future__ import annotations

import zipfile
import json
import shutil
import sys
import time
from io import StringIO
from pathlib import Path

import geopandas as gpd
import pandas as pd
import requests
import h3
from shapely.geometry import Point, Polygon, mapping
from shapely.ops import polygonize, unary_union
from shapely.geometry import LineString

ROOT = Path(__file__).resolve().parents[1]
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
RAW = ROOT / "data" / "raw"
OUT_GPKG = ROOT / "data" / "processed" / "bengaluru_inputs.gpkg"
CRS = CFG["project"]["analysis_crs"]
HEADERS = {"User-Agent": CFG["data_sources"]["user_agent"]}
RAW.mkdir(parents=True, exist_ok=True)
OUT_GPKG.parent.mkdir(parents=True, exist_ok=True)


def log(msg: str) -> None:
    print(f"[01_download] {msg}", flush=True)


# --------------------------------------------------------------------------- #
# Overpass helpers
# --------------------------------------------------------------------------- #
def overpass(query: str, cache_name: str) -> dict:
    """Run an Overpass query, caching the raw JSON so reruns are offline and reproducible."""
    cache = RAW / f"osm_{cache_name}.json"
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    for attempt in range(1, 5):
        try:
            r = requests.post(CFG["data_sources"]["overpass_url"], data={"data": query},
                              headers=HEADERS, timeout=300)
            if r.status_code == 200:
                cache.write_text(r.text, encoding="utf-8")
                return r.json()
            log(f"Overpass HTTP {r.status_code} for {cache_name}, retrying ({attempt}/4)")
        except requests.RequestException as exc:
            log(f"Overpass error for {cache_name}: {exc}, retrying ({attempt}/4)")
        time.sleep(15 * attempt)
    sys.exit(f"Overpass query failed: {cache_name}")


def city_boundary() -> gpd.GeoDataFrame:
    rel = CFG["project"]["osm_relation_id"]
    data = overpass(f"[out:json][timeout:180];relation({rel});out geom;", "boundary")
    relation = data["elements"][0]
    lines = [LineString([(p["lon"], p["lat"]) for p in m["geometry"]])
             for m in relation["members"] if m["type"] == "way" and m.get("role") in ("outer", "")]
    polys = list(polygonize(unary_union(lines)))
    geom = unary_union(polys)
    gdf = gpd.GeoDataFrame({"name": [relation["tags"].get("name:en", relation["tags"].get("name"))],
                            "osm_id": [rel]}, geometry=[geom], crs="EPSG:4326")
    return gdf


def poi_layer(name: str, selectors: list[str]) -> gpd.GeoDataFrame:
    area_id = 3_600_000_000 + CFG["project"]["osm_relation_id"]
    body = "".join(f"{s}(area.city);" for s in selectors)
    query = f"[out:json][timeout:240];area({area_id})->.city;({body});out center tags;"
    data = overpass(query, name)
    rows = []
    for el in data["elements"]:
        if el["type"] == "node":
            lon, lat = el["lon"], el["lat"]
        elif "center" in el:
            lon, lat = el["center"]["lon"], el["center"]["lat"]
        else:
            continue
        tags = el.get("tags", {})
        rows.append({
            "osm_id": f"{el['type'][0]}{el['id']}",
            "name": tags.get("name:en") or tags.get("name"),
            "brand": tags.get("brand"),
            "category": name,
            "subtype": tags.get("amenity") or tags.get("office") or tags.get("shop")
                       or tags.get("place") or tags.get("railway") or tags.get("highway")
                       or tags.get("building"),
            "geometry": Point(lon, lat),
        })
    gdf = gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:4326")
    return gdf.drop_duplicates("osm_id")


# --------------------------------------------------------------------------- #
# Analysis grid (H3) and population raster (GHSL)
# --------------------------------------------------------------------------- #
def h3_grid(boundary_wgs: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Every H3 cell whose centre lies inside the city boundary."""
    res = CFG["project"]["h3_resolution"]
    geom = boundary_wgs.geometry.iloc[0]
    cells = set()
    for poly in getattr(geom, "geoms", [geom]):
        cells |= set(h3.geo_to_cells(mapping(poly), res))
    rows = [{"h3": c, "geometry": Polygon([(lng, lat) for lat, lng in h3.cell_to_boundary(c)])}
            for c in sorted(cells)]
    grid = gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:4326").to_crs(CRS)
    grid["area_km2"] = (grid.geometry.area / 1e6).round(4)
    return grid


def population_raster() -> Path:
    """Download the GHSL 100 m population tile that covers Bengaluru (~50 MB zip)."""
    url = CFG["data_sources"]["population"]
    zpath = RAW / Path(url).name
    tif = RAW / (zpath.stem + ".tif")
    if not tif.exists():
        if not zpath.exists():
            log(f"Downloading GHSL population tile (~50 MB): {url}")
            with requests.get(url, stream=True, headers=HEADERS, timeout=600) as r:
                r.raise_for_status()
                with open(zpath, "wb") as fh:
                    shutil.copyfileobj(r.raw, fh, length=1 << 20)
        with zipfile.ZipFile(zpath) as zf:
            member = next(n for n in zf.namelist() if n.lower().endswith(".tif"))
            with zf.open(member) as src, open(tif, "wb") as dst:
                shutil.copyfileobj(src, dst, length=1 << 20)
    return tif


# --------------------------------------------------------------------------- #
# Wards with Census 2011 population
# --------------------------------------------------------------------------- #
def cached_get(url: str, name: str) -> str:
    path = RAW / name
    if not path.exists():
        r = requests.get(url, headers=HEADERS, timeout=120)
        r.raise_for_status()
        path.write_text(r.text, encoding="utf-8")
    return path.read_text(encoding="utf-8")


def wards() -> gpd.GeoDataFrame:
    geo = cached_get(CFG["data_sources"]["ward_boundaries"], "bbmp_198_wards.geojson")
    w = gpd.read_file(StringIO(geo))
    w["ward_no"] = w["WARD_NO"].astype(int)
    w["geometry"] = w.geometry.make_valid()

    html = cached_get(CFG["data_sources"]["ward_census_2011"], "wikipedia_bbmp_wards_2011.html")
    table = max(pd.read_html(StringIO(html)), key=len)
    table.columns = [" ".join(dict.fromkeys(str(c) for c in col)) for col in table.columns]
    col = lambda key: next(c for c in table.columns if key in c)  # noqa: E731
    census = pd.DataFrame({
        "ward_no": pd.to_numeric(table[col("Ward No")], errors="coerce"),
        "pop_2001": pd.to_numeric(table[col("Population 2001")], errors="coerce"),
        "pop_2011": pd.to_numeric(table[col("Population 2011")], errors="coerce"),
    }).dropna().astype(int)

    w = w.merge(census, on="ward_no", how="left", validate="1:1")
    missing = w["pop_2011"].isna().sum()
    if missing:
        sys.exit(f"{missing} wards have no Census 2011 population after the join")
    w = w.rename(columns={"WARD_NAME": "ward_name"})[["ward_no", "ward_name", "pop_2001", "pop_2011",
                                                       "geometry"]].to_crs(CRS)
    w["area_km2"] = (w.geometry.area / 1e6).round(3)
    w["density_2011"] = (w["pop_2011"] / w["area_km2"]).round(0)
    return w


def main() -> None:
    log("City boundary ...")
    boundary = city_boundary().to_crs(CRS)
    boundary["area_km2"] = (boundary.geometry.area / 1e6).round(1)
    boundary.to_file(OUT_GPKG, layer="city_boundary", driver="GPKG", engine="pyogrio")
    log(f"  {boundary['name'].iloc[0]}: {boundary['area_km2'].iloc[0]} km2")

    log("H3 analysis grid ...")
    grid = h3_grid(boundary.to_crs("EPSG:4326"))
    grid.to_file(OUT_GPKG, layer="h3_grid", driver="GPKG", engine="pyogrio")
    log(f"  {len(grid):,} hexagons at resolution {CFG['project']['h3_resolution']}")

    log("Wards + Census 2011 population ...")
    w = wards()
    w.to_file(OUT_GPKG, layer="wards", driver="GPKG", engine="pyogrio")
    log(f"  {len(w)} wards, Census 2011 population {w['pop_2011'].sum():,}")

    log("Population raster ...")
    tif = population_raster()
    log(f"  {tif.relative_to(ROOT)}")

    summary = []
    for name, selectors in CFG["osm_layers"].items():
        log(f"OSM layer '{name}' ...")
        gdf = poi_layer(name, selectors).to_crs(CRS)
        gdf = gdf[gdf.within(boundary.geometry.iloc[0])].reset_index(drop=True)
        gdf.to_file(OUT_GPKG, layer=name, driver="GPKG", engine="pyogrio")
        summary.append({"layer": name, "features": len(gdf)})
        log(f"  {len(gdf):,} features")
        time.sleep(2)  # be polite to the public Overpass server

    summary.append({"layer": "h3_grid", "features": len(grid)})
    pd.DataFrame(summary).to_csv(ROOT / "outputs" / "tables" / "input_layer_counts.csv", index=False)
    log(f"Done -> {OUT_GPKG.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
