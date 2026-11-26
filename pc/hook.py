"""Claude Code hook: record this session's state for the LED bridge.

Claude Code runs this script on session events and passes the event as JSON
on stdin. The script writes the session's state to
    ~/.claude/led-status/<session_id>.json
It never prints anything and always exits 0, so it cannot disturb a session.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

STATUS_DIR = Path(os.environ.get("CLAUDE_LED_STATUS_DIR", Path.home() / ".claude" / "led-status"))

EVENT_TO_STATE = {
    "SessionStart": "idle",
    "UserPromptSubmit": "working",
    "PreToolUse": "working",
    "PostToolUse": "working",
    "PostToolUseFailure": "working",
    "PermissionRequest": "waiting",
    "Stop": "completed",
    "StopFailure": "error",
}

# Events on which the hook makes sure the bridge is running. This is what
# starts the bridge by itself when the Claude app opens a session.
BRIDGE_START_EVENTS = {"SessionStart", "UserPromptSubmit"}
BRIDGE_SCRIPT = Path(__file__).resolve().with_name("bridge.py")

# Notification types that mean "Claude needs the user".
WAITING_NOTIFICATIONS = {"permission_prompt", "elicitation_dialog", "elicitation_url_dialog", "agent_needs_input"}


def bridge_is_running():
    """True if a bridge holds its lock file (see take_single_instance_lock in bridge.py)."""
    try:
        import msvcrt
        with open(STATUS_DIR / "_bridge.lock", "a+") as handle:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)     # fails if the bridge has it
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        return False
    except ImportError:
        return True               # not Windows: auto-start is not supported, do nothing
    except OSError:
        return True


def ensure_bridge():
    """Start the bridge as a hidden background process if it is not running."""
    if os.environ.get("CLAUDE_LED_NO_AUTOSTART") or not BRIDGE_SCRIPT.exists():
        return
    STATUS_DIR.mkdir(parents=True, exist_ok=True)
    if bridge_is_running():
        return
    no_window, new_group, breakaway = 0x08000000, 0x00000200, 0x01000000
    command = [sys.executable, "-u", str(BRIDGE_SCRIPT)]
    # First try to leave Claude Code's process group so the bridge outlives the hook.
    for flags in (no_window | new_group | breakaway, no_window | new_group):
        try:
            with open(STATUS_DIR / "_bridge.log", "w") as log:
                subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                 creationflags=flags, close_fds=True)
            return
        except OSError:
            continue


def main():
    try:
        event = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return

    if event.get("hook_event_name") in BRIDGE_START_EVENTS:
        try:
            ensure_bridge()
        except Exception:
            pass

    session_id = str(event.get("session_id") or "")
    name = event.get("hook_event_name")
    # Session ids become file names: accept only plain id characters.
    if not session_id or not all(c.isalnum() or c in "-_" for c in session_id):
        return

    path = STATUS_DIR / (session_id + ".json")

    if name == "SessionEnd":
        try:
            path.unlink()
        except OSError:
            pass
        return

    if name == "Notification":
        if event.get("notification_type") not in WAITING_NOTIFICATIONS:
            return
        state = "waiting"
    else:
        state = EVENT_TO_STATE.get(name)
        if state is None:
            return
        # The turn ended but background work (shell command, subagent,
        # workflow...) is still running: the session is not really done.
        # Claude Code lists that work in "background_tasks"; when it finishes
        # the session wakes up and a new Stop arrives with an empty list.
        if name == "Stop" and event.get("background_tasks"):
            state = "background"

    STATUS_DIR.mkdir(parents=True, exist_ok=True)
    record = {"state": state, "ts": time.time(), "event": name, "cwd": event.get("cwd", "")}
    tmp = path.with_name("%s.%d.tmp" % (path.name, os.getpid()))
    tmp.write_text(json.dumps(record), encoding="utf-8")
    os.replace(tmp, path)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
