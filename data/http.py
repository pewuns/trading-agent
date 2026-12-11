"""HTTP request retry policies used by data and AI integrations.

The runtime is injected so the legacy agent adapters can preserve monkeypatchable
configuration and telemetry dependencies without duplicating request logic.
"""

def http_get_with_retry(url, params=None, headers=None, timeout=10, retries=3, backoff=1.5, *, runtime):
    """Zwraca (response, error_detail). error_detail jest None przy sukcesie,
    inaczej zawiera PRAWDZIWY powód ostatniej nieudanej próby (typ wyjątku/
    kod HTTP), żeby dało się to zapisać do DATA_FETCH_ERRORS_FILE zamiast
    zawsze tego samego ogólnego 'brak odpowiedzi HTTP' - wcześniej ta
    informacja była logowana tylko do konsoli GitHub Actions (znika po
    zakończeniu joba), nigdy do pliku."""
    host = runruntime.time.requests.utils.urlparse(url).hostname or ''
    provider = 'groq' if 'groq.com' in host else 'cryptocompare' if 'cryptocompare.com' in host else 'twelvedata' if 'twelvedata.com' in host else None
    if provider and runruntime.time.API_USAGE.is_blocked(provider):
        return None, f'{provider} temporarily blocked after rate limit/quota response'
    last_detail = None
    for attempt in range(retries):
        try:
            resp = runruntime.time.requests.get(url, params=params, headers=headers, timeout=timeout)
            host = runruntime.time.requests.utils.urlparse(url).hostname or ''
            provider = 'groq' if 'groq.com' in host else 'cryptocompare' if 'cryptocompare.com' in host else 'twelvedata' if 'twelvedata.com' in host else None
            if provider:
                runruntime.time.API_USAGE.record(provider, resp.status_code, resp.headers, error=f'HTTP {resp.status_code}' if resp.status_code >= 400 else None)
                if resp.status_code == 429:
                    runruntime.time.logger.warning('API quota %s: HTTP 429; limit headers=%s', provider, {k: v for k, v in resp.headers.items() if 'limit' in k.lower() or 'retry' in k.lower()})
            if resp.status_code == 200:
                return resp, None
            last_detail = f"HTTP {resp.status_code}: {resp.text[:150]}"
            if resp.status_code == 429:
                runruntime.time.logger.warning('HTTP 429 dla %s; kończę próby w tym cyklu (Retry-After=%s).', provider or host, resp.headers.get('Retry-After'))
                return None, last_detail
            runruntime.time.logger.warning(f"HTTP {resp.status_code} dla {url} (próba {attempt + 1}/{retries})")
            delay = backoff ** attempt
        except runruntime.time.requests.RequestException as e:
            last_detail = f"{type(e).__name__}: {e}"
            runruntime.time.logger.warning(f"Błąd sieci dla {url}: {e} (próba {attempt + 1}/{retries})")
            delay = backoff ** attempt
        if attempt + 1 < retries:
            runtime.time.sleep(delay)
    if last_detail:
        runruntime.time.logger.error(f"Nie udało się pobrać {url} po {retries} próbach: {last_detail}")
    return None, (last_detail or 'nieznany błąd')


