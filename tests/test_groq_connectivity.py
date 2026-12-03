import base64
import struct
import unittest
import zlib
from unittest.mock import Mock

from scripts.groq_connectivity_test import make_test_png, parse_error


class GroqConnectivityDiagnosticsTests(unittest.TestCase):
    def test_generated_image_is_a_valid_png_with_expected_dimensions(self):
        image = make_test_png(64, 48)
        self.assertEqual(image[:8], b"\x89PNG\r\n\x1a\n")
        length = struct.unpack(">I", image[8:12])[0]
        self.assertEqual(image[12:16], b"IHDR")
        width, height = struct.unpack(">II", image[16:24])
        self.assertEqual((width, height), (64, 48))
        self.assertEqual(length, 13)

    def test_rejects_unreasonable_image_dimensions(self):
        with self.assertRaises(ValueError):
            make_test_png(0, 64)

    def test_extracts_actionable_api_message_and_redacts_key(self):
        response = Mock()
        response.json.return_value = {
            "error": {"code": "invalid_image", "message": "bad image token-secret"}
        }
        code, message = parse_error(response, "token-secret")
        self.assertEqual(code, "invalid_image")
        self.assertIn("bad image", message)
        self.assertNotIn("token-secret", message)


if __name__ == "__main__":
    unittest.main()
