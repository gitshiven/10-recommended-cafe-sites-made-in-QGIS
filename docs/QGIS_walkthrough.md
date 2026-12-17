# Reproducing the analysis in QGIS Desktop (no code)

The scripts automate everything, but you should be able to do and explain each step by hand. This guide follows exactly what [`02_site_suitability_qgis.py`](../scripts/02_site_suitability_qgis.py) and [`03_build_qgis_project.py`](../scripts/03_build_qgis_project.py) do, using QGIS 3.44 LTR menus.

> Tip: every tool below is also in the **Processing Toolbox** (`Ctrl+Alt+T`). Search for it by name there. After running a tool, *Processing ▸ History* shows the exact Python call, which is how the scripts were built.

---

## 0. Set up
1. Run `python scripts/01_download_data.py` once (or use the **QuickOSM** plugin to fetch the OSM layers yourself).
2. Open QGIS ▸ *Project ▸ New*. *Project ▸ Properties ▸ CRS* → **WGS 84 / UTM zone 43N (EPSG:32643)**. A metric CRS makes buffers and distances come out in metres.
3. In the **Browser** panel, expand `data/processed/bengaluru_inputs.gpkg` and drag in `h3_grid`, `city_boundary`, `wards`, `cafes`, `offices`, `education`, `malls`, `bus_stops`, `metro_stations`, `localities`.
4. *Layer ▸ Add Layer ▸ Add Raster Layer* → `data/raw/GHS_POP_E2025_GLOBE_R2023A_54009_100_V1_0_R8_C26.tif`.

## 1. Population surface (dasymetric correction)
| Step | Tool | Settings |
|---|---|---|
| 1.1 Clip the GHSL tile | *Raster ▸ Extraction ▸ Clip Raster by Extent* | Extent: *Calculate from layer* → `city_boundary`, then widen by ~3 km |
| 1.2 Wards into raster CRS | *Vector ▸ Data Management Tools ▸ Reproject Layer* | Target CRS: the raster's (ESRI:54009 Mollweide, an equal-area CRS) |
| 1.3 GHSL people per ward | *Processing ▸ Raster analysis ▸ Zonal statistics* | Input: reprojected wards; statistic: **Sum**; prefix `ghsl_` |
| 1.4 Ward 2025 estimate | Field Calculator (`Ctrl+I`) | `pop_trend` = `max("pop_2011" + 1.4 * ("pop_2011" - "pop_2001"), 0.8 * "pop_2011")` |
| | | `pop_2025_est` = `round("pop_trend" / sum("pop_trend") * sum("ghsl_sum"))` |
| | | `factor` = `"pop_2025_est" / nullif("ghsl_sum", 0)` |
| 1.5 Factor raster | *Raster ▸ Conversion ▸ Rasterize (Vector to Raster)* | Field `factor`; georeferenced units; 100 × 100; extent = clipped raster |
| 1.6 Corrected population | *Raster ▸ Raster Calculator* | `"ghsl_clip@1" * "factor@1"` |

**Why:** GHSL put ~86,000 people/km² in Malleswaram but ~1,700 in Koramangala. Census ward totals fix *how many* people live in each ward, while GHSL decides *where inside the ward* they live.

## 2. Catchments and criteria
| Step | Tool | Settings |
|---|---|---|
| 2.1 Hexagon population | *Zonal statistics* on `h3_grid` (reprojected to the raster CRS) | Raster: corrected population; Sum |
| 2.2 Hexagon centres | *Vector ▸ Geometry Tools ▸ Centroids* | on `h3_grid` |
| 2.3 1 km catchments | *Vector ▸ Geoprocessing Tools ▸ Buffer* | Distance **1000 m**, segments 24, no dissolve |
| 2.4 Count competitors and drivers | *Vector ▸ Analysis Tools ▸ Count Points in Polygon* | Run 5×: `cafes`→`n_cafes`, `offices`→`n_offices`, `education`→`n_education`, `malls`→`n_malls`, `bus_stops`→`n_bus_stops` |
| 2.5 Residents per catchment | *Zonal statistics* on the catchments | Sum → `catch_sum` |
| 2.6 Nearest metro | *Processing ▸ Vector general ▸ Join attributes by nearest* | Input: centroids; join: `metro_stations`; prefix `metro_`; gives the `distance` field |
| 2.7 Area names | *Join attributes by nearest* | Join `localities` (and `suburb`-only, via *Extract by attribute*) |
| 2.8 Bring it together | *Processing ▸ Vector general ▸ Join attributes by field value* | Join on `h3` back to the hexagons |

