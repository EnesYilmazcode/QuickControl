"""Work in a window on a secondary monitor without using the person's mouse or keyboard.

Buttons go through UI Automation; clicks, text, keys and scrolling are posted to
the target window's own message queue. WS_EX_NOACTIVATE is set only while a plan
runs, so the window cannot pull focus away from what the person is doing.
Calls skip the control lease: nothing here injects input, so there is no reason
to suppress theirs. Double-Escape still stops a plan.

Limits: Ctrl/Alt shortcuts need real modifier state, so they are refused. Proven
with Chrome and WebView2 apps (new Outlook); apps that ignore posted messages will
not respond. Typing goes to whatever field has the page's focus, so click a field
(or fill it) before typing into it.
"""
from __future__ import annotations

import ctypes
import json
import sys
import time
from ctypes import wintypes
from pathlib import Path

import qc_desktop as desk
from ghost_cursor import GHOST

TOOL = 'Background'
GWL_EXSTYLE, WS_EX_NOACTIVATE = -20, 0x08000000
WM_KEYDOWN, WM_KEYUP, WM_CHAR = 0x100, 0x101, 0x102
WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_MOUSEWHEEL = 0x200, 0x201, 0x202, 0x20A
# name: (virtual key, scan code, extended, character)
KEYS = {'enter': (0x0D, 0x1C, 0, 13), 'tab': (0x09, 0x0F, 0, 9), 'escape': (0x1B, 0x01, 0, 27),
        'backspace': (0x08, 0x0E, 0, 8), 'delete': (0x2E, 0x53, 1, 0),
        'arrowup': (0x26, 0x48, 1, 0), 'arrowdown': (0x28, 0x50, 1, 0),
        'arrowleft': (0x25, 0x4B, 1, 0), 'arrowright': (0x27, 0x4D, 1, 0),
        'pageup': (0x21, 0x49, 1, 0), 'pagedown': (0x22, 0x51, 1, 0),
        'home': (0x24, 0x47, 1, 0), 'end': (0x23, 0x4F, 1, 0)}
INVOKABLE = ('button', 'menuitem', 'splitbutton', 'link', 'listitem')

# Own handle: argtypes set here must not leak into other users of user32.
user32 = ctypes.WinDLL('user32', use_last_error=True)
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.ScreenToClient.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromWindow.restype = wintypes.HMONITOR
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.c_void_p]
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = ctypes.c_long
user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.WindowFromPoint.restype = user32.GetAncestor.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.IsIconic.argtypes = user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.GetParent.argtypes = [wintypes.HWND]
user32.GetParent.restype = wintypes.HWND
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.DWORD), ('rcMonitor', wintypes.RECT),
                ('rcWork', wintypes.RECT), ('dwFlags', wintypes.DWORD)]


def on_primary(hwnd):
    info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    if not user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, 2), ctypes.byref(info)):
        raise RuntimeError('Could not tell which monitor the window is on')
    return bool(info.dwFlags & 1)


def off_limits(hwnd):
    """The main monitor is his, unless it is the only monitor connected."""
    return user32.GetSystemMetrics(80) > 1 and on_primary(hwnd)  # 80 = SM_CMONITORS


def secondary_windows():
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        if user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd):
            title = desk.window_title(hwnd).strip()
            if title and title not in ('Program Manager', 'Windows Input Experience') and not off_limits(hwnd):
                found.append((hwnd, title))
        return True
    user32.EnumWindows(visit, 0)
    return found


def target_window(title):
    windows = secondary_windows()
    for hwnd, name in windows:
        if title.casefold() in name.casefold():
            return hwnd
    raise LookupError(f'No window titled like {title!r} on the second monitor. There: {[n for _, n in windows]}')


def class_name(hwnd):
    buffer = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buffer, 256)
    return buffer.value


