@echo off
rem Stops the NIFTY Desk server (whatever is listening on port 8000).
powershell -NoProfile -Command "$c = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue; if ($c) { $c | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }; Write-Host 'NIFTY Desk stopped.' } else { Write-Host 'NIFTY Desk is not running.' }; Start-Sleep -Seconds 2"
