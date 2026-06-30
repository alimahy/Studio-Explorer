@echo off
rem Creates / refreshes a "Studio Explorer" shortcut on your Desktop.
rem Safe to re-run anytime (e.g. after moving this folder).
setlocal
cd /d "%~dp0"

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ws = '%~dp0'.TrimEnd('\');" ^
  "$pyexe = (Get-Command python -ErrorAction SilentlyContinue).Source; if(-not $pyexe){$pyexe=(Get-Command py -ErrorAction SilentlyContinue).Source};" ^
  "if(-not $pyexe){Write-Host 'Python not found on PATH.'; exit 1};" ^
  "$pyw = Join-Path (Split-Path $pyexe) 'pythonw.exe'; if(-not (Test-Path $pyw)){$pyw=$pyexe};" ^
  "$lnk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Studio Explorer.lnk';" ^
  "$sh = New-Object -ComObject WScript.Shell; $s = $sh.CreateShortcut($lnk);" ^
  "$s.TargetPath = $pyw; $s.Arguments = '\"' + (Join-Path $ws 'gui.py') + '\"';" ^
  "$s.WorkingDirectory = $ws; $s.IconLocation = \"$env:SystemRoot\System32\SHELL32.dll,4\";" ^
  "$s.Description = 'Studio Explorer - workspace folder explorer & smart preview'; $s.WindowStyle = 1; $s.Save();" ^
  "Write-Host ('Shortcut created on Desktop: ' + $lnk)"

echo.
pause