def input_window(hwnd):
    """The window that takes posted input. WebView2 apps (new Outlook, Teams) ignore input sent
    to their own frame; their page lives in a Chrome_WidgetWin_1 child owned by the WebView2
    browser process, the same window Chrome itself takes input in."""
    if class_name(hwnd).startswith('Chrome_WidgetWin'):
        return hwnd
    hosts = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(child, _):
        if class_name(child) == 'Chrome_RenderWidgetHostHWND' and user32.IsWindowVisible(child):
            host = user32.GetParent(child)
            if class_name(host) == 'Chrome_WidgetWin_1':
                rect = wintypes.RECT()
                user32.GetWindowRect(host, ctypes.byref(rect))
                hosts.append(((rect.right - rect.left) * (rect.bottom - rect.top), host))
        return True
    user32.EnumChildWindows(hwnd, visit, 0)
    return max(hosts)[1] if hosts else hwnd


def post(hwnd, message, wparam, lparam):
    if not user32.PostMessageW(hwnd, message, wparam, lparam):
        raise OSError(f'The window refused a message (error {ctypes.get_last_error()})')


def click_at(hwnd, x, y):
    GHOST.go(x, y, press=True)
    point = wintypes.POINT(x, y)
    user32.ScreenToClient(hwnd, ctypes.byref(point))
    where = ((point.y & 0xFFFF) << 16) | (point.x & 0xFFFF)
    post(hwnd, WM_MOUSEMOVE, 0, where)
    post(hwnd, WM_LBUTTONDOWN, 1, where)
    time.sleep(0.04)
    post(hwnd, WM_LBUTTONUP, 0, where)
    time.sleep(0.15)


def type_text(hwnd, text):
    if any(ord(c) < 32 for c in text):
        raise ValueError('Text has a line break or control character; use {"press": "Enter"} instead')
    units = text.encode('utf-16-le')
    for i in range(0, len(units), 2):
        post(hwnd, WM_CHAR, int.from_bytes(units[i:i + 2], 'little'), 1)
        time.sleep(0.004)


def press(hwnd, name):
    if name.casefold() not in KEYS:
        raise ValueError(f'{name!r} is not available in the background; use one of {sorted(KEYS)}')
    vk, scan, extended, char = KEYS[name.casefold()]
    data = 1 | scan << 16 | extended << 24
    post(hwnd, WM_KEYDOWN, vk, data)
    if char:
        post(hwnd, WM_CHAR, char, data)
    post(hwnd, WM_KEYUP, vk, data | 0xC0000000)
    time.sleep(0.05)


def look(hwnd, want=None):
    """Scan the window; Chrome builds its page tree on first request, so allow a retry."""
    elements, texts = desk.scan(hwnd, limit=900)
    if want is None:
        return elements, texts
    try:
        return desk.match(elements, want)
    except LookupError:
        time.sleep(0.6)
        return desk.match(desk.scan(hwnd, limit=900)[0], want)


FIELD_ROLES = ('edit', 'combobox', 'document')


def field(hwnd, target):
    """A text field by label. Prefers real fields over a same-named button (Outlook's "To"
    button opens the address book), and finds contenteditable boxes, which UIA reports as
    focusable groups that a normal scan skips."""
    elements = look(hwnd)[0]
    try:
        return desk.match([e for e in elements if e.role in FIELD_ROLES], target)
    except LookupError:
        pass
    wanted = str(target.get('name', target.get('text', ''))).casefold().strip()
    automation = desk._automation()
    found = automation.ElementFromHandle(hwnd).FindAll(4, automation.CreatePropertyCondition(desk.P_FOCUSABLE, True))
    groups = []
    for index in range(found.Length if found else 0):
        raw = found.GetElement(index)
        try:
            role = desk.TYPES.get(raw.CurrentControlType, 'other')
            name = (raw.CurrentName or '').strip()
            if role in ('group', 'pane', 'custom') and name.casefold() == wanted and not raw.CurrentIsOffscreen:
                rect = desk._rect(raw.GetCurrentPropertyValue(desk.P_RECT))
                if rect[2] > rect[0] and rect[3] > rect[1]:
                    groups.append(desk.Element(raw, role, name, '', rect, True, [], raw.CurrentAutomationId or ''))
        except Exception:
            continue
    if groups:
        return groups[min(int(target.get('nth', 0)), len(groups) - 1)]
    return desk.match(elements, target)


