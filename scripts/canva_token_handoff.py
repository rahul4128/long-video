"""Encrypted, one-run-only handoff of short-lived Canva access tokens.

Refresh tokens are single-use and never enter artifacts. The encrypted handoff
supports both Canva accounts while remaining able to read legacy single-token
artifacts produced by earlier workflow runs.
"""
import base64
import hashlib
import json
import os
from pathlib import Path

from nacl.exceptions import CryptoError
from nacl.secret import SecretBox


def _key(secret: str) -> bytes:
    if not secret or len(secret) < 20:
        raise ValueError("REPO_SECRETS_TOKEN is missing or too short for token handoff")
    return hashlib.blake2b(
        secret.encode("utf-8"), digest_size=SecretBox.KEY_SIZE,
        person=b"canva-run-oauth",
    ).digest()


def _validate_tokens(access_tokens):
    if not isinstance(access_tokens, dict):
        raise ValueError("Canva access tokens must be supplied as a mapping")
    clean = {}
    for name in ("CANVA_ACCESS_TOKEN", "CANVA_ACCESS_TOKEN_2"):
        value = access_tokens.get(name)
        if value is None:
            continue
        value = str(value).strip()
        if not value or "\n" in value or "\r" in value:
            raise ValueError(f"{name} is empty or invalid")
        clean[name] = value
    if not clean:
        raise ValueError("No Canva access token to hand off")
    return clean


def seal_access_tokens(access_tokens: dict, path: str, *, secret: str) -> None:
    clean = _validate_tokens(access_tokens)
    payload = json.dumps({"version": 2, "access_tokens": clean}, separators=(",", ":"))
    encrypted = SecretBox(_key(secret)).encrypt(payload.encode("utf-8"))
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(base64.b64encode(encrypted))
    target.chmod(0o600)


def unseal_access_tokens(path: str, *, secret: str) -> dict:
    try:
        encrypted = base64.b64decode(Path(path).read_bytes(), validate=True)
        plaintext = SecretBox(_key(secret)).decrypt(encrypted).decode("utf-8")
    except (OSError, ValueError, CryptoError, UnicodeDecodeError) as exc:
        raise RuntimeError("Canva access handoff is missing or could not be decrypted") from exc

    # New multi-account format.
    try:
        payload = json.loads(plaintext)
    except (ValueError, TypeError):
        payload = None
    if isinstance(payload, dict) and payload.get("version") == 2:
        return _validate_tokens(payload.get("access_tokens") or {})

    # Backward compatibility with the original encrypted plain access token.
    return _validate_tokens({"CANVA_ACCESS_TOKEN": plaintext})


def seal_access_token(access: str, path: str, *, secret: str) -> None:
    """Compatibility wrapper for callers/tests using the original API."""
    seal_access_tokens({"CANVA_ACCESS_TOKEN": access}, path, secret=secret)


def unseal_access_token(path: str, *, secret: str) -> str:
    """Compatibility wrapper returning the primary account token."""
    tokens = unseal_access_tokens(path, secret=secret)
    return tokens.get("CANVA_ACCESS_TOKEN") or tokens["CANVA_ACCESS_TOKEN_2"]


def restore_from_environment() -> None:
    path = os.environ.get("CANVA_TOKEN_TRANSFER_FILE", "out/canva-token.enc")
    secret = os.environ.get("REPO_SECRETS_TOKEN", "")
    tokens = unseal_access_tokens(path, secret=secret)
    with open(os.environ["GITHUB_ENV"], "a", encoding="utf-8") as handle:
        for name, access in tokens.items():
            print(f"::add-mask::{access}")
            handle.write(f"{name}={access}\n")
    print(f"Canva access tokens restored securely for finishing ({len(tokens)} account(s)).")


if __name__ == "__main__":
    restore_from_environment()
