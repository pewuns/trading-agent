import base64
import struct
import unittest
import zlib
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import Mock, patch

from scripts.groq_connectivity_test import make_test_png, parse_error, run_check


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

    @patch("scripts.groq_connectivity_test.requests.post")
    def test_text_check_reserves_tokens_for_reasoning_and_requests_visible_answer(self, post):
        response = Mock(status_code=200)
        response.json.return_value = {
            "choices": [{"message": {"content": "GROQ_TEXT_OK"}, "finish_reason": "stop"}],
            "usage": {"total_tokens": 30},
        }
        post.return_value = response
        output = StringIO()

        with redirect_stdout(output):
            result = run_check(
                "text", "openai/gpt-oss-120b",
                [{"role": "user", "content": "Reply with exactly: GROQ_TEXT_OK"}],
                {"Authorization": "Bearer test"}, "https://example.test"
            )

        self.assertTrue(result)
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["max_completion_tokens"], 512)
        self.assertEqual(payload["reasoning_effort"], "low")
        self.assertFalse(payload["include_reasoning"])
        self.assertNotIn("max_tokens", payload)

    @patch("scripts.groq_connectivity_test.requests.post")
    def test_empty_text_response_reports_finish_reason_and_reasoning_usage(self, post):
        response = Mock(status_code=200)
        response.json.return_value = {
            "choices": [{
                "message": {"content": ""},
                "finish_reason": "length",
            }],
            "usage": {
                "total_tokens": 512,
                "completion_tokens_details": {"reasoning_tokens": 512},
            },
        }
        post.return_value = response
        output = StringIO()

        with redirect_stdout(output):
            result = run_check(
                "text", "openai/gpt-oss-120b",
                [{"role": "user", "content": "Reply with exactly: GROQ_TEXT_OK"}],
                {"Authorization": "Bearer test"}, "https://example.test"
            )

        self.assertFalse(result)
        self.assertIn("finish_reason=length", output.getvalue())
        self.assertIn("reasoning_tokens=512", output.getvalue())


if __name__ == "__main__":
    unittest.main()
