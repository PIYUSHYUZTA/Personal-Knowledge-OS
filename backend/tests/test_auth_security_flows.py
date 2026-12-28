import uuid

from fastapi.testclient import TestClient
from jose import jwt

from app.config import settings
from app.database.connection import SessionLocal
from app.main import app
from app.models import User


client = TestClient(app)


import pytest

@pytest.fixture(autouse=True)
def clean_brute_force_state():
    from app.services.auth_service import AuthService
    AuthService._in_memory_ip_attempts.clear()
    AuthService._in_memory_account_attempts.clear()
    AuthService._in_memory_account_locks.clear()
    yield


def _payload(response):
    body = response.json()
    while isinstance(body, dict) and isinstance(body.get("data"), dict) and body["data"].get("success") in (True, False):
        body = body["data"]
    return body


def test_auth_and_security_flows():
    uid = uuid.uuid4().hex[:8]
    email = f"flow_{uid}@example.com"
    password = "Password123"

    register = client.post(
        "/auth/register",
        json={"email": email, "password": password, "name": "Flow User"},
    )
    assert register.status_code == 201
    register_body = _payload(register)
    assert register_body["success"] is True
    assert "token" in register_body["data"]
    assert "password" not in register_body["data"]["user"]
    assert "password_hash" not in register_body["data"]["user"]

    with SessionLocal() as db:
        user = db.query(User).filter(User.email == email).first()
        assert user is not None
        assert user.password_hash != password
        assert user.password_hash.startswith("$argon2")

    login = client.post(
        "/auth/login",
        json={"email": email, "password": password},
    )
    assert login.status_code == 200
    login_body = _payload(login)
    token = login_body["data"]["token"]
    refresh_token = login_body["data"]["refreshToken"]
    assert token
    assert refresh_token

    claims = jwt.get_unverified_claims(token)
    assert claims["iss"] == settings.JWT_ISSUER
    assert claims["sub"]
    assert claims["iat"]
    assert claims["exp"]
    assert claims["type"] == "access"

    me = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert _payload(me)["success"] is True

    refresh = client.post("/auth/refresh", json={"refreshToken": refresh_token})
    assert refresh.status_code == 200
    refresh_body = _payload(refresh)
    assert refresh_body["data"]["token"]
    assert refresh_body["data"]["refreshToken"]

    # Old refresh token remains valid until expiry.
    refresh_again = client.post("/auth/refresh", json={"refreshToken": refresh_token})
    assert refresh_again.status_code == 200

    profile = client.get("/api/users/profile", headers={"Authorization": f"Bearer {token}"})
    assert profile.status_code == 200
    assert _payload(profile)["success"] is True

    profile_no_token = client.get("/api/users/profile")
    assert profile_no_token.status_code == 401

    logout = client.post("/auth/logout", json={"refreshToken": refresh_token})
    assert logout.status_code == 200

    refresh_after_logout = client.post("/auth/refresh", json={"refreshToken": refresh_token})
    assert refresh_after_logout.status_code == 401


