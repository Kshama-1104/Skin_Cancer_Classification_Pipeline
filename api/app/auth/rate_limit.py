"""Distributed PostgreSQL rate limiter, bounded local fallback, and trusted-proxy IP extraction."""

from __future__ import annotations

from collections import OrderedDict, deque
from datetime import datetime, timedelta, timezone
import hashlib
import ipaddress
import math
import re
import threading
import time
from typing import Deque, Optional, Tuple

from fastapi import Depends, Request
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from api.app.core.config import Settings
from api.app.core.exceptions import RateLimitExceededError, RateLimitUnavailableError
from api.app.core.logging import get_logger
from api.app.db.models import RateLimitCounter
from api.app.dependencies.model_dependencies import get_app_settings


LOGGER = get_logger("rate_limit")
IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
_SAFE_BUCKET_RE = re.compile(r"[^A-Za-z0-9_.:-]")


def make_rate_limit_bucket_key(bucket: str, client_key: str) -> str:
    """Create a bounded, PII-safe primary key (`<= 160` chars) for rate-limit storage."""
    clean_bucket = _SAFE_BUCKET_RE.sub("_", bucket.strip())[:64] or "default"
    digest = hashlib.sha256(client_key.encode("utf-8", errors="replace")).hexdigest()[:48]
    return f"{clean_bucket}:{digest}"


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


class SlidingWindowRateLimiter:
    """Thread-safe bounded in-memory sliding-window rate limiter with LRU key eviction."""

    def __init__(self, *, max_keys: int = 10_000) -> None:
        self._lock = threading.Lock()
        self._max_keys = max(1, int(max_keys))
        self._buckets: OrderedDict[Tuple[str, str], Deque[float]] = OrderedDict()

    def check(self, *, bucket: str, client_key: str, limit: int, window_seconds: int) -> None:
        now = time.monotonic()
        cutoff = now - float(window_seconds)
        key = (bucket, client_key)

        with self._lock:
            dq = self._buckets.get(key)
            if dq is None:
                while len(self._buckets) >= self._max_keys:
                    self._buckets.popitem(last=False)
                dq = deque()
                self._buckets[key] = dq
            else:
                self._buckets.move_to_end(key)

            while dq and dq[0] <= cutoff:
                dq.popleft()

            if len(dq) >= limit:
                retry_after = max(1, int(dq[0] + window_seconds - now) + 1)
                raise RateLimitExceededError(
                    "Too many requests. Please retry later.",
                    retry_after_seconds=retry_after,
                )
            dq.append(now)

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


