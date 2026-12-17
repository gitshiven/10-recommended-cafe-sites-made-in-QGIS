"""
Starts QGIS without the desktop GUI so the analysis and map exports can run as scripts.

Run the PyQGIS scripts with the Python that ships with QGIS, for example:
    "C:\\Program Files\\QGIS 3.44.15\\bin\\python-qgis-ltr.bat" scripts\\02_site_suitability_qgis.py
(run_all.ps1 finds that launcher for you.)
"""
import os
import sys
from pathlib import Path

from qgis.core import QgsApplication

_app = None


def start_qgis():
    """Initialise QgsApplication + the Processing framework once and return the app."""
    global _app
    if _app is not None:
        return _app
    # QGIS switches GeoPackages to SQLite WAL mode unless this is set. In a script that
    # opens many layers of one GeoPackage, WAL mode floods the log with harmless
    # "unable to open database file" errors, so use the classic rollback journal.
    os.environ.setdefault("OGR_SQLITE_JOURNAL", "DELETE")
    prefix = os.environ.get("QGIS_PREFIX_PATH")
    if prefix:
        QgsApplication.setPrefixPath(prefix, True)
    # On Linux servers without a display (e.g. CI) use Qt's offscreen platform. Not on
    # Windows/macOS: there it has no font database and every label renders as boxes.
    if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _app = QgsApplication([], False)
    _app.initQgis()

    plugins = Path(QgsApplication.prefixPath()) / "python" / "plugins"
    if str(plugins) not in sys.path:
        sys.path.append(str(plugins))
    from processing.core.Processing import Processing  # noqa: E402
    Processing.initialize()
    return _app


def stop_qgis():
    global _app
    if _app is not None:
        _app.exitQgis()
        _app = None
