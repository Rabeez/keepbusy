import subprocess
import threading
import unittest
from argparse import Namespace
from contextlib import nullcontext
from unittest.mock import Mock, patch

import main


class KeepAwakeTests(unittest.TestCase):
    def test_caffeinate_flags_and_cleanup(self):
        for display, flags in [(False, "-i"), (True, "-di")]:
            with self.subTest(display=display), patch.object(main.subprocess, "Popen") as start:
                proc = start.return_value
                proc.poll.return_value = None
                with main._caffeinate(display) as running:
                    assert running is proc
                    start.assert_called_once_with(
                        [main.CAFFEINATE, flags, "-w", str(main.os.getpid())],
                        start_new_session=True,
                    )
                proc.terminate.assert_called_once()
                proc.wait.assert_called_once_with(timeout=5)

    def test_activity_posts_at_current_position_only_after_idle(self):
        point = Namespace(x=321.0, y=123.0)
        with (
            patch.object(main, "CoreGraphics") as quartz,
            patch.object(main, "_post_mouse_moved") as post,
        ):
            quartz.CGEventSourceSecondsSinceLastEventType.side_effect = [
                0, main.DISPLAY_ACTIVITY_SECONDS,
            ]
            quartz.CGEventGetLocation.return_value = point
            main._refresh_gui_activity()
            post.assert_not_called()
            main._refresh_gui_activity()
            post.assert_called_once_with((321.0, 123.0))

    def test_quiet_awake_reasserts_sleep_override(self):
        stop = Mock(spec=threading.Event)
        stop.is_set.side_effect = [False, False, True]
        with (
            patch.object(main, "_lid_sleep_override", return_value=nullcontext()),
            patch.object(main, "active_session", return_value=nullcontext()),
            patch.object(main, "_sleep_disabled", side_effect=[False, True]),
            patch.object(main, "_set_disablesleep") as set_sleep,
            patch.object(main.time, "monotonic", side_effect=[0, 0, 0, 0, 11, 11]),
            patch.object(main, "console"),
        ):
            main.run_awake(Namespace(quiet=True, keep_display=False), stop)
            set_sleep.assert_called_once_with(1)

    def test_awake_display_does_not_change_sleep_without_input_access(self):
        with (
            patch.object(main, "_require_gui_input", side_effect=SystemExit("denied")),
            patch.object(main, "_lid_sleep_override") as override,
        ):
            with self.assertRaisesRegex(SystemExit, "denied"):  # noqa: PT027 — stdlib tests
                main.run_awake(Namespace(quiet=True, keep_display=True), threading.Event())
            override.assert_not_called()

    def test_failed_caffeinate_is_reported(self):
        proc = Mock(spec=subprocess.Popen)
        proc.poll.return_value = 1
        with self.assertRaisesRegex(SystemExit, "caffeinate exited unexpectedly"):  # noqa: PT027
            main._check_caffeinate(proc)


if __name__ == "__main__":
    unittest.main()
