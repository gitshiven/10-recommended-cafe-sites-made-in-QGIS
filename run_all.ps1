<#
  Runs the whole pipeline end to end:
    1. download + prepare data        (regular Python 3)
    2. site-suitability analysis      (QGIS Python / PyQGIS)
    3. QGIS project + map exports     (QGIS Python / PyQGIS)
   3b. 3D map render                  (QGIS Desktop opens for ~20 s and closes itself;
                                       its 3D engine needs the desktop OpenGL context)
    4. sensitivity, charts, web map   (regular Python 3)

  Usage:  .\run_all.ps1
          .\run_all.ps1 -QgisPython "C:\Program Files\QGIS 3.44.15\bin\python-qgis-ltr.bat"
          .\run_all.ps1 -Skip3D        # skip the QGIS Desktop 3D render
#>
param([string]$QgisPython = $env:QGIS_PYTHON, [switch]$Skip3D)

$ErrorActionPreference = "Continue"   # QGIS/GDAL write warnings to stderr; exit codes are checked instead
Set-Location $PSScriptRoot

if (-not $QgisPython) {
    $QgisPython = Get-ChildItem "C:\Program Files\QGIS*\bin\python-qgis*.bat" -ErrorAction SilentlyContinue |
        Sort-Object FullName -Descending | Select-Object -First 1 -ExpandProperty FullName
}
if (-not $QgisPython) { throw "QGIS not found. Install QGIS LTR or pass -QgisPython <path to python-qgis-ltr.bat>" }

function Invoke-Step($Name, $Exe, $Script) {
    Write-Host "`n=== $Name ===" -ForegroundColor Cyan
    $t = Get-Date
    & $Exe $Script
    if ($LASTEXITCODE -ne 0) { throw "$Name failed (exit code $LASTEXITCODE)" }
    Write-Host ("    done in {0:n0} s" -f ((Get-Date) - $t).TotalSeconds) -ForegroundColor DarkGray
}

Invoke-Step "1/4 Download data"            "python"    "scripts\01_download_data.py"
Invoke-Step "2/4 QGIS suitability analysis" $QgisPython "scripts\02_site_suitability_qgis.py"
Invoke-Step "3/4 QGIS project and maps"     $QgisPython "scripts\03_build_qgis_project.py"
function Invoke-Render3D {
    Write-Host "`n=== 3b/4 QGIS 3D render (QGIS Desktop opens and closes by itself) ===" -ForegroundColor Cyan
    $t = Get-Date
    $desktop = Get-ChildItem (Split-Path $QgisPython) -Filter "qgis*.bat" |
        Where-Object { $_.Name -notmatch "python|process|designer|grass" } | Select-Object -First 1 -ExpandProperty FullName
    if (-not $desktop) { throw "QGIS Desktop launcher not found next to $QgisPython" }
    $status = "outputs\tables\3d_render_status.json"
    Remove-Item $status -ErrorAction SilentlyContinue
    $env:SITE_SELECTION_ROOT = $PSScriptRoot
    $profileDir = Join-Path $env:TEMP "bengaluru-site-selection-qgis-profile"   # keeps your own QGIS profile untouched
    New-Item -ItemType Directory -Force $profileDir | Out-Null
    & cmd /c "`"$desktop`" --profiles-path `"$profileDir`" --nologo --noversioncheck --noplugins --code `"$PSScriptRoot\scripts\03b_render_3d_desktop.py`""
    $deadline = (Get-Date).AddMinutes(4)
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 2
        if (Test-Path $status) {
            $s = Get-Content $status -Raw | ConvertFrom-Json
            if ($null -ne $s.ok) {
                if (-not $s.ok) { throw "3D render failed: $($s.steps -join ' | ')" }
                Write-Host ("    done in {0:n0} s" -f ((Get-Date) - $t).TotalSeconds) -ForegroundColor DarkGray
                return
            }
        }
    }
    throw "3D render timed out; see $status"
}

if (-not $Skip3D) { Invoke-Render3D }
Invoke-Step "4/4 Sensitivity and web map"   "python"    "scripts\04_report.py"

Write-Host "`nAll done. Open qgis\bengaluru_site_selection.qgz in QGIS, or outputs\web\index.html in a browser." -ForegroundColor Green
