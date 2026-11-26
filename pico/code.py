#!/usr/bin/env circuitpython 6.3
"""! @brief This script shows the status of Claude Code sessions on the pimoroni keypad LEDs."""
##
# @mainpage Switchboard - Claude Session Status Matrix
#
# @section description_main Description
#   Every LED of the 4x4 keypad is one Claude Code session running on the PC.
#   The PC (bridge.py) sends the state of the 16 sessions over the USB serial,
#   and this script paints each LED with the color of its session state.
#
#   Pressing a key tells the PC to open the session of that LED in the Claude
#   app, and turns the LED off until the session reports something new.
#
#       Working     -> Purple (pulsing)
#       Background  -> Blue   (turn ended, but background work still running)
#       Completed   -> Green
#       Waiting     -> Amber  (Claude needs you: permission / question)
#       Error       -> Red
#       Idle        -> Dim white (15%) (session open, nothing going on)
#       No session  -> Off
#
# @section notes_main Notes
#   Info
#		#? Board: PiPico_2020 + Pimoroni Pico RGB Keypad Base
#       #? Requires: [rgbkeypad.py]  (already in the root of the drive)
#		#? PC side:  [bridge.py, hook.py]
#
#   Serial Protocol (PC -> Pico), one text line per frame:
#       F<16 state letters>\n           e.g.  Fwwc.e...........
#       Letter n is the state of LED n. LED 0 is key (x=0, y=0),
#       LED 1 is key (x=1, y=0) ... LED 15 is key (x=3, y=3).
#
#   Serial Protocol (Pico -> PC), one text line per key press:
#       K:<n>\n                         e.g.  K:2   (key of LED 2 was pressed)
#
#   Docs:
#       Serial input without blocking:
#           https://circuitpython.readthedocs.io/en/6.3.x/shared-bindings/supervisor/index.html
#
#   Version Control
#       - v0.0          11 Nov 2026. (First version, LEDs only)
#       - v0.1          11 Nov 2026. (Background state -> Blue)
#       - v0.2          11 Nov 2026. (Key press -> open session on the PC + LED off)
#       - v0.3          11 Nov 2026. (Named "Switchboard")
#       - v0.4          12 Nov 2026. (Key press only turns off green LEDs)
#       - v0.5          12 Nov 2026. (Idle sessions dim white; off only when the session ends)
#
# Copyright (c) 2026 Miguel Maranha.  Released under the MIT License (see LICENSE).

# =========== Headers ========= #
import time                         # Timmers
import sys                          # Serial input (stdin)
import math                         # Sine wave for the pulse
import supervisor                   # Tells if there are serial bytes waiting
from rgbkeypad import RGBKeypad     # Custom Wraper for ledkeypads


# ========= Constants ========= #

# == Keypad == #
NUM_LEDS = 16                       # 4x4 matrix
BRIGHTNESS = 0.5                    # Global LED brightness [0.0 - 1.0]

# == State Colors == #
#? State letter (sent by the PC) -> (red, green, blue) [0 - 255]
STATE_COLORS = {
    ".": (0, 0, 0),                 # No session           -> Off
    "i": (38, 38, 38),              # Idle (still open)    -> White at 15% (38 = 15% of 255)
    "w": (150, 0, 255),             # Working              -> Purple
    "b": (0, 0, 255),               # Background work      -> Blue
    "c": (0, 255, 0),               # Completed            -> Green
    "n": (255, 110, 0),             # Needs you (waiting)  -> Amber
    "e": (255, 0, 0),               # Error                -> Red
}
PULSING_STATES = ("w",)             # States that pulse instead of staying steady
CLEAR_ON_PRESS = ("c",)             # States a key press sends back to idle (completed only)
#? To make the background LED pulse too:  PULSING_STATES = ("w", "b")

# == Animation == #
PULSE_PERIOD_MS = 2000              # Duration of one "working" pulse
PULSE_MIN = 0.25                    # Lowest point of the pulse [0.0 - 1.0]
LOOP_SLEEP_S = 0.02                 # Main loop pause (~50 updates per second)

# == Serial == #
FRAME_HEADER = "F"                  # First char of a valid frame
KEY_HEADER = "K:"                   # Start of a key press message (Pico -> PC)
MAX_BUFFER_LEN = 64                 # Garbage protection for the rx buffer
HOST_TIMEOUT_MS = 10000             # PC silent for this long -> all LEDs off


# =========  Objects  ========= #

# == Keypad == #
#! auto_update is off: all 16 LEDs are sent in one go with keypad.update()
keypad = RGBKeypad(brightness=BRIGHTNESS, auto_update=False)


# ========= Globals ========= #
rx_buffer = ""                      # Chars received until the next "\n"
keys_before = [False] * NUM_LEDS    # Key states of the previous loop (to detect a new press)


'''
#=======================================================================#
#																		#
#							  Functions 								#
#																		#
#=======================================================================#
'''

