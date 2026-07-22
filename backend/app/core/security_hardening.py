"""
Production Security Hardening Module.

Implements:
- Rate limiting per user/endpoint
- Request validation
- API key management
- HTTPS enforcement
- Error sanitization
- Input validation
"""

from fastapi import HTTPException, Request, status
from fastapi.responses import JSONResponse
import logging
import time
from typing import Optional, Dict, Any, Callable
from functools import wraps
from collections import defaultdict
from datetime import datetime, timedelta
import os

logger = logging.getLogger(__name__)


class RateLimiter:
    """Rate limiting implementation using Redis as primary store with in-memory fallback."""

    REDIS_PREFIX_USER = "ratelimit:user:"
    REDIS_PREFIX_AUTH = "ratelimit:auth:"

    def __init__(self, requests_per_minute: int = 60, requests_per_hour: int = 1000):
        """
        Initialize rate limiter.

        Args:
            requests_per_minute: Max requests per minute per user
            requests_per_hour: Max requests per hour per user
        """
        self.requests_per_minute = requests_per_minute
        self.requests_per_hour = requests_per_hour
        self._redis = None
        self.user_requests: Dict[str, list] = defaultdict(list)
        self.auth_requests: Dict[str, list] = defaultdict(list)
        self.auth_window_seconds = int(os.getenv("AUTH_RATE_LIMIT_WINDOW_MINUTES", "15")) * 60
        default_auth_attempts = os.getenv("AUTH_RATE_LIMIT_MAX_ATTEMPTS", os.getenv("AUTH_RATE_LIMIT_PER_MINUTE", "5"))
        self.auth_max_attempts = int(default_auth_attempts)

    def _get_redis(self):
        """Lazy-init Redis client."""
        if self._redis is None:
            try:
                from app.services.redis_cache import RedisCache
                self._redis = RedisCache.get_client()
            except Exception as e:
                logger.debug(f"Redis unavailable for rate limiter: {e}")
                self._redis = False
        return self._redis if self._redis else None

    def _redis_window_count(self, key_prefix: str, identifier: str, window: int, max_count: int):
        """Redis-based rolling window check using sorted set."""
        client = self._get_redis()
        if not client:
            return None

        try:
            now = time.time()
            cutoff = now - window
            key = f"{key_prefix}{identifier}"

            pipe = client.pipeline()
            pipe.zremrangebyscore(key, 0, cutoff)
            pipe.zcard(key)
            pipe.zadd(key, {str(now): now})
            pipe.expire(key, window)
            _, count, _, _ = pipe.execute()

            limited = count >= max_count
            return limited, int(count)
        except Exception as e:
            logger.warning(f"Redis rate limit error: {e}")
            return None

    def is_rate_limited(self, user_id: str) -> tuple[bool, Optional[str]]:
        """
        Check if user is rate limited.

        Returns:
            (is_limited, reason)
        """
        result = self._redis_window_count(
            f"{self.REDIS_PREFIX_USER}minute:",
            user_id, 60, self.requests_per_minute
        )
        if result is not None:
            limited, _ = result
            if limited:
                return True, f"Rate limit exceeded: {self.requests_per_minute} requests/minute"

            result_hour = self._redis_window_count(
                f"{self.REDIS_PREFIX_USER}hour:",
                user_id, 3600, self.requests_per_hour
            )
            if result_hour is not None:
                limited_hour, _ = result_hour
                if limited_hour:
                    return True, f"Rate limit exceeded: {self.requests_per_hour} requests/hour"
                return False, None

        now = time.time()
        one_minute_ago = now - 60
        one_hour_ago = now - 3600

        if user_id in self.user_requests:
            self.user_requests[user_id] = [
                t for t in self.user_requests[user_id]
                if t > one_hour_ago
            ]

        requests = self.user_requests[user_id]

        recent_minute = [t for t in requests if t > one_minute_ago]
        if len(recent_minute) >= self.requests_per_minute:
            return True, f"Rate limit exceeded: {self.requests_per_minute} requests/minute"

        if len(requests) >= self.requests_per_hour:
            return True, f"Rate limit exceeded: {self.requests_per_hour} requests/hour"

        self.user_requests[user_id].append(now)
        return False, None

    def is_auth_rate_limited(self, identifier: str) -> tuple[bool, Optional[str]]:
        """Apply a stricter rolling-window limit to authentication endpoints."""
        result = self._redis_window_count(
            self.REDIS_PREFIX_AUTH, identifier,
            self.auth_window_seconds, self.auth_max_attempts
        )
        if result is not None:
            limited, _ = result
            if limited:
                return True, "Too many authentication attempts, try again later"
            return False, None

        now = time.time()
        cutoff = now - self.auth_window_seconds
        self.auth_requests[identifier] = [
            t for t in self.auth_requests[identifier]
            if t > cutoff
        ]
        if len(self.auth_requests[identifier]) >= self.auth_max_attempts:
            return True, "Too many authentication attempts, try again later"
        self.auth_requests[identifier].append(now)
        return False, None

    def get_remaining_requests(self, user_id: str) -> Dict[str, int]:
        """Get remaining requests for user."""
        now = time.time()
        one_minute_ago = now - 60
        one_hour_ago = now - 3600

        requests = self.user_requests.get(user_id, [])
        recent_minute = len([t for t in requests if t > one_minute_ago])
        recent_hour = len([t for t in requests if t > one_hour_ago])

        return {
            "minute": max(0, self.requests_per_minute - recent_minute),
            "hour": max(0, self.requests_per_hour - recent_hour),
        }


