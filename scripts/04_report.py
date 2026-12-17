"""
Step 4 - Sensitivity analysis, charts, interactive web map and map book
=======================================================================
Reads the QGIS results (data/processed/bengaluru_site_selection.gpkg) and produces:

  outputs/charts/score_breakdown.png       what drives each recommended site's score
  outputs/charts/sensitivity_heatmap.png   does the shortlist survive other weightings?
  outputs/charts/population_correction.png raw GHSL vs census-corrected population
  outputs/tables/sensitivity_ranks.csv     rank of every shortlisted site per scenario
  outputs/tables/hex_scores.csv            full scored grid (for Excel / Power BI / Tableau)
  outputs/web/index.html                   interactive Leaflet map (open in any browser)
  outputs/maps/bengaluru_cafe_site_selection_mapbook.pdf   the QGIS layouts (2D + 3D) in one PDF

Run with a normal Python 3 environment:  python scripts/04_report.py
"""
import json
from pathlib import Path

import folium
import geopandas as gpd
import matplotlib
import numpy as np
import pandas as pd
import shapely

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import BoundaryNorm, ListedColormap  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
GPKG = ROOT / "data" / "processed" / "bengaluru_site_selection.gpkg"
CHARTS, TABLES, WEB, MAPS = (ROOT / "outputs" / d for d in ("charts", "tables", "web", "maps"))
for d in (CHARTS, TABLES, WEB):
    d.mkdir(parents=True, exist_ok=True)

CRITERIA = ["demand", "market_gap", "footfall", "transit"]
LABELS = {"demand": "Demand (residents)", "market_gap": "Market gap (people per café)",
          "footfall": "Footfall (offices, colleges, malls)", "transit": "Transit access"}
COLORS = {"demand": "#2a6f97", "market_gap": "#e09f3e", "footfall": "#9e2a2b", "transit": "#6a4c93"}
plt.rcParams.update({"font.family": "Segoe UI", "font.size": 10, "axes.spines.top": False,
                     "axes.spines.right": False, "figure.dpi": 150})


def log(msg):
    print(f"[04_report] {msg}", flush=True)


def pick_sites(df, score_col, n, spacing):
    """Same greedy rule as the QGIS step: best score first, at least `spacing` metres apart."""
    picked = []
    for idx, row in df.sort_values(score_col, ascending=False).iterrows():
        if all(row.geometry.centroid.distance(df.loc[p].geometry.centroid) >= spacing for p in picked):
            picked.append(idx)
        if len(picked) == n:
            break
    return picked


def score_breakdown(sites, hexes):
    w = CFG["weights"]
    rows = hexes.set_index("h3").loc[sites["h3"]]
    contrib = pd.DataFrame({c: 100 * w[c] * rows[f"s_{c}"].values for c in CRITERIA},
                           index=[f"{r}. {a}" for r, a in zip(sites["site_rank"], sites["label"])])
    fig, ax = plt.subplots(figsize=(10, 6.2))
    left = np.zeros(len(contrib))
    for c in CRITERIA:
        ax.barh(contrib.index, contrib[c], left=left, color=COLORS[c], label=LABELS[c], height=0.65)
        left += contrib[c].values
    for y, total in enumerate(left):
        ax.text(total + 0.8, y, f"{total:.1f}", va="center", fontsize=9, color="#333")
    ax.invert_yaxis()
    ax.set_xlim(0, 100)
    ax.set_xlabel("Suitability score (0-100) = sum of weighted criteria")
    ax.set_title("What drives each recommended site?", loc="left", fontsize=14, fontweight="bold")
    ax.legend(loc="upper center", bbox_to_anchor=(0.4, -0.11), ncol=4, frameon=False, fontsize=8.5)
    fig.tight_layout()
    fig.savefig(CHARTS / "score_breakdown.png")
    plt.close(fig)


