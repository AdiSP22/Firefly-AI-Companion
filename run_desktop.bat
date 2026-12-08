@echo off
setlocal
cd /d "%~dp0"
set "PYTHON=%~dp0.venv\Scripts\python.exe"

if not exist "%PYTHON%" (
    echo [Firefly] Virtual environment belum tersedia. Membuat .venv...
    py -3 -m venv ".venv"
    if errorlevel 1 goto :error
    if not exist "%PYTHON%" goto :error
    echo [Firefly] Menginstal dependensi awal...
    "%PYTHON%" -m pip install -r "requirements.txt"
    if errorlevel 1 goto :error
)

rem Zona waktu Windows diperlukan oleh companion_mind.py.
"%PYTHON%" -c "from zoneinfo import ZoneInfo; ZoneInfo('Asia/Jakarta')" >nul 2>&1
if errorlevel 1 (
    echo [Firefly] Data zona waktu belum tersedia. Menginstal tzdata...
    "%PYTHON%" -m pip install tzdata
    if errorlevel 1 goto :error
)

rem Startup normal tetap tersedia untuk diagnosis: set FIREFLY_CONSOLE=1
if "%FIREFLY_CONSOLE%"=="1" goto :console
set "PYTHONW=%~dp0.venv\Scripts\pythonw.exe"
if not exist "%PYTHONW%" goto :console
rem Tidak menambah launcher baru. Jendela BAT dapat berkedip singkat.
start "" /D "%~dp0" "%PYTHONW%" "%~dp0desktop.py"
if errorlevel 1 goto :error
exit /b 0
:console
echo [Firefly] Menjalankan desktop menggunakan "%PYTHON%"
"%PYTHON%" "%~dp0desktop.py"
if errorlevel 1 goto :error
exit /b 0

:error
echo.
echo [Firefly] Startup gagal. Lihat pesan error di atas.
pause
exit /b 1
