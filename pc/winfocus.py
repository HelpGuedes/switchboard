"""Bring the Claude desktop app window to the front (Windows only).

Used by bridge.py when a key is pressed on the Pico, so the session opens in
front of whatever window is active at that moment.

    python winfocus.py        test: prints the window found and brings it to the front
"""

import os
import sys

APP_EXE = "claude.exe"           # executable name of the Claude desktop app

if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [EnumWindowsProc, wintypes.LPARAM]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_void_p]
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                    ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD

    GW_OWNER = 4
    SW_RESTORE = 9
    VK_MENU = 0x12                # the Alt key
    KEYEVENTF_KEYUP = 0x0002
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def _exe_name(pid):
    """Return the lower-case executable file name of a process, or ""."""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buffer = ctypes.create_unicode_buffer(size.value)
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return ""
        return os.path.basename(buffer.value).lower()
    finally:
        kernel32.CloseHandle(handle)


def find_app_window():
    """Return (handle, title) of the Claude app's main window, or (None, "")."""
    if os.name != "nt":
        return None, ""
    found = []

    def visit(hwnd, _lparam):
        # Main window = visible, has a title, is not owned by another window
        if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, GW_OWNER):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if _exe_name(pid.value) != APP_EXE:
            return True
        title = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title, length + 1)
        found.append((hwnd, title.value))
        return True

    callback = EnumWindowsProc(visit)       # keep a reference while EnumWindows runs
    user32.EnumWindows(callback, 0)
    # EnumWindows goes from the front-most window to the back: take the first match
    return found[0] if found else (None, "")


def bring_app_to_front():
    """Make the Claude app the active window. Returns True if it is in front afterwards."""
    hwnd, _title = find_app_window()
    if not hwnd:
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)             # it was minimised
    if user32.GetForegroundWindow() == hwnd:
        return True

    # Windows only lets a background program take the focus right after user
    # input. A tap of the Alt key counts as that input.
    user32.keybd_event(VK_MENU, 0, 0, None)
    user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, None)

    # Sharing input with the current foreground window makes the switch reliable.
    foreground = user32.GetForegroundWindow()
    this_thread = kernel32.GetCurrentThreadId()
    other_thread = user32.GetWindowThreadProcessId(foreground, None) if foreground else 0
    attached = bool(other_thread and other_thread != this_thread
                    and user32.AttachThreadInput(this_thread, other_thread, True))
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(this_thread, other_thread, False)

    return user32.GetForegroundWindow() == hwnd


if __name__ == "__main__":
    handle, window_title = find_app_window()
    print("window found:", bool(handle), "| title:", window_title)
    if "--find-only" not in sys.argv:
        print("in front now:", bring_app_to_front())
