"""Persistent lesson memory used by the AI analysis layer."""


class AIMemory:
    def __init__(self, file_path, logger, timestamp_fn):
        self.file_path = file_path
        self.logger = logger
        self.timestamp_fn = timestamp_fn
        self.memory = self.load()

    def load(self):
        import json
        import os

        try:
            if os.path.exists(self.file_path):
                with open(self.file_path, "r", encoding="utf-8") as handle:
                    return json.load(handle)
        except Exception as exc:
            self.logger.warning(f"Nie udało się wczytać {self.file_path}: {exc}")
        return {"lessons": []}

    def save(self):
        import json

        try:
            with open(self.file_path, "w", encoding="utf-8") as handle:
                json.dump(self.memory, handle, indent=2, ensure_ascii=False)
        except Exception as exc:
            self.logger.error(f"Nie udało się zapisać {self.file_path}: {exc}")

    def add_lesson(self, lesson):
        self.memory["lessons"].append({
            "timestamp": self.timestamp_fn().isoformat(),
            "lesson": lesson,
        })
        self.memory["lessons"] = self.memory["lessons"][-500:]
        self.save()

    def get_context(self):
        if not self.memory["lessons"]:
            return "Brak wcześniejszych lekcji."
        lessons_text = "\n".join(
            f"- {lesson['lesson'][:200]}"
            for lesson in self.memory["lessons"][-15:]
        )
        return f"Dotychczasowe lekcje:\n{lessons_text}"
