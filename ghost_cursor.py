"""A second, drawn cursor that shows where background work is happening.

It is only a picture: click-through, never focused, not in the taskbar. The real
mouse is never read or moved. One thread owns the window and animates it.
"""
from __future__ import annotations

import logging
import queue
import threading
import time
import ctypes
from ctypes import wintypes

from glide import glide_path

SIZE, TIP = 72, 24       # bitmap size, and where the arrow's point sits inside it
LINGER = 12.0            # seconds it stays after the last action
GLIDE_MS = 550
BLUE = (45, 145, 255)
ARROW = [(0, 0), (0, 22), (5.2, 17.2), (8.6, 25), (12.6, 23.3), (9.3, 15.6), (16.4, 15.6)]
log = logging.getLogger(__name__)


def picture(pressed=False):
    from PIL import Image, ImageDraw, ImageFilter
    scale = 4
    big = SIZE * scale
    points = [((TIP + x) * scale, (TIP + y) * scale) for x, y in ARROW]
    glow = Image.new('RGBA', (big, big), (*BLUE, 0))
    draw = ImageDraw.Draw(glow)
    if pressed:
        r, c = 15 * scale, TIP * scale
        draw.ellipse((c - r, c - r, c + r, c + r), fill=(*BLUE, 150))
    draw.polygon(points, fill=(*BLUE, 200))
    glow = glow.filter(ImageFilter.GaussianBlur((2 if pressed else 5) * scale))
    draw = ImageDraw.Draw(glow)
    draw.line([*points, points[0], points[1]], fill=(255, 255, 255, 255), width=3 * scale, joint='curve')
    draw.polygon(points, fill=(*BLUE, 255))
    return glow.resize((SIZE, SIZE), Image.LANCZOS)


class Ghost:
    def __init__(self):
        self.jobs = queue.Queue()
        self.thread = None
        self.broken = False

    def go(self, x, y, press=False):
        """Glide to a screen point and return on arrival. Never fails the caller."""
        if self.broken:
            return
        if not self.thread or not self.thread.is_alive():
            self.thread = threading.Thread(target=self._run, name='ghost-cursor', daemon=True)
            self.thread.start()
        arrived = threading.Event()
        self.jobs.put((int(x), int(y), press, arrived))
        arrived.wait(2)

    def _run(self):
        layers = []
        try:
            from windows_mcp.desktop.control_overlay import _Layer
            from windows_mcp.desktop.overlay_bitmap import premultiplied_bgra
            user32 = ctypes.WinDLL('user32')
            user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
            message = wintypes.MSG()
            for pressed in (False, True):
                layer = _Layer(0, 0, SIZE, SIZE, premultiplied_bgra(picture(pressed), 1.0), f'ghost{pressed:d}')
                user32.SetWindowDisplayAffinity(layer.hwnd, 0)  # Let recordings show it.
                layers.append(layer)
            arrow, pulse = layers
            at, shown, last = None, False, time.monotonic()

            def pump():
                while user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
                    user32.DispatchMessageW(ctypes.byref(message))

            while True:
                pump()
                try:
                    x, y, press, arrived = self.jobs.get(timeout=0.05)
                except queue.Empty:
                    if shown and time.monotonic() - last > LINGER:
                        arrow.hide()
                        shown = False
                    continue
                try:
                    if at is None:
                        at = (x - 260, y - 160)
                    if not shown:
                        arrow.move(at[0] - TIP, at[1] - TIP)
                        arrow.show()
                        shown = True
                    points, delay = glide_path(at, (x, y), GLIDE_MS)
                    for px, py in points:
                        arrow.move(px - TIP, py - TIP)
                        pump()
                        time.sleep(delay)
                    arrow.move(x - TIP, y - TIP)
                    at, last = (x, y), time.monotonic()
                finally:
                    arrived.set()
                if press:
                    pulse.move(x - TIP, y - TIP)
                    pulse.show()
                    time.sleep(0.14)
                    pulse.hide()
        except Exception:
            self.broken = True
            log.warning('ghost cursor unavailable', exc_info=True)
        finally:
            for layer in layers:
                layer.close()
            while not self.jobs.empty():
                self.jobs.get_nowait()[3].set()


GHOST = Ghost()