def caret_point(element):
    """Where to click to put the caret in a field: the middle of a one-line box, but the first
    line of a tall one, so typing starts at the top of a message body, not below its signature."""
    left, top, right, bottom = element.rect
    if element.role in FIELD_ROLES + ('group',) and bottom - top > 60:
        return left + 12, top + 12
    return element.center


def pick_suggestion(hwnd, text, before):
    """Pickers like Outlook's To box keep typed text as a draft until a suggestion is chosen.
    Choose the new suggestion that names exactly what was typed, if one shows up."""
    wanted, deadline = text.casefold().strip(), time.monotonic() + 2.5
    while time.monotonic() < deadline:
        time.sleep(0.25)
        for element in look(hwnd)[0]:
            if (element.role in INVOKABLE and element.name not in before
                    and wanted in element.name.casefold() and desk.invoke(element)):
                time.sleep(0.3)
                return element.name
    return None


CONTACT_FILE = Path.home() / '.quickcontrol' / 'contact.json'


def contact(key):
    """His own details for forms, kept outside the repo: {"fill": "Email", "contact": "email"}."""
    data = json.loads(CONTACT_FILE.read_text(encoding='utf-8')) if CONTACT_FILE.exists() else {}
    if key not in data:
        raise KeyError(f'No "{key}" in {CONTACT_FILE}; there: {sorted(data)}')
    return str(data[key])


def run_step(hwnd, step, sink=None):
    sink = sink or hwnd  # Where input is posted; hwnd is still the window that is read.
    def find(key):
        target = step[key]
        return look(hwnd, target if isinstance(target, dict) else {'name': str(target)})
    if 'click' in step:
        element = find('click')
        if not element.enabled:
            raise RuntimeError(f'"{element.name}" is disabled')
        if element.role in INVOKABLE:
            GHOST.go(*element.center, press=True)
            if desk.invoke(element):
                time.sleep(0.15)
                return f'pressed {element.role} "{element.name}"'
        click_at(sink, *caret_point(element))
        return f'clicked {element.role} "{element.name}"'
    if 'click_at' in step:
        x, y = step['click_at']
        click_at(sink, int(x), int(y))
        return f'clicked at {x},{y}'
    if 'fill' in step:
        element = field(hwnd, step['fill'] if isinstance(step['fill'], dict) else {'name': str(step['fill'])})
        text = contact(step['contact']) if 'contact' in step else str(step.get('text', ''))
        click_at(sink, *caret_point(element))  # Put the caret here, or a later Enter goes elsewhere.
        desk.set_value(element, text)
        time.sleep(0.1)
        if (desk.current_value(element) or '').strip() == text.strip():
            press(sink, 'End')
            return f'filled "{element.name}"'
        if (desk.current_value(element) or '').strip():
            raise RuntimeError(f'"{element.name}" already has text that cannot be replaced in the background')
        before = {e.name for e in look(hwnd)[0]}
        type_text(sink, text)
        if element.role not in FIELD_ROLES:
            chosen = pick_suggestion(hwnd, text, before)
            if chosen:
                return f'typed into "{element.name}" and chose "{chosen}"'
        return f'typed into "{element.name}"'
    if 'type' in step:
        type_text(sink, str(step['type']))
        return 'typed text'
    if 'press' in step:
        press(sink, str(step['press']))
        return f'pressed {step["press"]}'
    if 'scroll' in step:
        rect = wintypes.RECT()
        ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
        x, y = step.get('at') or ((rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2)
        if user32.GetAncestor(user32.WindowFromPoint(wintypes.POINT(x, y)), 2) != hwnd:
            # Chrome hands wheel messages to whatever window is on top there.
            raise RuntimeError('another window covers that spot, so scrolling would move the wrong window')
        GHOST.go(x, y)
        notch = 120 if step['scroll'] == 'up' else -120
        for _ in range(int(step.get('times', 3))):
            post(sink, WM_MOUSEWHEEL, (notch & 0xFFFF) << 16, ((y & 0xFFFF) << 16) | (x & 0xFFFF))
            time.sleep(0.03)
        return f'scrolled {step["scroll"]}'
    if 'wait' in step:
        want, deadline = str(step['wait']).casefold(), time.monotonic() + min(float(step.get('timeout', 10)), 30)
        while True:
            try:
                elements, texts = look(hwnd)
            except Exception:  # The page tree is being replaced during a navigation.
                elements, texts = [], []
            if want in ' '.join([desk.window_title(hwnd), *texts, *(e.name + ' ' + e.value for e in elements)]).casefold():
                return f'saw "{step["wait"]}"'
            if time.monotonic() > deadline:
                raise RuntimeError(f'"{step["wait"]}" did not appear')
            time.sleep(0.2)
    raise ValueError(f'Unknown step {step}')


def run(title, steps, max_text, stopped=lambda: False):
    if not title:
        return 'Windows on the second monitor: ' + ' | '.join(n for _, n in secondary_windows())
    hwnd, log = target_window(title), []
    sink = input_window(hwnd)
    if steps:
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE)
        try:
            for i, step in enumerate(steps, 1):
                try:
                    if stopped():
                        raise RuntimeError('stopped by double-Escape')
                    if off_limits(hwnd):
                        raise RuntimeError('the window moved to the main monitor')
                    log.append(f'{i}. {run_step(hwnd, step, sink)}')
                except Exception as error:
                    log.append(f'{i}. FAILED: {error}. {len(steps) - i} later steps not run.')
                    break
            time.sleep(0.2)
        finally:
            if not style & WS_EX_NOACTIVATE:
                now = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                user32.SetWindowLongW(hwnd, GWL_EXSTYLE, now & ~WS_EX_NOACTIVATE)
    elements, texts = look(hwnd)
    return '\n'.join([*log, desk.describe(elements, texts, desk.window_title(hwnd), max_text)])