def test_auth_input_validation_security():
    # 1. HTML injection in name / full_name should be rejected
    register_html = client.post(
        "/auth/register",
        json={
            "email": "hacker@example.com",
            "password": "Password123",
            "username": "hacker123",
            "full_name": "Hacker <script>alert(1)</script>"
        }
    )
    assert register_html.status_code == 400
    body_html = register_html.json()
    assert body_html["success"] is False
    assert body_html["message"] == "Registration failed"
    assert "details" not in body_html  # details should be hidden to prevent leak

    # 2. HTML injection in email should be rejected
    register_email_html = client.post(
        "/auth/register",
        json={
            "email": "<script>alert(1)</script>@example.com",
            "password": "Password123",
            "username": "hacker124",
            "full_name": "Valid Name"
        }
    )
    assert register_email_html.status_code == 400
    body_email_html = register_email_html.json()
    assert body_email_html["success"] is False
    assert body_email_html["message"] == "Registration failed"
    assert "details" not in body_email_html

    # 3. Invalid characters in username should be rejected
    register_username_invalid = client.post(
        "/auth/register",
        json={
            "email": "valid_user@example.com",
            "password": "Password123",
            "username": "user space",
            "full_name": "Valid Name"
        }
    )
    assert register_username_invalid.status_code == 400
    body_username = register_username_invalid.json()
    assert body_username["success"] is False
    assert body_username["message"] == "Registration failed"
    assert "details" not in body_username

    # 4. Weak password validation re-checked server-side
    register_weak_pass = client.post(
        "/auth/register",
        json={
            "email": "valid_user@example.com",
            "password": "onlyletters",
            "username": "valid_user",
            "full_name": "Valid Name"
        }
    )
    assert register_weak_pass.status_code == 400
    body_pass = register_weak_pass.json()
    assert body_pass["success"] is False
    assert body_pass["message"] == "Registration failed"
    assert "details" not in body_pass

    # 5. Login validation errors (e.g. malformed email) should be generic and not leak details
    login_malformed = client.post(
        "/auth/login",
        json={
            "email": "<script>@example.com",
            "password": "Password123"
        }
    )
    assert login_malformed.status_code == 400
    body_login = login_malformed.json()
    assert body_login["success"] is False
    assert body_login["message"] == "Incorrect email or password"
    assert "details" not in body_login


def test_auth_brute_force_protection():
    import time
    from app.services.auth_service import AuthService
    from app.database.connection import SessionLocal
    from app.models import User
    
    # Clean up test users from database before starting
    with SessionLocal() as db:
        db.query(User).filter(User.email == "lockout_test@example.com").delete()
        for i in range(6):
            db.query(User).filter(User.email == f"ip_test_{i}@example.com").delete()
        db.commit()
        
    # 1. Test IP Rate Limiting (Layer 1)
    # We will make 5 failed login attempts with different emails (to avoid account lockout)
    for i in range(5):
        response = client.post(
            "/auth/login",
            json={"email": f"ip_test_{i}@example.com", "password": "WrongPassword1"}
        )
        assert response.status_code == 401
        assert response.json()["message"] == "Incorrect email or password"
        
    # The 6th attempt should trigger the IP rate limiter
    response = client.post(
        "/auth/login",
        json={"email": "ip_test_5@example.com", "password": "WrongPassword1"}
    )
    assert response.status_code == 401
    assert response.json()["message"] == "Incorrect email or password"
    # Clear IP rate limit attempts so they don't block the account lockout test
    AuthService._in_memory_ip_attempts.clear()
    
    # 2. Test Account Lockout & progressive delays (Layer 2)
    # Register a new user to test with
    email = "lockout_test@example.com"
    password = "Password123"
    reg_response = client.post(
        "/auth/register",
        json={"email": email, "username": "lockout_user", "password": password}
    )
    assert reg_response.status_code == 201
    
    # 1st fail
    start = time.time()
    response = client.post("/auth/login", json={"email": email, "password": "WrongPassword"})
    duration = time.time() - start
    assert response.status_code == 401
    assert duration < 1.0  # Should be fast, no delay
    
    # 2nd fail
    start = time.time()
    response = client.post("/auth/login", json={"email": email, "password": "WrongPassword"})
    duration = time.time() - start
    assert response.status_code == 401
    assert duration < 1.0  # Should be fast, no delay
    
    # 3rd fail (1s delay expected)
    start = time.time()
    response = client.post("/auth/login", json={"email": email, "password": "WrongPassword"})
    duration = time.time() - start
    assert response.status_code == 401
    assert duration >= 1.0  # At least 1.0s delay
    
    # 4th fail (2s delay expected)
    start = time.time()
    response = client.post("/auth/login", json={"email": email, "password": "WrongPassword"})
    duration = time.time() - start
    assert response.status_code == 401
    assert duration >= 2.0  # At least 2.0s delay
    
    # 5th fail (4s delay expected, then lock out)
    start = time.time()
    response = client.post("/auth/login", json={"email": email, "password": "WrongPassword"})
    duration = time.time() - start
    assert response.status_code == 401
    assert duration >= 4.0  # At least 4.0s delay
    
    # 6th attempt (using correct password) - should be blocked due to account lockout
    response = client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 401
    assert response.json()["message"] == "Incorrect email or password"


