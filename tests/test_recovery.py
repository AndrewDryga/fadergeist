from contextlib import contextmanager
from pathlib import Path
import sys
import importlib.util
import logging
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from recovery import RESTART, RecoveryMonitor, RestartAudioHost, StreamHealth


class RecoveryTests(unittest.TestCase):
    @patch('recovery.time.time', return_value=1000.)
    @patch('recovery.time.monotonic', return_value=100.)
    def test_wake_restarts_even_when_main_thread_resumes_first(self, monotonic, wall):
        monitor = RecoveryMonitor(lambda: 1)
        wall.return_value += 3600
        with self.assertRaisesRegex(RestartAudioHost, 'woke'):
            monitor.beat()

    def test_device_change_invalidates_cached_audio_handles(self):
        snapshot = Mock(side_effect=[10, 10, 20])
        monitor = RecoveryMonitor(snapshot)
        monitor.beat()
        with self.assertRaisesRegex(RestartAudioHost, 'devices changed'):
            monitor.beat()

    @patch('recovery.time.time', return_value=1000.)
    @patch('recovery.time.monotonic', return_value=100.)
    def test_watchdog_terminates_host_that_cannot_close_a_stream(self, monotonic, wall):
        exit_process = Mock()
        monitor = RecoveryMonitor(lambda: 1, exit_process)
        monotonic.return_value += 16
        wall.return_value += 16
        monitor.watch()
        exit_process.assert_called_once_with(RESTART)

    @patch('recovery.time.monotonic', return_value=100.)
    def test_silent_audio_is_healthy_but_stale_alignment_is_not(self, monotonic):
        health = StreamHealth()
        monotonic.return_value += 3.5
        health.touch('microphone')
        health.touch('output')
        with self.assertRaisesRegex(RestartAudioHost, 'aligned audio'):
            health.check()
        health.touch('aligned audio')
        health.check()

    @patch('recovery.time.monotonic', return_value=100.)
    def test_missing_microphone_or_output_callbacks_are_detected(self, monotonic):
        for stalled in ('microphone', 'output'):
            health = StreamHealth()
            monotonic.return_value += 4
            for name in health.progress:
                if name != stalled:
                    health.touch(name)
            with self.assertRaisesRegex(RestartAudioHost, stalled):
                health.check()

    @contextmanager
    def supervisor(self):
        native = SimpleNamespace(deskMicNeeded=Mock(return_value=1),
                                 deskMicPermission=Mock(return_value=3),
                                 deskAudioDevices=Mock(return_value=1),
                                 deskDeviceAvailable=Mock(), deskWaitForDevices=Mock())
        run = Mock(side_effect=RuntimeError('Internal PortAudio error'))
        entry = Path(__file__).resolve().parents[1] / 'app/on_demand.py'
        spec = importlib.util.spec_from_file_location('test_supervisor', entry)
        module = importlib.util.module_from_spec(spec)
        with tempfile.TemporaryDirectory() as temp, \
                patch('pathlib.Path.home', return_value=Path(temp)), \
                patch('ctypes.CDLL', return_value=native), \
                patch.dict(sys.modules, {'combined_mic': SimpleNamespace(run=run)}):
            try:
                spec.loader.exec_module(module)
                yield module, run
            finally:
                handler = getattr(module, 'handler', None)
                if handler is not None:
                    logging.getLogger('Fadergeist').removeHandler(handler)
                    handler.close()

    def test_failed_stream_open_exits_instead_of_retrying_stale_handles(self):
        with self.supervisor() as (module, run):
            self.assertEqual(module.supervise(Mock()), RESTART)
            run.assert_called_once()

    def test_standby_waits_for_primary_mic_and_sink_even_with_a_call_open(self):
        with self.supervisor() as (module, run):
            module.read_settings = Mock(return_value={'microphone': 'USB mic', 'guide': 'Optional webcam'})
            module.available.side_effect = [False, True, False, True, True]
            module.wait_for_dock()
            self.assertEqual(module.available.call_args_list, [
                ((b'USB mic', 1),), ((b'USB mic', 1),), ((b'BlackHole 16ch', 0),),
                ((b'USB mic', 1),), ((b'BlackHole 16ch', 0),),
            ])
            self.assertEqual(module.wait_for_change.call_count, 2)
            module.permission.assert_not_called()
            module.needed.assert_not_called()
            run.assert_not_called()
