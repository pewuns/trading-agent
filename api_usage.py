"""Small persistent provider usage/rate-limit telemetry; stores no credentials."""
import json
import os
import tempfile
from datetime import datetime, timedelta, timezone

HEADER_ALIASES = {
    'x-ratelimit-limit-requests': 'limit_requests',
    'x-ratelimit-remaining-requests': 'remaining_requests',
    'x-ratelimit-reset-requests': 'reset_requests',
    'x-ratelimit-limit-tokens': 'limit_tokens',
    'x-ratelimit-remaining-tokens': 'remaining_tokens',
    'x-ratelimit-reset-tokens': 'reset_tokens',
    'x-ratelimit-limit-req-minute': 'limit_requests_minute',
    'x-ratelimit-remaining-req-minute': 'remaining_requests_minute',
    'x-ratelimit-limit-tokens-minute': 'limit_tokens_minute',
    'x-ratelimit-remaining-tokens-minute': 'remaining_tokens_minute',
    'x-ratelimit-reset-req-minute': 'reset_requests_minute',
    'x-ratelimit-reset-tokens-minute': 'reset_tokens_minute',
    'x-ratelimit-limit-req-second': 'limit_requests_second',
    'x-ratelimit-remaining-req-second': 'remaining_requests_second',
    'x-ratelimit-limit-tokens-second': 'limit_tokens_second',
    'x-ratelimit-remaining-tokens-second': 'remaining_tokens_second',
    'ratelimit-limit-requests': 'limit_requests',
    'ratelimit-remaining-requests': 'remaining_requests',
    'ratelimit-limit-tokens': 'limit_tokens',
    'ratelimit-remaining-tokens': 'remaining_tokens',
    'api-credits-used': 'credits_used',
    'api-credits-left': 'credits_left',
    'x-ratelimit-limit': 'limit',
    'x-ratelimit-remaining': 'remaining',
    'retry-after': 'retry_after',
    'ratelimit-reset': 'rate_limit_reset',
    'x-ratelimit-reset': 'rate_limit_reset',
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

    def record(self, provider, status, headers=None, error=None, count_request=True,
               operation='unspecified', model=None, latency_ms=None, request_metadata=None):
        providers = self.data.setdefault('providers', {})
        item = providers.setdefault(provider, {'requests': 0, 'http_429': 0, 'http_errors': 0, 'rate_limit_errors': 0})
        now = datetime.now(timezone.utc)
        if count_request:
            item['requests'] += 1
            item['last_request_at'] = now.isoformat()
        daily = item.setdefault('daily', {}).setdefault(now.strftime('%Y-%m-%d'), {'requests': 0, 'http_429': 0, 'http_errors': 0, 'rate_limit_errors': 0})
        if count_request:
            daily['requests'] += 1
            operation_name = str(operation or 'unspecified')[:80]
            operation_stats = daily.setdefault('operations', {}).setdefault(
                operation_name, {'requests': 0, 'http_429': 0, 'http_errors': 0,
                                 'latency_ms_total': 0.0, 'latency_samples': 0}
            )
            operation_stats['requests'] += 1
            if status == 429:
                operation_stats['http_429'] += 1
            if status is not None and status >= 400:
                operation_stats['http_errors'] += 1
            if latency_ms is not None:
                try:
                    elapsed = max(0.0, float(latency_ms))
                    operation_stats['latency_ms_total'] = round(operation_stats['latency_ms_total'] + elapsed, 3)
                    operation_stats['latency_samples'] += 1
                except (TypeError, ValueError):
                    pass
            if model:
                operation_stats['model'] = str(model)[:100]
            if request_metadata:
                safe_metadata = {}
                for key in ('image_count', 'image_bytes', 'prompt_chars', 'max_tokens'):
                    try:
                        if key in request_metadata:
                            safe_metadata[key] = max(0, int(request_metadata[key] or 0))
                    except (TypeError, ValueError):
                        continue
                if safe_metadata:
                    totals = operation_stats.setdefault('request_metadata_totals', {})
                    for key, value in safe_metadata.items():
                        totals[key] = totals.get(key, 0) + value
        is_rate_limit = status == 429 or any(token in str(error or '').lower() for token in ('rate limit', 'rate_limit', 'quota', 'credits', 'limit exceeded'))
        if count_request and status == 429:
            item['http_429'] += 1
            daily['http_429'] += 1
        if is_rate_limit:
            item['rate_limit_errors'] = item.get('rate_limit_errors', 0) + 1
            daily['rate_limit_errors'] = daily.get('rate_limit_errors', 0) + 1
        if count_request and status is not None and status >= 400:
            item['http_errors'] += 1
            daily['http_errors'] += 1
        if headers:
            normalized = {str(k).lower(): str(v) for k, v in headers.items()}
            limits = {target: normalized[key] for key, target in HEADER_ALIASES.items() if key in normalized}
            if limits:
                item['last_limits'] = limits
                item['last_limits_at'] = now.isoformat()
        if error:
            item['last_error'] = str(error)[:200]
        if status == 429:
            normalized_headers = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
            try:
                cooldown = max(1.0, float(normalized_headers.get('retry-after', 60.0)))
            except (TypeError, ValueError):
                cooldown = 60.0
            item['blocked_until'] = max(
                item.get('blocked_until', ''),
                (now + timedelta(seconds=cooldown)).isoformat(),
            )
            item['block_reason'] = 'HTTP 429'
        self._save()

    def block_provider(self, provider, seconds, reason='quota exhausted', now=None):
        now = now or datetime.now(timezone.utc)
        item = self.data.setdefault('providers', {}).setdefault(
            provider, {'requests': 0, 'http_429': 0, 'http_errors': 0, 'rate_limit_errors': 0}
        )
        blocked_until = (now + timedelta(seconds=max(1.0, float(seconds)))).isoformat()
        item['blocked_until'] = max(item.get('blocked_until', ''), blocked_until)
        item['block_reason'] = str(reason)[:160]
        self._save()
        return item['blocked_until']

    def is_blocked(self, provider, now=None):
        item = self.data.get('providers', {}).get(provider, {})
        raw = item.get('blocked_until')
        if not raw:
            return False
        try:
            until = datetime.fromisoformat(raw)
            if until.tzinfo is None:
                until = until.replace(tzinfo=timezone.utc)
            current = now or datetime.now(timezone.utc)
            if current.tzinfo is None:
                current = current.replace(tzinfo=timezone.utc)
            return current.astimezone(timezone.utc) < until.astimezone(timezone.utc)
        except (TypeError, ValueError, OverflowError):
            return False

    @staticmethod
    def cryptocompare_cooldown_seconds(rate_limit, now=None):
        """Estimate reset time from CryptoCompare calls_made/max_calls counters."""
        now = now or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        now = now.astimezone(timezone.utc)
        if not isinstance(rate_limit, dict):
            return 60.0
        made = rate_limit.get('calls_made') or {}
        maximum = rate_limit.get('max_calls') or {}
        windows = {
            'second': max(1.0, 1.0 - now.microsecond / 1_000_000),
            'minute': max(1.0, 60.0 - now.second - now.microsecond / 1_000_000),
            'hour': max(1.0, 3600.0 - now.minute * 60 - now.second - now.microsecond / 1_000_000),
            'day': max(1.0, (now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1) - now).total_seconds()),
        }
        next_month = (now.replace(day=28) + timedelta(days=4)).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        windows['month'] = max(1.0, (next_month - now).total_seconds())
        exhausted = []
        for name, window_seconds in windows.items():
            try:
                if float(maximum.get(name, 0)) > 0 and float(made.get(name, 0)) >= float(maximum[name]):
                    exhausted.append(window_seconds)
            except (TypeError, ValueError):
                continue
        return max(exhausted) + 1.0 if exhausted else 60.0

    def record_token_usage(self, provider, usage, now=None, model=None, operation='unspecified'):
        """Accumulate provider-reported token consumption and per-model totals."""
        if not isinstance(usage, dict):
            return
        now = now or datetime.now(timezone.utc)
        item = self.data.setdefault('providers', {}).setdefault(
            provider, {'requests': 0, 'http_429': 0, 'http_errors': 0, 'rate_limit_errors': 0}
        )
        daily = item.setdefault('daily', {}).setdefault(
            now.strftime('%Y-%m-%d'),
            {'requests': 0, 'http_429': 0, 'http_errors': 0, 'rate_limit_errors': 0},
        )
        if model:
            item['last_model'] = str(model)[:100]
            model_daily = item.setdefault('models', {}).setdefault(str(model)[:100], {}).setdefault(
                now.strftime('%Y-%m-%d'), {'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0}
            )
        else:
            model_daily = None
        operation_name = str(operation or 'unspecified')[:80]
        operation_tokens = daily.setdefault('operations', {}).setdefault(
            operation_name, {'requests': 0, 'http_429': 0, 'http_errors': 0,
                             'latency_ms_total': 0.0, 'latency_samples': 0}
        )
        for field in ('prompt_tokens', 'completion_tokens', 'total_tokens'):
            try:
                value = max(0, int(usage.get(field, 0) or 0))
            except (TypeError, ValueError):
                value = 0
            daily[field] = daily.get(field, 0) + value
            operation_tokens[field] = operation_tokens.get(field, 0) + value
            if model_daily is not None:
                model_daily[field] = model_daily.get(field, 0) + value
        self._save()

    def record_quota_details(self, provider, rate_limit):
        """Persist CryptoCompare's server-reported calls_made/max_calls counters."""
        if not isinstance(rate_limit, dict):
            return
        made = rate_limit.get('calls_made') or {}
        maximum = rate_limit.get('max_calls') or {}
        details = {}
        for window in ('second', 'minute', 'hour', 'day', 'month'):
            try:
                used = int(made.get(window, 0) or 0)
                limit = int(maximum.get(window, 0) or 0)
            except (TypeError, ValueError):
                continue
            if limit:
                details[window] = {
                    'calls_made': used,
                    'max_calls': limit,
                    'over_by': max(0, used - limit),
                    'usage_percent': round(100.0 * used / limit, 2),
                }
        item = self.data.setdefault('providers', {}).setdefault(
            provider, {'requests': 0, 'http_429': 0, 'http_errors': 0, 'rate_limit_errors': 0}
        )
        item['last_quota_details'] = details
        self._save()

    def seconds_until_slot(self, provider, min_interval_seconds, now=None):
        """Return the delay needed to respect a provider's request pacing."""
        item = self.data.get('providers', {}).get(provider, {})
        last_request = item.get('last_request_at')
        if not last_request:
            return 0.0
        try:
            last = datetime.fromisoformat(last_request)
            if last.tzinfo is None:
                last = last.replace(tzinfo=timezone.utc)
            current = now or datetime.now(timezone.utc)
            if current.tzinfo is None:
                current = current.replace(tzinfo=timezone.utc)
            elapsed = (current - last.astimezone(timezone.utc)).total_seconds()
            return max(0.0, float(min_interval_seconds) - elapsed)
        except (TypeError, ValueError, OverflowError):
            return 0.0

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
