"""Safe, reproducible connectivity checks for Groq text and vision models."""
import base64
import json
import os
import struct
import sys
import time
import zlib

import requests


def make_test_png(width=64, height=64):
    """Build a valid RGB PNG without third-party imaging dependencies."""
    if width < 1 or height < 1 or width > 1024 or height > 1024:
        raise ValueError("PNG dimensions must be between 1 and 1024")
    raw = b"".join(
        b"\x00" + b"".join(bytes(((x * 4) % 256, (y * 4) % 256, 180)) for x in range(width))
        for y in range(height)
    )

    def chunk(kind, data):
        payload = kind + data
        return struct.pack(">I", len(data)) + payload + struct.pack(">I", zlib.crc32(payload) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">2I5B", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def parse_error(response, api_key=""):
    """Return a short, credential-redacted API diagnostic."""
    try:
        payload = response.json()
    except (ValueError, json.JSONDecodeError):
        payload = {}
    error = payload.get("error", {}) if isinstance(payload, dict) else {}
    if isinstance(error, dict):
        code = error.get("code") or error.get("type") or "unknown"
        message = error.get("message") or "No error message returned"
    else:
        code, message = "unknown", str(error)
    message = str(message).replace(api_key, "[REDACTED]") if api_key else str(message)
    message = " ".join(message.split())[:300]
    return str(code)[:80], message


def run_check(label, model, messages, headers, url):
    payload = {"model": model, "messages": messages, "max_tokens": 40, "temperature": 0}
    started = time.monotonic()
    try:
        response = requests.post(url, headers=headers, json=payload, timeout=45)
    except requests.RequestException as exc:
        print(f"FAIL {label}: network_error={type(exc).__name__}")
        return False
    elapsed = round(time.monotonic() - started, 2)
    if response.status_code == 200:
        try:
            body = response.json()
            content = body["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            print(f"FAIL {label}: HTTP=200 but response schema/content was invalid; latency={elapsed}s")
            return False
        usage = body.get("usage", {})
        print(f"PASS {label}: model={model}, latency={elapsed}s, response_received={'yes' if content else 'empty'}, tokens={usage.get('total_tokens', 'n/a')}")
        return bool(content)
    code, message = parse_error(response, os.environ.get("GROQ_API_KEY", ""))
    retry_after = response.headers.get("Retry-After")
    retry_note = f", retry_after={retry_after}" if retry_after else ""
    print(f"FAIL {label}: model={model}, HTTP={response.status_code}, code={code}, message={message}, latency={elapsed}s{retry_note}")
    return False


def main():
    key = os.environ.get("GROQ_API_KEY")
    if not key:
        print("FAIL: missing GROQ_API_KEY repository secret")
        return 1
    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    image = base64.b64encode(make_test_png()).decode("ascii")
    checks = [
        ("text", "openai/gpt-oss-120b", [
            {"role": "user", "content": "Reply with exactly: GROQ_TEXT_OK"}
        ]),
        ("vision", "qwen/qwen3.8-27b", [
            {"role": "user", "content": [
                {"type": "text", "text": "Describe this 64 by 64 test image in one short sentence."},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + image}}
            ]}
        ])
    ]
    success = True
    for label, model, messages in checks:
        success = run_check(label, model, messages, headers, url) and success
    return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())