## 3. Score (Field Calculator on the hexagon layer)
```text
catch_pop        round(coalesce("catch_sum", 0))
footfall_raw     "n_offices" + 3 * "n_education" + 5 * "n_malls"
people_per_cafe  "catch_pop" / ("n_cafes" + 1)
metro_access     max(0, 1 - "metro_dist_m" / 3000)
eligible         if("catch_pop" >= 20000, 1, 0)

s_demand         ("catch_pop" - minimum("catch_pop")) / (maximum("catch_pop") - minimum("catch_pop"))
s_market_gap     same min-max formula on ln(1 + "people_per_cafe")
s_footfall       same min-max formula on ln(1 + "footfall_raw")
s_bus            same min-max formula on ln(1 + "n_bus_stops")
s_transit        0.7 * "metro_access" + 0.3 * "s_bus"

score            round(100 * (0.30*"s_demand" + 0.25*"s_market_gap" + 0.25*"s_footfall" + 0.20*"s_transit"), 1)
```
`minimum()` / `maximum()` are **aggregate functions**: they look at the whole layer, which is what makes min-max scaling possible inside the Field Calculator. Log scaling (`ln(1 + x)`) stops a few extreme hexagons (up to 70 cafés within 1 km in Richmond Town and Indiranagar) from squashing everyone else to zero.

**Pick the sites:** sort the attribute table by `score` (filter `"eligible" = 1`), take the best hexagon, then skip any hexagon within 2 km of one you already picked (*Measure Line* or *Select by Location ▸ within distance* helps). Repeat until you have 10.

## 4. Cartography
| Element | Where |
|---|---|
| Population raster classes | *Layer Properties ▸ Symbology ▸ Singleband pseudocolor*, mode **Discrete**, YlOrRd |
| Suitability hexagons | *Symbology ▸ Graduated* on `score`, manual breaks 50/60/70; filter `"eligible" = 1` (*Layer ▸ Filter*, `Ctrl+F`) |
| Café hotspots | *Symbology ▸ Heatmap*, radius 700 map units (m) |
| Chains | *Symbology ▸ Categorized* on `brand` |
| Numbered site markers | *Labels ▸ Rule-based labeling*: one rule for `site_rank` on the point, one for the area name *Around point* |
| Greyscale basemap | *Browser ▸ XYZ Tiles ▸ OpenStreetMap*, then *Symbology ▸ Hue / Saturation ▸ Grayscale*, opacity 45 % |
| Map themes | Layers panel ▸ eye icon ▸ *Add Theme…* (one per map) |
| Print layouts | *Project ▸ New Print Layout*: *Add Map* (tick *Follow map theme*), *Add Legend*, *Add Scale Bar*, *Add North Arrow*, *Add Attribute Table* (for the shortlist), *Layout ▸ Export as Image / PDF* |

## 4b. 3D view
| Step | Where |
|---|---|
| Open a 3D view | *View ▸ 3D Map Views ▸ New 3D Map View* (`Ctrl+Alt+M`). It shows the layers currently visible in the 2D map, so apply the theme **5 3D view** first |
| Extrude hexagons by score | *Suitability layer ▸ Layer Properties ▸ 3D View ▸ Rule-based*. Add one rule per 5-point score band (`"score" >= 65 AND "score" < 70`), symbol **Polygon**, *Altitude clamping* **Absolute**, *Extrusion* = (band midpoint − 30) × 45 m, *Add back faces* ticked, colour = the 2D class colour |
| Site pins | *Recommended sites ▸ 3D View ▸ Rule-based*: a **Cylinder** (radius 110, length 3600, translated up 1800) and a **Sphere** (radius 330 at 3600); one **Billboard** rule per `site_rank` showing the number |
| Lighting and camera | 3D view toolbar ▸ *Configure* ▸ *Lights*: one directional light. Orbit with the mouse (`Shift`+drag tilts the camera) |
| 3D print layout | *Print Layout ▸ Add Item ▸ 3D Map*, then *Item Properties ▸ Copy Settings from 3D View* to copy the camera position |
| Animation (optional) | 3D view toolbar ▸ *Animations*: add keyframes and *Export Animation Frames* to make a fly-through video for LinkedIn |

**Why fixed heights per band?** In QGIS 3.44 the 3D print-layout export ignored a data-defined extrusion expression (`"score" * 45`) in my tests, and all hexagons came out flat. Rule-based bands with fixed heights render reliably.

The finished versions of all of this are in `qgis/bengaluru_site_selection.qgz`. Open it and inspect any layer's properties to see the exact settings.

## 4c. Check the sites in Street View
1. Install the **Street View** plugin: *Plugins ▸ Manage and Install Plugins*, search "Street View" (by Saccon Fabio), *Install*. Or close QGIS and run `.\tools\install_streetview_plugin.ps1`.
2. Click the StreetView button (Plugins toolbar), then press on the map where you'd stand and drag towards where you want to look. Google Street View opens in your browser facing that way.
3. For a recommended site, you can skip the plugin: use *Identify Features* on the site and pick the **Street View** action. It's defined under *Layer Properties ▸ Actions* as an *Open URL* action, with the expression `[% round(y(transform(centroid($geometry), @layer_crs, 'EPSG:4326')), 6) %]` for the latitude (and `x(...)` for the longitude).

## 5. Stretch goals (good interview talking points)
- Rebuild steps 2–3 in the **Graphical Modeler** (*Processing ▸ Graphical Modeler*) so the whole score is one reusable tool.
- Replace the 1 km buffer with a **network service area** (*Processing ▸ Network analysis ▸ Service area (from layer)*) using OSM roads.
- Publish the result with the **qgis2web** plugin, or **QGIS Server / QField** for field validation of the shortlist.
