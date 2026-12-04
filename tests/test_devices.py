from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from devices import SINK, choose, device_index, options, read_settings, save_settings


class DeviceSelection(unittest.TestCase):
    devices = [
        {"name": "USB", "index": 3, "max_input_channels": 1, "max_output_channels": 0},
        {"name": "USB Monitor", "index": 5, "max_input_channels": 0, "max_output_channels": 2},
        {"name": SINK, "index": 2, "max_input_channels": 16, "max_output_channels": 16},
    ]

    def test_virtual_sink_is_excluded_from_choices(self):
        self.assertEqual(options(self.devices, "input"), ["USB"])
        self.assertEqual(options(self.devices, "output"), ["USB Monitor"])

    def test_selection_survives_portaudio_reordering(self):
        self.assertEqual(device_index(self.devices[::-1], "USB", "input"), 3)
        with self.assertRaisesRegex(ValueError, "disconnected"):
            device_index(self.devices, "USB", "output")
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            device_index(self.devices * 2, "USB", "input")

    @patch("builtins.print")
    @patch("builtins.input", return_value="")
    def test_guide_defaults_off(self, _input, _print):
        self.assertIsNone(choose("Guide", ["Camera"], optional=True))

    def test_settings_can_round_trip_unicode_and_replace_an_old_choice(self):
        config = {"microphone": "RØDE", "speakers": "USB Monitor", "guide": "Camera"}
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "settings/devices.json"
            self.assertIsNone(read_settings(path))
            save_settings(config, path)
            self.assertEqual(read_settings(path), config)
            config["guide"] = None
            save_settings(config, path)
            self.assertEqual(read_settings(path), config)
            self.assertEqual(list(path.parent.iterdir()), [path])
