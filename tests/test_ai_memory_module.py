import json
import os
import tempfile
import unittest
from datetime import datetime, timezone

from ai.memory import AIMemory


class AIMemoryTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.temp_dir.name, "ai_memory.json")
        self.now = datetime(2026, 12, 10, 12, 30, tzinfo=timezone.utc)

        class Logger:
            def __init__(self):
                self.warnings = []
                self.errors = []

            def warning(self, message):
                self.warnings.append(message)

            def error(self, message):
                self.errors.append(message)

        self.logger = Logger()
        self.memory = AIMemory(
            self.path, logger=self.logger, timestamp_fn=lambda: self.now
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_missing_file_uses_empty_lessons(self):
        self.assertEqual(self.memory.memory, {"lessons": []})

    def test_add_lesson_persists_timestamp_and_unicode(self):
        self.memory.add_lesson("Rynek zmienił trend — obserwować wolumen")
        with open(self.path, encoding="utf-8") as handle:
            payload = json.load(handle)
        self.assertEqual(payload["lessons"], [{
            "timestamp": self.now.isoformat(),
            "lesson": "Rynek zmienił trend — obserwować wolumen",
        }])

    def test_keeps_only_last_500_lessons(self):
        for index in range(505):
            self.memory.add_lesson(f"lesson-{index}")
        self.assertEqual(len(self.memory.memory["lessons"]), 500)
        self.assertEqual(self.memory.memory["lessons"][0]["lesson"], "lesson-5")
        self.assertEqual(self.memory.memory["lessons"][-1]["lesson"], "lesson-504")

    def test_context_uses_last_15_and_truncates_each_lesson(self):
        self.memory.memory["lessons"] = [
            {"lesson": f"lesson-{index}-" + ("x" * 250)}
            for index in range(20)
        ]
        context = self.memory.get_context()
        self.assertNotIn("lesson-4-", context)
        self.assertIn("lesson-5-", context)
        self.assertIn("lesson-19-", context)
        self.assertNotIn("x" * 201, context)

    def test_empty_context_message_is_unchanged(self):
        self.assertEqual(self.memory.get_context(), "Brak wcześniejszych lekcji.")

    def test_malformed_file_logs_warning_and_falls_back(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("{broken")
        loaded = AIMemory(
            self.path, logger=self.logger, timestamp_fn=lambda: self.now
        )
        self.assertEqual(loaded.memory, {"lessons": []})
        self.assertEqual(len(self.logger.warnings), 1)


if __name__ == "__main__":
    unittest.main()
