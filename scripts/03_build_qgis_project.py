"""
Step 3 - QGIS project, cartography and map exports (PyQGIS)
===========================================================
Builds qgis/bengaluru_site_selection.qgz from the analysis GeoPackage:

  * styled layers (graduated, Jenks breaks, heatmap, categorized, rule-based labels)
  * one map theme per story map, so the desktop project switches views in one click
  * four A4 print layouts with legend, scale bar, north arrow, credits and a results table
  * PNG (200 dpi) and PDF exports in outputs/maps/
  * QML style files in qgis/styles/ (re-usable in any QGIS project)
  * 3D renderers (extruded score hexagons, site pins) and a 3D print layout. The 3D
    layout is exported by 03b_render_3d_desktop.py, because 3D rendering needs QGIS
    Desktop's OpenGL context

Open the .qgz in QGIS Desktop afterwards to explore the data or tweak the layouts.
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from qgis_env import start_qgis, stop_qgis  # noqa: E402

start_qgis()

from qgis.core import (  # noqa: E402
    Qgis, QgsCategorizedSymbolRenderer, QgsColorRampShader, QgsCoordinateReferenceSystem,
    QgsFillSymbol, QgsGradientColorRamp, QgsGradientStop, QgsGraduatedSymbolRenderer,
    QgsHeatmapRenderer, QgsHueSaturationFilter, QgsLayoutExporter, QgsLayoutFrame, QgsLayoutItemAttributeTable,
    QgsLayoutItemLabel, QgsLayoutItemLegend, QgsLayoutItemMap, QgsLayoutItemPage,
    QgsLayoutItemPicture, QgsLayoutItemScaleBar, QgsMapLayerLegendUtils, QgsLayoutPoint, QgsLayoutSize,
    QgsLegendStyle, QgsMapThemeCollection, QgsMarkerSymbol,
    QgsPalLayerSettings, QgsPrintLayout, QgsProject, QgsRasterLayer, QgsRasterShader,
    QgsRendererCategory, QgsSingleBandPseudoColorRenderer,
    QgsRendererRange, QgsRuleBasedLabeling, QgsSingleSymbolRenderer, QgsStyle, QgsTextBufferSettings, QgsTextFormat,
    QgsUnitTypes, QgsVectorLayer,
)
from qgis.PyQt.QtCore import Qt  # noqa: E402
from osgeo import gdal  # noqa: E402
from qgis.core import QgsAction, QgsFontMarkerSymbolLayer, QgsLegendRenderer, QgsSimpleMarkerSymbolLayer, QgsVector3D  # noqa: E402
from qgis.PyQt.QtGui import QMatrix4x4  # noqa: E402
from qgis._3d import (  # noqa: E402
    Qgs3DMapSettings, QgsCameraPose, QgsDirectionalLightSettings, QgsFlatTerrainSettings,
    QgsLayoutItem3DMap, QgsPhongMaterialSettings, QgsPoint3DSymbol, QgsPolygon3DSymbol,
    QgsRuleBased3DRenderer, QgsVectorLayer3DTilingSettings,
)
from qgis.PyQt.QtGui import QColor, QFont  # noqa: E402

CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
GPKG = ROOT / "data" / "processed" / "bengaluru_site_selection.gpkg"
POP_TIF = ROOT / "data" / "processed" / "population_2025_dasymetric_100m.tif"
QGZ = ROOT / "qgis" / "bengaluru_site_selection.qgz"
MAPS = ROOT / "outputs" / "maps"
STYLES = ROOT / "qgis" / "styles"
for d in (MAPS, STYLES):
    d.mkdir(parents=True, exist_ok=True)

FONT = "Segoe UI"
MM = QgsUnitTypes.LayoutMillimeters
CRS = QgsCoordinateReferenceSystem(CFG["project"]["analysis_crs"])
CHAINS = ["Cafe Coffee Day", "Starbucks", "Third Wave Coffee Roasters",
          "Blue Tokai Coffee Roasters", "Chai Point", "Chaayos"]
CREDITS = (f"Analysis & cartography: {CFG['project']['author']}  |  QGIS {Qgis.version().split('-')[0]}  |  "
           "Data: © OpenStreetMap contributors (ODbL); GHSL GHS-POP R2023A, EU JRC (CC BY 4.0); "
           "Census of India 2001/2011 ward totals; BBMP ward map, Datameet (CC BY-SA 2.5 IN)  |  "
           "EPSG:32643")
KEEP = []  # holds Python references to layout items so they are not garbage-collected

project = QgsProject.instance()
project.clear()
project.setCrs(CRS)
project.setTitle(CFG["project"]["title"])
project.setFileName(str(QGZ))  # lets layer paths be stored relative to the project


def log(msg):
    print(f"[03_project] {msg}", flush=True)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def text_format(size, color="#212121", bold=False, buffer=None):
    tf = QgsTextFormat()
    font = QFont(FONT)
    font.setBold(bold)
    tf.setFont(font)
    tf.setSize(size)
    tf.setColor(QColor(color))
    if buffer:
        b = QgsTextBufferSettings()
        b.setEnabled(True)
        b.setSize(0.8)
        b.setColor(QColor(buffer))
        tf.setBuffer(b)
    return tf


def vlayer(table, title, subset=None):
    lyr = QgsVectorLayer(f"{GPKG}|layername={table}", title, "ogr")
    if not lyr.isValid():
        sys.exit(f"Layer {table} not found in {GPKG}")
    if subset:
        lyr.setSubsetString(subset)
    return lyr


def marker(color, size=2.0, outline="white", width=0.3, shape="circle"):
    return QgsMarkerSymbol.createSimple({"name": shape, "color": color, "outline_color": outline,
                                         "outline_width": str(width), "size": str(size)})


# --------------------------------------------------------------------------- #
# Layers and styles
# --------------------------------------------------------------------------- #
basemap = QgsRasterLayer(
    "type=xyz&url=https://tile.openstreetmap.org/{z}/{x}/{y}.png&zmax=19&zmin=0",
    "Basemap: OpenStreetMap (greyscale)", "wms")
basemap.hueSaturationFilter().setGrayscaleMode(QgsHueSaturationFilter.GrayscaleLuminosity)
basemap.setOpacity(0.45)

boundary = vlayer("city_boundary", "City limits (BBMP)")
boundary.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple(
    {"style": "no", "outline_color": "#263238", "outline_width": "0.6"})))

# Population - 100 m raster (dasymetric 2025 estimate), discrete classes in people / km²
population = QgsRasterLayer(str(POP_TIF), "Residents per km² (2025 estimate, 100 m grid)")
ramp_fn = QgsColorRampShader()
ramp_fn.setColorRampType(QgsColorRampShader.Discrete)
ramp_fn.setColorRampItemList([  # cell value = people per hectare; x100 = people per km²
    QgsColorRampShader.ColorRampItem(5, QColor(240, 240, 240, 0), "< 500 (parks, lakes, industry)"),
    QgsColorRampShader.ColorRampItem(50, QColor("#ffffb2"), "500 – 5,000"),
    QgsColorRampShader.ColorRampItem(150, QColor("#fed976"), "5,000 – 15,000"),
    QgsColorRampShader.ColorRampItem(300, QColor("#feb24c"), "15,000 – 30,000"),
    QgsColorRampShader.ColorRampItem(500, QColor("#fd8d3c"), "30,000 – 50,000"),
    QgsColorRampShader.ColorRampItem(800, QColor("#f03b20"), "50,000 – 80,000"),
    QgsColorRampShader.ColorRampItem(float("inf"), QColor("#bd0026"), "> 80,000"),
])
shader = QgsRasterShader()
shader.setRasterShaderFunction(ramp_fn)
population.setRenderer(QgsSingleBandPseudoColorRenderer(population.dataProvider(), 1, shader))

wards = vlayer("wards_population", "BBMP wards (198)")
wards.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple(
    {"style": "no", "outline_color": "90,90,90,150", "outline_width": "0.12"})))

# Suitability score - manual classes that match the score_class field
suitability = vlayer("hex_suitability", "Suitability score (0–100)", '"eligible" = 1')
classes = [(0, 50, "Weak  (< 50)", "#edf8e9"), (50, 60, "Average  (50–60)", "#a1d99b"),
           (60, 70, "Strong  (60–70)", "#41ab5d"), (70, 101, "Top tier  (70+)", "#00441b")]
suitability.setRenderer(QgsGraduatedSymbolRenderer("score", [
    QgsRendererRange(lo, hi, QgsFillSymbol.createSimple(
        {"color": col, "outline_color": "255,255,255,140", "outline_width": "0.1"}), label)
    for lo, hi, label, col in classes]))
suitability.setOpacity(0.9)

below = vlayer("hex_suitability", "Below demand threshold (< 20k people in 1 km)", '"eligible" = 0')
below.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple(
    {"color": "224,224,224,120", "outline_color": "255,255,255,140", "outline_width": "0.1"})))

# Competition - kernel density heatmap of every café + the big chains on top
cafe_heat = vlayer("cafes", "Café density (all 1,100+ cafés, heatmap)")
heat = QgsHeatmapRenderer()
heat.setRadius(700)
heat.setRadiusUnit(Qgis.RenderUnit.MapUnits)
heat.setRenderQuality(1)
heat.setColorRamp(QgsGradientColorRamp(
    QColor(255, 255, 204, 0), QColor(128, 0, 38, 235), False,
    [QgsGradientStop(0.04, QColor(255, 237, 160, 140)), QgsGradientStop(0.15, QColor(254, 178, 76, 200)),
     QgsGradientStop(0.4, QColor(240, 59, 32, 225))]))
cafe_heat.setRenderer(heat)

chain_colors = ["#6d4c41", "#00704a", "#1e88e5", "#0d47a1", "#f9a825", "#8e24aa"]
chain_list = ", ".join("'" + c.replace("'", "''") + "'" for c in CHAINS)
chains = vlayer("cafes", "Chain cafés", f'"brand" IN ({chain_list})')
chains.setRenderer(QgsCategorizedSymbolRenderer("brand", [
    QgsRendererCategory(b, marker(c, 2.2, "white", 0.35), b) for b, c in zip(CHAINS, chain_colors)]))

all_cafes = vlayer("cafes", "Existing cafés (competitors)")
all_cafes.setRenderer(QgsSingleSymbolRenderer(marker("#6d4c41", 1.2, "white", 0.15)))

metro = vlayer("metro_stations", "Namma Metro station")
metro.setRenderer(QgsSingleSymbolRenderer(marker("#7b1fa2", 2.4, "white", 0.4, "square")))

catchments = vlayer("site_catchments", "1 km walking catchment")
catchments.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple(
    {"color": "198,40,40,28", "outline_color": "#c62828", "outline_width": "0.45",
     "outline_style": "dash"})))

sites = vlayer("recommended_sites", "Recommended site (rank)")
sites.setRenderer(QgsSingleSymbolRenderer(marker("#c62828", 5.2, "white", 0.6)))
num = QgsPalLayerSettings()
num.fieldName = "site_rank"
num.placement = Qgis.LabelPlacement.OverPoint
num.setFormat(text_format(7.5, "white", True))
num.displayAll = True
name = QgsPalLayerSettings()
name.isExpression = True
name.fieldName = "coalesce(nullif(\"area\", ''), \"locality\")"
name.placement = Qgis.LabelPlacement.AroundPoint  # QGIS picks a free position
name.dist = 3.2
name.setFormat(text_format(8, "#b71c1c", True, buffer="white"))
name.displayAll = True
rules = QgsRuleBasedLabeling.Rule(None)
rules.appendChild(QgsRuleBasedLabeling.Rule(num))
rules.appendChild(QgsRuleBasedLabeling.Rule(name))
sites.setLabeling(QgsRuleBasedLabeling(rules))
sites.setLabelsEnabled(True)

# Street View: a layer action ("Open Google Street View here") on the point and hexagon layers.
# Run it from the Identify Features panel, the attribute table, or the "Run Feature Action"
# tool. It is stored in the project, so it works without any plugin; the Street View
# plugin (tools/install_streetview_plugin.ps1) adds free click-and-drag viewing anywhere.
SV_URL = ("https://www.google.com/maps/@?api=1&map_action=pano&viewpoint="
          "[% round(y(transform(centroid($geometry), @layer_crs, 'EPSG:4326')), 6) %],"
          "[% round(x(transform(centroid($geometry), @layer_crs, 'EPSG:4326')), 6) %]")
for lyr in (sites, suitability, below, all_cafes, chains, metro):
    sv = QgsAction(Qgis.AttributeActionType.OpenUrl, "Open Google Street View here", SV_URL, "", False,
                   "Street View", {"Feature", "Canvas"})
    lyr.actions().addAction(sv)
    lyr.actions().setDefaultAction("Canvas", sv.id())

# Layer tree order = drawing order (top first)
ordered = [sites, catchments, metro, chains, all_cafes, cafe_heat, boundary, wards,
           suitability, below, population, basemap]
root = project.layerTreeRoot()
for lyr in ordered:
    project.addMapLayer(lyr, False)  # register without adding to the tree ...
    root.addLayer(lyr)               # ... then append in drawing order

# Save re-usable QML styles (load them via Layer Properties > Style > Load Style)
for lyr, fname in [(population, "population_raster"), (wards, "wards"), (suitability, "suitability_score"),
                   (cafe_heat, "cafe_heatmap"), (chains, "chain_cafes"), (metro, "metro_stations"),
                   (sites, "recommended_sites"), (catchments, "site_catchments"),
                   (boundary, "city_boundary")]:
    lyr.saveNamedStyle(str(STYLES / f"{fname}.qml"))


# --------------------------------------------------------------------------- #
# Map themes (one per story map)
# --------------------------------------------------------------------------- #
THEMES = {
    "1 Population": [boundary, wards, population, metro, basemap],
    "2 Competition": [boundary, chains, cafe_heat, metro, basemap],
    "3 Suitability": [sites, boundary, suitability, below, metro, basemap],
    "4 Recommended sites": [sites, catchments, all_cafes, metro, boundary, suitability, below, basemap],
    "5 3D view": [sites, metro, boundary, suitability, below, basemap],
}
for theme, layers in THEMES.items():
    rec = QgsMapThemeCollection.MapThemeRecord()
    rec.setLayerRecords([QgsMapThemeCollection.MapThemeLayerRecord(l) for l in layers])
    project.mapThemeCollection().insert(theme, rec)


# --------------------------------------------------------------------------- #
# Print layouts
# --------------------------------------------------------------------------- #
def add_label(layout, text, x, y, w, h, tf, halign=Qt.AlignLeft):
    item = QgsLayoutItemLabel(layout)
    item.setText(text)
    item.setTextFormat(tf)
    item.setHAlign(halign)
    item.setVAlign(Qt.AlignTop)
    layout.addLayoutItem(item)
    item.attemptMove(QgsLayoutPoint(x, y, MM))
    item.attemptResize(QgsLayoutSize(w, h, MM))
    KEEP.append(item)
    return item


def make_layout(name, title, subtitle, theme, legend_layers, notes, table=False, map_extent=None):
    layout = QgsPrintLayout(project)
    layout.initializeDefaults()
    layout.setName(name)
    layout.pageCollection().page(0).setPageSize("A4", QgsLayoutItemPage.Orientation.Landscape)

    add_label(layout, title, 10, 7, 277, 10, text_format(17, "#1b1b1b", True))
    add_label(layout, subtitle, 10, 17, 277, 7, text_format(9.5, "#5f6368"))

    mp = QgsLayoutItemMap(layout)
    layout.addLayoutItem(mp)
    mp.attemptMove(QgsLayoutPoint(10, 26, MM))
    mp.attemptResize(QgsLayoutSize(186, 172, MM))
    mp.setCrs(CRS)
    extent = map_extent or boundary.extent()
    extent.grow(900)
    mp.zoomToExtent(extent)
    mp.setFollowVisibilityPreset(True)
    mp.setFollowVisibilityPresetName(theme)
    mp.setFrameEnabled(True)
    mp.setFrameStrokeColor(QColor("#9e9e9e"))

    north = QgsLayoutItemPicture(layout)
    north.setPicturePath(":/images/north_arrows/layout_default_north_arrow.svg")
    layout.addLayoutItem(north)
    north.attemptMove(QgsLayoutPoint(183, 29, MM))
    north.attemptResize(QgsLayoutSize(9, 13, MM))

    sb = QgsLayoutItemScaleBar(layout)
    sb.setStyle("Single Box")
    sb.setLinkedMap(mp)
    sb.applyDefaultSize()
    sb.setUnits(Qgis.DistanceUnit.Kilometers)
    sb.setUnitLabel("km")
    sb.setUnitsPerSegment(2.5)
    sb.setNumberOfSegments(4)
    sb.setNumberOfSegmentsLeft(0)
    sb.setTextFormat(text_format(7.5))
    sb.setBackgroundEnabled(True)
    sb.setBackgroundColor(QColor(255, 255, 255, 200))
    layout.addLayoutItem(sb)
    sb.attemptMove(QgsLayoutPoint(13, 186, MM))
    sb.update()

    y = 26
    if table:
        add_label(layout, "Shortlist", 202, y, 85, 6, text_format(10.5, "#1b1b1b", True))
        t = QgsLayoutItemAttributeTable.create(layout)
        t.setVectorLayer(sites)
        t.setMaximumNumberOfFeatures(CFG["analysis"]["top_n_sites"])
        # Column headings come from field aliases (also shown in the QGIS attribute table)
        shown = {"site_rank": "#", "area": "Area", "score": "Score", "catch_pop": "Pop. 1 km",
                 "n_cafes": "Cafés", "metro_dist_m": "Metro m"}
        for field, alias in shown.items():
            sites.setFieldAlias(sites.fields().indexOf(field), alias)
        t.setDisplayedFields(list(shown))
        t.setHeaderTextFormat(text_format(7, "#1b1b1b", True))
        t.setContentTextFormat(text_format(7))
        t.setCellMargin(1.2)
        t.setGridStrokeWidth(0.1)
        t.setGridColor(QColor("#bdbdbd"))
        layout.addMultiFrame(t)
        frame = QgsLayoutFrame(layout, t)
        frame.attemptMove(QgsLayoutPoint(202, y + 7, MM))
        frame.attemptResize(QgsLayoutSize(85, 62, MM))
        t.addFrame(frame)
        KEEP.extend([t, frame])
        y += 72

    leg = QgsLayoutItemLegend(layout)
    leg.setTitle("Legend")
    leg.setLinkedMap(mp)
    leg.setAutoUpdateModel(False)
    group = leg.model().rootGroup()
    group.removeAllChildren()
    for lyr in legend_layers:
        node = group.addLayer(lyr)
        if lyr is population:  # hide the "Band 1 (Gray)" line above the classes
            n_items = len(ramp_fn.colorRampItemList())
            QgsMapLayerLegendUtils.setLegendNodeOrder(node, list(range(1, n_items + 1)))
            leg.model().refreshLayerLegend(node)
    for style, size, bold in [(QgsLegendStyle.Title, 10.5, True), (QgsLegendStyle.Subgroup, 8.5, True),
                              (QgsLegendStyle.SymbolLabel, 7.5, False)]:
        leg.rstyle(style).setTextFormat(text_format(size, "#1b1b1b", bold))
    leg.setWrapString("|")
    leg.setSymbolWidth(5)
    leg.setSymbolHeight(3.2)
    layout.addLayoutItem(leg)
    KEEP.extend([mp, north, sb, leg, layout])
    leg.attemptMove(QgsLayoutPoint(202, y, MM))
    leg.updateLegend()
    leg.adjustBoxSize()

    add_label(layout, notes, 202, 160, 85, 36, text_format(7.2, "#424242"))
    add_label(layout, CREDITS, 10, 201, 277, 6, text_format(6.3, "#757575"))
    project.layoutManager().addLayout(layout)
    return layout


A = CFG["analysis"]
W = CFG["weights"]


def top_areas(field, n=4):
    """Distinct well-known area names of the hexagons with the highest value of `field`."""
    feats = sorted(vlayer("hex_suitability", "tmp").getFeatures(),
                   key=lambda f: f[field] or 0, reverse=True)
    names = []
    for f in feats:
        if f["area_name"] and f["area_name"] not in names:
            names.append(f["area_name"])
        if len(names) == n:
            break
    return names


layouts = [
    make_layout("01_population_density",
                "Where do people live? Population density in Bengaluru",
                "2025 estimate on a 100 m grid: GHSL population pattern, rescaled ward by ward to "
                "Census 2001–2011 trends (dasymetric mapping)",
                "1 Population", [population, wards, metro, boundary],
                "Demand is the first criterion: a café needs enough residents within walking distance. "
                f"The densest areas are {', '.join(top_areas('density_km2'))}. "
                "The raw global grid (GHSL) mis-placed millions of people between parts of the city, "
                "so each ward was rescaled to its census total before any scoring."),
    make_layout("02_competition_landscape",
                "Who is already there? The café competition landscape",
                f"Kernel density (heatmap, 700 m radius) of all {all_cafes.featureCount():,} cafés in "
                "OpenStreetMap, with the six largest chains",
                "2 Competition", [chains, cafe_heat, metro, boundary],
                f"Cafés cluster most around {', '.join(top_areas('n_cafes'))}. These markets are close to "
                "saturated: the 'market gap' criterion (residents per existing café within 1 km) "
                "rewards dense areas that are still under-served."),
    make_layout("03_suitability_score",
                "Where would a new café do best? Site-suitability score",
                f"Weighted overlay: demand {W['demand']:.0%}, market gap {W['market_gap']:.0%}, "
                f"footfall {W['footfall']:.0%}, transit access {W['transit']:.0%}  (each rescaled 0–1)",
                "3 Suitability", [suitability, below, sites, metro, boundary],
                f"Every hexagon is scored inside a {A['catchment_radius_m'] / 1000:g} km walking catchment. "
                "Footfall counts offices, colleges (x3) and malls (x5); transit combines distance to the "
                "nearest metro station (70%) and bus-stop density (30%). Hexagons with fewer than "
                f"{A['min_catchment_population'] // 1000}k residents within 1 km are excluded."),
    make_layout("04_recommended_sites",
                f"Recommendation: {A['top_n_sites']} sites for the next cafés",
                f"Highest-scoring hexagons, picked greedily at least {A['min_site_spacing_m'] / 1000:g} km apart "
                "so new outlets do not cannibalise each other",
                "4 Recommended sites", [sites, catchments, all_cafes, metro],
                "Next steps: validate the shortlist on the ground (footfall counts at peak hours, "
                "rent per sq ft, visibility and parking) and stress-test it with the weighting scenarios "
                "in outputs/charts/sensitivity_heatmap.png.",
                table=True),
]

# --------------------------------------------------------------------------- #
# 3D: extruded suitability hexagons + site pins
# --------------------------------------------------------------------------- #
V3 = CFG["view_3d"]


def phong(color, ambient_factor=0.55):
    m = QgsPhongMaterialSettings()
    c = QColor(color)
    m.setDiffuse(c)
    m.setAmbient(QColor(int(c.red() * ambient_factor), int(c.green() * ambient_factor),
                        int(c.blue() * ambient_factor)))
    m.setSpecular(QColor(40, 40, 40))
    m.setShininess(8)
    KEEP.append(m)
    return m


def raised(z):
    t = QMatrix4x4()
    t.translate(0, 0, z)
    KEEP.append(t)
    return t


# Hexagons: height and colour both encode the score. One rule per 5-point score band with a
# fixed height (QGIS's 3D export ignores data-defined extrusion), so the surface is stepped.
STEP = 5
hex_root = QgsRuleBased3DRenderer.Rule(None)
lo_band = int(V3["score_floor"])
for band in range(lo_band - STEP, 100, STEP):
    lo, hi = (-1, lo_band) if band < lo_band else (band, band + STEP)
    mid = lo_band if band < lo_band else band + STEP / 2
    col = next(c for a, b, _, c in classes if a <= max(mid, 0) < b)
    sym = QgsPolygon3DSymbol()
    sym.setMaterialSettings(phong(col))
    sym.setExtrusionHeight(max(mid - lo_band, 2) * V3["metres_per_score_point"])
    sym.setAltitudeClamping(Qgis.AltitudeClamping.Absolute)  # flat terrain at z=0
    sym.setAddBackFaces(True)  # no see-through walls when the camera looks between hexes
    sym.setEdgesEnabled(True)
    sym.setEdgeColor(QColor(255, 255, 255, 150))
    sym.setEdgeWidth(0.6)
    label = f"Score < {lo_band}" if lo < 0 else f"Score {lo}–{hi}"
    rule = QgsRuleBased3DRenderer.Rule(sym, f'"score" >= {lo} AND "score" < {hi}', label)
    hex_root.appendChild(rule)
    KEEP.extend([sym, rule])
hex_renderer = QgsRuleBased3DRenderer(hex_root)
suitability.setRenderer3D(hex_renderer)

# Sites: red pin (cylinder + sphere) and a floating numbered marker, one rule per site
SHAPE = getattr(Qgis, "Point3DShape", QgsPoint3DSymbol)
pin_h = V3["pin_height_m"]
pin_root = QgsRuleBased3DRenderer.Rule(None)
stick = QgsPoint3DSymbol()
stick.setShape(SHAPE.Cylinder)
stick.setShapeProperties({"radius": 110, "length": pin_h})
stick.setMaterialSettings(phong("#c62828", 0.7))
stick.setTransform(raised(pin_h / 2))
pin_root.appendChild(QgsRuleBased3DRenderer.Rule(stick, "", "Pin"))
head = QgsPoint3DSymbol()
head.setShape(SHAPE.Sphere)
head.setShapeProperties({"radius": 330})
head.setMaterialSettings(phong("#e53935", 0.7))
head.setTransform(raised(pin_h))
pin_root.appendChild(QgsRuleBased3DRenderer.Rule(head, "", "Pin head"))
for rank in range(1, CFG["analysis"]["top_n_sites"] + 1):
    badge = QgsMarkerSymbol.createSimple({"name": "circle", "color": "#c62828", "outline_color": "white",
                                           "outline_width": "0.7", "size": "9"})
    digit = QgsFontMarkerSymbolLayer(FONT, str(rank), 5.4 if rank < 10 else 4.4, QColor("white"))
    digit.setFontStyle("Bold")
    badge.appendSymbolLayer(digit)
    bb = QgsPoint3DSymbol()
    bb.setShape(SHAPE.Billboard)
    bb.setBillboardSymbol(badge)
    bb.setTransform(raised(pin_h + 900))
    rule = QgsRuleBased3DRenderer.Rule(bb, f'"site_rank" = {rank}', f"Site {rank}")
    pin_root.appendChild(rule)
    KEEP.extend([badge, digit, bb, rule])
pin_renderer = QgsRuleBased3DRenderer(pin_root)
# One 3D tile for the 10 sites: with QGIS's default 3 zoom levels, billboard symbols in the
# finer tiles are drawn offset from their pins in close-up views
tiling = QgsVectorLayer3DTilingSettings()
tiling.setZoomLevelsCount(1)
pin_renderer.setTilingSettings(tiling)
KEEP.append(tiling)
sites.setRenderer3D(pin_renderer)
KEEP.extend([hex_root, pin_root, stick, head])


def settings_3d():
    s = Qgs3DMapSettings()
    s.setCrs(CRS)
    ext = boundary.extent()
    ext.grow(3000)
    s.setExtent(ext)
    s.setOrigin(QgsVector3D(ext.center().x(), ext.center().y(), 0))
    s.setLayers(THEMES["5 3D view"])
    s.setTerrainSettings(QgsFlatTerrainSettings())
    s.setBackgroundColor(QColor("#eef2f5"))
    light = QgsDirectionalLightSettings()
    light.setDirection(QgsVector3D(0.45, 0.65, -1.0))
    light.setIntensity(1.1)
    s.setLightSources([light])
    KEEP.extend([s, light])
    s.setTransformContext(project.transformContext())
    s.setPathResolver(project.pathResolver())
    s.setMapThemeCollection(project.mapThemeCollection())
    return s


def camera_pose(name, s):
    """Camera presets from config.json; look_at = 'city' centre or the centroid of the top 5 sites."""
    c = V3["cameras"][name]
    if c["look_at"] == "city":
        target = boundary.extent().center()
        tx, ty = target.x(), target.y()
    else:
        pts = [f.geometry().asPoint() for f in sites.getFeatures() if f["site_rank"] <= 5]
        tx, ty = sum(p.x() for p in pts) / len(pts), sum(p.y() for p in pts) / len(pts)
    pose = QgsCameraPose()
    pose.setCenterPoint(s.mapToWorldCoordinates(QgsVector3D(tx, ty, 0)))
    pose.setDistanceFromCenterPoint(c["distance_m"])
    pose.setPitchAngle(c["pitch_deg"])
    pose.setHeadingAngle(c["heading_deg"])
    return pose


layout3d = QgsPrintLayout(project)
layout3d.initializeDefaults()
layout3d.setName("05_3d_suitability")
layout3d.pageCollection().page(0).setPageSize("A4", QgsLayoutItemPage.Orientation.Landscape)
add_label(layout3d, "Bengaluru in 3D: where would a new café do best?", 10, 7, 277, 10,
          text_format(17, "#1b1b1b", True))
add_label(layout3d, "Hexagon height and colour = suitability score (0–100); red pins = the 10 recommended sites",
          10, 17, 277, 7, text_format(9.5, "#5f6368"))
map3d = QgsLayoutItem3DMap(layout3d)
layout3d.addLayoutItem(map3d)
map3d.attemptMove(QgsLayoutPoint(10, 26, MM))
map3d.attemptResize(QgsLayoutSize(277, 160, MM))
s3d = settings_3d()
map3d.setMapSettings(s3d)
map3d.setCameraPose(camera_pose("overview", s3d))
map3d.setFrameEnabled(True)
map3d.setFrameStrokeColor(QColor("#9e9e9e"))
leg3d = QgsLayoutItemLegend(layout3d)
leg3d.setTitle("Suitability score")
leg3d.setAutoUpdateModel(False)
leg3d.model().rootGroup().removeAllChildren()
leg3d.model().rootGroup().addLayer(suitability)
leg3d.model().rootGroup().addLayer(sites)
QgsLegendRenderer.setNodeLegendStyle(leg3d.model().rootGroup().findLayer(suitability), QgsLegendStyle.Hidden)
for style, size, bold in [(QgsLegendStyle.Title, 9.5, True), (QgsLegendStyle.Subgroup, 1, False),
                          (QgsLegendStyle.SymbolLabel, 7.5, False)]:
    leg3d.rstyle(style).setTextFormat(text_format(size, "#1b1b1b", bold))
leg3d.setBackgroundColor(QColor(255, 255, 255, 215))
layout3d.addLayoutItem(leg3d)
leg3d.attemptMove(QgsLayoutPoint(13, 29, MM))
leg3d.updateLegend()
leg3d.adjustBoxSize()
add_label(layout3d, "Sites: " + "  ·  ".join(
    f"{f['site_rank']} {f['area'] or f['locality']}" for f in sorted(sites.getFeatures(), key=lambda f: f["site_rank"])),
    10, 189, 277, 8, text_format(8, "#b71c1c", True))
add_label(layout3d, CREDITS + "  |  3D: QGIS 3D map view, vertical scale "
          f"{V3['metres_per_score_point']} m per score point", 10, 201, 277, 6, text_format(6.3, "#757575"))
project.layoutManager().addLayout(layout3d)
KEEP.extend([map3d, leg3d, layout3d])

# --------------------------------------------------------------------------- #
# Export + save
# --------------------------------------------------------------------------- #
for layout in layouts:
    exporter = QgsLayoutExporter(layout)
    img = QgsLayoutExporter.ImageExportSettings()
    img.dpi = 200
    gdal.PushErrorHandler("CPLQuietErrorHandler")  # QGIS tries to georeference the PNG via GDAL,
    r1 = exporter.exportToImage(str(MAPS / f"{layout.name()}.png"), img)  # which PNG can't store
    gdal.PopErrorHandler()
    pdf = QgsLayoutExporter.PdfExportSettings()
    pdf.dpi = 200
    r2 = exporter.exportToPdf(str(MAPS / f"{layout.name()}.pdf"), pdf)
    ok = r1 == QgsLayoutExporter.Success and r2 == QgsLayoutExporter.Success
    log(f"{layout.name()}: {'exported' if ok else f'export failed ({r1}, {r2})'}")

ok = project.write(str(QGZ))
log(f"Saved project -> {QGZ.relative_to(ROOT)}" if ok else "Could not save the QGIS project")
# Skip QGIS teardown: Python and C++ both hold some 3D objects (see KEEP), and freeing
# them twice at exit would crash after all the work is already saved.
sys.stdout.flush()
os._exit(0 if ok else 1)