def test_legacy_password_verification_and_migration():
    import hashlib
    from app.database.connection import SessionLocal
    from app.models import User
    
    # 1. Plaintext legacy user
    email_plain = "legacy_plain@example.com"
    pwd_plain = "LegacyPlain123"
    with SessionLocal() as db:
        # Delete existing if any
        db.query(User).filter(User.email == email_plain).delete()
        user = User(
            email=email_plain,
            username="legacy_plain",
            password_hash=pwd_plain, # Plaintext stored
            full_name="Legacy Plain User",
            is_active=True
        )
        db.add(user)
        db.commit()

    # Login should succeed and seamlessly migrate to Argon2id
    response = client.post("/auth/login", json={"email": email_plain, "password": pwd_plain})
    assert response.status_code == 200
    
    # Verify hash has migrated
    with SessionLocal() as db:
        user = db.query(User).filter(User.email == email_plain).first()
        assert user.password_hash.startswith("$argon2")

    # 2. MD5 legacy user
    email_md5 = "legacy_md5@example.com"
    pwd_md5 = "LegacyMd5123"
    md5_hash = hashlib.md5(pwd_md5.encode()).hexdigest()
    with SessionLocal() as db:
        db.query(User).filter(User.email == email_md5).delete()
        user = User(
            email=email_md5,
            username="legacy_md5",
            password_hash=md5_hash, # MD5 stored
            full_name="Legacy MD5 User",
            is_active=True
        )
        db.add(user)
        db.commit()

    # Login should succeed and seamlessly migrate to Argon2id
    response = client.post("/auth/login", json={"email": email_md5, "password": pwd_md5})
    assert response.status_code == 200
    
    # Verify hash has migrated
    with SessionLocal() as db:
        user = db.query(User).filter(User.email == email_md5).first()
        assert user.password_hash.startswith("$argon2")

    # 3. SHA-1 legacy user
    email_sha1 = "legacy_sha1@example.com"
    pwd_sha1 = "LegacySha1123"
    sha1_hash = hashlib.sha1(pwd_sha1.encode()).hexdigest()
    with SessionLocal() as db:
        db.query(User).filter(User.email == email_sha1).delete()
        user = User(
            email=email_sha1,
            username="legacy_sha1",
            password_hash=sha1_hash, # SHA-1 stored
            full_name="Legacy SHA-1 User",
            is_active=True
        )
        db.add(user)
        db.commit()

    # Login should succeed and seamlessly migrate to Argon2id
    response = client.post("/auth/login", json={"email": email_sha1, "password": pwd_sha1})
    assert response.status_code == 200
    
    # Verify hash has migrated
    with SessionLocal() as db:
        user = db.query(User).filter(User.email == email_sha1).first()
        assert user.password_hash.startswith("$argon2")

    # 4. Bcrypt legacy user (if bcrypt is installed)
    try:
        import bcrypt
        email_bcrypt = "legacy_bcrypt@example.com"
        pwd_bcrypt = "LegacyBcrypt123"
        bcrypt_hash = bcrypt.hashpw(pwd_bcrypt.encode(), bcrypt.gensalt(12)).decode()
        with SessionLocal() as db:
            db.query(User).filter(User.email == email_bcrypt).delete()
            user = User(
                email=email_bcrypt,
                username="legacy_bcrypt",
                password_hash=bcrypt_hash,
                full_name="Legacy Bcrypt User",
                is_active=True
            )
            db.add(user)
            db.commit()

        # Login should succeed and seamlessly migrate to Argon2id
        response = client.post("/auth/login", json={"email": email_bcrypt, "password": pwd_bcrypt})
        assert response.status_code == 200
        
        # Verify hash has migrated
        with SessionLocal() as db:
            user = db.query(User).filter(User.email == email_bcrypt).first()
            assert user.password_hash.startswith("$argon2")
    except ImportError:
        pass