def sensitivity(hexes, sites):
    """Re-score the grid under alternative weightings and track the base shortlist."""
    elig = hexes[hexes["eligible"] == 1].copy()
    n = CFG["analysis"]["top_n_sites"]
    spacing = CFG["analysis"]["min_site_spacing_m"]
    ranks, overlap = {}, {}
    for name, wts in CFG["sensitivity_scenarios"].items():
        col = f"score::{name}"
        elig[col] = 100 * sum(wts[c] * elig[f"s_{c}"] for c in CRITERIA)
        ranks[name] = elig[col].rank(ascending=False, method="min").astype(int).set_axis(elig["h3"])
        overlap[name] = len(set(elig.loc[pick_sites(elig, col, n, spacing), "h3"]) & set(sites["h3"]))
    table = pd.DataFrame(ranks).loc[sites["h3"]]
    table.index = [f"{r}. {a}" for r, a in zip(sites["site_rank"], sites["label"])]
    top_pct = 0.10 * len(elig)
    table["Scenarios in top 10%"] = (table[list(ranks)] <= top_pct).sum(axis=1)
    table.to_csv(TABLES / "sensitivity_ranks.csv")

    fig, ax = plt.subplots(figsize=(11, 5.8))
    data = table[list(ranks)].values
    cmap = ListedColormap(["#1b7837", "#7fbf7b", "#d9f0d3", "#f7f7f7", "#e7d4e8"])
    norm = BoundaryNorm([0, 10.5, 25.5, top_pct + 0.5, 150.5, 10_000], cmap.N)
    ax.imshow(data, cmap=cmap, norm=norm, aspect="auto")
    for (i, j), v in np.ndenumerate(data):
        ax.text(j, i, f"#{v}", ha="center", va="center", fontsize=9,
                color="white" if v <= 10 else "#222")
    cols = [f"{c}\n({overlap[c]}/{n} same sites)" for c in ranks]
    ax.set_xticks(range(len(cols)), cols, fontsize=8.5)
    ax.set_yticks(range(len(table)), table.index, fontsize=9)
    ax.tick_params(length=0)
    for side in ax.spines.values():
        side.set_visible(False)
    ax.set_title(f"Sensitivity analysis: city-wide rank (out of {len(elig)}) of each shortlisted site "
                 "under six weightings", loc="left", fontsize=12, fontweight="bold")
    fig.text(0.01, 0.01, "Dark green = top 10 in the city, light green = top 25, pale = top 10%. "
             "'same sites' = how many of the 10 base picks the scenario's own top 10 keeps.",
             fontsize=8, color="#555")
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(CHARTS / "sensitivity_heatmap.png")
    plt.close(fig)
    return table, overlap


def population_correction(hexes, boundary, wards):
    fig, axes = plt.subplots(1, 2, figsize=(12, 6.4))
    bins = [0, 5_000, 15_000, 30_000, 50_000, 80_000, 1e9]
    cmap = ListedColormap(["#ffffb2", "#fed976", "#feb24c", "#fd8d3c", "#f03b20", "#bd0026"])
    norm = BoundaryNorm(bins, cmap.N)
    for ax, col, title in [(axes[0], "pop_ghsl_raw", "Raw GHSL 2025 grid"),
                           (axes[1], "population", "After ward-level census correction")]:
        dens = hexes[col] / hexes["area_km2"]
        hexes.assign(d=dens).plot(column="d", cmap=cmap, norm=norm, ax=ax, linewidth=0)
        wards.boundary.plot(ax=ax, color="#555", linewidth=0.15)
        boundary.boundary.plot(ax=ax, color="#222", linewidth=0.8)
        ax.set_title(title, fontsize=12, fontweight="bold")
        ax.set_axis_off()
    for name, (lon, lat) in {"Koramangala": (77.624, 12.935), "Malleswaram": (77.570, 13.003),
                             "Whitefield": (77.750, 12.970)}.items():
        pt = gpd.GeoSeries(gpd.points_from_xy([lon], [lat]), crs=4326).to_crs(hexes.crs).iloc[0]
        row = hexes[hexes.contains(pt)].iloc[0]
        for ax, col in [(axes[0], "pop_ghsl_raw"), (axes[1], "population")]:
            ax.annotate(f"{name}\n{row[col] / row['area_km2']:,.0f}/km²", (pt.x, pt.y),
                        fontsize=7.5, ha="center", xytext=(0, 14), textcoords="offset points",
                        arrowprops={"arrowstyle": "-", "color": "#222", "lw": 0.6},
                        bbox={"boxstyle": "round,pad=0.2", "fc": "white", "ec": "none", "alpha": 0.85})
    handles = [plt.Rectangle((0, 0), 1, 1, color=cmap(i)) for i in range(cmap.N)]
    labels = ["< 5k", "5–15k", "15–30k", "30–50k", "50–80k", "> 80k"]
    fig.legend(handles, labels, title="Residents per km²", loc="lower center", ncol=6, frameon=False)
    fig.suptitle("Data-quality fix: the global population grid mis-places millions of people",
                 x=0.02, ha="left", fontsize=14, fontweight="bold")
    fig.tight_layout(rect=(0, 0.07, 1, 0.95))
    fig.savefig(CHARTS / "population_correction.png")
    plt.close(fig)


