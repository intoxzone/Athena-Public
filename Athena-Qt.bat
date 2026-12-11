@echo off
rem Lance la NOUVELLE interface (PySide6) AVEC la console (pour voir les messages en direct et les erreurs). Pour un lancement normal, utilise Athena-Qt.pyw.
cd /d "%~dp0"
"%~dp0..\venv\Scripts\python.exe" ui_qt.py
if errorlevel 1 (
    echo.
    echo Athena s'est arretee avec une erreur. Copie le texte ci-dessus pour le montrer.
    pause
)
