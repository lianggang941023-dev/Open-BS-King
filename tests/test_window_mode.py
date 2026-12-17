import unittest
from unittest.mock import Mock, patch

from quant_terminal import win_caption as cap


class WindowModeTest(unittest.TestCase):
    def setUp(self):
        self.api = Mock()
        self.api.GetClassNameW.side_effect = lambda h, buf, n: setattr(buf, 'value', 'Chrome_WidgetWin_1')
        self.api.GetWindowTextW.side_effect = lambda h, buf, n: setattr(buf, 'value', cap.TARGET_TITLE)
        patcher = patch.object(cap, '_load', return_value=self.api)
        patcher.start()
        self.addCleanup(patcher.stop)

    def apply(self, style):
        self.api.GetWindowLongW.return_value = style
        cap.enforce_maximized(123)

    def test_only_restore_normal_terminal(self):
        self.apply(cap.WS_CAPTION | cap.WS_MAXIMIZEBOX)
        self.api.PostMessageW.assert_called_once_with(123, 0x112, 0xF030, 0)
        self.api.SetWindowLongW.assert_not_called()

    def test_preserve_minimize_button(self):
        self.apply(0x17cf0000)
        self.api.SetWindowLongW.assert_called_once_with(123, -16, 0x17ce0000)
        self.api.PostMessageW.assert_not_called()

    def test_skip_minimized_fullscreen_and_other_windows(self):
        for style in (0x36ce0000, 0x170a0000, 0x17ce0000):
            self.apply(style)
        self.api.GetWindowTextW.side_effect = lambda h, buf, n: setattr(buf, 'value', 'Other')
        self.apply(cap.WS_CAPTION)
        self.api.PostMessageW.assert_not_called()
        self.api.SetWindowLongW.assert_not_called()
