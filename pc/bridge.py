"""Switchboard bridge: show Claude Code session states on the Pico RGB Keypad.

Reads the state files written by hook.py, gives each session one of the 16
LEDs, and sends frames to the Pico over USB serial. Claude desktop chats
(which run no hooks) are followed by chatwatch.py and get LEDs too.

When a key is pressed the Pico sends "K:<n>". The bridge then opens the
session of LED n in the Claude desktop app and turns that LED off until the
session reports something new.

    python bridge.py              find the Pico automatically and run
    python bridge.py --port COM5  use a specific serial port
    python bridge.py --dry-run    no Pico needed: print frames instead
    python bridge.py --once       print the current frame once and exit
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

import winfocus                  # brings the Claude app window to the front (same folder)
import chatwatch                 # follows Claude desktop chats (same folder)

STATUS_DIR = Path(os.environ.get("CLAUDE_LED_STATUS_DIR", Path.home() / ".claude" / "led-status"))
SLOTS_FILE = "_slots.json"
LOCK_FILE = "_bridge.lock"       # held while a bridge runs, so only one runs at a time
PID_FILE = "_bridge.pid"         # process id of the running bridge (used by stop_bridge.bat)

NUM_LEDS = 16
# USB vendor ids of a Pico: CircuitPython reports Adafruit, MicroPython Raspberry Pi
PICO_USB_VIDS = (0x239A, 0x2E8A)
POLL_S = 0.25                    # how often the state files are checked
HEARTBEAT_S = 1.0                # a frame is sent at least this often
STALE_S = 24 * 3600              # forget sessions silent for this long

# Where the Claude desktop app keeps one JSON file per session. Each file maps
# the Claude Code session id ("cliSessionId") to the app's own id ("local_...").
APP_SESSIONS_DIR = Path(os.environ.get("APPDATA", "")) / "Claude" / "claude-code-sessions"
APP_SESSION_LINK = "claude://code/continue?session=%s"

# "." (off) is only used for an LED with no session; an open but idle session is "i" (dim white)
LETTERS = {"idle": "i", "working": "w", "background": "b", "completed": "c", "waiting": "n", "error": "e"}


def read_sessions(now, completed_hold_s):
    """Return {session_id: (state, cwd, ts)} from the state files."""
    sessions = {}
    if not STATUS_DIR.is_dir():
        return sessions
    for path in STATUS_DIR.glob("*.json"):
        if path.name.startswith("_"):
            continue
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            state, ts = record["state"], float(record["ts"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        age = now - ts
        if age > STALE_S:
            try:
                path.unlink()
            except OSError:
                pass
            continue
        if state == "completed" and completed_hold_s > 0 and age > completed_hold_s:
            state = "idle"
        if state in LETTERS:
            sessions[path.stem] = (state, record.get("cwd", ""), ts)
    return sessions


def load_slots():
    try:
        data = json.loads((STATUS_DIR / SLOTS_FILE).read_text(encoding="utf-8"))
        return {str(k): int(v) for k, v in data.items() if 0 <= int(v) < NUM_LEDS}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def save_slots(slots):
    try:
        STATUS_DIR.mkdir(parents=True, exist_ok=True)
        (STATUS_DIR / SLOTS_FILE).write_text(json.dumps(slots), encoding="utf-8")
    except OSError:
        pass


def assign_slots(slots, sessions):
    """Keep each live session on its LED; give new sessions the first free one.

    Returns True if the assignment changed.
    """
    changed = False
    for sid in [s for s in slots if s not in sessions]:
        del slots[sid]
        changed = True
    used = set(slots.values())
    for sid in sorted(sessions):
        if sid in slots:
            continue
        free = [i for i in range(NUM_LEDS) if i not in used]
        if not free:
            break                 # more than 16 sessions: the extra ones wait
        slots[sid] = free[0]
        used.add(free[0])
        changed = True
    return changed


def shown_state(sid, sessions, seen):
    """State to display: a session whose key was pressed stays off until it reports again."""
    state, _cwd, ts = sessions[sid]
    if sid in seen:
        if seen[sid] == ts:
            return "idle"
        del seen[sid]             # the session did something new: show it again
    return state


def build_frame(slots, sessions, seen):
    letters = ["."] * NUM_LEDS
    for sid, index in slots.items():
        letters[index] = LETTERS[shown_state(sid, sessions, seen)]
    return "F" + "".join(letters)


def describe(slots, sessions, seen):
    lines = []
    for sid, index in sorted(slots.items(), key=lambda kv: kv[1]):
        state, cwd = sessions[sid][0], sessions[sid][1]
        if sid in seen:
            state += " (seen)"
        folder = Path(cwd).name if cwd else "?"
        if sid.startswith("chat:"):
            folder, sid = "Chat: " + sid[len("chat:"):], "chat"
        lines.append("  LED %2d  %-17s  %s  (%s)" % (index, state, folder, sid[:8]))
    return "\n".join(lines) or "  (no sessions)"


def find_app_session(sid):
    """Return the desktop app id ("local_...") of a Claude Code session, or None."""
    if not APP_SESSIONS_DIR.is_dir():
        return None
    best = None
    for path in APP_SESSIONS_DIR.glob("*/*/local_*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if sid in (data.get("cliSessionId"), data.get("lastAssistantCliSessionId")):
            app_id = str(data.get("sessionId", ""))
            activity = data.get("lastActivityAt") or 0
            if app_id.startswith("local_") and (best is None or activity > best[0]):
                best = (activity, app_id)
    return best[1] if best else None


def handle_key(index, slots, sessions, seen):
    """A key was pressed on the Pico: open its session in the app and turn the LED off."""
    sid = next((s for s, i in slots.items() if i == index), None)
    if sid is None or sid not in sessions:
        print("Key %d pressed: no session on this LED" % index, flush=True)
        return
    # Only a finished (green) session is cleared by the press; any other
    # state stays lit, so a session can be looked at without losing its status.
    if sessions[sid][0] == "completed":
        seen[sid] = sessions[sid][2]

    # A desktop chat: bring the app forward, switch to Chat and click the chat
    if sid.startswith("chat:"):
        title = sid[len("chat:"):]
        winfocus.bring_app_to_front()
        found = chatwatch.open_chat(title)
        print("Key %d pressed: chat %r %s" % (index, title, "opened" if found else "(Chat view shown)"), flush=True)
        return
    app_id = find_app_session(sid)
    if app_id is None:
        print("Key %d pressed: session %s is not a desktop app session, nothing to open" % (index, sid[:8]), flush=True)
        return
    print("Key %d pressed: opening %s (%s)" % (index, app_id, sid[:8]), flush=True)
    try:
        # The app only switches session when it is the active window, so it
        # is brought to the front before and after the link is opened.
        in_front = winfocus.bring_app_to_front()
        os.startfile(APP_SESSION_LINK % app_id)      # Windows hands the link to the Claude app
        time.sleep(0.3)
        in_front = winfocus.bring_app_to_front() or in_front
        if not in_front:
            print("  (could not bring the Claude window to the front)", flush=True)
    except (OSError, AttributeError) as exc:
        print("Could not open the Claude app: %s" % exc, flush=True)


def read_keys(ser, rx):
    """Return the key numbers the Pico reported since the last call. rx is a bytearray buffer."""
    keys = []
    waiting = ser.in_waiting
    if waiting:
        rx.extend(ser.read(waiting))
    while b"\n" in rx:
        line, _, rest = bytes(rx).partition(b"\n")
        rx[:] = rest
        text = line.decode("ascii", "ignore").strip()
        if text.startswith("K:") and text[2:].isdigit() and int(text[2:]) < NUM_LEDS:
            keys.append(int(text[2:]))
    if len(rx) > 4096:            # garbage protection
        rx.clear()
    return keys


def take_single_instance_lock():
    """Return an open, locked file if no other bridge is running, else None.

    The lock disappears by itself when the process ends, however it ends.
    """
    STATUS_DIR.mkdir(parents=True, exist_ok=True)
    handle = open(STATUS_DIR / LOCK_FILE, "a+")
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def find_pico_port():
    from serial.tools import list_ports
    for port in list_ports.comports():
        if port.vid in PICO_USB_VIDS:
            return port.device
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--port", help="serial port of the Pico, e.g. COM5 (default: auto-detect)")
    parser.add_argument("--dry-run", action="store_true", help="print frames instead of sending them")
    parser.add_argument("--once", action="store_true", help="print the current frame once and exit")
    parser.add_argument("--hold", type=float, default=600,
                        help="seconds a finished session stays green (0 = until the next prompt; default 600)")
    args = parser.parse_args()

    dry = args.dry_run or args.once
    if not dry:
        try:
            import serial
        except ImportError:
            sys.exit("pyserial is missing. Install it with:  python -m pip install pyserial")

        lock = take_single_instance_lock()      # kept open for the whole run
        if lock is None:
            print("The bridge is already running. Nothing to do.")
            return
        (STATUS_DIR / PID_FILE).write_text(str(os.getpid()), encoding="utf-8")
        print("Bridge started (process %d)" % os.getpid(), flush=True)

    slots = load_slots()
    chats = chatwatch.ChatWatcher()
    seen = {}                    # session id -> state timestamp when its key was pressed
    rx = bytearray()             # bytes received from the Pico, up to the next newline
    ser = None
    last_frame = None
    last_sent = 0.0
    next_connect = 0.0

    while True:
        now = time.time()
        sessions = read_sessions(now, args.hold)
        chats.poll(now)
        sessions.update(chats.sessions(now, args.hold))
        if assign_slots(slots, sessions):
            save_slots(slots)
        if ser is not None:
            try:
                for key in read_keys(ser, rx):
                    handle_key(key, slots, sessions, seen)
            except (serial.SerialException, OSError):
                pass              # the write below notices a lost Pico and reconnects

        frame = build_frame(slots, sessions, seen)

        if frame != last_frame:
            print(time.strftime("%H:%M:%S"), frame)
            print(describe(slots, sessions, seen), flush=True)
        if args.once:
            return

        if not dry:
            if ser is None and now >= next_connect:
                port = args.port or find_pico_port()
                if port:
                    try:
                        ser = serial.Serial(port, 115200, timeout=0, write_timeout=1)
                        print("Connected to Pico on", port, flush=True)
                        rx.clear()
                        last_sent = 0.0
                    except serial.SerialException as exc:
                        print("Cannot open %s: %s" % (port, exc), flush=True)
                else:
                    print("No Pico found, retrying...", flush=True)
                next_connect = now + 3
            if ser is not None and (frame != last_frame or now - last_sent >= HEARTBEAT_S):
                try:
                    ser.write((frame + "\n").encode("ascii"))
                    last_sent = now
                except (serial.SerialException, OSError):
                    print("Lost the Pico, reconnecting...", flush=True)
                    try:
                        ser.close()
                    except Exception:
                        pass
                    ser = None

        last_frame = frame
        time.sleep(POLL_S)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
