@echo off
rem Puente de Obed - instalador para Windows. Doble clic (nunca "como administrador").
rem Se vuelve a correr para actualizar. Modo ensayo: instalar-windows.cmd -Ensayo
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar-windows.ps1" %*
echo.
pause