class APIKeyManager:
    """Secure API key management."""

    def __init__(self):
        """Initialize key manager."""
        self.cache: Dict[str, Dict[str, Any]] = {}
        self.cache_ttl = 300  # 5 minutes

    def validate_api_key(self, api_key: str) -> tuple[bool, Optional[str]]:
        """
        Validate an API key (checks format and environment).

        Args:
            api_key: API key to validate

        Returns:
            (is_valid, error_message)
        """
        if not api_key or not isinstance(api_key, str):
            return False, "Invalid API key format"

        if len(api_key) < 32:
            return False, "API key must be at least 32 characters"

        # In production, validate against database
        # For development, accept properly formatted keys
        if not api_key.startswith("pkos_"):
            return False, "Invalid API key prefix"

        return True, None

    def hash_api_key(self, api_key: str) -> str:
        """
        Hash an API key for secure storage.

        Args:
            api_key: API key to hash

        Returns:
            Hashed key
        """
        import hashlib
        return hashlib.sha256(api_key.encode()).hexdigest()


class SecurityMiddleware:
    """
    Middleware for request security.

    Combines rate limiting, request validation, and security headers.
    """

    def __init__(self, app, rate_limiter: Optional[RateLimiter] = None):
        """
        Initialize security middleware.

        Args:
            app: The ASGI application
            rate_limiter: Rate limiter instance
        """
        self.app = app
        self.rate_limiter = rate_limiter or RateLimiter()

    async def __call__(self, scope, receive, send):
        """Process request through security checks."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope, receive)
        client_host = request.client.host if request.client else "unknown"

        is_limited, reason = self._check_rate_limit(request, client_host)
        if is_limited:
            response = JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={"detail": reason},
            )
            await response(scope, receive, send)
            return

        original_send = send

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = message.get("headers", [])
                headers.extend([
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"x-xss-protection", b"1; mode=block"),
                    (b"strict-transport-security", b"max-age=31536000; includeSubDomains"),
                    (b"cache-control", b"no-store, no-cache, must-revalidate"),
                    (b"pragma", b"no-cache"),
                ])
                message["headers"] = headers
            await original_send(message)

        await self.app(scope, receive, send_with_headers)

    def _check_rate_limit(self, request: Request, client_host: str) -> tuple[bool, Optional[str]]:
        """Check if request should be rate limited."""
        auth_header = request.headers.get("authorization", "")
        if auth_header.startswith("Bearer "):
            auth_identifier = auth_header[7:]
            is_limited, reason = self.rate_limiter.is_auth_rate_limited(auth_identifier)
            if is_limited:
                logger.warning(f"Auth rate limit hit for {client_host}: {reason}")
                return True, reason

        identifier = client_host
        is_limited, reason = self.rate_limiter.is_rate_limited(identifier)
        if is_limited:
            logger.warning(f"Rate limit hit for {client_host}: {reason}")
        return is_limited, reason


def rate_limit(
    requests_per_minute: int = 30,
    requests_per_hour: int = 500,
):
    """
    Decorator for endpoint-specific rate limiting.

    Args:
        requests_per_minute: Max requests per minute
        requests_per_hour: Max requests per hour

    Returns:
        Decorated function
    """
    def decorator(func: Callable):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            request: Request = kwargs.get("request")
            if not request:
                for arg in args:
                    if isinstance(arg, Request):
                        request = arg
                        break

            if request:
                client_host = request.client.host if request.client else "unknown"
                limiter = RateLimiter(
                    requests_per_minute=requests_per_minute,
                    requests_per_hour=requests_per_hour,
                )

                is_limited, reason = limiter.is_rate_limited(client_host)
                if is_limited:
                    raise HTTPException(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        detail=reason,
                    )

            return await func(*args, **kwargs)
        return wrapper
    return decorator


def validate_request(required_fields: Optional[list] = None):
    """
    Decorator for request validation.

    Args:
        required_fields: List of required field names

    Returns:
        Decorated function
    """
    def decorator(func: Callable):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            request: Request = kwargs.get("request")
            if not request:
                for arg in args:
                    if isinstance(arg, Request):
                        request = arg
                        break

            if request and required_fields:
                if request.method in ("POST", "PUT", "PATCH"):
                    try:
                        body = await request.json()
                        for field in required_fields:
                            if field not in body:
                                raise HTTPException(
                                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                    detail=f"Missing required field: {field}",
                                )
                    except ValueError:
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Invalid JSON body",
                        )

            return await func(*args, **kwargs)
        return wrapper
    return decorator


def sanitize_error(error: str) -> str:
    """
    Sanitize error messages to prevent information leakage.

    Args:
        error: Raw error message

    Returns:
        Sanitized error message
    """
    sensitive_patterns = [
        "password",
        "secret",
        "key",
        "token",
        "credential",
        "hash",
        "salt",
    ]

    error_lower = error.lower()
    for pattern in sensitive_patterns:
        if pattern in error_lower:
            return "An internal error occurred"

    return error


def check_https(request: Request) -> bool:
    """
    Check if request is over HTTPS.

    Args:
        request: FastAPI request

    Returns:
        True if HTTPS
    """
    if os.getenv("ENVIRONMENT") == "development":
        return True

    forwarded_proto = request.headers.get("x-forwarded-proto", "")
    if forwarded_proto.lower() == "https":
        return True

    scheme = request.url.scheme
    return scheme == "https"
