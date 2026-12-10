import unittest

from notifications.telegram import send_telegram


class _Logger:
    def __init__(self):
        self.errors = []
        self.infos = []

    def error(self, message):
        self.errors.append(message)

    def info(self, message):
        self.infos.append(message)


class TelegramClientTests(unittest.TestCase):
    def setUp(self):
        self.logger = _Logger()
        self.calls = []

        def http_post(url, **kwargs):
            self.calls.append((url, kwargs))
            return type("Response", (), {"json": lambda self: {"ok": True}})()

        self.http_post = http_post

    def test_missing_credentials_do_not_send_request(self):
        result = send_telegram(
            "hello",
            token="",
            chat_id="123",
            disclaimer=" disclaimer",
            http_post=self.http_post,
            logger=self.logger,
        )
        self.assertFalse(result)
        self.assertEqual(self.calls, [])
        self.assertIn("brak TELEGRAM_TOKEN", self.logger.errors[0])

    def test_success_sends_markdown_payload_with_disclaimer(self):
        result = send_telegram(
            "hello",
            token="secret",
            chat_id="123",
            disclaimer=" disclaimer",
            http_post=self.http_post,
            logger=self.logger,
        )
        self.assertTrue(result)
        self.assertEqual(
            self.calls,
            [(
                "https://api.telegram.org/botsecret/sendMessage",
                {
                    "json_payload": {
                        "chat_id": "123",
                        "text": "hello disclaimer",
                        "parse_mode": "Markdown",
                    },
                    "timeout": 10,
                    "retries": 3,
                },
            )],
        )
        self.assertTrue(self.logger.infos)

    def test_disclaimer_can_be_disabled(self):
        send_telegram(
            "hello",
            token="secret",
            chat_id="123",
            disclaimer=" disclaimer",
            http_post=self.http_post,
            logger=self.logger,
            add_disclaimer=False,
        )
        self.assertEqual(self.calls[0][1]["json_payload"]["text"], "hello")

    def test_missing_http_response_returns_false(self):
        result = send_telegram(
            "hello", token="secret", chat_id="123", disclaimer="",
            http_post=lambda *args, **kwargs: None, logger=self.logger,
        )
        self.assertFalse(result)
        self.assertIn("brak poprawnej odpowiedzi HTTP", self.logger.errors[0])

    def test_invalid_json_response_returns_false(self):
        class Response:
            def json(self):
                raise ValueError("invalid json")

        result = send_telegram(
            "hello", token="secret", chat_id="123", disclaimer="",
            http_post=lambda *args, **kwargs: Response(), logger=self.logger,
        )
        self.assertFalse(result)
        self.assertIn("nie można odczytać JSON", self.logger.errors[0])

    def test_api_rejection_returns_false(self):
        class Response:
            def json(self):
                return {"ok": False, "description": "chat not found"}

        result = send_telegram(
            "hello", token="secret", chat_id="123", disclaimer="",
            http_post=lambda *args, **kwargs: Response(), logger=self.logger,
        )
        self.assertFalse(result)
        self.assertIn("chat not found", self.logger.errors[0])

    def test_http_exception_is_logged_and_returns_false(self):
        def fail(*args, **kwargs):
            raise RuntimeError("network down")

        result = send_telegram(
            "hello", token="secret", chat_id="123", disclaimer="",
            http_post=fail, logger=self.logger,
        )
        self.assertFalse(result)
        self.assertIn("network down", self.logger.errors[0])


if __name__ == "__main__":
    unittest.main()
