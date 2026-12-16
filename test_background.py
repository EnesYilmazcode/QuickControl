import unittest
from unittest import mock

import qc_background as bg


class BackgroundTests(unittest.TestCase):
    def test_line_breaks_are_refused_before_anything_is_sent(self):
        with mock.patch.object(bg, 'post') as post:
            with self.assertRaises(ValueError):
                bg.type_text(1, 'one\ntwo')
            post.assert_not_called()

    def test_shortcuts_are_refused(self):
        with mock.patch.object(bg, 'post') as post:
            with self.assertRaises(ValueError):
                bg.press(1, 'ctrl+w')
            post.assert_not_called()

    def test_main_monitor_window_is_never_a_target(self):
        with mock.patch.object(bg, 'secondary_windows', return_value=[(7, 'Notes')]):
            self.assertEqual(bg.target_window('notes'), 7)
            with self.assertRaises(LookupError):
                bg.target_window('Question types')

    def test_plan_stops_on_failure_and_restores_the_window(self):
        with mock.patch.multiple(bg, target_window=mock.Mock(return_value=7), off_limits=mock.Mock(return_value=False),
                                 input_window=mock.Mock(return_value=7),
                                 look=mock.Mock(return_value=([], [])), user32=mock.Mock(),
                                 run_step=mock.Mock(side_effect=['ok', RuntimeError('no')])) as _:
            bg.user32.GetWindowLongW.side_effect = [0x100, 0x100 | bg.WS_EX_NOACTIVATE]
            text = bg.run('x', [{'press': 'Tab'}] * 3, 100)
            self.assertIn('2. FAILED: no. 1 later steps not run.', text)
            self.assertEqual(bg.user32.SetWindowLongW.call_args_list[-1].args[2], 0x100)


if __name__ == '__main__':
    unittest.main()
