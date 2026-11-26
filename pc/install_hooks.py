"""Add (or remove) the LED status hooks in the user's Claude Code settings.

    python install_hooks.py              add the hooks to ~/.claude/settings.json
    python install_hooks.py --uninstall  remove them again
    python install_hooks.py --print      only show what would be added

A backup of settings.json is saved next to it before any change.
Hooks that are already in the file are left untouched.
"""

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

SETTINGS = Path.home() / ".claude" / "settings.json"
HOOK_SCRIPT = str(Path(__file__).resolve().with_name("hook.py"))
MARKER = "--switchboard"

# event -> run in the background?  Tool events fire very often, so they must
# not slow the session down; the rest are rare and run in order.
EVENTS = {
    "SessionStart": False,
    "UserPromptSubmit": False,
    "PreToolUse": True,
    "PostToolUse": True,
    "PostToolUseFailure": True,
    "PermissionRequest": False,
    "Notification": False,
    "Stop": False,
    "StopFailure": False,
    "SessionEnd": False,
}


def our_entry(run_async):
    # "--switchboard" is ignored by hook.py; it only marks the entry as ours,
    # so install / uninstall work whatever the repository folder is called.
    hook = {"type": "command", "command": sys.executable, "args": [HOOK_SCRIPT, MARKER]}
    if run_async:
        hook["async"] = True
    return {"hooks": [hook]}


def is_ours(entry):
    for hook in entry.get("hooks", []) if isinstance(entry, dict) else []:
        text = json.dumps(hook)
        # MARKER for new installs; the folder name for installs made before the marker existed
        if "hook.py" in text and (MARKER in text or "pico-claude-status" in text):
            return True
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--uninstall", action="store_true")
    parser.add_argument("--print", action="store_true", dest="show")
    args = parser.parse_args()

    wanted = {event: [our_entry(run_async)] for event, run_async in EVENTS.items()}
    if args.show:
        print(json.dumps({"hooks": wanted}, indent=2))
        return

    settings = {}
    if SETTINGS.exists():
        try:
            # utf-8-sig also accepts files saved with a byte-order mark
            settings = json.loads(SETTINGS.read_text(encoding="utf-8-sig"))
        except ValueError as exc:
            sys.exit("Cannot read %s (%s). Nothing was changed." % (SETTINGS, exc))
        backup = SETTINGS.with_name("settings.json.bak-led-%s" % time.strftime("%Y%m%d-%H%M%S"))
        shutil.copy2(SETTINGS, backup)
        print("Backup saved:", backup)

    hooks = settings.setdefault("hooks", {})
    for event in list(hooks):
        if isinstance(hooks[event], list):
            hooks[event] = [e for e in hooks[event] if not is_ours(e)]
            if not hooks[event]:
                del hooks[event]
    if not args.uninstall:
        for event, entries in wanted.items():
            hooks.setdefault(event, []).extend(entries)
    if not hooks:
        del settings["hooks"]

    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    print("Hooks removed from" if args.uninstall else "Hooks added to", SETTINGS)
    print("Restart your Claude Code sessions for the change to take effect.")


if __name__ == "__main__":
    main()
