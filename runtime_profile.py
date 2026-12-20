"""Adapt Windows MCP at process startup without changing installed package files."""
import ctypes
import functools
import inspect
import time

from control_policy import default_displays


def _next_hook(code, wparam, lparam):
    return ctypes.windll.user32.CallNextHookEx(None, code, wparam, lparam)


def install():
    from windows_mcp.desktop import control_hooks as hooks
    from windows_mcp.desktop import control_overlay, control_overlay_art
    from windows_mcp.desktop.service import Desktop
    from windows_mcp.tools import snapshot

    if getattr(hooks, '_quickcontrol_installed', False):
        return
    original_state = Desktop.get_state
    original_register = snapshot.register
    signature = inspect.signature(original_state)
    if not {'display_indices', 'region'}.issubset(signature.parameters):
        raise RuntimeError('Unsupported Windows MCP get_state API; QuickControl profile not installed')

    @functools.wraps(original_state)
    def get_state(*args, **kwargs):
        bound = signature.bind(*args, **kwargs)
        selected = bound.arguments.get('display_indices')
        region = bound.arguments.get('region')
        if selected is None and region is None:
            bound.arguments['display_indices'] = default_displays(
                bound.arguments['self'].get_displays(), selected, region)
        return original_state(*bound.args, **bound.kwargs)

    def register(mcp, **kwargs):
        class Registrar:
            def tool(self, **metadata):
                if metadata.get('name') in ('Screenshot', 'Snapshot'):
                    description = metadata.get('description', '').replace(
                        'omit it to keep the default full-desktop behavior',
                        'omit it to capture the primary display')
                    metadata['description'] = description + (
                        ' QuickControl defaults to the primary display. '
                        'Use display=[1] for another display or display=[0,1] for both. '
                        'Explicit region coordinates override the default display.')
                return mcp.tool(**metadata)
        return original_register(Registrar(), **kwargs)

    # Never freeze his mouse or keyboard: the hooks only pass input through.
    # Real-input tools are blocked by a Claude Code hook; Background has its own cursor.
    hooks.physical_key = lambda owner, code, wparam, lparam: _next_hook(code, wparam, lparam)
    hooks.physical_mouse = lambda owner, code, wparam, lparam: _next_hook(code, wparam, lparam)
    hooks.raw_input = lambda owner, lparam: None
    # No edge glow and no screenshot flash; the Background cursor is the only indicator.
    import os
    os.environ['WINDOWS_MCP_DISABLE_FLASH'] = '1'
    control_overlay.start = lambda: None
    control_overlay.stop = lambda: None
    control_overlay.set_active = lambda active, *, generation=None: True
    control_overlay.set_pending = lambda pending, *, generation=None: True
    control_overlay.is_healthy = lambda: True
    Desktop.get_state = get_state
    snapshot.register = register
    # The edge indicator is off above; this only drops the old shortcut panel art.
    control_overlay._notice_bitmap = lambda width: None
    control_overlay_art._notice_bitmap = control_overlay._notice_bitmap
    try:
        from windows_mcp.desktop import control  # noqa: F401  (absent in unit-test stubs)
    except ImportError:
        control = None
    if control is not None:
        # No low-level mouse or keyboard hooks at all. Even pass-through hooks
        # froze his real input whenever this Python process stalled (12-16, twice).
        # Background posts its own input and needs no hooks.
        control.ControlCoordinator._install_hooks = lambda self, instance: None
        _escape_only_takeover()
        _stall_tolerant_watchdog()
    hooks._quickcontrol_installed = True


def _stall_tolerant_watchdog():
    """A short GIL or indicator stall stops input suppression instead of
    declaring an emergency. Upstream treated any 1 s hiccup (a large
    screenshot, a busy lock) as a fault: control went 'unavailable' and then
    'user' for 10 s even with nobody at the computer.
    """
    from windows_mcp.desktop import control as control_mod
    from windows_mcp.desktop.control import ControlCoordinator

    interactive = control_mod._interactive_desktop
    original_recover = ControlCoordinator._recover_after_rehook

    def watch(self):
        while True:
            self._release_requested.wait(0.25)
            self._release_requested.clear()
            if self._stop.is_set():
                return
            if self._emergency:
                self._mark_unavailable()
                continue
            now = time.monotonic()
            try:
                desktop_ok = interactive()
            except Exception:
                desktop_ok = False
            # Real faults (dead input thread, lock screen/UAC) still fail open.
            if not self._thread or not self._thread.is_alive() or not desktop_ok:
                self._fail_open()
                self._mark_unavailable()
                continue
            try:
                indicator_ok = self._health_probe is None or self._health_probe()
            except Exception:
                indicator_ok = False
            stalled = now - self._thread_beat > 1.0 or not indicator_ok
            if not self._lock.acquire(blocking=False):
                continue  # Not renewed, so suppression lapses at its deadline.
            try:
                if (not stalled and self._state == 'ai' and self._visual_armed
                        and not self._fast_takeover):
                    self._deadline = now + 1.0
                    self._suppress = True
                else:
                    self._suppress = False
            finally:
                self._lock.release()

    def recover(self):
        original_recover(self)
        # Upstream reopens in 'user' with a 10 s wait; nobody touched anything.
        with self._lock:
            if not self._emergency and self._state == 'user' and not self._fast_takeover:
                self._last_user = 0.0

    ControlCoordinator._watch = watch
    ControlCoordinator._recover_after_rehook = recover


def _escape_only_takeover():
    """Ordinary mouse/keyboard use never blocks or interrupts the AI.

    Only double-Escape (the 'hotkey' event) hands control back, followed by
    the usual 10 s cooldown measured from that Escape.
    """
    from windows_mcp.desktop.control import ControlCoordinator

    original_handle = ControlCoordinator._handle
    original_tick = ControlCoordinator._tick_locked

    def tick(self, now):
        real = self._last_physical_event
        self._last_physical_event = 0.0
        changed = False
        try:
            changed = original_tick(self, now)
        finally:
            self._last_physical_event = real
            if changed:
                self._visual_event_stamp = real
        return changed

    def handle(self, event):
        if event[0] not in ('key', 'point', 'raw'):
            return original_handle(self, event)
        now = time.monotonic()
        with self._lock:
            if self._emergency:
                changed = self._set_locked('unavailable')
            else:
                changed = self._tick_locked(now)
            result = self._snapshot_locked(now)
        if changed:
            self._notify(result)

    ControlCoordinator._tick_locked = tick
    ControlCoordinator._handle = handle
