@echo off
setlocal
title SentinelFusion - Wi-Fi monitor
echo Opening SentinelFusion for this computer's Wi-Fi adapter...
wsl.exe --distribution Ubuntu --exec bash -c "exec bash ~/projects/NIDS/scripts/start-wifi.sh"
if errorlevel 1 (
    echo Check the Ubuntu checkout in ~/projects/NIDS and run bash scripts/setup-wsl.sh if needed.
    pause
    exit /b 1
)
start "" chrome.exe "http://localhost:8000/"
echo Use Stop Windows monitor in the dashboard to end capture.
echo You can close this window once Chrome is paired.
pause