def register(mcp, *, get_desktop, get_analytics):
    from mcp.types import ToolAnnotations
    from windows_mcp.desktop.control import get_controller
    from windows_mcp.infrastructure import thread_affinity

    @mcp.tool(name=TOOL, description=(
        'QuickControl: PREFERRED way to work while the person uses the computer. Reads and operates a '
        'window on the SECOND monitor without moving the mouse, taking keyboard focus or blocking their '
        'input (a drawn blue cursor shows the work); refuses windows on the main monitor unless it is the only monitor. window = part of its title (omit to list windows). '
        'Omit steps to just read it. Steps run in order and stop at the first failure: {"click": "label"} | '
        '{"click_at": [x, y]} (screen pixels) | {"fill": "field label", "text": "..."} (also To/Cc pickers; a matching suggestion is chosen) (or "contact": email/phone/first_name/last_name/full_name for his saved details) | {"type": "..."} (into the focused field: click a body first, which puts the caret on its first line) | '
        '{"press": "Enter"} (no Ctrl/Alt shortcuts) | {"scroll": "down", "times": 3} | '
        '{"wait": "text", "timeout": 10}. A label may be {"name": "...", "role": "button", "nth": 0}. '
        'Returns the window\'s new state.'),
        annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True,
                                    idempotentHint=False, openWorldHint=True))
    async def background(window: str | None = None, steps: list[dict] | None = None, max_text: int = 1500) -> str:
        controller = get_controller()
        return await thread_affinity.run_uia_affine(
            run, window, steps, max_text, lambda: controller.status()['state'] in ('user', 'takeover_pending'))


def install():
    from windows_mcp import tools
    from windows_mcp.tools import control_notifications as notes
    module = sys.modules[__name__]
    if module not in tools._MODULES:
        tools._MODULES.append(module)
    middleware = next(c for c in vars(notes).values() if isinstance(c, type)
                      and c.__module__ == notes.__name__ and 'on_call_tool' in vars(c))
    original = middleware.on_call_tool
    if getattr(original, '_quickcontrol_background', False):
        return

    async def on_call_tool(self, context, call_next):
        if context.message.name == TOOL:
            return await call_next(context)
        return await original(self, context, call_next)
    on_call_tool._quickcontrol_background = True
    middleware.on_call_tool = on_call_tool
