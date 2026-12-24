"""impulse.triggerImpulse placeholder (SRV-13): an empty Dn_Impulse, and a captured reply wins over it."""
import unittest

from gamelab import wire
from gamelab.server.registry import FALLBACKS, HANDLERS
from tests.test_homestead import reply_to
from tests.test_server import client_frame


class Impulse(unittest.TestCase):
    def test_registered_as_a_fallback(self):
        self.assertIn("1101/3", HANDLERS)
        self.assertIn("1101/3", FALLBACKS)

    def test_empty_reply_without_a_capture(self):
        dn = reply_to(client_frame(1101, 3, b"", 9))
        self.assertEqual(dn[1], 9)
        self.assertEqual(wire.parse(dn[1101]), [(3, 2, b"")])  # impulse.triggerImpulse, empty Dn_Impulse

    def test_a_captured_reply_wins(self):
        captured = wire.f_bytes(1, wire.f_varint(1, 2))  # a Dn_Impulse with one queue
        dn = reply_to(client_frame(1101, 3, b"", 10), {"1101/3": ("1101/3", captured)})
        self.assertEqual(wire.parse(dn[1101]), [(3, 2, captured)])


if __name__ == "__main__":
    unittest.main()
