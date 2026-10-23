# FILE: packages/core/src/fidp_core/webhook_signing.py
"""HMAC-SHA256 webhook signatures with a timestamp (replay protection).
Header: `t=<unix>,v1=<hex>`."""

import hashlib
import hmac
import time


def sign_payload(secret: str, body: bytes, timestamp: int | None = None) -> str:
    t = int(time.time()) if timestamp is None else timestamp
    digest = hmac.new(secret.encode(), f"{t}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={t},v1={digest}"


def verify_signature(
    secret: str, header: str, body: bytes, *, tolerance_s: int = 300, now: int | None = None
) -> bool:
    try:
        parts = dict(p.split("=", 1) for p in header.split(","))
        t, got = int(parts["t"]), parts["v1"]
    except (ValueError, KeyError):
        return False
    if abs((int(time.time()) if now is None else now) - t) > tolerance_s:
        return False
    want = hmac.new(secret.encode(), f"{t}.".encode() + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, got)
