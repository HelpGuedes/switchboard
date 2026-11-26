"""Switchboard: follow Claude desktop *chat* conversations (not Claude Code).

Chats in the Claude desktop app run no hooks, so their state is read from the
app window itself, through Windows UI Automation (the accessibility interface
screen readers use). Nothing in the app is changed and no login is touched.

What the app shows, and what we read (found by watching a real chat, 2026-11-12):
    - The open chat's title comes from its header button "<title>, rename chat".
    - While the open chat answers, the message box shows a "Stop response"
      button instead of "Send message". It disappears when the answer ends.
    - When Claude asks you something with answer cards, a "Skip" button is
      shown with "Submit" (one question) or "Next question" (several). This
      is checked before "answering", so the LED goes amber.
    - The sidebar status icons always said "Idle", even while answering, so
      they are NOT used.

Limits:
    - Only the chat that is open in the Chat view can be followed. In the Code
      view, or on another chat, its LED keeps its last state.
    - A chat left while it is still answering stays purple; it turns green when
      you open it again after it finished, or its LED is freed after LOST_S.
    - A chat is identified by its title. A new chat renames itself during its
      first answer; that rename is followed.

    python chatwatch.py          test: print what is seen right now
"""

import time

# --------------------------------------------------------------- settings ---

POLL_S = 1.5                     # how often the app window is read
LOST_S = 600                     # a purple chat not open for this long has its LED freed
IDLE_KEEP_S = 2 * 3600           # an idle (dim white) chat keeps its LED this long, then it is freed

STOP_BUTTON = "Stop response"    # shown while the open chat answers
# Question cards (Claude asks you something before going on): a "Skip" button
# plus "Submit" (one question) or "Next question" (several). Seen 2026-11-13.
QUESTION_SKIP = "Skip"
QUESTION_NEXT = ("Submit", "Next question")
# Buttons of a tool permission prompt (lower case, start of the name).
# Seen in a real prompt (2026-11-13): "Allow once", "Always allow", "Deny". The others are extra guesses.
PERMISSION_PREFIXES = ("allow once", "always allow", "allow always", "allow for this chat",
                       "allow for this conversation", "deny", "don't allow", "do not allow")
RENAME_SUFFIX = ", rename chat"  # header button of the open chat: "<title>, rename chat"

# ---------------------------------------------------------------------------

_uia = None                      # the UI Automation COM object, created on first use
_U = None                        # the generated UI Automation type library


def _init():
    """Load UI Automation through comtypes. Returns False if it is not available."""
    global _uia, _U
    if _uia is not None:
        return bool(_uia)
    try:
        import comtypes.client
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as U
        _uia = comtypes.client.CreateObject(U.CUIAutomation._reg_clsid_, interface=U.IUIAutomation)
        _U = U
        return True
    except Exception as exc:          # comtypes missing, not Windows, ...
        print("Chat watching is off (%s). Install it with:  python -m pip install comtypes" % exc, flush=True)
        _uia = False
        return False


def _app_root():
    """UI Automation element of the Claude app window, or None."""
    import winfocus
    hwnd, _title = winfocus.find_app_window()
    if not hwnd:
        return None
    try:
        return _uia.ElementFromHandle(hwnd)
    except Exception:
        return None


def _by_name(element, name):
    """First descendant with exactly this accessible name, or None."""
    U = _U
    try:
        cond = _uia.CreatePropertyCondition(U.UIA_NamePropertyId, name)
        found = element.FindFirst(U.TreeScope_Descendants, cond)
    except Exception:
        return None
    return found if found else None


def _buttons(element):
    """All button descendants of an element, as a Python list."""
    U = _U
    try:
        cond = _uia.CreatePropertyCondition(U.UIA_ControlTypePropertyId, U.UIA_ButtonControlTypeId)
        array = element.FindAll(U.TreeScope_Descendants, cond)
        return [array.GetElement(i) for i in range(array.Length)]
    except Exception:
        return []


def _name(element):
    """Accessible name of an element; "" if it vanished meanwhile."""
    try:
        return element.CurrentName or ""
    except Exception:
        return ""


def _invoke(element):
    """Click an element through UI Automation. Returns True on success."""
    U = _U
    try:
        pattern = element.GetCurrentPattern(U.UIA_InvokePatternId).QueryInterface(U.IUIAutomationInvokePattern)
        pattern.Invoke()
        return True
    except Exception:
        return False


def _chat_view(root):
    """Sidebar element if the app shows the Chat view, else None."""
    sidebar = _by_name(root, "Sidebar")
    # The Chat view sidebar has a "Chats" section; the Code view does not.
    if sidebar is None or _by_name(sidebar, "Chats") is None:
        return None
    return sidebar


def open_chat_title(root):
    """Title of the chat open in the main area, or None."""
    for button in _buttons(root):
        name = _name(button)
        if name.endswith(RENAME_SUFFIX):
            return name[: -len(RENAME_SUFFIX)].strip() or None
    return None


