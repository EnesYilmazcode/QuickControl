"""Exercise hook adapters without installing hooks or touching a desktop."""
import ctypes
import sys
import time
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from runtime_profile import install


class KeyData(ctypes.Structure):
    _fields_ = [('vkCode', ctypes.c_uint32), ('flags', ctypes.c_uint32)]


class MouseData(ctypes.Structure):
    _fields_ = [('flags', ctypes.c_uint32)]


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.hooks = ModuleType('windows_mcp.desktop.control_hooks')
        self.original_key = self.hooks.physical_key = Mock(return_value=90)
        self.original_mouse = self.hooks.physical_mouse = Mock(return_value=91)
        self.original_raw = self.hooks.raw_input = Mock()
        self.hooks._KeyHookData = KeyData
        self.hooks._MouseHookData = MouseData
        class Desktop:
            def get_displays(self):
                return [SimpleNamespace(index=1, primary=True)]
            def get_state(self, use_vision=False, display_indices=None, region=None):
                return display_indices, region
        self.Desktop = Desktop
        desktop = ModuleType('windows_mcp.desktop')
        desktop.control_hooks = self.hooks
        desktop.control_overlay = SimpleNamespace(_notice_bitmap=Mock())
        desktop.control_overlay_art = SimpleNamespace(_notice_bitmap=Mock())
        self.desktop_module = desktop
        self.snapshot = SimpleNamespace(register=Mock())
        self.original_register = self.snapshot.register
        package = ModuleType('windows_mcp')
        package.desktop = desktop
        self.modules = patch.dict(sys.modules, {
            'windows_mcp': package, 'windows_mcp.desktop': desktop,
            'windows_mcp.desktop.service': SimpleNamespace(Desktop=Desktop),
            'windows_mcp.tools': SimpleNamespace(snapshot=self.snapshot),
        })
        self.modules.start()
        install()
        self.owner = SimpleNamespace(_state='ai', _emergency=False, _suppress=True,
            _visual_paused=False, _deadline=time.monotonic()+10, _generation=3,
            _fail_open=Mock(), _queue=Mock(), input_ledger=SimpleNamespace(block_new=Mock()))

    def tearDown(self):
        self.modules.stop()

    def key(self, vk, down=True, flags=0):
        data = KeyData(vkCode=vk, flags=flags)
        return self.hooks.physical_key(self.owner, 0, 0x100 if down else 0x101, ctypes.addressof(data))

    def test_physical_input_always_passes_through(self):
        with patch('runtime_profile._next_hook', return_value=0) as nxt:
            for state in ('ai', 'takeover_pending', 'ready', 'user'):
                self.owner._state = state
                self.assertEqual(self.key(65), 0)
                self.assertEqual(self.key(27, False), 0)
                data = MouseData(flags=0)
                self.assertEqual(self.hooks.physical_mouse(self.owner, 0, 0x201, ctypes.addressof(data)), 0)
            self.assertEqual(nxt.call_count, 12)
        self.assertIsNone(self.hooks.raw_input(self.owner, 123))
        self.owner._queue.assert_not_called()
        self.original_key.assert_not_called()
        self.original_mouse.assert_not_called()
        self.original_raw.assert_not_called()

    def test_edge_glow_and_flash_are_off(self):
        overlay = self.desktop_module.control_overlay
        self.assertTrue(overlay.set_active(True, generation=1))
        self.assertTrue(overlay.set_pending(True))
        self.assertTrue(overlay.is_healthy())
        self.assertIsNone(overlay.start())
        import os
        self.assertEqual(os.environ.get('WINDOWS_MCP_DISABLE_FLASH'), '1')

    def test_capture_defaults_overrides_and_banner(self):
        desktop = self.Desktop()
        self.assertEqual(desktop.get_state(), ([1], None))
        self.assertEqual(desktop.get_state(display_indices=[]), ([], None))
        self.assertEqual(desktop.get_state(display_indices=[0]), ([0], None))
        region = [1, 2, 100, 200]
        self.assertEqual(desktop.get_state(region=region), (None, region))
        self.assertIsNone(self.desktop_module.control_overlay._notice_bitmap(1920))

    def test_tool_help_reports_the_actual_default(self):
        mcp = SimpleNamespace(tool=Mock())
        self.snapshot.register(mcp, get_desktop=None, get_analytics=None)
        proxy = self.original_register.call_args.args[0]
        proxy.tool(name='Snapshot', description='omit it to keep the default full-desktop behavior')
        description = mcp.tool.call_args.kwargs['description']
        self.assertIn('primary display', description)
        self.assertNotIn('default full-desktop', description)


if __name__ == '__main__':
    unittest.main()
