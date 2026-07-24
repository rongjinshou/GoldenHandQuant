@echo off
rem Daily shadow post-close task: refresh, consistency check, paper NAV, ledger.
rem Output is appended to logs\shadow_postclose.log for failure diagnosis.
cd /d C:\Codes\GoldenHandQuant
if not exist logs mkdir logs
echo [%date% %time%] ===== post-close start ===== >> logs\shadow_postclose.log
C:\Users\11492\.conda\envs\goldenhandquant\python.exe -u scripts\shadow_tuesday.py --force --post-close >> logs\shadow_postclose.log 2>&1
set EC=%ERRORLEVEL%
echo [%date% %time%] ===== post-close exit %EC% ===== >> logs\shadow_postclose.log
exit /b %EC%
