@echo off
cd /d "%~dp0"
set PYTHONDONTWRITEBYTECODE=1
echo Opening GNR607 Denoising Lab in your browser...
echo Keep this window open while using the app. Close it to stop the server.
python -m streamlit run streamlit_app.py
if errorlevel 1 pause
