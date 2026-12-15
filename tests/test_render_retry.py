import unittest
from unittest.mock import Mock
from scripts.retry_remotion import is_transient_render_error, run_with_retry


class RenderRetryTests(unittest.TestCase):
    def test_recognizes_transient_browser_and_network_failures(self):
        self.assertTrue(is_transient_render_error("Error: Target closed"))
        self.assertTrue(is_transient_render_error("net::ERR_CONNECTION_RESET (ECONNRESET)"))

    def test_does_not_retry_deterministic_props_error(self):
        runner = Mock(return_value=Mock(returncode=1, stdout="Invalid props: missing scenes"))
        sleeper = Mock()
        result = run_with_retry(["npx", "remotion"], "out/video.mp4",
                                runner=runner, sleeper=sleeper)
        self.assertEqual(result, 1)
        self.assertEqual(runner.call_count, 1)
        sleeper.assert_not_called()

    def test_retries_transient_failure_once_then_passes(self):
        runner = Mock(side_effect=[
            Mock(returncode=1, stdout="Error: Target closed"),
            Mock(returncode=0, stdout="Render complete"),
        ])
        sleeper = Mock()
        result = run_with_retry(["npx", "remotion"], "out/video.mp4",
                                runner=runner, sleeper=sleeper)
        self.assertEqual(result, 0)
        self.assertEqual(runner.call_count, 2)
        sleeper.assert_called_once_with(3.0)

    def test_stops_after_retry_limit(self):
        runner = Mock(return_value=Mock(returncode=1, stdout="Browser disconnected"))
        sleeper = Mock()
        result = run_with_retry(["npx", "remotion"], "out/video.mp4",
                                max_attempts=2, runner=runner, sleeper=sleeper)
        self.assertEqual(result, 1)
        self.assertEqual(runner.call_count, 2)
        sleeper.assert_called_once_with(3.0)

    def test_rejects_unbounded_retry_configuration(self):
        with self.assertRaises(ValueError):
            run_with_retry(["npx", "remotion"], "out/video.mp4",
                           max_attempts=9)


if __name__ == "__main__":
    unittest.main()
