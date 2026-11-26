@echo off
rem ======================================================================
rem  Starts the Claude LED bridge in this window (PC -> Pico RGB Keypad).
rem  Keep the window open; close it (or press Ctrl+C) to stop the bridge.
rem  If a bridge is already running in the background, it says so and stops.
rem ======================================================================
title Switchboard bridge
python "%~dp0pc\bridge.py" %*
echo.
pause
