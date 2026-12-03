@echo off
rem Double-click to open AnswerMap in your browser. Close this window to stop it.
cd /d "%~dp0"
".venv\Scripts\answermap.exe" serve
pause
