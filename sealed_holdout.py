"""One-shot, encrypted hold-out storage and evaluator boundary.

The vault is deliberately excluded from the scheduled agent workflow and its
runtime cache. The independent SEALED_HOLDOUT_KEY must only be available to a
separate, human-authorized evaluator process.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import subprocess
from datetime import datetime, timezone
from typing import Any, Callable, Mapping

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback
    fcntl = None

from research_registry_utils import canonical_json, instrument_slug, utc_now


_MAGIC = b'TRADING_AGENT_SEALED_HOLDOUT_V1\n'
_SALT_BYTES = 16
_IV_BYTES = 16
_TAG_BYTES = 32
_PBKDF2_ITERATIONS = 600_000


def _derive_keys(key: str, salt: bytes) -> tuple[bytes, bytes]:
    if not isinstance(key, str) or not key:
        raise ValueError('an independent sealed holdout key is required')
    material = hashlib.pbkdf2_hmac(
        'sha256', key.encode('utf-8'), salt, _PBKDF2_ITERATIONS, dklen=64,
    )
    return material[:32], material[32:]


def _openssl(data: bytes, *, encrypt: bool, encryption_key: bytes, iv: bytes) -> bytes:
    command = ['openssl', 'enc']
    if not encrypt:
        command.append('-d')
    command.extend([
        '-aes-256-cbc', '-K', encryption_key.hex(), '-iv', iv.hex(), '-nosalt',
    ])
    try:
        completed = subprocess.run(
            command, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            check=True,
        )
    except FileNotFoundError as exc:
        raise RuntimeError('OpenSSL is required to access the sealed holdout vault') from exc
    except subprocess.CalledProcessError as exc:
        raise ValueError('sealed holdout decryption failed') from exc
    return completed.stdout


def encrypt_bytes(plaintext: bytes, key: str) -> bytes:
    if not isinstance(plaintext, bytes):
        raise TypeError('plaintext must be bytes')
    salt, iv = os.urandom(_SALT_BYTES), os.urandom(_IV_BYTES)
    encryption_key, authentication_key = _derive_keys(key, salt)
    ciphertext = _openssl(plaintext, encrypt=True, encryption_key=encryption_key, iv=iv)
    authenticated = _MAGIC + salt + iv + ciphertext
    tag = hmac.new(authentication_key, authenticated, hashlib.sha256).digest()
    return authenticated + tag


def decrypt_bytes(sealed: bytes, key: str) -> bytes:
    minimum = len(_MAGIC) + _SALT_BYTES + _IV_BYTES + _TAG_BYTES
    if not isinstance(sealed, bytes) or len(sealed) < minimum or not sealed.startswith(_MAGIC):
        raise ValueError('invalid sealed holdout file format')
    salt_start = len(_MAGIC)
    iv_start = salt_start + _SALT_BYTES
    ciphertext_start = iv_start + _IV_BYTES
    ciphertext_end = len(sealed) - _TAG_BYTES
    salt, iv = sealed[salt_start:iv_start], sealed[iv_start:ciphertext_start]
    ciphertext, supplied_tag = sealed[ciphertext_start:ciphertext_end], sealed[ciphertext_end:]
    encryption_key, authentication_key = _derive_keys(key, salt)
    expected_tag = hmac.new(authentication_key, sealed[:ciphertext_end], hashlib.sha256).digest()
    if not hmac.compare_digest(supplied_tag, expected_tag):
        raise ValueError('sealed holdout authentication failed')
    return _openssl(ciphertext, encrypt=False, encryption_key=encryption_key, iv=iv)


def _validate_optional_timestamp(value: str | None, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f'{field} must be a timezone-aware ISO-8601 timestamp')
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError as exc:
        raise ValueError(f'{field} must be a timezone-aware ISO-8601 timestamp') from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f'{field} must be a timezone-aware ISO-8601 timestamp')
    return parsed.astimezone(timezone.utc).isoformat()


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f'.{os.getpid()}.tmp')
    with temporary.open('wb') as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def seal_dataset(source_path: str | Path, vault_dir: str | Path, *, key: str,
                 instrument: str, timeframe: str,
                 first_timestamp: str | None = None,
                 last_timestamp: str | None = None) -> dict[str, Any]:
    source_path, vault_dir = Path(source_path), Path(vault_dir)
    if not source_path.is_file():
        raise FileNotFoundError(source_path)
    if not isinstance(timeframe, str) or not timeframe.strip():
        raise ValueError('timeframe is required')
    if not isinstance(key, str) or not key:
        raise ValueError('an independent sealed holdout key is required')
    first_timestamp = _validate_optional_timestamp(first_timestamp, 'first_timestamp')
    last_timestamp = _validate_optional_timestamp(last_timestamp, 'last_timestamp')
    if first_timestamp and last_timestamp and first_timestamp >= last_timestamp:
        raise ValueError('first_timestamp must precede last_timestamp')
    if vault_dir.exists() and any(vault_dir.iterdir()):
        raise FileExistsError('sealed holdout vault is immutable and already contains data')

    raw = source_path.read_bytes()
    fingerprint = 'sha256:' + hashlib.sha256(raw).hexdigest()
    slug = instrument_slug(instrument)
    vault_dir.mkdir(parents=True, exist_ok=True)
    sealed_path = vault_dir / f'{slug}_{timeframe}_{fingerprint[7:23]}.enc'
    _atomic_write(sealed_path, encrypt_bytes(raw, key))
    manifest = {
        'schema_version': 1,
        'instrument': instrument.strip(),
        'instrument_key': slug,
        'timeframe': timeframe.strip(),
        'first_timestamp_utc': first_timestamp,
        'last_timestamp_utc': last_timestamp,
        'dataset_fingerprint': fingerprint,
        'source_filename': source_path.name,
        'source_bytes': len(raw),
        'sealed_filename': sealed_path.name,
        'created_at': utc_now(),
        'encryption': 'AES-256-CBC + HMAC-SHA256; PBKDF2-HMAC-SHA256 600000 iterations; independent derived keys',
    }
    _atomic_write(vault_dir / 'manifest.json', (canonical_json(manifest) + '\n').encode('utf-8'))
    return {**manifest, 'sealed_path': str(sealed_path)}


class SealedHoldoutEvaluator:
    """Evaluates one frozen candidate batch per sealed dataset.

    Detailed metrics are encrypted at rest and never returned in the receipt.
    The public ledger contains only candidate hashes and the dataset fingerprint.
    """

    REQUIRED_CANDIDATE_FIELDS = ('candidate_id', 'strategy_version', 'config_hash', 'source_revision')

    def __init__(self, vault_dir: str | Path, *, key: str):
        if not isinstance(key, str) or not key:
            raise ValueError('an independent sealed holdout key is required')
        self.vault_dir = Path(vault_dir)
        self.key = key
        self.manifest = json.loads((self.vault_dir / 'manifest.json').read_text(encoding='utf-8'))
        sealed_filename = self.manifest.get('sealed_filename', '')
        if not sealed_filename or Path(sealed_filename).name != sealed_filename:
            raise ValueError('invalid sealed holdout manifest path')
        self.sealed_path = self.vault_dir / sealed_filename
        if not self.sealed_path.is_file():
            raise FileNotFoundError(self.sealed_path)
        self.ledger_path = self.vault_dir / 'evaluations.jsonl'

    def _read_ledger(self) -> list[dict[str, Any]]:
        if not self.ledger_path.exists():
            return []
        return [json.loads(line) for line in self.ledger_path.read_text(encoding='utf-8').splitlines() if line.strip()]

    def evaluate_batch(self, batch_id: str, candidates: list[Mapping[str, Any]],
                       evaluator: Callable[[bytes, list[dict[str, Any]]], Mapping[str, Any]]) -> dict[str, Any]:
        if not isinstance(batch_id, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}', batch_id):
            raise ValueError('batch_id contains unsupported characters')
        if not isinstance(candidates, list) or not 1 <= len(candidates) <= 50:
            raise ValueError('one frozen batch must contain between 1 and 50 candidates')
        if not callable(evaluator):
            raise TypeError('evaluator must be callable')
        normalized = []
        candidate_digests = []
        for candidate in candidates:
            if not isinstance(candidate, Mapping):
                raise ValueError('candidate manifest entries must be objects')
            missing = [field for field in self.REQUIRED_CANDIDATE_FIELDS if not candidate.get(field)]
            if missing or candidate.get('frozen') is not True:
                raise ValueError('every candidate must be frozen and include id, version, config hash and source revision')
            item = dict(candidate)
            normalized.append(item)
            candidate_digests.append(hashlib.sha256(canonical_json(item).encode('utf-8')).hexdigest())
        candidate_ids = [item['candidate_id'] for item in normalized]
        if len(set(candidate_ids)) != len(candidate_ids):
            raise ValueError('candidate_id values must be unique within the batch')

        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        with self.ledger_path.open('a+', encoding='utf-8') as ledger:
            if fcntl is not None:
                fcntl.flock(ledger.fileno(), fcntl.LOCK_EX)
            try:
                ledger.seek(0)
                prior = [json.loads(line) for line in ledger if line.strip()]
                consumed_path = self.vault_dir / 'consumed.json'
                if consumed_path.exists() or any(row['dataset_fingerprint'] == self.manifest['dataset_fingerprint'] for row in prior):
                    raise ValueError('this sealed dataset has already been evaluated; create a new future holdout')
                if any(row['batch_id'] == batch_id for row in prior):
                    raise ValueError('batch_id has already been used')
                results_path = self.vault_dir / 'results' / f'{batch_id}.enc'
                if results_path.exists():
                    raise ValueError('encrypted results already exist for this batch_id')

                raw_data = decrypt_bytes(self.sealed_path.read_bytes(), self.key)
                actual_fingerprint = 'sha256:' + hashlib.sha256(raw_data).hexdigest()
                if actual_fingerprint != self.manifest.get('dataset_fingerprint'):
                    raise ValueError('sealed dataset fingerprint does not match its manifest')
                results = evaluator(raw_data, normalized)
                if not isinstance(results, Mapping):
                    raise ValueError('holdout evaluator must return a JSON object')
                results_bytes = (canonical_json(dict(results)) + '\n').encode('utf-8')
                _atomic_write(results_path, encrypt_bytes(results_bytes, self.key))
                _atomic_write(consumed_path, (canonical_json({
                    'batch_id': batch_id,
                    'dataset_fingerprint': self.manifest['dataset_fingerprint'],
                    'candidate_digests': candidate_digests,
                    'consumed_at': utc_now(),
                }) + '\n').encode('utf-8'))
                record = {
                    'schema_version': 1, 'batch_id': batch_id,
                    'dataset_fingerprint': self.manifest['dataset_fingerprint'],
                    'candidate_ids': candidate_ids,
                    'candidate_digests': candidate_digests,
                    'candidate_count': len(normalized),
                    'evaluated_at': utc_now(),
                    'status': 'EVALUATED',
                }
                ledger.seek(0, os.SEEK_END)
                ledger.write(canonical_json(record) + '\n')
                ledger.flush()
                os.fsync(ledger.fileno())
                return {
                    'batch_id': batch_id, 'status': 'EVALUATED',
                    'candidate_count': len(normalized),
                    'encrypted_results_path': str(results_path),
                    'dataset_fingerprint': self.manifest['dataset_fingerprint'],
                }
            finally:
                if fcntl is not None:
                    fcntl.flock(ledger.fileno(), fcntl.LOCK_UN)

    def read_results(self, batch_id: str) -> dict[str, Any]:
        if not isinstance(batch_id, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}', batch_id):
            raise ValueError('invalid batch_id')
        path = self.vault_dir / 'results' / f'{batch_id}.enc'
        if not path.is_file():
            raise FileNotFoundError(path)
        decoded = json.loads(decrypt_bytes(path.read_bytes(), self.key).decode('utf-8'))
        if not isinstance(decoded, dict):
            raise ValueError('invalid sealed evaluation result format')
        return decoded
