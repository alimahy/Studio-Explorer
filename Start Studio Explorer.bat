@echo off
setlocal enabledelayedexpansion
title Studio Explorer
cd /d "%~dp0"

rem --- locate Python ---
set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY ( where py >nul 2>nul && set "PY=py" )
if not defined PY (
  echo.
  echo   Python 3 was not found on your PATH.
  echo   Install it from https://www.python.org/downloads/  ^(tick "Add to PATH"^),
  echo   then run this launcher again.
  echo.
  pause
  exit /b 1
)

:menu
cls
echo ============================================================
echo                  STUDIO  EXPLORER  -  launcher
echo ============================================================
echo.
echo    [1]  Start as DESKTOP APP   ^(native window - recommended^)
echo    [2]  Start in browser   ^(this computer only^)
echo    [3]  Start and SHARE on my network  ^(other devices^)
echo    [4]  Stop the server   ^(free port 8765^)
echo    [5]  Status / connection info
echo    [6]  Open in browser   ^(if already running^)
echo    [7]  Quit
echo.
set "c="
set /p "c=Choose 1-7: "
if "%c%"=="1" goto desktop
if "%c%"=="2" goto local
if "%c%"=="3" goto share
if "%c%"=="4" goto stop
if "%c%"=="5" goto status
if "%c%"=="6" goto open
if "%c%"=="7" exit /b 0
goto menu

:desktop
cls
echo Starting Studio Explorer as a desktop app...
echo (First run may ask to install pywebview - if it isn't there, it opens in your browser.)
echo.
%PY% gui.py
echo.
echo App closed.
pause
goto menu

:local
cls
echo Starting Studio Explorer (local only).
echo Your browser will open automatically.  Press Ctrl+C here to stop.
echo.
%PY% server.py
echo.
echo Server stopped.
pause
goto menu

:share
cls
echo ------------------------------------------------------------
echo  SHARING MODE
echo  Other devices on the same Wi-Fi/LAN will be able to connect.
echo  A share link with an access KEY is printed below once it starts.
echo  Anyone with that link can browse your files and open apps,
echo  so only share it with people you trust on this network.
echo ------------------------------------------------------------
echo.
%PY% server.py --share
echo.
echo Sharing stopped.
pause
goto menu

:stop
echo.
powershell -NoProfile -Command "$c=Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue; if($c){$c.OwningProcess | Select-Object -Unique | ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue; Write-Host ('Stopped server (PID ' + $_ + ').') } } else { Write-Host 'Nothing is running on port 8765.' }"
echo.
pause
goto menu

:status
echo.
powershell -NoProfile -Command "$run = Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue; if($run){Write-Host 'Server : RUNNING on port 8765'} else {Write-Host 'Server : not running'}; $ip=(Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } | Select-Object -First 1).IPAddress; Write-Host ('This PC : http://127.0.0.1:8765/'); if($ip){ Write-Host ('On LAN  : http://' + $ip + ':8765/   (needs the access key when sharing)') }"
echo.
pause
goto menu

:open
start "" http://127.0.0.1:8765/
goto menu