def now_ms() -> int:
    ''' Returns the time since power up in milliseconds '''
    # monotonic_ns is used because monotonic() loses precision after a few hours
    return time.monotonic_ns() // 1000000

def startup_routine() -> None:
    ''' Runs at Program startup. Sweeps a dim white through every LED '''
    # loop through all the keys
    for key in keypad.keys:
        key.color = (40, 40, 40)
        keypad.update()
        time.sleep(0.03)
    # and turn them all off again
    keypad.clear()

def parse_frame(line: str):
    ''' Given a received line returns the list of 16 state letters, or None if the line is not a valid frame '''
    line = line.strip()

    # A frame is the header + one letter per LED
    if len(line) != NUM_LEDS + 1 or line[0] != FRAME_HEADER:
        return None

    states = list(line[1:])

    # Every letter must be a known state
    for state in states:
        if state not in STATE_COLORS:
            return None

    return states

def read_serial_frame():
    ''' Reads the chars waiting in the USB serial. Returns the newest complete frame, or None '''
    global rx_buffer
    frame = None

    # Only read when there is something waiting, so the loop never blocks
    while supervisor.runtime.serial_bytes_available:
        char = sys.stdin.read(1)

        if char == "\n":
            # End of line -> try to decode it
            new_frame = parse_frame(rx_buffer)
            if new_frame is not None:
                frame = new_frame
            rx_buffer = ""
        elif char != "\r":
            rx_buffer += char
            # Line too long, this is not a frame -> throw it away
            if len(rx_buffer) > MAX_BUFFER_LEN:
                rx_buffer = ""

    return frame

def read_new_presses() -> list:
    ''' Returns the index of every key that was pressed since the last call (press edge only) '''
    global keys_before
    new_presses = []

    # One I2C read gives the state of the 16 keys
    keys_now = keypad.get_keys_pressed()

    for index in range(NUM_LEDS):
        # Pressed now and not pressed before -> this is a new press
        if keys_now[index] and not keys_before[index]:
            new_presses.append(index)

    keys_before = keys_now
    return new_presses

def pulse_level(time_ms: int) -> float:
    ''' Returns the pulse intensity [PULSE_MIN - 1.0] for the given time '''
    phase = (time_ms % PULSE_PERIOD_MS) / PULSE_PERIOD_MS       # [0.0 - 1.0[
    wave = (math.sin(2 * math.pi * phase) + 1) / 2               # [0.0 - 1.0]
    return PULSE_MIN + (1.0 - PULSE_MIN) * wave

def state_color(state: str, pulse: float) -> tuple:
    ''' Returns the (red, green, blue) color of a state, already scaled if the state pulses '''
    red, green, blue = STATE_COLORS[state]

    if state in PULSING_STATES:
        return (int(red * pulse), int(green * pulse), int(blue * pulse))

    return (red, green, blue)

def paint_states(states: list, time_ms: int) -> None:
    ''' Paints every LED with the color of its session state '''
    pulse = pulse_level(time_ms)

    # LED n is keypad.keys[n] -> key (x = n % 4, y = n // 4)
    for index in range(NUM_LEDS):
        keypad.keys[index].color = state_color(states[index], pulse)

    # Send the 16 LEDs at once
    keypad.update()


'''
#=======================================================================#
#																		#
#							  Main Code									#
#																		#
#=======================================================================#
'''
if __name__ == "__main__":

    try:
        print("\t Starting Switchboard - Claude session status matrix\n")

        startup_routine()

        states = ["."] * NUM_LEDS           # Current state of every LED
        last_frame_ms = now_ms()            # Time of the last valid frame
        host_alive = False                  # True while the PC is sending frames

        #** ===== Loop Forever ==== **#
        while True:
            time_ms = now_ms()

            # Did the PC send a new frame?
            frame = read_serial_frame()

            if frame is not None:
                # debug - print out only when something changed
                if frame != states or not host_alive:
                    print("Frame: {}".format("".join(frame)))

                states = frame
                last_frame_ms = time_ms
                host_alive = True

            # PC is silent for too long (bridge closed?) -> turn everything off
            elif host_alive and time_ms - last_frame_ms > HOST_TIMEOUT_MS:
                print("Host timeout, LEDs off")
                states = ["."] * NUM_LEDS
                host_alive = False

            # Was a key pressed? -> tell the PC to open that session
            for index in read_new_presses():
                print("{}{}".format(KEY_HEADER, index))

                #! Only a finished (green) session is "acknowledged" by the press:
                #! its LED goes off right away, the PC confirms it in the next frame.
                #! Any other state stays lit, so you can look at a session
                #! without losing its status.
                if states[index] in CLEAR_ON_PRESS:
                    states[index] = "i"     # back to idle: dim white, the session is still open

            paint_states(states, time_ms)

            time.sleep(LOOP_SLEEP_S)

    except SystemExit:
        print("exiting")
        pass
