# Using this project on your CV

## CV entry (pick the version that fits your space)

**Retail Site Selection: Bengaluru Café Expansion (QGIS, PyQGIS, Python)** · *Dec 2026* · [github link]

**3-bullet version (data analyst roles)**
- Built a multi-criteria site-suitability model in **QGIS** that scored 942 H3 hexagons across Bengaluru (717 km², 13.3 M residents) on demand, competition, footfall and transit access. It shortlisted 10 café sites with a median 54,500 residents per existing café, **4.7× less competition** than the city average.
- Found that a global population dataset mis-allocated **5.2 M people (39 %)** across the city, and corrected it with **dasymetric mapping** against Census 2001/2011 ward totals (zonal statistics, rasterize, raster calculator).
- Automated the pipeline end to end (**PyQGIS Processing**, GeoPandas, Overpass API) and tested robustness with a 6-scenario **sensitivity analysis**. Delivered 4 print-layout maps, a **QGIS 3D** extruded-score scene, an interactive web map and a PDF map book.

**2-bullet version**
- Designed a QGIS multi-criteria site-selection model (H3 grid, 1 km catchments, weighted overlay) that recommended 10 café locations in Bengaluru with 4.7× less competition than the city average; 6 of 10 sites stayed top-ranked under every weighting scenario.
- Detected and fixed a 39 % population misallocation in GHSL data via dasymetric correction with census ward data; automated the workflow with PyQGIS and produced print-ready maps plus an interactive web map.

**One-liner (skills section or LinkedIn headline project)**
> QGIS site-suitability analysis for retail expansion in Bengaluru: MCDA on an H3 grid, dasymetric population correction and sensitivity analysis, automated with PyQGIS.

**Skills this project evidences:** QGIS · PyQGIS · QGIS Processing · Print Layouts · Map Themes · GDAL · Zonal Statistics · Raster Calculator · Spatial joins · Multi-criteria decision analysis (MCDA) · Dasymetric mapping · H3 · GeoPandas · pandas · Folium/Leaflet · Overpass API / OpenStreetMap · Sensitivity analysis · Cartography · CRS management

The map credit comes from `"author"` in [`config.json`](../config.json); after changing it, rerun `.\run_all.ps1` so every map updates.

---

## Interview talking points
Expect "walk me through a project". A 2-minute structure: **question → data → method → the problem I found → result → what I'd do next.**

**Why hexagons (H3) instead of wards or a square grid?**
Wards vary in size (0.3 to 28 km²), so counts aren't comparable between them. H3 cells have equal area, and every neighbour is the same distance away, unlike squares, whose diagonal neighbours are further. That keeps buffers and catchments consistent.

**Why EPSG:32643?**
UTM 43N is Bengaluru's local metric projection, so a 1,000 m buffer really is 1 km. Population sums were done in the raster's equal-area Mollweide CRS so that areas aren't distorted.

**Why log-scale some criteria?**
Café and office counts are heavily skewed: a few hexagons around Richmond Town, Indiranagar and Koramangala have 55–70 cafés within 1 km. Without `ln(1+x)`, min-max scaling would squash every other hexagon near zero.

**How did you choose the weights?**
They are a business judgement, not a fact, which is why I ran a sensitivity analysis. Six sites stay in the top 10 % under every scenario. The office-focused scenario overlaps on only one site. That is the key conversation to have with the client: *who is the target customer?*

**What was the hardest part?**
The population data. Both Kontur and GHSL showed Koramangala, a famously dense area, as nearly empty, while Malleswaram had 86,000 people/km². I traced it to census inputs being assigned to the wrong parts of the city. I fixed it by keeping GHSL's 100 m pattern inside each ward but rescaling every ward to its census trend. The independent ward projection matched GHSL's city total within 11 %, which gave me confidence in the result.

**Why "residents per café" and not just "number of cafés"?**
Raw café counts also measure demand: cafés cluster where customers are. Dividing by residents separates *saturated* markets (lots of cafés per resident) from *under-served* ones.

**Limitations?**
No income or rent data. Straight-line buffers instead of walking networks. OSM is less complete at the city edge. The population figures are a modelled estimate. Next steps would be network service areas, adding rent per sq ft, and validating against the chain's best existing stores.

**Why a 3D map? Isn't it just decoration?**
In 3D the shape of the market is easy to read: a ridge of high-scoring hexagons runs from Malleswaram to Banashankari, with a second cluster around BTM and HSR. Non-GIS stakeholders get that in seconds, whereas a choropleth needs a legend. Height and colour encode the *same* variable on purpose, so the 3D adds clarity, not a second message. For precise reading I still use the 2D maps. A technical detail worth mentioning: the 3D layout export ignored a data-defined extrusion, so I used rule-based height bands instead. I also found that QGIS's default 3D tiling dropped one site pin in the close-up view, and fixed it by forcing a single tile.

**How would you validate the shortlist before recommending it?**
Desk analysis first, then ground truth. Every site in the QGIS project has a Street View action, and the Street View plugin lets me check any spot by clicking and dragging. That way I can rule out a site that scores well but is, say, a flyover or a gated campus, before anyone visits. In a real engagement, the next step is a site visit and a footfall count at peak hours.

**Why is the pipeline scripted if it's a QGIS project?**
Reproducibility. Changing a weight or the radius in `config.json` regenerates every map in about a minute. Each script step maps one-to-one to a QGIS Processing tool, so it can also be done by hand (see [`QGIS_walkthrough.md`](QGIS_walkthrough.md)).

---

## Portfolio tips
- **GitHub:** push this folder as a public repo. The README renders the maps, charts and the Mermaid diagram automatically.
- **Live web map:** enable GitHub Pages on the repo and link `outputs/web/index.html` from your CV. Recruiters can click around without installing anything.
- **LinkedIn:** post map 4 plus the before/after population chart. "I found that a global dataset had misplaced 5 million people" is a strong hook.
- **Adapt it:** to target a different employer, change `osm_layers.cafes` in `config.json` from `nwr["amenity"="cafe"]` to e.g. `nwr["shop"="supermarket"]`, `nwr["amenity"="pharmacy"]` or `nwr["leisure"="fitness_centre"]`. Rename the title and rerun; the whole analysis follows.