def web_map(hexes, sites, cafes, metro, boundary):
    def to_wgs(g):  # WGS 84 rounded to ~1 m keeps the HTML small
        g = g.to_crs(4326)
        return g.set_geometry(shapely.set_precision(g.geometry.values, 1e-5))
    b = to_wgs(boundary).total_bounds
    m = folium.Map(location=[(b[1] + b[3]) / 2, (b[0] + b[2]) / 2], zoom_start=11, tiles=None,
                   control_scale=True)
    folium.TileLayer("OpenStreetMap", name="OpenStreetMap", opacity=0.6).add_to(m)

    h = to_wgs(hexes[hexes["eligible"] == 1])[["h3", "area_name", "score", "catch_pop", "n_cafes",
                                                  "footfall_raw", "metro_name", "metro_dist_m",
                                                  "rank", "geometry"]].copy()
    h["catch_pop"] = h["catch_pop"].map("{:,}".format)
    colours = [(70, "#00441b"), (60, "#41ab5d"), (50, "#a1d99b"), (0, "#edf8e9")]
    folium.GeoJson(
        h, name="Suitability score (hexagons)",
        style_function=lambda f: {"fillColor": next(c for t, c in colours if f["properties"]["score"] >= t),
                                  "color": "white", "weight": 0.4, "fillOpacity": 0.75},
        tooltip=folium.GeoJsonTooltip(
            ["area_name", "score", "rank", "catch_pop", "n_cafes", "footfall_raw", "metro_name", "metro_dist_m"],
            ["Area", "Score", "City rank", "Residents within 1 km", "Cafés within 1 km",
             "Footfall index", "Nearest metro", "Metro distance (m)"], sticky=True),
    ).add_to(m)

    folium.GeoJson(to_wgs(boundary.assign(geometry=boundary.simplify(10))), name="City limits",
                   style_function=lambda f: {"color": "#263238", "weight": 2, "fill": False}).add_to(m)

    c = to_wgs(cafes)[["name", "brand", "geometry"]].fillna({"name": "Café", "brand": "independent"})
    folium.GeoJson(c, name=f"Existing cafés ({len(c):,})", show=False,
                   marker=folium.CircleMarker(radius=3, color="#6d4c41", weight=0, fill=True,
                                              fill_color="#6d4c41", fill_opacity=0.85),
                   tooltip=folium.GeoJsonTooltip(["name", "brand"], ["Café", "Brand"])).add_to(m)

    mg = folium.FeatureGroup(name="Namma Metro stations").add_to(m)
    for _, r in to_wgs(metro).iterrows():
        folium.RegularPolygonMarker([r.geometry.y, r.geometry.x], number_of_sides=4, radius=5,
                                    color="white", weight=1, fill_color="#7b1fa2", fill_opacity=1,
                                    tooltip=f"{r['name']} metro").add_to(mg)

    sg = folium.FeatureGroup(name="Recommended sites").add_to(m)
    for _, r in sites.iterrows():
        folium.Circle([r["lat"], r["lon"]], radius=CFG["analysis"]["catchment_radius_m"],
                      color="#c62828", weight=1.5, dash_array="6", fill=True, fill_opacity=0.05).add_to(sg)
        html = (f"<b>#{r['site_rank']} {r['label']}</b><br>Score <b>{r['score']}</b> "
                f"(city rank {r['city_rank']})<br>{r['catch_pop']:,} residents within 1 km<br>"
                f"{r['n_cafes']} existing cafés · {r['n_offices']} offices · {r['n_education']} colleges"
                f"<br>{r['metro_dist_m']:,} m to {r['metro_name']} metro"
                f'<br><a href="https://www.google.com/maps/@?api=1&map_action=pano&viewpoint={r["lat"]},{r["lon"]}"'
                f' target="_blank" rel="noopener">Open Street View ↗</a>')
        folium.Marker([r["lat"], r["lon"]], popup=folium.Popup(html, max_width=280),
                      tooltip=f"#{r['site_rank']} {r['label']}",
                      icon=folium.DivIcon(html=f'<div style="background:#c62828;color:white;border:2px solid white;'
                                               f'border-radius:50%;width:24px;height:24px;text-align:center;'
                                               f'font:bold 12px/20px sans-serif;margin:-12px 0 0 -12px;'
                                               f'box-shadow:0 1px 4px rgba(0,0,0,.4)">{r["site_rank"]}</div>')
                      ).add_to(sg)

    title = (f'<div style="position:fixed;bottom:40px;left:10px;z-index:9999;background:white;padding:8px 12px;'
             f'border-radius:6px;box-shadow:0 1px 6px rgba(0,0,0,.3);font-family:sans-serif;max-width:360px">'
             f'<b style="font-size:15px">{CFG["project"]["title"]}</b><br><span style="font-size:12px">'
             f'Multi-criteria site-suitability analysis (QGIS). Hover a hexagon for its scores; '
             f'click a red marker for site details.</span></div>')
    m.get_root().html.add_child(folium.Element(title))
    folium.LayerControl(collapsed=False).add_to(m)
    m.fit_bounds([[b[1], b[0]], [b[3], b[2]]])
    m.save(WEB / "index.html")


