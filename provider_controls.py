"""Provider-side token budgeting and rate-limit gates.

Budgets use provider-reported quota headers when available. They deliberately
avoid inventing account limits when a provider does not publish them.
"""
from datetime import datetime, timezone


def _number(value):
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _quota_is_fresh(item, now=None):
    raw = item.get("last_limits_at")
    if not raw:
        return True
    try:
        observed = datetime.fromisoformat(raw)
        if observed.tzinfo is None:
            observed = observed.replace(tzinfo=timezone.utc)
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        return (current - observed.astimezone(timezone.utc)).total_seconds() < 60
    except (TypeError, ValueError, OverflowError):
        return True


class RateLimitManager:
    """Prevents requests while provider cooldowns or published RPM limits apply."""

    def __init__(self, usage_monitor):
        self.usage_monitor = usage_monitor

    def can_request(self, provider, now=None):
        if self.usage_monitor.is_blocked(provider, now=now):
            return False
        item = self.usage_monitor.snapshot().get("providers", {}).get(provider, {})
        limits = item.get("last_limits", {})
        remaining = _number(limits.get("remaining_requests_minute",
                                       limits.get("remaining_requests")))
        if remaining is not None and remaining <= 0 and _quota_is_fresh(item, now):
            return False
        return True


class TokenBudgetManager:
    """Reserves estimated prompt, image and completion tokens against live quota."""

    IMAGE_TOKEN_RESERVE = 4096

    def __init__(self, usage_monitor):
        self.usage_monitor = usage_monitor

    @classmethod
    def estimate_request_tokens(cls, messages, max_tokens):
        text_chars = 0
        image_count = 0
        for message in messages or []:
            content = message.get("content", "") if isinstance(message, dict) else ""
            if isinstance(content, str):
                text_chars += len(content)
            elif isinstance(content, list):
                for part in content:
                    if not isinstance(part, dict):
                        continue
                    if part.get("type") == "text":
                        text_chars += len(str(part.get("text", "")))
                    if part.get("type") == "image_url" or "image_url" in part:
                        image_count += 1
        prompt_reserve = (text_chars + 3) // 4
        output_reserve = max(0, int(max_tokens or 0))
        return prompt_reserve + image_count * cls.IMAGE_TOKEN_RESERVE + output_reserve

    def can_request(self, provider, messages, max_tokens, now=None):
        item = self.usage_monitor.snapshot().get("providers", {}).get(provider, {})
        limits = item.get("last_limits", {})
        remaining = _number(limits.get("remaining_tokens_minute",
                                       limits.get("remaining_tokens")))
        if remaining is None or not _quota_is_fresh(item, now):
            return True
        return remaining >= self.estimate_request_tokens(messages, max_tokens)
