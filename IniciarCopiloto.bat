@echo off
REM Lanzador del Copiloto Elite. Doble clic para arrancar.
REM Abre la consola MINIMIZADA (los mensajes quedan ahí por si hay que revisar algo)
REM y luego el panel visual en el navegador.
cd /d "%~dp0"
start "Copiloto Elite" /min python leer_ubicacion.py
timeout /t 2 /nobreak >nul
start "" http://localhost:5000