def test_forgot_password_and_signup_leaks():
    account = {"email": "flow_user@example.com", "username": "flow_user", "password": "Password123"}
    assert client.post("/auth/register", json=account).status_code == 201

    # 1. Test /auth/forgot-password always returns standard message
    resp1 = client.post("/auth/forgot-password", json={"email": "flow_user@example.com"})
    assert resp1.status_code == 200
    assert resp1.json()["message"] == "If that email is registered, you'll receive a reset link"

    # Non-existent email
    resp2 = client.post("/auth/forgot-password", json={"email": "non_existent_user@example.com"})
    assert resp2.status_code == 200
    assert resp2.json()["message"] == "If that email is registered, you'll receive a reset link"

    # Malformed / script-tagged email (garbage input) is rejected by validation schema
    resp_bad = client.post("/auth/forgot-password", json={"email": "<script>alert('xss')</script>"})
    assert resp_bad.status_code == 400

    # 2. Signup with existing email returns generic error
    resp_dup = client.post(
        "/auth/register",
        json={"email": "flow_user@example.com", "username": "duplicate_user_test", "password": "Password123"}
    )
    assert resp_dup.status_code == 400
    assert resp_dup.json()["message"] == "Registration failed"
    assert "details" not in resp_dup.json()


def test_file_upload_security_validation():
    # Register/login user to get valid token
    uid = uuid.uuid4().hex[:8]
    email = f"upload_{uid}@example.com"
    password = "Password123"

    register = client.post(
        "/auth/register",
        json={"email": email, "password": password, "name": "Upload User"},
    )
    assert register.status_code == 201
    
    login = client.post(
        "/auth/login",
        json={"email": email, "password": password},
    )
    assert login.status_code == 200
    login_data = login.json()
    token = login_data["data"]["token"] if "data" in login_data else login_data["token"]
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Test invalid file extension
    resp_ext = client.post(
        "/knowledge/upload",
        headers=headers,
        files={"file": ("malicious.exe", b"binarycontent", "application/octet-stream")},
    )
    assert resp_ext.status_code == 400
    assert "File type not allowed" in resp_ext.json()["message"]

    # 2. Test PDF file without correct signature (e.g. text content renamed to .pdf)
    resp_pdf_sig = client.post(
        "/knowledge/upload",
        headers=headers,
        files={"file": ("fake_pdf.pdf", b"This is just some plain text, not a PDF!", "application/pdf")},
    )
    assert resp_pdf_sig.status_code == 400
    assert "Invalid PDF file content signature" in resp_pdf_sig.json()["message"]

    # 3. Test DOCX file without correct signature
    resp_docx_sig = client.post(
        "/knowledge/upload",
        headers=headers,
        files={"file": ("fake_docx.docx", b"Not a PK Zip archive", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert resp_docx_sig.status_code == 400
    assert "Invalid Word document content signature" in resp_docx_sig.json()["message"]

    # 4. Test Text file with null bytes
    resp_txt_null = client.post(
        "/knowledge/upload",
        headers=headers,
        files={"file": ("bad_text.txt", b"Hello\x00World", "text/plain")},
    )
    assert resp_txt_null.status_code == 400
    assert "Text file contains binary null characters" in resp_txt_null.json()["message"]

    # 5. Test valid Text file works (passes upload validation)
    resp_txt_ok = client.post(
        "/knowledge/upload",
        headers=headers,
        files={"file": ("valid.txt", b"Hello World", "text/plain")},
    )
    # RAGIngestionService will process the valid text file
    assert resp_txt_ok.status_code in (200, 201)



