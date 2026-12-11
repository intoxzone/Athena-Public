@echo off
rem Installe les composants d'Athena (Whisper, Kokoro, Vosk, Silero, Python, modele Ollama). Double-clic suffit.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer.ps1" %*
echo.
pause
