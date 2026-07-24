@echo off
rem Daily shadow morning task: QMT guard, refresh, market-cap sync, dry-run sample.
rem --force enables daily sampling during the observation window.
rem Output is appended to logs\shadow_morning.log for failure diagnosis.
cd /d C:\Codes\GoldenHandQuant
if not exist logs mkdir logs
echo [%date% %time%] ===== morning start ===== >> logs\shadow_morning.log
C:\Users\11492\.conda\envs\goldenhandquant\python.exe -u scripts\shadow_tuesday.py --force >> logs\shadow_morning.log 2>&1
set EC=%ERRORLEVEL%
echo [%date% %time%] ===== morning exit %EC% ===== >> logs\shadow_morning.log
exit /b %EC%
