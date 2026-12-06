# Compila G3 en tu propio PC con Windows (sin depender de GitHub Actions).
# Uso: doble clic en packaging\compilar-windows.bat  (o: powershell -ExecutionPolicy Bypass -File packaging\compilar-windows.ps1)
# Resultado en la carpeta dist:
#   G3-Setup-<versión>.exe        instalador (Inno Setup 6.5+; si falta, avisa y genera sólo el zip)
#   G3-windows-portable.zip       versión portátil: programa + todos los extras (Gemma 4 E2B se descarga al primer uso: GitHub no admite archivos de más de 2 GB)
param()
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
function Paso($t) { Write-Host ""; Write-Host "==> $t" -ForegroundColor Cyan }

function Buscar-Python {
    foreach ($c in @(@{exe = "py"; args = @("-3.12")}, @{exe = "py"; args = @("-3")}, @{exe = "python"; args = @()})) {
        $cmd = Get-Command $c.exe -ErrorAction SilentlyContinue
        if (-not $cmd -or $cmd.Source -like "*WindowsApps*") { continue }   # el alias de la Tienda no es un Python real
        try {
            $v = & $c.exe @($c.args + "--version") 2>&1
            if ($LASTEXITCODE -eq 0 -and "$v" -match "Python 3\.(1[0-9])") { return $c }
        } catch { }
    }
    return $null
}

Paso "Buscando Python 3.10 o posterior"
$py = Buscar-Python
if (-not $py) {
    Paso "No hay Python: lo instalo con winget (Python 3.12, solo para tu usuario)"
    winget install -e --id Python.Python.3.12 --scope user --accept-source-agreements --accept-package-agreements
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "User") + ";" + [Environment]::GetEnvironmentVariable("Path", "Machine")
    $py = Buscar-Python
    if (-not $py) { throw "No se pudo instalar Python. Instálalo desde https://www.python.org/downloads/ (marca 'Add to PATH') y vuelve a ejecutar." }
}
Write-Host ("Usando: " + $py.exe + " " + ($py.args -join " "))

Paso "Preparando un entorno aislado (.build-venv)"
if (-not (Test-Path ".build-venv\Scripts\python.exe")) { & $py.exe @($py.args + @("-m", "venv", ".build-venv")) }
$vpy = Join-Path $root ".build-venv\Scripts\python.exe"
& $vpy -m pip install --upgrade pip --quiet
& $vpy -m pip install -r requirements.txt pyinstaller pywebview --quiet
if ($LASTEXITCODE -ne 0) { throw "Falló la instalación de dependencias" }

Paso "Compilando G3 en modo carpeta (tarda unos minutos)"
& $vpy -m PyInstaller --noconfirm --distpath dist packaging\g3g3ai.spec
if ($LASTEXITCODE -ne 0 -or -not (Test-Path "dist\G3\G3.exe")) { throw "Falló la compilación" }

$version = (Select-String -Path "g3g3ai\__init__.py" -Pattern '__version__ = "([^"]+)"').Matches[0].Groups[1].Value
Write-Host "Versión: $version"

Paso "Descargando los extras para el zip portátil"
if (Test-Path "dist\portable") { Remove-Item -Recurse -Force "dist\portable" }
New-Item -ItemType Directory -Path "dist\portable" | Out-Null
Copy-Item -Path "dist\G3\*" -Destination "dist\portable" -Recurse -Force
New-Item -ItemType File -Path "dist\portable\portable.txt" | Out-Null   # modo portátil: datos\ al lado del exe
& $vpy packaging\fetch_extras.py windows dist\portable\G3G3AI-extras

Paso "Creando el zip portátil G3-windows-portable.zip"
if (Test-Path "dist\G3-windows-portable.zip") { Remove-Item "dist\G3-windows-portable.zip" -Force }
Compress-Archive -Path "dist\portable\*" -DestinationPath "dist\G3-windows-portable.zip"

Paso "Instalador con Inno Setup"
$iscc = Get-Command ISCC.exe -ErrorAction SilentlyContinue
if (-not $iscc) {
    foreach ($p in @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe")) {
        if (Test-Path $p) { $iscc = @{ Source = $p }; break }
    }
}
if ($iscc) {
    & $iscc.Source "/DAppVersion=$version" packaging\g3-setup.iss
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path "dist\G3-Setup-$version.exe")) { throw "Falló el instalador (ISCC)" }
} else {
    Write-Warning "Inno Setup 6 no está instalado: no se genera G3-Setup-$version.exe."
    Write-Warning "Para generar el instalador: winget install -e --id JRSoftware.InnoSetup  (o: choco install innosetup)"
    Write-Warning "Mientras tanto, usa el zip portátil dist\G3-windows-portable.zip"
}

Paso "Listo"
Write-Host "  dist\G3-windows-portable.zip" -ForegroundColor Green
if ($iscc) { Write-Host "  dist\G3-Setup-$version.exe" -ForegroundColor Green }
Start-Process explorer.exe (Join-Path $root "dist")
