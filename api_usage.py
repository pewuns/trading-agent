"""Small persistent provider usage/rate-limit telemetry; stores no credentials."""
import json
import os
import tempfile
from datetime import datetime, timezone

HEADER_ALIASES = {
    'x-ratelimit-limit-requests': 'limit_requests',
    'x-ratelimit-remaining-requests': 'remaining_requests',
    'x-ratelimit-reset-requests': 'reset_requests',
    'x-ratelimit-limit-tokens': 'limit_tokens',
    'x-ratelimit-remaining-tokens': 'remaining_tokens',
    'x-ratelimit-reset-tokens': 'reset_tokens',
    'api-credits-used': 'credits_used',
    'api-credits-left': 'credits_left',
    'x-ratelimit-limit': 'limit',
    'x-ratelimit-remaining': 'remaining',
    'retry-after': 'retry_after',
}


class APIUsageMonitor:
    def __init__(self, path='api_usage.json'):
        self.path = path
        self.data = self._load()

    def _load(self):
        try:
            with open(self.path, encoding='utf-8') as stream:
                value = json.load(stream)
                return value if isinstance(value, dict) else {'providers': {}}
        except (OSError, ValueError):
            return {'providers': {}}

    def record(self, provider, status, headers=None, error=None):
        providers = self.data.setdefault('providers', {})
        item = providers.setdefault(provider, {'requests': 0, 'http_429': 0, 'http_errors': 0})
        now = datetime.now(timezone.utc)
        item['requests'] += 1
        item['last_request_at'] = now.isoformat()
        daily = item.setdefault('daily', {}).setdefault(now.strftime('%Y-%m-%d'), {'requests': 0, 'http_429': 0, 'http_errors': 0})
        daily['requests'] += 1
        if status == 429:
            item['http_429'] += 1
            daily['http_429'] += 1
        if status is not None and status >= 400:
            item['http_errors'] += 1
            daily['http_errors'] += 1
        if headers:
            normalized = {str(k).lower(): str(v) for k, v in headers.items()}
            limits = {target: normalized[key] for key, target in HEADER_ALIASES.items() if key in normalized}
            if limits:
                item['last_limits'] = limits
        if error:
            item['last_error'] = str(error)[:200]
        self._save()

    def snapshot(self):
        return self.data

    def _save(self):
        directory = os.path.dirname(os.path.abspath(self.path))
        fd, temp_path = tempfile.mkstemp(prefix='.api-usage-', suffix='.tmp', dir=directory)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                json.dump(self.data, stream, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_path, self.path)
        finally:
            if os.path.exists(temp_path):
                os.unlink(temp_path)
