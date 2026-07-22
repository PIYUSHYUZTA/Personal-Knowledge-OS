"""
Security utilities: JWT tokens, password hashing, MPC handshakes.
"""

from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple
import hashlib
import hmac
import secrets
from jose import JWTError, jwt
import logging
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError, VerificationError

from app.config import settings

logger = logging.getLogger(__name__)

# ============================================================================
# PASSWORD HASHING
# ============================================================================

_password_hasher = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=4,
)

def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _password_hasher.hash(password)

def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against its hash."""
    try:
        return _password_hasher.verify(hashed_password, plain_password)
    except (VerifyMismatchError, InvalidHashError, VerificationError):
        return False

def verify_password_and_check_rehash(plain_password: str, hashed_password: str) -> Tuple[bool, bool]:
    """
    Verify a plaintext password against its hash, supporting legacy hashes (bcrypt, MD5, SHA-1, plaintext).
    Returns (is_valid, needs_rehash).
    """
    # 1. Standard Argon2id hash
    if hashed_password.startswith("$argon2"):
        try:
            valid = _password_hasher.verify(hashed_password, plain_password)
            return valid, False
        except (VerifyMismatchError, InvalidHashError, VerificationError):
            return False, False

    # 2. Bcrypt hash (starts with $2a$, $2b$, or $2y$)
    if hashed_password.startswith(("$2a$", "$2b$", "$2y$")):
        try:
            import bcrypt
            # Verify using bcrypt
            valid = bcrypt.checkpw(plain_password.encode(), hashed_password.encode())
            return valid, True
        except ImportError:
            logger.warning("bcrypt library is not installed. Cannot verify bcrypt hash.")
            return False, False
        except Exception:
            return False, False

    # 3. Legacy MD5 hash (32-character hexadecimal)
    is_md5 = len(hashed_password) == 32 and all(c in "0123456789abcdefABCDEF" for c in hashed_password)
    if is_md5:
        computed = hashlib.md5(plain_password.encode()).hexdigest()
        if hmac.compare_digest(computed.encode(), hashed_password.lower().encode()):
            return True, True

    # 4. Legacy SHA-1 hash (40-character hexadecimal)
    is_sha1 = len(hashed_password) == 40 and all(c in "0123456789abcdefABCDEF" for c in hashed_password)
    if is_sha1:
        computed = hashlib.sha1(plain_password.encode()).hexdigest()
        if hmac.compare_digest(computed.encode(), hashed_password.lower().encode()):
            return True, True

    # 5. Legacy Plaintext storage (fallback)
    if hmac.compare_digest(plain_password.encode(), hashed_password.encode()):
        return True, True

    return False, False

# ============================================================================
# JWT TOKEN MANAGEMENT
# ============================================================================

def create_access_token(
    data: dict,
    expires_delta: Optional[timedelta] = None
) -> Tuple[str, datetime]:
    """
    Create a JWT access token with standard claims.

    Token contains:
    - iss: issuer (app name)
    - sub: subject (user ID)
    - iat: issued at timestamp
    - exp: expiration timestamp
    - jti: unique token ID
    - type: token type ("access")

    Returns:
        (token, expiration_datetime)
    """
    to_encode = data.copy()

    now = datetime.now(timezone.utc)
    if expires_delta:
        expire = now + expires_delta
    else:
        expire = now + timedelta(
            minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES
        )

    to_encode.update({
        "iss": settings.JWT_ISSUER,
        "iat": now,
        "exp": expire,
        "jti": secrets.token_urlsafe(16),
        "type": "access",
    })

    encoded_jwt = jwt.encode(
        to_encode,
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM
    )

    return encoded_jwt, expire


def create_refresh_token(data: dict) -> Tuple[str, datetime]:
    """
    Create a JWT refresh token with longer expiration.
    Uses a separate refresh secret from the access token secret.

    Token contains:
    - iss: issuer (app name)
    - sub: subject (user ID)
    - iat: issued at timestamp
    - exp: expiration timestamp
    - jti: unique token ID
    - type: token type ("refresh")

    Returns:
        (token, expiration_datetime)
    """
    to_encode = data.copy()
    now = datetime.now(timezone.utc)
    expire = now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)

    to_encode.update({
        "iss": settings.JWT_ISSUER,
        "iat": now,
        "exp": expire,
        "jti": secrets.token_urlsafe(16),
        "type": "refresh",
    })

    refresh_secret = settings.JWT_REFRESH_SECRET or settings.SECRET_KEY

    encoded_jwt = jwt.encode(
        to_encode,
        refresh_secret,
        algorithm=settings.ALGORITHM
    )

    return encoded_jwt, expire


def verify_token(token: str, expected_type: Optional[str] = None) -> Optional[dict]:
    """
    Verify a JWT token and extract claims.

    Args:
        token: JWT string to verify
        expected_type: If set, validates token type matches ("access" or "refresh")

    Returns:
        Claims dict if valid, None if invalid
    """
    try:
        # Try decoding with access token secret first
        try:
            payload = jwt.decode(
                token,
                settings.SECRET_KEY,
                algorithms=[settings.ALGORITHM]
            )
        except JWTError:
            # Fall back to refresh secret if access secret fails
            refresh_secret = settings.JWT_REFRESH_SECRET or settings.SECRET_KEY
            payload = jwt.decode(
                token,
                refresh_secret,
                algorithms=[settings.ALGORITHM]
            )

        # Validate token type if expected
        if expected_type and payload.get("type") != expected_type:
            logger.warning(f"Token type mismatch: expected={expected_type}, got={payload.get('type')}")
            return None

        return payload
    except JWTError as e:
        logger.warning(f"Invalid token: {e}")
        return None

# ============================================================================
# MPC (MULTI-PARTY COMPUTATION) SECURITY
# ============================================================================

def generate_mpc_handshake() -> str:
    """
    Generate a secure MPC handshake challenge.
    Used for multi-party computation security in distributed systems.
    """
    if not settings.MPC_ENABLED:
        return ""

    # Generate a random 32-byte challenge
    challenge = secrets.token_hex(32)
    return challenge

def compute_mpc_hash(
    challenge: str,
    private_key: Optional[str] = None
) -> str:
    """
    Compute HMAC-SHA256 hash for MPC verification.

    In a real MPC implementation:
    - Client generates challenge
    - Server signs with private key
    - Client verifies signature
    - Exchange is cryptographically secure
    """
    if private_key is None:
        private_key = settings.MPC_PRIVATE_KEY or settings.SECRET_KEY

    signature = hmac.new(
        private_key.encode(),
        challenge.encode(),
        hashlib.sha256
    ).hexdigest()

    return signature

def verify_mpc_handshake(
    challenge: str,
    signature: str,
    private_key: Optional[str] = None
) -> bool:
    """Verify MPC handshake signature."""
    expected_signature = compute_mpc_hash(challenge, private_key)
    return hmac.compare_digest(expected_signature, signature)

# ============================================================================
# SESSION TOKEN GENERATION
# ============================================================================

def generate_session_token() -> str:
    """Generate a secure random session token."""
    return secrets.token_urlsafe(64)


def extract_user_id_from_token(payload: dict) -> str:
    """
    Safely extract and validate user ID from JWT payload.
    
    Args:
        payload: JWT payload dict
        
    Returns:
        User ID as string
        
    Raises:
        ValueError: If user ID is missing or invalid
    """
    from uuid import UUID
    
    user_id = payload.get("sub")
    if not user_id:
        raise ValueError("Missing 'sub' claim in token")
    
    # Validate UUID format
    try:
        UUID(user_id)
    except (ValueError, AttributeError):
        raise ValueError(f"Invalid user ID format: {user_id}")
    
    return user_id
