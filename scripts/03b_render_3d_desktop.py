"""
Step 3b - 3D render (runs *inside QGIS Desktop*)
================================================
QGIS's 3D engine needs the OpenGL context of the desktop application, so this step is
started by run_all.ps1 as:

    qgis-ltr.bat --profiles-path <temp profile> --nologo --code scripts\\03b_render_3d_desktop.py

It opens qgis/bengaluru_site_selection.qgz and:
  * exports the "05_3d_suitability" layout from two camera angles
      outputs/maps/05_3d_suitability.png / .pdf   (city overview)
      outputs/maps/05b_3d_closeup.png             (close-up of the top sites)
  * adds an interactive 3D map view ("3D: suitability") that is saved in the project,
    so it reopens next time you open the .qgz
  * saves the project, writes outputs/tables/3d_render_status.json and closes QGIS.
"""
import json
import os
import sys
import time
import traceback
from pathlib import Path

# run_all.ps1 sets SITE_SELECTION_ROOT; otherwise use this file's location (QGIS --code sets __file__)
ROOT = Path(os.environ.get("SITE_SELECTION_ROOT") or Path(__file__).resolve().parents[1])
QGZ = ROOT / "qgis" / "bengaluru_site_selection.qgz"
MAPS = ROOT / "outputs" / "maps"
STATUS = ROOT / "outputs" / "tables" / "3d_render_status.json"
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
status = {"started": time.strftime("%Y-%m-%d %H:%M:%S"), "steps": []}


def note(msg):
    status["steps"].append(msg)
    STATUS.write_text(json.dumps(status, indent=2, ensure_ascii=False), encoding="utf-8")


def finish(ok):
    status["ok"] = ok
    note("finished" if ok else "failed")
    os._exit(0 if ok else 1)


def camera_pose(settings, sites, boundary, name):
    from qgis._3d import QgsCameraPose
    from qgis.core import QgsVector3D
    c = CFG["view_3d"]["cameras"][name]
    if c["look_at"] == "city":
        p = boundary.extent().center()
        tx, ty = p.x(), p.y()
    else:
        pts = [f.geometry().asPoint() for f in sites.getFeatures() if f["site_rank"] <= 5]
        tx, ty = sum(q.x() for q in pts) / len(pts), sum(q.y() for q in pts) / len(pts)
    pose = QgsCameraPose()
    pose.setCenterPoint(settings.mapToWorldCoordinates(QgsVector3D(tx, ty, 0)))
    pose.setDistanceFromCenterPoint(c["distance_m"])
    pose.setPitchAngle(c["pitch_deg"])
    pose.setHeadingAngle(c["heading_deg"])
    return pose


def run():
    from qgis.core import QgsLayoutExporter, QgsProject
    from qgis.utils import iface
    from qgis.PyQt.QtCore import QTimer

    project = QgsProject.instance()
    if not iface.addProject(str(QGZ)):
        note(f"could not open {QGZ}")
        return finish(False)
    note("project opened")
    layer = lambda name: project.mapLayersByName(name)[0]  # noqa: E731
    sites, boundary = layer("Recommended site (rank)"), layer("City limits (BBMP)")

    # 1. Export the 3D print layout from two angles
    layout = project.layoutManager().layoutByName("05_3d_suitability")
    from qgis._3d import QgsLayoutItem3DMap
    map3d = next(i for i in layout.items() if isinstance(i, QgsLayoutItem3DMap))
    clones = []
    shots = [("overview", "05_3d_suitability"), ("closeup", "05b_3d_closeup")]
    for cam, fname in shots:
        # Each shot gets a fresh copy of the layout: a 3D item re-rendered after a camera
        # change keeps the old screen positions of billboard symbols (the site numbers)
        shot = layout.clone()
        clones.append(shot)  # keep the copy alive until QGIS exits
        item = next(i for i in shot.items() if isinstance(i, QgsLayoutItem3DMap))
        item.setCameraPose(camera_pose(item.mapSettings(), sites, boundary, cam))
        exporter = QgsLayoutExporter(shot)
        img = QgsLayoutExporter.ImageExportSettings()
        img.dpi = 200
        r = exporter.exportToImage(str(MAPS / f"{fname}.png"), img)
        note(f"{fname}.png export result {r}")
        if cam == "overview":
            pdf = QgsLayoutExporter.PdfExportSettings()
            pdf.dpi = 200
            note(f"{fname}.pdf export result {exporter.exportToPdf(str(MAPS / f'{fname}.pdf'), pdf)}")
    map3d.setCameraPose(camera_pose(map3d.mapSettings(), sites, boundary, "overview"))

    # 2. An interactive 3D map view, saved with the project
    for c in iface.mapCanvases3D():
        iface.closeMapCanvas3D(c.objectName())
    root = project.layerTreeRoot()
    project.mapThemeCollection().applyTheme("5 3D view", root, iface.layerTreeView().layerTreeModel())
    iface.mapCanvas().setExtent(boundary.extent())
    canvas = iface.createNewMapCanvas3D("3D: suitability")
    settings = canvas.mapSettings()
    template = map3d.mapSettings()
    settings.setLayers(template.layers())
    settings.setBackgroundColor(template.backgroundColor())
    settings.setLightSources([l.clone() for l in template.lightSources()])

    def place_camera_and_save():
        canvas.cameraController().setCameraPose(camera_pose(settings, sites, boundary, "overview"))
        note("3D view created")
        QTimer.singleShot(4000, save)

    def save():
        ok = project.write()
        note(f"project saved: {ok}")
        finish(ok)

    QTimer.singleShot(3000, place_camera_and_save)


try:
    run()
except Exception:
    note(traceback.format_exc())
    finish(False)
