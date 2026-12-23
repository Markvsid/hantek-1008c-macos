import struct
import unittest
from unittest.mock import Mock, patch
import scope


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.unit = scope.Instrument()
        self.unit.fast = True
        self.gains = [1, 0.125, 0.02, 1] * 2
        self.unit.settings = 500, self.gains
        self.unit.device = Mock(fast=True)
        self.unit.device.read_burst_bytes.return_value = (
            struct.pack("<8H", 0, 4095, 2048, 2000, 100, 500, 900, 2300) * 500
        )

    def test_binary_and_json(self):
        data = self.unit.capture(500, self.gains)
        self.assertEqual(len(data), 8080)
        parsed = scope.legacy_frame(data, 500, self.gains)
        self.assertEqual(parsed["clip"], [True, True] + [False] * 6)
        self.assertEqual(
            parsed["v"][2], [round((2048 - scope.BASE[0.02][2]) * 0.0002, 8)] * 500
        )
        self.assertEqual(struct.unpack_from("<d", data, 72)[0], 1)

    def test_reject_invalid_adc(self):
        for packet in (b"", b"\xff" * 8000):
            self.unit.device.read_burst_bytes.return_value = packet
            with self.assertRaises(IOError):
                self.unit._read(500, self.gains)

    def test_retry_in_safe_mode(self):
        with (
            patch.object(self.unit, "_read", side_effect=[IOError(), b"ok"]),
            patch.object(self.unit, "release"),
        ):
            self.assertEqual(self.unit.capture(500, self.gains), b"ok")
            self.assertFalse(self.unit.fast)

    def test_prefetch_isolation(self):
        with patch.object(scope, "scope") as usb:
            usb.capture.side_effect = range(10)
            with scope.ScopeServer(("127.0.0.1", 0), scope.Handler) as server:
                self.assertEqual(server.acquire(500, self.gains, "live"), 0)
                self.assertEqual(server.acquire(500, self.gains, "live"), 1)
                self.assertEqual(server.acquire(100, self.gains, "live"), 3)
                self.assertEqual(server.acquire(100, self.gains, "new"), 5)
                self.assertEqual(server.acquire(100, self.gains), 7)
                self.assertEqual(server.acquire(100, self.gains), 8)


if __name__ == "__main__":
    unittest.main()