def read_open_chat():
    """Look at the app once.

    Returns (chat_view_visible, title, state) for the open chat, where state is
    "working", "waiting" or "idle". title is None when no chat is open.
    """
    if not _init():
        return False, None, None
    root = _app_root()
    if root is None or _chat_view(root) is None:
        return False, None, None
    title = open_chat_title(root)
    if title is None:
        return True, None, None
    #! "Needs you" is checked FIRST: while a chat waits for a permission or an
    #! answer, its "Stop response" button is still on screen, so checking
    #! "answering" first would keep the LED purple.
    if _needs_input(root):
        return True, title, "waiting"
    if _by_name(root, STOP_BUTTON) is not None:
        return True, title, "working"
    return True, title, "idle"


def _needs_input(root):
    """True if the open chat shows a permission prompt or question cards."""
    if _by_name(root, QUESTION_SKIP) is not None and any(_by_name(root, b) is not None for b in QUESTION_NEXT):
        return True
    for button in _buttons(root):
        name = _name(button).strip().lower()
        if name.startswith(PERMISSION_PREFIXES):
            return True
    return False


def open_chat(title):
    """Show a chat in the app: switch to the Chat view and click the chat in the sidebar.

    Returns True if the chat entry was found and clicked.
    """
    if not _init():
        return False
    root = _app_root()
    if root is None:
        return False
    chat_mode = _by_name(root, "Chat")
    if chat_mode is not None:
        _invoke(chat_mode)
    # The sidebar needs a moment to be rebuilt after switching view
    for _attempt in range(10):
        time.sleep(0.2)
        if open_chat_title(root) == title:
            return True               # it is already the open chat
        sidebar = _by_name(root, "Sidebar")
        if sidebar is None:
            continue
        for button in _buttons(sidebar):
            name = _name(button)
            # Sidebar entries are "<title>" or "<title> <status icon name>"
            if name == title or (name.startswith(title + " ") and not name.startswith("More options")):
                return _invoke(button)
    return False      # not in the sidebar (e.g. recents collapsed): the Chat view is shown anyway


class ChatWatcher:
    """Keeps the Switchboard state of every chat seen answering.

    A chat only gets an LED once it has been seen working. When it is seen
    idle afterwards it shows "completed" (green) for the hold time, then its
    LED is freed.
    """

    def __init__(self):
        self.chats = {}          # title -> {"state", "changed", "seen"}
        self.next_poll = 0.0
        self.last_open = None    # (title, state) of the open chat at the previous read

    def poll(self, now):
        """Read the app if it is time to. Cheap to call on every loop. Never raises."""
        if now < self.next_poll:
            return
        self.next_poll = now + POLL_S
        try:
            visible, title, state = read_open_chat()
        except Exception as exc:              # a screen element vanished mid-read, etc.
            print("Chat read failed, will retry: %s" % exc, flush=True)
            return
        if not visible or title is None:
            self.last_open = None
            self._forget_lost(now)
            return

        # A new chat renames itself during its first answer: carry its LED over
        if (self.last_open and self.last_open[0] != title and self.last_open[1] in ("working", "waiting")
                and state in ("working", "waiting") and title not in self.chats):
            old = self.chats.pop(self.last_open[0], None)
            if old is not None:
                self.chats[title] = old

        entry = self.chats.get(title)
        if entry is None:
            if state in ("working", "waiting"):
                self.chats[title] = {"state": state, "changed": now, "seen": now}
        else:
            entry["seen"] = now
            if state == "idle":
                state = "completed" if entry["state"] in ("working", "waiting") else entry["state"]
            if state != entry["state"]:
                entry["state"], entry["changed"] = state, now

        self.last_open = (title, state)
        self._forget_lost(now)

    def _forget_lost(self, now):
        """Free the LED of a chat left purple/amber for longer than LOST_S."""
        for title, entry in list(self.chats.items()):
            if entry["state"] in ("working", "waiting") and now - entry["seen"] > LOST_S:
                del self.chats[title]

    def sessions(self, now, hold_s):
        """Return {"chat:<title>": (state, "Chat", changed)} for the bridge."""
        result = {}
        for title, entry in list(self.chats.items()):
            state = entry["state"]
            if state == "completed" and hold_s > 0 and now - entry["changed"] > hold_s:
                state = "idle"               # green time is over: dim white, still clickable
            if state == "idle" and now - entry["changed"] > IDLE_KEEP_S + max(hold_s, 0):
                del self.chats[title]        # chats never "end": free the LED after a long idle
                continue
            result["chat:" + title] = (state, "Chat", entry["changed"])
        return result


if __name__ == "__main__":
    print("Chat view visible: %s | open chat: %r | state: %s" % read_open_chat())
