@echo off
rem ======================================================================
rem  Stops the Claude LED bridge that runs hidden in the background.
rem  The Pico turns all LEDs off about 10 seconds later.
rem  Note: the bridge starts again by itself on your next Claude message.
rem ======================================================================
set "PIDFILE=%USERPROFILE%\.claude\led-status\_bridge.pid"
if not exist "%PIDFILE%" (
    echo No bridge process file found. The bridge is probably not running.
    goto :end
)
set /p BRIDGEPID=<"%PIDFILE%"
taskkill /PID %BRIDGEPID% /F
:end
echo.
pause