def mapbook():
    try:
        from pypdf import PdfWriter
    except ImportError:
        log("pypdf not installed - skipping the combined PDF map book")
        return
    writer = PdfWriter()
    for pdf in sorted(MAPS.glob("0*_*.pdf")):
        writer.append(str(pdf))
    with open(MAPS / "bengaluru_cafe_site_selection_mapbook.pdf", "wb") as fh:
        writer.write(fh)


def main():
    read = lambda layer: gpd.read_file(GPKG, layer=layer, engine="pyogrio")  # noqa: E731
    hexes, sites, cafes = read("hex_suitability"), read("recommended_sites"), read("cafes")
    metro, boundary, wards = read("metro_stations"), read("city_boundary"), read("wards_population")
    sites = sites.sort_values("site_rank").reset_index(drop=True)
    hexes["area_km2"] = hexes.geometry.area / 1e6

    score_breakdown(sites, hexes)
    log("score_breakdown.png")
    table, overlap = sensitivity(hexes, sites)
    log(f"sensitivity_heatmap.png  (base picks kept per scenario: {overlap})")
    population_correction(hexes, boundary, wards)
    log("population_correction.png")
    hexes.drop(columns="geometry").to_csv(TABLES / "hex_scores.csv", index=False)
    web_map(hexes, sites, cafes, metro, boundary)
    log("web/index.html")
    mapbook()
    log("map book PDF")

    robust = table[table["Scenarios in top 10%"] == len(CFG["sensitivity_scenarios"])].index.tolist()
    summary = {
        "eligible_hexagons": int((hexes["eligible"] == 1).sum()),
        "population_on_grid": int(hexes["population"].sum()),
        "cafes": int(len(cafes)),
        "robust_sites_all_scenarios_top10pct": robust,
        "base_picks_kept_per_scenario": overlap,
    }
    (TABLES / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    log(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