class DatabaseRateLimiter:
    """PostgreSQL-backed atomic fixed-window distributed rate limiter across ECS API tasks."""

    _PG_ATOMIC_SQL = text(
        """
        INSERT INTO rate_limit_counters (bucket_key, window_start, request_count, expires_at)
        VALUES (:bucket_key, now(), 1, now() + make_interval(secs => :window_seconds))
        ON CONFLICT (bucket_key) DO UPDATE
        SET
            window_start = CASE
                WHEN rate_limit_counters.expires_at <= now() THEN now()
                ELSE rate_limit_counters.window_start
            END,
            expires_at = CASE
                WHEN rate_limit_counters.expires_at <= now() THEN now() + make_interval(secs => :window_seconds)
                ELSE rate_limit_counters.expires_at
            END,
            request_count = CASE
                WHEN rate_limit_counters.expires_at <= now() THEN 1
                ELSE LEAST(rate_limit_counters.request_count + 1, :max_count)
            END
        RETURNING
            request_count,
            GREATEST(1, CEIL(EXTRACT(EPOCH FROM (expires_at - now()))))::integer AS retry_after
        """
    )

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        settings: Settings,
        fallback_limiter: Optional[SlidingWindowRateLimiter] = None,
    ) -> None:
        self.session_factory = session_factory
        self.settings = settings
        self.fallback_limiter = fallback_limiter or SlidingWindowRateLimiter()
        self._sqlite_lock = threading.Lock()
        self._cleanup_lock = threading.Lock()
        self._check_calls = 0

    def _check_postgres(self, db: Session, *, bucket_key: str, limit: int, window_seconds: int) -> Tuple[int, int]:
        row = db.execute(
            self._PG_ATOMIC_SQL,
            {
                "bucket_key": bucket_key,
                "window_seconds": float(window_seconds),
                "max_count": int(limit) + 1,
            },
        ).one()
        return int(row[0]), max(1, int(row[1]))

    def _check_sqlite(self, db: Session, *, bucket_key: str, limit: int, window_seconds: int) -> Tuple[int, int]:
        with self._sqlite_lock:
            now = datetime.now(timezone.utc)
            new_exp = now + timedelta(seconds=float(window_seconds))
            existing = db.scalar(select(RateLimitCounter).where(RateLimitCounter.bucket_key == bucket_key))
            if existing is None or _as_utc(existing.expires_at) <= now:
                if existing is None:
                    db.add(
                        RateLimitCounter(
                            bucket_key=bucket_key,
                            window_start=now,
                            request_count=1,
                            expires_at=new_exp,
                        )
                    )
                else:
                    existing.window_start = now
                    existing.request_count = 1
                    existing.expires_at = new_exp
                return 1, max(1, int(math.ceil(window_seconds)))

            next_count = min(int(existing.request_count) + 1, int(limit) + 1)
            existing.request_count = next_count
            remaining = max(1, int(math.ceil((_as_utc(existing.expires_at) - now).total_seconds())))
            return next_count, remaining

    def cleanup_expired(self, *, batch_limit: Optional[int] = None) -> int:
        """Delete a bounded batch of expired rate-limit counter rows."""
        limit = batch_limit or self.settings.rate_limit_cleanup_batch_limit
        try:
            with self.session_factory() as db:
                dialect = db.bind.dialect.name if db.bind is not None else "sqlite"
                cutoff = db.scalar(select(func.now())) if dialect == "postgresql" else datetime.now(timezone.utc)
                stale_keys = list(
                    db.scalars(
                        select(RateLimitCounter.bucket_key)
                        .where(RateLimitCounter.expires_at <= cutoff)
                        .limit(limit)
                    )
                )
                if not stale_keys:
                    return 0
                res = db.execute(
                    delete(RateLimitCounter).where(RateLimitCounter.bucket_key.in_(stale_keys))
                )
                db.commit()
                return int(res.rowcount or 0)
        except SQLAlchemyError as exc:
            LOGGER.warning("Rate-limit expired counter cleanup skipped: %s", type(exc).__name__)
            return 0

    def _maybe_cleanup_expired(self) -> None:
        with self._cleanup_lock:
            self._check_calls += 1
            should_clean = (self._check_calls % 64) == 0
        if should_clean:
            self.cleanup_expired()

    def check(self, *, bucket: str, client_key: str, limit: int, window_seconds: int) -> None:
        bucket_key = make_rate_limit_bucket_key(bucket, client_key)
        try:
            with self.session_factory() as db:
                dialect = db.bind.dialect.name if db.bind is not None else "sqlite"
                if dialect == "postgresql":
                    count, retry_after = self._check_postgres(
                        db,
                        bucket_key=bucket_key,
                        limit=limit,
                        window_seconds=window_seconds,
                    )
                else:
                    count, retry_after = self._check_sqlite(
                        db,
                        bucket_key=bucket_key,
                        limit=limit,
                        window_seconds=window_seconds,
                    )
                db.commit()
        except SQLAlchemyError as exc:
            LOGGER.warning("Distributed rate-limiter DB error (%s): %s", bucket, type(exc).__name__)
            if self.settings.rate_limit_fail_closed:
                raise RateLimitUnavailableError(
                    "Rate limiting service is temporarily unavailable. Please retry shortly."
                ) from exc
            # Tightened local fallback only when fail-closed is explicitly disabled
            self.fallback_limiter.check(
                bucket=bucket,
                client_key=client_key,
                limit=max(1, limit // 2),
                window_seconds=window_seconds,
            )
            return

        self._maybe_cleanup_expired()
        if count > limit:
            raise RateLimitExceededError(
                "Too many requests. Please retry later.",
                retry_after_seconds=retry_after,
            )

    def reset(self) -> None:
        self.fallback_limiter.reset()
        try:
            with self.session_factory() as db:
                db.execute(delete(RateLimitCounter))
                db.commit()
        except SQLAlchemyError:
            pass


def _parse_ip(raw: str) -> Optional[IPAddress]:
    token = raw.strip()
    if token.startswith("[") and token.endswith("]"):
        token = token[1:-1]
    try:
        return ipaddress.ip_address(token)
    except ValueError:
        return None


def extract_client_ip(request: Request, *, settings: Optional[Settings] = None) -> str:
    """Resolve client IP safely, trusting X-Forwarded-For only from configured proxy CIDRs.

    Walks X-Forwarded-For from right to left past trusted proxy hops (e.g. AWS ALB ENIs
    inside VPC CIDR) to defeat spoofed left-most client headers. When no trusted proxy
    CIDRs are configured or the immediate peer is untrusted, returns the direct peer host.
    """
    direct_host = request.client.host if (request.client and request.client.host) else "unknown"
    trusted_nets = settings.trusted_proxy_networks if settings is not None else ()
    if not trusted_nets:
        return direct_host

    direct_ip = _parse_ip(direct_host)
    if direct_ip is None or not any(direct_ip in net for net in trusted_nets):
        return direct_host

    forwarded = request.headers.get("X-Forwarded-For", "").strip()
    if not forwarded:
        return direct_host

    entries = [part.strip() for part in forwarded.split(",") if part.strip()]
    if not entries:
        return direct_host

    last_trusted: Optional[str] = None
    for entry in reversed(entries):
        hop_ip = _parse_ip(entry)
        if hop_ip is None:
            return last_trusted or direct_host
        if any(hop_ip in net for net in trusted_nets):
            last_trusted = str(hop_ip)
            continue
        return str(hop_ip)

    return last_trusted or direct_host


_extract_client_ip = extract_client_ip


def get_rate_limiter(request: Request):
    """Retrieve the configured distributed rate limiter from FastAPI app state."""
    return getattr(request.app.state, "rate_limiter", None) or request.app.state.auth_rate_limiter


def rate_limit_auth_endpoint(bucket_name: str):
    """Build a FastAPI dependency enforcing distributed auth endpoint rate limits."""

    def _dependency(
        request: Request,
        settings: Settings = Depends(get_app_settings),
    ) -> None:
        if not settings.auth_rate_limit_enabled:
            return
        limiter = get_rate_limiter(request)
        client_ip = extract_client_ip(request, settings=settings)
        limiter.check(
            bucket=bucket_name,
            client_key=client_ip,
            limit=settings.auth_rate_limit_requests,
            window_seconds=settings.auth_rate_limit_window_seconds,
        )

    return _dependency


def rate_limit_predict_ip(
    request: Request,
    settings: Settings = Depends(get_app_settings),
) -> None:
    """Enforce IP-level safety-net rate limit on inference before endpoint body execution."""
    if not settings.predict_rate_limit_enabled:
        return
    limiter = get_rate_limiter(request)
    client_ip = extract_client_ip(request, settings=settings)
    limiter.check(
        bucket="predict_ip",
        client_key=client_ip,
        limit=settings.predict_rate_limit_ip_requests,
        window_seconds=settings.predict_rate_limit_window_seconds,
    )
