@echo off
rem Navigate to the project directory
cd /d "%~dp0"

rem Activate the virtual environment
call venv\Scripts\activate.bat

rem Start the FastAPI application with Uvicorn
echo Starting TeleSearch web application...
echo Access it at: http://127.0.0.1:8000
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

rem Pause before closing (optional, to see messages if app closes unexpectedly)
pause