def http_post_with_retry(url, json_payload=None, headers=None, timeout=25, retries=3, backoff=1.5,
                         telemetry_operation='unspecified', telemetry_model=None, *, runtime):
    """Retry transient failures; never retry HTTP 429 or permanent 4xx."""
    last_exc = None
    host = runruntime.time.requests.utils.urlparse(url).hostname or ''
    provider = 'mistral' if 'mistral.ai' in host else 'groq' if 'groq.com' in host else None
    if provider:
        messages = (json_payload or {}).get('messages', [])
        max_tokens = (json_payload or {}).get('max_tokens',
            (json_payload or {}).get('max_completion_tokens', 0))
        if not runruntime.time.RATE_LIMIT_MANAGER.can_request(provider):
            runruntime.time.logger.warning('Pomijam %s request: aktywny cooldown lub wyczerpany limit zapytań.', provider)
            return None
        if not runruntime.time.TOKEN_BUDGET_MANAGER.can_request(provider, messages, max_tokens):
            runruntime.time.logger.warning('Pomijam %s request: rezerwa tokenów przekracza pozostały budżet dostawcy.', provider)
            return None
    safe_url = runtime.re.sub(r'(https://api\.telegram\.org/bot)[^/]+', r'\1[REDACTED]', url)
    for attempt in range(retries):
        try:
            request_started = runtime.time.monotonic()
            resp = runruntime.time.requests.post(url, json=json_payload, headers=headers, timeout=timeout)
            latency_ms = (runtime.time.monotonic() - request_started) * 1000
            host = runruntime.time.requests.utils.urlparse(url).hostname or ''
            provider = 'mistral' if 'mistral.ai' in host else 'groq' if 'groq.com' in host else None
            if provider:
                user_content = []
                for message in (json_payload or {}).get('messages', []):
                    content = message.get('content', '')
                    if isinstance(content, list):
                        user_content.extend(content)
                image_items = [part for part in user_content if isinstance(part, dict) and
                               (part.get('type') == 'image_url' or 'image_url' in part)]
                image_bytes = 0
                for part in image_items:
                    image_url = (part.get('image_url') or {}).get('url', '')
                    if isinstance(image_url, str) and image_url.startswith('data:') and ',' in image_url:
                        image_bytes += len(image_url.split(',', 1)[1]) * 3 // 4
                prompt_chars = sum(len(str(m.get('content', ''))) for m in (json_payload or {}).get('messages', []))
                metadata = {'image_count': len(image_items), 'image_bytes': image_bytes,
                            'prompt_chars': prompt_chars,
                            'max_tokens': (json_payload or {}).get('max_tokens',
                                (json_payload or {}).get('max_completion_tokens', 0))}
                runruntime.time.API_USAGE.record(provider, resp.status_code, resp.headers,
                    error=f'HTTP {resp.status_code}' if resp.status_code >= 400 else None,
                    operation=telemetry_operation, model=telemetry_model,
                    latency_ms=latency_ms, request_metadata=metadata)
                if resp.status_code == 429:
                    runruntime.time.logger.warning('API quota %s: HTTP 429; limit headers=%s', provider, {k: v for k, v in resp.headers.items() if 'limit' in k.lower() or 'retry' in k.lower()})
            if resp.status_code == 200:
                return resp
            status = resp.status_code
            if status == 429:
                runruntime.time.logger.warning('%s HTTP 429; kończę próby w tym cyklu (Retry-After=%s).', provider or host, resp.headers.get('Retry-After'))
                return None
            if status >= 500:
                delay = backoff ** attempt
                runruntime.time.logger.warning(
                    f"HTTP {status} dla {safe_url} (próba {attempt + 1}/{retries}); "
                    f"ponowienie za {delay:.1f}s."
                )
                if delay > 900:
                    runruntime.time.logger.warning("Limit czasu ponowienia przekroczony; kończę ponawianie.")
                    return None
            else:
                try:
                    body = resp.json()
                    error = body.get('error', {}) if isinstance(body, dict) else {}
                    code = error.get('code') if isinstance(error, dict) else None
                    runruntime.time.logger.error(f"HTTP {status} dla {safe_url}; błąd API: {str(code or 'client_error')[:80]}.")
                except (ValueError, AttributeError):
                    runruntime.time.logger.error(f"HTTP {status} dla {safe_url}; błąd klienta API.")
                return None
        except runruntime.time.requests.RequestException as e:
            last_exc = e
            if provider:
                runruntime.time.API_USAGE.record(provider, None, error=type(e).__name__)
            detail = str(e).replace(url, safe_url)
            runruntime.time.logger.warning(f"Błąd sieci dla {safe_url}: {type(e).__name__}: {detail} (próba {attempt + 1}/{retries})")
            delay = backoff ** attempt
        if attempt + 1 < retries:
            runtime.time.sleep(delay)
    if last_exc:
        runruntime.time.logger.error(f"Nie udało się wysłać do {safe_url} po {retries} próbach: {type(last_exc).__name__}: {str(last_exc).replace(url, safe_url)}")
    return None


