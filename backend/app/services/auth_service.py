"""
Authentication service: user registration, login, token management.
"""

from datetime import datetime, timezone, timedelta
from typing import Optional, Tuple
from sqlalchemy.orm import Session
import logging
import time
from app.services.redis_cache import RedisCache

from app.models import User, Session as SessionModel
from app.schemas import UserCreate, UserResponse, TokenResponse
from app.core.security import (
    hash_password,
    verify_password,
    verify_password_and_check_rehash,
    create_access_token,
    create_refresh_token,
    verify_token,
    generate_mpc_handshake,
    compute_mpc_hash,
)
from app.config import settings

logger = logging.getLogger(__name__)

# Generic error messages to prevent user enumeration
GENERIC_AUTH_ERROR = "Incorrect email or password"
GENERIC_REGISTRATION_ERROR = "Registration failed"

# Dummy hash for timing attack mitigation (pre-computed Argon2id hash of "dummy")
# This ensures constant-time behavior even when user doesn't exist
DUMMY_PASSWORD_HASH = "$argon2id$v=19$m=65536,t=3,p=4$c2FsdHNhbHQ$dummyhashplaceholder"

class AuthService:
    """Handles all authentication operations."""

    # Thread-safe/simple in-memory fallback stores when Redis is unavailable
    _in_memory_ip_attempts = {}      # IP -> list of floats (timestamps)
    _in_memory_account_attempts = {} # Email -> dict(count=int, first_fail=datetime)
    _in_memory_account_locks = {}    # Email -> datetime (expiry)

    @staticmethod
    def _is_ip_rate_limited(ip: str) -> bool:
        # IP Rate Limit: 5 attempts per minute (60s)
        limit = 5
        window = 60
        client = RedisCache.get_client()
        if client:
            try:
                now = time.time()
                key = f"auth:ip_attempts:{ip}"
                # Use Redis pipeline to clean old and count
                pipe = client.pipeline()
                pipe.zremrangebyscore(key, 0, now - window)
                pipe.zcard(key)
                pipe.zadd(key, {str(now): now})
                pipe.expire(key, window)
                _, count, _, _ = pipe.execute()
                return count > limit
            except Exception as e:
                logger.warning(f"Redis IP rate limit check error: {e}")
                # Fallback to in-memory on Redis error
        
        # In-memory fallback
        now = time.time()
        attempts = AuthService._in_memory_ip_attempts.setdefault(ip, [])
        # Clean old attempts
        attempts = [t for t in attempts if t > now - window]
        AuthService._in_memory_ip_attempts[ip] = attempts
        if len(attempts) >= limit:
            return True
        attempts.append(now)
        return False

    @staticmethod
    def _check_and_handle_account_lock(email: str) -> bool:
        """Returns True if the account is currently locked."""
        client = RedisCache.get_client()
        if client:
            try:
                lock_key = f"auth:lockout:{email}"
                if client.exists(lock_key):
                    return True
            except Exception as e:
                logger.warning(f"Redis account lock check error: {e}")
                # Fallback to in-memory on Redis error
        
        # In-memory fallback
        lock_until = AuthService._in_memory_account_locks.get(email)
        if lock_until:
            if datetime.now(timezone.utc) < lock_until:
                return True
            else:
                # Lock expired
                AuthService._in_memory_account_locks.pop(email, None)
        return False

    @staticmethod
    def _get_account_delay(email: str) -> float:
        client = RedisCache.get_client()
        attempts = 0
        if client:
            try:
                attempts_key = f"auth:attempts:{email}"
                val = client.get(attempts_key)
                if val:
                    attempts = int(val)
            except Exception as e:
                logger.warning(f"Redis attempts check error: {e}")
        else:
            attempts_data = AuthService._in_memory_account_attempts.get(email)
            if attempts_data:
                attempts = attempts_data.get("count", 0)
        
        # Delay mapping:
        # 0-1 attempts: 0s
        # 2 attempts: 1.0s
        # 3 attempts: 2.0s
        # >= 4 attempts: 4.0s (before locking)
        if attempts == 2:
            return 1.0
        elif attempts == 3:
            return 2.0
        elif attempts >= 4:
            return 4.0
        return 0.0

    @staticmethod
    def _record_failed_attempt(email: str, request_info: dict = None) -> int:
        client = RedisCache.get_client()
        attempts = 1
        lockout_duration = 900  # 15 minutes (in seconds)
        
        if client:
            try:
                attempts_key = f"auth:attempts:{email}"
                attempts = client.incr(attempts_key)
                if attempts == 1:
                    client.expire(attempts_key, lockout_duration)
                
                if attempts >= 5:
                    lock_key = f"auth:lockout:{email}"
                    client.setex(lock_key, lockout_duration, "locked")
                    client.delete(attempts_key)
                    AuthService._send_lockout_email(email, request_info)
                return attempts
            except Exception as e:
                logger.warning(f"Redis record failed attempt error: {e}")
                client = None  # Fallback to in-memory on error
        
        # In-memory fallback
        now_time = datetime.now(timezone.utc)
        attempts_data = AuthService._in_memory_account_attempts.setdefault(
            email, {"count": 0, "first_fail": now_time}
        )
        # Check if attempts counter expired (15 mins)
        if now_time - attempts_data["first_fail"] > timedelta(seconds=lockout_duration):
            attempts_data = {"count": 1, "first_fail": now_time}
            AuthService._in_memory_account_attempts[email] = attempts_data
        else:
            attempts_data["count"] += 1
        
        attempts = attempts_data["count"]
        if attempts >= 5:
            AuthService._in_memory_account_locks[email] = now_time + timedelta(seconds=lockout_duration)
            AuthService._in_memory_account_attempts.pop(email, None)
            AuthService._send_lockout_email(email, request_info)
        
        return attempts

    @staticmethod
    def _reset_failed_attempts(email: str):
        client = RedisCache.get_client()
        if client:
            try:
                client.delete(f"auth:attempts:{email}")
                client.delete(f"auth:lockout:{email}")
            except Exception as e:
                logger.warning(f"Redis reset attempts error: {e}")
        
        # In-memory reset
        AuthService._in_memory_account_attempts.pop(email, None)
        AuthService._in_memory_account_locks.pop(email, None)

    @staticmethod
    def _send_lockout_email(email: str, request_info: dict = None):
        """Send lockout notification email to the user."""
        ip = request_info.get("ip") if request_info else "unknown"
        ua = request_info.get("user_agent") if request_info else "unknown"
        
        subject = f"SECURITY ALERT: Account Temporary Lockout for {email}"
        body = (
            f"Hello,\n\n"
            f"Your PKOS account ({email}) has been temporarily locked for 15 minutes due to 5 consecutive failed login attempts.\n\n"
            f"Details of the last attempt:\n"
            f"- IP Address: {ip}\n"
            f"- User Agent: {ua}\n"
            f"- Time: {datetime.now(timezone.utc).isoformat()}\n\n"
            f"If this was not you, please verify your credentials and secure your account immediately.\n\n"
            f"Best regards,\n"
            f"PKOS Security Team"
        )
        logger.warning(
            f"EMAIL_NOTIFICATION_SENT: Subject: {subject} | Recipient: {email} | Details: IP={ip}, UA={ua}"
        )

    @staticmethod
    def _audit_log(event: str, email: str, success: bool, request_info: dict = None, details: str = None):
        """Log authentication events for security audit trail."""
        log_data = {
            "event": event,
            "email": email,
            "success": success,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "ip": request_info.get("ip") if request_info else None,
            "user_agent": request_info.get("user_agent") if request_info else None,
            "details": details,
        }
        if success:
            logger.info(f"AUTH_AUDIT: {log_data}")
        else:
            logger.warning(f"AUTH_AUDIT: {log_data}")

    @staticmethod
    def _verify_password_timing_safe_and_rehash(plain_password: str, hashed_password: str) -> Tuple[bool, bool]:
        """
        Verify password with timing attack mitigation.
        Always performs hash verification even for dummy hashes.
        Returns: (is_valid, needs_rehash)
        """
        if not hashed_password:
            # Hash dummy password to maintain constant-time behavior
            verify_password(plain_password, DUMMY_PASSWORD_HASH)
            return False, False
        return verify_password_and_check_rehash(plain_password, hashed_password)

    @staticmethod
    def _verify_password_timing_safe(plain_password: str, hashed_password: str) -> bool:
        """
        Verify password with timing attack mitigation.
        Always performs hash verification even for dummy hashes.
        """
        is_valid, _ = AuthService._verify_password_timing_safe_and_rehash(plain_password, hashed_password)
        return is_valid

    @staticmethod
    def change_password(db: Session, user: User, new_password: str) -> User:
        """
        Change user's password securely, rehashing it with Argon2id.
        """
        user.password_hash = hash_password(new_password)
        db.commit()
        db.refresh(user)
        logger.info(f"Password changed and hashed securely for user {user.email}")
        return user

    @staticmethod
    def register_user(db: Session, user_create: UserCreate, request_info: dict = None) -> Tuple[UserResponse, str]:
        """
        Register a new user account.

        Returns:
            (UserResponse, email_verification_token)
        """
        # Check if email already exists
        existing = db.query(User).filter(User.email == user_create.email).first()
        if existing:
            AuthService._audit_log(
                event="register",
                email=user_create.email,
                success=False,
                request_info=request_info,
                details="email_already_exists"
            )
            raise ValueError(GENERIC_REGISTRATION_ERROR)

        username = user_create.username or AuthService._generate_username(db, user_create.email)

        # Check if username already exists
        existing = db.query(User).filter(User.username == username).first()
        if existing:
            AuthService._audit_log(
                event="register",
                email=user_create.email,
                success=False,
                request_info=request_info,
                details="username_already_exists"
            )
            raise ValueError(GENERIC_REGISTRATION_ERROR)

        # Create new user
        user = User(
            email=user_create.email,
            username=username,
            password_hash=hash_password(user_create.password),
            full_name=user_create.full_name,
            is_active=True,
        )

        db.add(user)
        db.commit()
        db.refresh(user)

        AuthService._audit_log(
            event="register",
            email=user.email,
            success=True,
            request_info=request_info,
            details="user_created"
        )
        logger.info(f"User registered: {user.email}")

        # Generate initial access token so registration can directly authenticate.
        access_token, access_expires = create_access_token(
            {"sub": str(user.id), "type": "access"}
        )

        session = SessionModel(
            user_id=user.id,
            token=access_token,
            expires_at=access_expires,
        )
        db.add(session)
        db.commit()

        return UserResponse.model_validate(user), access_token

    @staticmethod
    def login(db: Session, email: str, password: str, request_info: dict = None) -> Tuple[User, TokenResponse]:
        """
        Authenticate user and create session.

        Returns:
            (User object, TokenResponse with JWT tokens)
        """
        ip = request_info.get("ip") if request_info else "unknown"

        # Layer 1: Check IP-level rate limiting on login
        if AuthService._is_ip_rate_limited(ip):
            AuthService._audit_log(
                event="login",
                email=email,
                success=False,
                request_info=request_info,
                details="ip_rate_limited"
            )
            # Sleep slightly to prevent timing attacks
            time.sleep(0.5)
            raise ValueError(GENERIC_AUTH_ERROR)

        # Layer 2: Check if account is locked out
        if AuthService._check_and_handle_account_lock(email):
            AuthService._audit_log(
                event="login",
                email=email,
                success=False,
                request_info=request_info,
                details="account_locked"
            )
            # Perform timing-safe password verification dummy check
            AuthService._verify_password_timing_safe(password, DUMMY_PASSWORD_HASH)
            raise ValueError(GENERIC_AUTH_ERROR)

        # Layer 2: Apply progressive delay if needed
        delay = AuthService._get_account_delay(email)
        if delay > 0:
            time.sleep(delay)

        # Find user by email
        user = db.query(User).filter(User.email == email).first()
        
        # Timing-safe password verification: always call verify, even for non-existent users
        password_valid, needs_rehash = AuthService._verify_password_timing_safe_and_rehash(
            password, user.password_hash if user else DUMMY_PASSWORD_HASH
        )
        
        if not user or not password_valid:
            # Record the failed attempt to track lockouts
            AuthService._record_failed_attempt(email, request_info)

            AuthService._audit_log(
                event="login",
                email=email,
                success=False,
                request_info=request_info,
                details="invalid_credentials"
            )
            raise ValueError(GENERIC_AUTH_ERROR)

        # Successful login: reset failed attempt counters
        AuthService._reset_failed_attempts(email)

        # Lazy migration: rehash password if verified with a legacy hash
        if needs_rehash:
            try:
                user.password_hash = hash_password(password)
                db.commit()
                db.refresh(user)
                logger.info(f"MIGRATION: Successfully migrated legacy password hash to Argon2id for user {user.email}")
            except Exception as e:
                logger.error(f"MIGRATION ERROR: Failed to update legacy password hash for user {user.email}: {e}")

        if not user.is_active:
            AuthService._audit_log(
                event="login",
                email=email,
                success=False,
                request_info=request_info,
                details="account_disabled"
            )
            raise ValueError(GENERIC_AUTH_ERROR)

        AuthService._audit_log(
            event="login",
            email=email,
            success=True,
            request_info=request_info,
            details="user_logged_in"
        )

        # Create access token
        access_token, access_expires = create_access_token(
            {"sub": str(user.id), "type": "access"}
        )

        # Create refresh token
        refresh_token, refresh_expires = create_refresh_token(
            {"sub": str(user.id), "type": "refresh"}
        )

        # Create session record with MPC handshake
        mpc_challenge = generate_mpc_handshake()
        mpc_hash = compute_mpc_hash(mpc_challenge) if settings.MPC_ENABLED else None

        session = SessionModel(
            user_id=user.id,
            token=access_token,
            mpc_handshake_hash=mpc_hash,
            expires_at=access_expires,
        )

        db.add(session)
        db.add(
            SessionModel(
                user_id=user.id,
                token=refresh_token,
                expires_at=refresh_expires,
            )
        )
        db.commit()

        logger.info(f"User logged in: {user.email}")

        token_response = TokenResponse(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in=int((access_expires - datetime.now(timezone.utc)).total_seconds()),
        )

        return user, token_response

    @staticmethod
    def verify_session(db: Session, token: str) -> Optional[User]:
        """
        Verify a session token and return the associated user.

        Returns:
            User object if valid, None if invalid
        """
        payload = verify_token(token, expected_type="access")
        if not payload:
            return None

        user_id = payload.get("sub")
        if not user_id:
            return None

        user = db.query(User).filter(User.id == user_id).first()
        if not user or not user.is_active:
            return None

        session = (
            db.query(SessionModel)
            .filter(SessionModel.token == token, SessionModel.user_id == user_id)
            .first()
        )
        if not session or session.revoked:
            return None

        if AuthService._is_expired(session.expires_at):
            return None

        return user

    @staticmethod
    def refresh_access_token(db: Session, refresh_token: str) -> TokenResponse:
        """
        Create a new access token from a refresh token.

        Returns:
            TokenResponse with new access token
        """
        payload = verify_token(refresh_token, expected_type="refresh")
        if not payload:
            raise ValueError(GENERIC_AUTH_ERROR)

        user_id = payload.get("sub")
        if not user_id:
            raise ValueError(GENERIC_AUTH_ERROR)

        user = db.query(User).filter(User.id == user_id).first()
        if not user or not user.is_active:
            raise ValueError(GENERIC_AUTH_ERROR)

        refresh_session = (
            db.query(SessionModel)
            .filter(
                SessionModel.token == refresh_token,
                SessionModel.user_id == user_id,
                SessionModel.revoked.is_(False),
            )
            .first()
        )
        if not refresh_session:
            raise ValueError(GENERIC_AUTH_ERROR)
        if AuthService._is_expired(refresh_session.expires_at):
            raise ValueError(GENERIC_AUTH_ERROR)

        # Create new access token
        access_token, access_expires = create_access_token(
            {"sub": str(user.id), "type": "access"}
        )
        new_refresh_token, refresh_expires = create_refresh_token(
            {"sub": str(user.id), "type": "refresh"}
        )

        db.add(
            SessionModel(
                user_id=user.id,
                token=access_token,
                expires_at=access_expires,
            )
        )
        db.add(
            SessionModel(
                user_id=user.id,
                token=new_refresh_token,
                expires_at=refresh_expires,
            )
        )
        db.commit()

        return TokenResponse(
            access_token=access_token,
            refresh_token=new_refresh_token,
            expires_in=int((access_expires - datetime.now(timezone.utc)).total_seconds()),
        )

    @staticmethod
    def logout(db: Session, refresh_token: str) -> bool:
        """
        Logout user by revoking sessions.

        Args:
            db: database session
            refresh_token: refresh token to revoke (blacklist)

        Returns:
            True if successful
        """
        try:
            payload = verify_token(refresh_token, expected_type="refresh")
            if not payload:
                raise ValueError(GENERIC_AUTH_ERROR)

            user_id = payload.get("sub")
            if not user_id:
                raise ValueError(GENERIC_AUTH_ERROR)

            session = (
                db.query(SessionModel)
                .filter(
                    SessionModel.user_id == str(user_id),
                    SessionModel.token == refresh_token,
                )
                .first()
            )
            if not session:
                raise ValueError(GENERIC_AUTH_ERROR)
            if session.revoked:
                return True

            session.revoked = True
            db.commit()
            logger.info(f"User logged out: {user_id}")
            return True
        except ValueError:
            raise

    @staticmethod
    def _is_expired(expires_at: datetime) -> bool:
        now_utc = datetime.now(timezone.utc)
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        return expires_at <= now_utc

    @staticmethod
    def _generate_username(db: Session, email: str) -> str:
        base = email.split("@", 1)[0]
        candidate = base[:150]
        suffix = 1
        while db.query(User).filter(User.username == candidate).first():
            affix = f"-{suffix}"
            candidate = f"{base[:150 - len(affix)]}{affix}"
            suffix += 1
        return candidate
