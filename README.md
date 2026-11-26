# Claude Desktop Switchboard with Pimoroni Keypad

![Alt text](./imgs/cover.webp "Optional hover tooltip")
**A 4×4 light-up status board for your Claude sessions.**

This project turns a Raspberry Pi Pico with a Pimoroni Pico RGB Keypad Base into a desk-side status panel for [Claude Code](https://claude.com/claude-code) and the Claude desktop app. Every key is one session: its LED shows what that session is doing, and pressing the key jumps straight to it.

Like an old telephone switchboard: a lamp lights when a line needs attention, and a key press puts you through.

| LED | Meaning |
|---|---|
| 🟣 Purple, pulsing | Claude is working |
| 🔵 Blue | Turn finished, but background work is still running (background command, subagent, workflow) |
| 🟢 Green | Turn finished, nothing left running (stays green 10 minutes, then dim white) |
| 🟠 Amber | Claude needs you: a permission prompt or a question |
| 🔴 Red | The turn ended with an error |
| ⚪ Dim white | Session is open but idle; press its key to jump to it |
| ⚫ Off | No session on this key |

**Keys:** pressing a key brings the Claude desktop app to the front and opens that key's session. If the LED was green, the press also acknowledges it (back to dim white); any other colour stays lit, so you can check on a session without losing its status.

> Switchboard is an independent hobby project. It is not made, endorsed or supported by Anthropic or Pimoroni.

## What you need

**Hardware**

- Raspberry Pi Pico (RP2040)
- [Pimoroni Pico RGB Keypad Base](https://shop.pimoroni.com/products/pico-rgb-keypad-base)
- A USB cable

**Software**

- Windows 10 or 11 (key-press switching, window focus and chat watching use Windows APIs)
- Python 3.10 or newer on the PC (tested with 3.12)
- [CircuitPython](https://circuitpython.org/board/raspberry_pi_pico/) on the Pico (tested with 6.3.0)
- Claude Code, and the Claude desktop app for the key-press jump and chat tracking

## Repository layout

```
switchboard/
├── pico/                     copy these to the Pico's CIRCUITPY drive
│   ├── code.py               firmware: reads frames from USB, lights LEDs, reports key presses
│   ├── rgbkeypad.py          keypad driver by Martin O'Hanlon (MIT, see rgbkeypad.LICENSE)
│   └── rgbkeypad.LICENSE
├── pc/
│   ├── hook.py               Claude Code hook: records each session's state
│   ├── bridge.py             assigns LEDs, talks to the Pico, handles key presses
│   ├── chatwatch.py          follows Claude desktop chats (they run no hooks)
│   ├── winfocus.py           brings the Claude window to the front
│   └── install_hooks.py      adds / removes the hooks in Claude Code's settings
├── start_bridge.bat          run the bridge in a visible window
├── stop_bridge.bat           stop the background bridge
└── requirements.txt
```

## Setup

### 1. The Pico

1. Install CircuitPython on the Pico: hold **BOOTSEL** while plugging it in and drag the CircuitPython `.uf2` onto the `RPI-RP2` drive. It comes back as a drive called `CIRCUITPY`.
2. Copy `pico/code.py` and `pico/rgbkeypad.py` to the root of `CIRCUITPY`. (Rename any `code.py` already there first if you want to keep it.)
3. The keys light up in a short white sweep: the firmware is running. With no PC talking to it, all LEDs stay off.

### 2. The PC

Install the Python libraries:

```bash
python -m pip install -r requirements.txt
```

Add the Switchboard hooks to Claude Code. This edits `~/.claude/settings.json`; a backup is saved next to it first, and hooks you already have are kept.

```bash
python pc/install_hooks.py
```

Restart your Claude Code sessions so they load the hooks.

### 3. Run it

**Automatic:** you don't need to start anything. The hook starts the bridge in the background the first time a Claude session starts or you send a message, if it isn't already running. Its log is `~/.claude/led-status/_bridge.log`.

**By hand:** double-click `start_bridge.bat` to run the bridge in a window (useful to watch what it does). Only one bridge runs at a time.

**Stop:** double-click `stop_bridge.bat`. It starts again on your next Claude message unless you set the environment variable `CLAUDE_LED_NO_AUTOSTART=1`.

**Remove the hooks:**

```bash
python pc/install_hooks.py --uninstall
```

## Claude desktop chats

Chats in the Claude desktop app (normal and project chats) don't run hooks, so `pc/chatwatch.py` reads their state from the app window through Windows UI Automation, the accessibility interface screen readers use. It changes nothing in the app and touches no login.

- A chat gets a key once it is seen answering: purple while it answers, amber when it asks you something (question cards, permission prompts), green when done, then dim white. An idle chat frees its key after 2 hours.
- Pressing its key switches the app to the Chat view and opens that chat.
- **Limit:** only the chat that is *open* in the Chat view can be followed live. While you are in the Code view or on another chat, its LED keeps its last state and catches up when you open it again.
- Chats are tracked by title; a new chat's automatic rename during its first answer is followed.

## Customising

| What | Where |
|---|---|
| Colours, brightness, pulse speed, which colours a key press clears | top of `pico/code.py` (`STATE_COLORS`, `BRIGHTNESS`, `PULSE_PERIOD_MS`, `CLEAR_ON_PRESS`) |
| How long a finished session stays green | `python pc/bridge.py --hold 600` (seconds; `0` = until the next prompt) |
| How often chats are read, how long idle chats keep a key | top of `pc/chatwatch.py` (`POLL_S`, `IDLE_KEEP_S`, `LOST_S`) |

After changing `code.py`, copy it to the Pico again; CircuitPython reloads by itself.

## How it works

```mermaid
flowchart LR
    subgraph PC["PC (Windows)"]
        direction TB
        sessions["Claude Code sessions"]
        hook["hook.py<br/>runs on every session event"]
        files[("State files<br/>~/.claude/led-status/<br/>one per session")]
        bridge["bridge.py<br/>one LED per session<br/>builds the 16-letter frame"]
        app["Claude desktop app<br/>jumps to the session"]
        chats["Claude desktop chats<br/>(no hooks)"]

        sessions -- "event: start, prompt, tool,<br/>permission, stop, error, end" --> hook
        hook -- "writes state" --> files
        hook -. "starts it if not running" .-> bridge
        files -- "read 4x per second" --> bridge
        chats -- "chatwatch.py reads the<br/>app window every 1.5 s" --> bridge
        bridge -- "opens the session" --> app
    end

    subgraph PICO["Raspberry Pi Pico + Pimoroni RGB Keypad"]
        direction TB
        code["code.py<br/>CircuitPython"]
        leds["16 LEDs"]
        keys["16 keys"]

        code -- "paints colours" --> leds
        keys -- "press" --> code
    end

    bridge == "USB serial: frame<br/>Fwi.cb..........." ==> code
    code == "USB serial: key press<br/>K:2" ==> bridge
```

1. Claude Code runs `hook.py` on every session event, and the hook saves that session's state to a small file.
2. `bridge.py` reads those files (and the chat states from `chatwatch.py`), gives each session the first free key, and sends the 16 states to the Pico over USB serial.
3. `code.py` on the Pico paints the LEDs. When you press a key it sends the key number back, and the bridge opens that session in the Claude app.

**Hook events → state**

| Claude Code event | State |
|---|---|
| `SessionStart` | idle |
| `UserPromptSubmit`, `PreToolUse`, `PostToolUse` | working |
| `PermissionRequest`, permission / question notifications | waiting |
| `Stop` | completed, or background if the event lists running `background_tasks` |
| `StopFailure` | error |
| `SessionEnd` | the key is freed |

**Serial protocol** (115200 baud, text lines)

- PC → Pico: `F` + 16 letters + newline, one letter per key: `.` no session, `i` idle, `w` working, `b` background, `c` completed, `n` waiting, `e` error. Sent on every change and at least once a second. If the Pico hears nothing for 10 seconds it turns all LEDs off.
- Pico → PC: `K:<n>` + newline when key *n* (0–15, left to right, top to bottom) is pressed.

## Troubleshooting

| Problem | Fix |
|---|---|
| LEDs stay off | Check `~/.claude/led-status/_bridge.log`. "No Pico found" means the board is not detected; "Cannot open COMx" means another program (Mu, Thonny, a serial monitor) holds the port: close it. |
| A session never lights up | Restart it after running `install_hooks.py`; hooks load when a session starts. |
| Key press doesn't switch session | Only sessions of the Claude desktop app can be opened; Claude Code in a terminal still gets an LED. |
| Chat LEDs don't update | Keep the chat open in the Chat view (see the limit above). `python pc/chatwatch.py` prints what it can see right now. |
| Test without the Pico | `python pc/bridge.py --dry-run` prints the frames and the key-to-session list. |

## Caveats

Switchboard relies on details of the Claude desktop app that are not a public API: its `claude://` session links, its local session files, and the accessibility names of its buttons. A future app update can break the key-press jump or chat tracking. The hook-based status for Claude Code sessions uses documented [Claude Code hooks](https://code.claude.com/docs/en/hooks).

## Credits

- `pico/rgbkeypad.py` by Martin O'Hanlon, from [pico-rgbkeypad](https://github.com/martinohanlon/pico-rgbkeypad), MIT License (see `pico/rgbkeypad.LICENSE`).

## License

Switchboard is released under the [MIT License](LICENSE).
