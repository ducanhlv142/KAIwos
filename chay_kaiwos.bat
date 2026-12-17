@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\streamlit.exe" (
  echo Chua cai dat. Xem README.md, muc "Cai dat tren Windows".
  pause
  exit /b 1
)
echo Dang mo KAIwos tren trinh duyet. Dong cua so nay de tat.
".venv\Scripts\streamlit.exe" run src\kaiwos\app.py
pause
