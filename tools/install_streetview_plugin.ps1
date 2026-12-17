<#
  Installs and enables the "Street View" QGIS plugin
  (plugins.qgis.org, plugin ID 488, version 4.4 by Saccon Fabio, GPL-2).

  Same result as QGIS > Plugins > Manage and Install Plugins > "Street View" > Install,
  but scripted. The download is checked against the SHA-256 of the version that was
  reviewed for this project.

  What the plugin does: click a point on the map and drag towards where you want to look;
  Google Street View opens in your browser at that spot, facing that direction. While you
  pick, Google's Street View coverage (blue lines) is shown as a temporary layer.

  Usage (close QGIS first):
      .\tools\install_streetview_plugin.ps1
      .\tools\install_streetview_plugin.ps1 -ProfileName myprofile
#>
param([string]$ProfileName = "default")

$ErrorActionPreference = "Stop"
$Version = "4.4"
$Sha256 = "543989E8100E675BFCD06BB17D65E33FEA42B7F1A3A31698C7AE944EE11C2A9B"
$Url = "https://plugins.qgis.org/plugins/StreetView/version/$Version/download/"

if (Get-Process -Name "qgis*" -ErrorAction SilentlyContinue) {
    throw "QGIS is running. Close it, then run this script again (QGIS rewrites its settings on exit)."
}

$profileDir = Join-Path $env:APPDATA "QGIS\QGIS3\profiles\$ProfileName"
$pluginsDir = Join-Path $profileDir "python\plugins"
New-Item -ItemType Directory -Force $pluginsDir | Out-Null

# 1. Download from the official QGIS plugin repository and verify
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$zip = Join-Path $env:TEMP "StreetView.$Version.zip"
Write-Host "Downloading Street View $Version from plugins.qgis.org ..."
Invoke-WebRequest -Uri $Url -OutFile $zip -UseBasicParsing
$hash = (Get-FileHash $zip -Algorithm SHA256).Hash
if ($hash -ne $Sha256) {
    Remove-Item $zip
    throw "Checksum mismatch (got $hash). The file on plugins.qgis.org changed; install it from QGIS's plugin manager instead."
}

# 2. Unpack into the profile's plugin folder (replaces an older copy of this plugin only)
$target = Join-Path $pluginsDir "StreetView"
if (Test-Path $target) { Remove-Item $target -Recurse -Force }
Expand-Archive -Path $zip -DestinationPath $pluginsDir
Remove-Item $zip

# 3. Enable it: [PythonPlugins] StreetView=true in the profile's QGIS3.ini
$iniDir = Join-Path $profileDir "QGIS"
$ini = Join-Path $iniDir "QGIS3.ini"
New-Item -ItemType Directory -Force $iniDir | Out-Null
$lines = New-Object System.Collections.Generic.List[string]
if (Test-Path $ini) { $lines.AddRange([IO.File]::ReadAllLines($ini)) }
$section = $lines.IndexOf("[PythonPlugins]")
if ($section -lt 0) {
    if ($lines.Count -gt 0 -and $lines[$lines.Count - 1] -ne "") { $lines.Add("") }
    $lines.Add("[PythonPlugins]")
    $lines.Add("StreetView=true")
} else {
    $end = $section + 1
    while ($end -lt $lines.Count -and -not $lines[$end].StartsWith("[")) { $end++ }
    $existing = -1
    for ($i = $section + 1; $i -lt $end; $i++) { if ($lines[$i] -like "StreetView=*") { $existing = $i } }
    if ($existing -ge 0) { $lines[$existing] = "StreetView=true" } else { $lines.Insert($section + 1, "StreetView=true") }
}
[IO.File]::WriteAllLines($ini, $lines)   # UTF-8 without BOM, which QGIS expects

Write-Host "Installed and enabled: $target" -ForegroundColor Green
Write-Host "Start QGIS: the Street View button (pegman icon) is on the Plugins toolbar and under Plugins > StreetView."
