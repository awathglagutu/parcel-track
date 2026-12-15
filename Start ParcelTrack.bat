@echo off
rem ParcelTrack launcher: double-click to set up and start the app.
cd /d "%~dp0"

where pyw >nul 2>nul && (start "" pyw -3 "%~dp0launcher.py" & exit /b 0)
where pythonw >nul 2>nul && (start "" pythonw "%~dp0launcher.py" & exit /b 0)
where py >nul 2>nul && (py -3 "%~dp0launcher.py" --cli & exit /b 0)
where python >nul 2>nul && (python "%~dp0launcher.py" --cli & exit /b 0)

echo Python 3 was not found on this computer.
echo Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
pause
