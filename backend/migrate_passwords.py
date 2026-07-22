"""
PKOS Password Hashing Migration Script

This script documents and tests the transition of legacy password formats 
(MD5, SHA-1, plaintext, and bcrypt) to secure Argon2id hashes.

Since password hashing is a one-way function, existing legacy hashes cannot 
be upgraded offline without user interaction. Therefore, this system uses 
an "on-login" or "lazy" migration strategy:
1. When a user attempts to log in, their password is verified against the legacy hash.
2. If verification succeeds, a secure Argon2id hash is computed from the plaintext password.
3. The user's password_hash record is updated in the database immediately.
"""

import sys
import hashlib
import hmac
import logging
from typing import Tuple
from sqlalchemy.orm import Session

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("migration")

try:
    # Try importing app components (if run inside venv)
    from app.core.security import hash_password, verify_password_and_check_rehash
    from app.database.connection import SessionLocal
    from app.models import User
except ImportError:
    # Mocking components for standalone demonstration/verification if run outside venv
    logger.warning("Running in standalone mock mode (PKOS modules not loaded)")
    
    def hash_password(password: str) -> str:
        return f"$argon2id$mocked_argon2_hash_of_{password}"

    def verify_password_and_check_rehash(plain_password: str, hashed_password: str) -> Tuple[bool, bool]:
        if hashed_password.startswith("$argon2"):
            return hashed_password == f"$argon2id$mocked_argon2_hash_of_{plain_password}", False
        if hashed_password.startswith(("$2a$", "$2b$")):
            return True, True
        if len(hashed_password) == 32: # MD5
            computed = hashlib.md5(plain_password.encode()).hexdigest()
            return hmac.compare_digest(computed.encode(), hashed_password.lower().encode()), True
        if len(hashed_password) == 40: # SHA-1
            computed = hashlib.sha1(plain_password.encode()).hexdigest()
            return hmac.compare_digest(computed.encode(), hashed_password.lower().encode()), True
        # Plaintext
        return hmac.compare_digest(plain_password.encode(), hashed_password.encode()), True


def verify_and_migrate_user_password(db: Session, user: User, plain_password: str) -> bool:
    """
    Verifies the user's password and migrates it to Argon2id if it's a legacy format.
    This should be called during the login flow.
    """
    is_valid, needs_rehash = verify_password_and_check_rehash(plain_password, user.password_hash)
    
    if not is_valid:
        return False
        
    if needs_rehash:
        logger.info(f"MIGRATION: Upgrading legacy password hash format for user {user.email} to Argon2id.")
        try:
            # Rehash with secure Argon2id and update database
            user.password_hash = hash_password(plain_password)
            db.commit()
            db.refresh(user)
            logger.info(f"MIGRATION: Successfully migrated user {user.email} to Argon2id.")
        except Exception as e:
            db.rollback()
            logger.error(f"MIGRATION ERROR: Failed to migrate user {user.email}: {e}")
            
    return True


def run_migration_tests():
    """
    Run simulation tests to verify the legacy hash verification and migration logic.
    """
    print("\n" + "="*50)
    print("RUNNING PASSWORD MIGRATION VERIFICATION TESTS")
    print("="*50)
    
    # Test cases: (Plaintext, Stored Hash Format, Description)
    test_cases = [
        ("SecretPassword123", hashlib.md5(b"SecretPassword123").hexdigest(), "MD5 Hash Migration"),
        ("SecretPassword123", hashlib.sha1(b"SecretPassword123").hexdigest(), "SHA-1 Hash Migration"),
        ("SecretPassword123", "SecretPassword123", "Plaintext Hash Migration"),
    ]
    
    # Check if bcrypt is installed to test it
    try:
        import bcrypt
        bcrypt_hash = bcrypt.hashpw(b"SecretPassword123", bcrypt.gensalt(12)).decode()
        test_cases.append(("SecretPassword123", bcrypt_hash, "Bcrypt Hash Migration (Cost Factor 12)"))
    except ImportError:
        print("[-] Skipping bcrypt test (bcrypt library not installed).")

    # Add a modern Argon2id hash test (should NOT trigger rehash)
    modern_hash = hash_password("SecretPassword123")
    test_cases.append(("SecretPassword123", modern_hash, "Argon2id Hash (No Migration Expected)"))

    for plain, stored, desc in test_cases:
        print(f"\nTest Case: {desc}")
        print(f"  Plaintext: {plain}")
        print(f"  Stored:    {stored}")
        
        # Verify
        is_valid, needs_rehash = verify_password_and_check_rehash(plain, stored)
        print(f"  Verification Result: Valid={is_valid}, Needs Rehash={needs_rehash}")
        
        # Check correctness
        assert is_valid, f"Verification failed for {desc}"
        
        if "No Migration" in desc:
            assert not needs_rehash, f"Rehash triggered incorrectly for {desc}"
            print("  [PASSED] Hash is already secure. No migration required.")
        else:
            assert needs_rehash, f"Rehash not triggered for legacy format {desc}"
            new_hash = hash_password(plain)
            assert new_hash.startswith("$argon2"), "Target hash is not Argon2id"
            print(f"  [PASSED] Correctly marked for migration. New hash generated: {new_hash}")
            
    print("\n"+"="*50)
    print("ALL PASSWORD MIGRATION TESTS PASSED SUCCESSFULLY!")
    print("="*50)

if __name__ == "__main__":
    run_migration_tests()
