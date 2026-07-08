# release.ps1 — Publica una nueva versión de Copiloto Elite
# Uso: .\release.ps1 1.2
# Hace: actualiza VERSION en el código → commit → tag → build → ZIP → GitHub Release

param(
    [Parameter(Mandatory=$true)]
    [string]$version
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot

Write-Host ""
Write-Host "======================================" -ForegroundColor Cyan
Write-Host "  Copiloto Elite — Release v$version" -ForegroundColor Cyan
Write-Host "======================================" -ForegroundColor Cyan
Write-Host ""

# 1. Actualizar VERSION en leer_ubicacion.py
Write-Host "[1/6] Actualizando VERSION en leer_ubicacion.py..." -ForegroundColor Yellow
$pyFile = Join-Path $root "leer_ubicacion.py"
(Get-Content $pyFile -Raw) -replace 'VERSION = "[^"]*"', "VERSION = `"$version`"" | Set-Content $pyFile -Encoding utf8
Write-Host "      VERSION = `"$version`" ✓" -ForegroundColor Green

# 2. Commit y tag de git
Write-Host "[2/6] Commit y tag git v$version..." -ForegroundColor Yellow
git -C $root add leer_ubicacion.py
git -C $root commit -m "Release v$version"
git -C $root tag "v$version"
git -C $root push
git -C $root push origin "v$version"
Write-Host "      Commit y tag v$version pusheados ✓" -ForegroundColor Green

# 3. Build con PyInstaller
Write-Host "[3/6] Build con PyInstaller..." -ForegroundColor Yellow
python -m PyInstaller (Join-Path $root "copiloto.spec") --clean -y 2>&1 | Where-Object { $_ -match "completed|Error|WARNING" } | ForEach-Object { Write-Host "      $_" }
Write-Host "      Build completado ✓" -ForegroundColor Green

# 4. Copiar IniciarCopiloto.bat al dist
Write-Host "[4/6] Preparando carpeta dist..." -ForegroundColor Yellow
$batDst = Join-Path $root "dist\CopilotoElite\IniciarCopiloto.bat"
@"
@echo off
start "" /min "%~dp0CopilotoElite.exe"
timeout /t 3 /nobreak >nul
start http://localhost:5000
"@ | Set-Content $batDst -Encoding ascii
Write-Host "      IniciarCopiloto.bat copiado ✓" -ForegroundColor Green

# 5. Crear ZIP con el número de versión
Write-Host "[5/6] Creando ZIP..." -ForegroundColor Yellow
$zipName = "CopilotoElite-v$version.zip"
$zipPath = Join-Path $root "dist\$zipName"
if (Test-Path $zipPath) { Remove-Item $zipPath }
Compress-Archive -Path (Join-Path $root "dist\CopilotoElite") -DestinationPath $zipPath
$sizeMB = [math]::Round((Get-Item $zipPath).Length / 1MB, 0)
Write-Host "      $zipName ($sizeMB MB) ✓" -ForegroundColor Green

# 6. Publicar GitHub Release
Write-Host "[6/6] Publicando GitHub Release v$version..." -ForegroundColor Yellow
$notes = "## v$version`n`nDescarga el ZIP, descomprime y ejecuta ``IniciarCopiloto.bat``."
& "$env:ProgramFiles\GitHub CLI\gh.exe" release create "v$version" $zipPath --repo Simcal-dev/copiloto-elite --title "Copiloto Elite v$version" --notes $notes
Write-Host "      GitHub Release publicado ✓" -ForegroundColor Green

Write-Host ""
Write-Host "======================================" -ForegroundColor Cyan
Write-Host "  Release v$version publicada" -ForegroundColor Cyan
Write-Host "  https://github.com/Simcal-dev/copiloto-elite/releases/tag/v$version" -ForegroundColor Cyan
Write-Host "======================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "Recuerda subir el ZIP a Itch.io manualmente:" -ForegroundColor Yellow
Write-Host "  https://simcal-dev.itch.io/copiloto-elite/edit" -ForegroundColor White
Write-Host ""
