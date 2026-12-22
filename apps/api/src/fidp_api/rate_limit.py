# File: apps/api/src/fidp_api/rate_limit.py
"""Thread-safe per-tenant sliding-window rate limiter for API intake & control-plane routes."""

from __future__ import annotations

import math
import threading
import time
from collections import defaultdict, deque
from typing import Annotated

from fastapi import Depends, HTTPException, Response, status
from fidp_contracts.errors import ErrorCode, make_error
from fidp_contracts.settings import UserProfile

from .dependencies import get_current_user_profile, get_tenant_scope
from .settings import get_settings


class SlidingWindowLimiter:
    def __init__(self, window_s: float = 60.0) -> None:
        self.window_s = window_s
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, limit: int) -> tuple[bool, int, int]:
        """Return (allowed, remaining, retry_after_s)."""
        now = time.monotonic()
        cutoff = now - self.window_s
        with self._lock:
            q = self._hits[key]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= limit:
                retry_after = max(1, math.ceil(q[0] + self.window_s - now))
                return False, 0, retry_after
            q.append(now)
            return True, max(0, limit - len(q)), 0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


_limiter = SlidingWindowLimiter(window_s=60.0)


def get_rate_limiter() -> SlidingWindowLimiter:
    return _limiter


def enforce_tenant_rate_limit(
    response: Response,
    profile: Annotated[UserProfile, Depends(get_current_user_profile)],
) -> None:
    """Enforce per-tenant RPM rate limit (keyed by org_id or user_id)."""
    limit = get_settings().rate_limit_rpm
    if limit <= 0:
        return

    user_id, org_id = get_tenant_scope(profile)
    tenant_key = org_id or user_id
    allowed, remaining, retry_after = _limiter.check(tenant_key, limit)

    response.headers["X-RateLimit-Limit"] = str(limit)
    response.headers["X-RateLimit-Remaining"] = str(remaining)

    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=make_error(
                ErrorCode.PROVIDER_RATE_LIMIT,
                f"Tenant rate limit exceeded ({limit} req/min). Retry after {retry_after}s.",
            ).model_dump(mode="json"),
            headers={
                "Retry-After": str(retry_after),
                "X-RateLimit-Limit": str(limit),
                "X-RateLimit-Remaining": "0",
            },
        )
