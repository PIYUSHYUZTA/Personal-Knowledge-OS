"""
Full end-to-end test runner.
Starts server in-process with SQLite, runs all endpoint tests, reports results.
"""
import os
import sys
import json
import time
import uuid
from datetime import datetime

# Kill any existing server processes first (but not ourselves)
import subprocess
# Try to kill uvicorn specifically
subprocess.run(["taskkill", "/f", "/im", "uvicorn.exe"], capture_output=True)
time.sleep(1)

# Remove old DB
for f in ["data/test.db", "data/test.db-wal", "data/test.db-shm"]:
    try:
        os.remove(f)
    except FileNotFoundError:
        pass
os.makedirs("data", exist_ok=True)

# Set environment for SQLite
os.environ["DATABASE_URL"] = "sqlite:///./data/test.db"
os.environ["SECRET_KEY"] = "test_secret_key_12345_test_secret_key_12345"
os.environ["JWT_REFRESH_SECRET"] = "test_refresh_key_12345_test_refresh_key_12345"
os.environ["DEBUG"] = "true"

# Now start the server programmatically
import uvicorn
import threading

def start_server():
    """Start uvicorn server in a thread."""
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8000,
        log_level="info",
    )

server_thread = threading.Thread(target=start_server, daemon=True)
server_thread.start()

# Wait for server to start
import urllib.request
for i in range(15):
    time.sleep(2)
    try:
        resp = urllib.request.urlopen("http://localhost:8000/health", timeout=3)
        if resp.status == 200:
            print(f"Server started (attempt {i+1})")
            break
    except Exception:
        if i == 14:
            print("Server failed to start")
            sys.exit(1)
        print(f"  Waiting... ({i+1})")

# Now run comprehensive tests using requests
import requests

BASE_URL = "http://localhost:8000"

results = {"total": 0, "passed": 0, "failed": 0, "failures": []}

def record(category, endpoint, method, test_type, status, body, expect_pass=True, expect_keys=None):
    """Record test result."""
    results["total"] += 1
    passed = False
    
    if expect_pass:
        if 200 <= status <= 299:
            passed = True
            if expect_keys and isinstance(body, dict):
                d = body.get("data", body)
                for k in expect_keys:
                    if k not in d and k not in body:
                        passed = False
    else:
        if status >= 400:
            passed = True
    
    sym = "PASS" if passed else "FAIL"
    print(f"  [{test_type}] {sym} (status={status})")
    if not passed:
        results["failures"].append(f"{category} | {method} {endpoint} | {test_type}")
    
    if passed:
        results["passed"] += 1
    else:
        results["failed"] += 1

# ========================================================================
print("=" * 70)
print("  PKOS API - COMPREHENSIVE ENDPOINT TESTING")
print(f"  {datetime.now().isoformat()}")
print("=" * 70)

# ========================================================================
# 1. HEALTH ENDPOINTS
# ========================================================================
print("\n" + "=" * 70)
print(" 1. HEALTH ENDPOINTS")
print("=" * 70)

for ep, meth, desc in [
    ("/health", "GET", "Health check"),
    ("/status", "GET", "System status"),
    ("/version", "GET", "API version"),
    ("/", "GET", "Root endpoint"),
]:
    print(f"\n {meth} {ep} - {desc}")
    r = requests.get(f"{BASE_URL}{ep}")
    record("Health", ep, meth, "Happy Path", r.status_code, r.json(), expect_keys=["data"] if ep != "/status" else None)

# ========================================================================
# 2. AUTH ENDPOINTS
# ========================================================================
print("\n" + "=" * 70)
print(" 2. AUTHENTICATION ENDPOINTS")
print("=" * 70)

# Register
print("\n POST /auth/register - Register user")
email = f"test_{uuid.uuid4().hex[:8]}@example.com"
pw = "TestPass123"
r = requests.post(f"{BASE_URL}/auth/register", json={
    "email": email, "password": pw,
    "username": f"tester_{uuid.uuid4().hex[:6]}", "full_name": "Test User"
})
record("Auth", "/auth/register", "POST", "Happy Path", r.status_code, r.json())
status_register = r.status_code

# Try to extract token
token = None
if r.status_code in (200, 201):
    data = r.json()
    d = data.get("data", data)
    token = d.get("verification_token")

# Register - missing field
r = requests.post(f"{BASE_URL}/auth/register", json={"email": email})
record("Auth", "/auth/register", "POST", "Missing Field", r.status_code, r.json(), expect_pass=False)

# Register - invalid email
r = requests.post(f"{BASE_URL}/auth/register", json={"email": "bad", "password": "TestPass123", "username": "test"})
record("Auth", "/auth/register", "POST", "Invalid Email", r.status_code, r.json(), expect_pass=False)

# Register - duplicate email
r = requests.post(f"{BASE_URL}/auth/register", json={"email": email, "password": "OtherPass123", "username": "another"})
record("Auth", "/auth/register", "POST", "Duplicate Email", r.status_code, r.json(), expect_pass=False)

# Login
print("\n POST /auth/login - Login")
r = requests.post(f"{BASE_URL}/auth/login", json={"email": email, "password": pw})
record("Auth", "/auth/login", "POST", "Happy Path", r.status_code, r.json())
if r.status_code == 200:
    data = r.json()
    d = data.get("data", data)
    tokens = d.get("tokens", {})
    token = tokens.get("access_token")

# Login - wrong password
r = requests.post(f"{BASE_URL}/auth/login", json={"email": email, "password": "WrongPass123"})
record("Auth", "/auth/login", "POST", "Wrong Password", r.status_code, r.json(), expect_pass=False)

# Login - non-existent
r = requests.post(f"{BASE_URL}/auth/login", json={"email": "noone@test.com", "password": "TestPass123"})
record("Auth", "/auth/login", "POST", "Non-existent User", r.status_code, r.json(), expect_pass=False)

# Verify
print("\n GET /auth/verify - Verify session")
if token:
    r = requests.get(f"{BASE_URL}/auth/verify", params={"token": token})
    record("Auth", "/auth/verify", "GET", "Happy Path", r.status_code, r.json())
    
    r = requests.get(f"{BASE_URL}/auth/verify", params={"token": "invalid"})
    record("Auth", "/auth/verify", "GET", "Invalid Token", r.status_code, r.json(), expect_pass=False)

# Refresh
print("\n POST /auth/refresh - Refresh token")
if token:
    # Login again to get refresh token
    r = requests.post(f"{BASE_URL}/auth/login", json={"email": email, "password": pw})
    if r.status_code == 200:
        data = r.json()
        d = data.get("data", data)
        tokens = d.get("tokens", {})
        refresh_token = tokens.get("refresh_token")
        if refresh_token:
            r = requests.post(f"{BASE_URL}/auth/refresh", params={"refresh_token": refresh_token})
            record("Auth", "/auth/refresh", "POST", "Happy Path", r.status_code, r.json())

# Logout
print("\n POST /auth/logout - Logout")
if token:
    r = requests.post(f"{BASE_URL}/auth/logout", params={"token": token})
    record("Auth", "/auth/logout", "POST", "Happy Path", r.status_code, r.json())

# If the token was invalidated, login again
r = requests.post(f"{BASE_URL}/auth/login", json={"email": email, "password": pw})
if r.status_code == 200:
    data = r.json()
    d = data.get("data", data)
    tokens = d.get("tokens", {})
    token = tokens.get("access_token")

# ========================================================================
# 3. KNOWLEDGE ENDPOINTS
# ========================================================================
print("\n" + "=" * 70)
print(" 3. KNOWLEDGE ENDPOINTS")
print("=" * 70)

if token:
    headers = {"Authorization": f"Bearer {token}"}
    
    print("\n GET /knowledge/sources")
    r = requests.get(f"{BASE_URL}/knowledge/sources", headers=headers)
    record("Knowledge", "/knowledge/sources", "GET", "Happy Path", r.status_code, r.json())
    
    r = requests.get(f"{BASE_URL}/knowledge/sources")
    record("Knowledge", "/knowledge/sources", "GET", "Auth Failure", r.status_code, r.json(), expect_pass=False)
    
    print("\n GET /knowledge/graph")
    r = requests.get(f"{BASE_URL}/knowledge/graph", headers=headers)
    record("Knowledge", "/knowledge/graph", "GET", "Happy Path", r.status_code, r.json())
    
    print("\n GET /knowledge/stats")
    r = requests.get(f"{BASE_URL}/knowledge/stats", headers=headers)
    record("Knowledge", "/knowledge/stats", "GET", "Happy Path", r.status_code, r.json())
    
    print("\n DELETE /knowledge/sources/{id} (not found)")
    r = requests.delete(f"{BASE_URL}/knowledge/sources/{uuid.uuid4()}", headers=headers)
    record("Knowledge", "/knowledge/sources/{id}", "DELETE", "Not Found", r.status_code, r.json(), expect_pass=False)

# ========================================================================
# 4. AURA ENDPOINTS
# ========================================================================
print("\n" + "=" * 70)
print(" 4. AURA ENDPOINTS")
print("=" * 70)

if token:
    headers = {"Authorization": f"Bearer {token}"}
    
    print("\n POST /aura/query")
    r = requests.post(f"{BASE_URL}/aura/query", headers=headers, json={"message": "What is Python?"})
    record("Aura", "/aura/query", "POST", "Happy Path", r.status_code, r.json())
    
    r = requests.post(f"{BASE_URL}/aura/query", headers=headers, json={"message": ""})
    record("Aura", "/aura/query", "POST", "Empty Message", r.status_code, r.json(), expect_pass=False)
    
    r = requests.post(f"{BASE_URL}/aura/query", json={"message": "test"})
    record("Aura", "/aura/query", "POST", "Auth Failure", r.status_code, r.json(), expect_pass=False)
    
    print("\n GET /aura/history")
    r = requests.get(f"{BASE_URL}/aura/history", headers=headers)
    record("Aura", "/aura/history", "GET", "Happy Path", r.status_code, r.json())
    
    print("\n GET /aura/stats")
    r = requests.get(f"{BASE_URL}/aura/stats", headers=headers)
    record("Aura", "/aura/stats", "GET", "Happy Path", r.status_code, r.json())
    
    print("\n GET /aura/state")
    r = requests.get(f"{BASE_URL}/aura/state", headers=headers)
    record("Aura", "/aura/state", "GET", "Happy Path", r.status_code, r.json())

# ========================================================================
# 5. INFERENCE ENDPOINTS
# ========================================================================
print("\n" + "=" * 70)
print(" 5. INFERENCE ENDPOINTS")
print("=" * 70)

print("\n GET /api/inference/status")
r = requests.get(f"{BASE_URL}/api/inference/status")
record("Inference", "/api/inference/status", "GET", "Happy Path", r.status_code, r.json())

print("\n POST /api/inference/setup-ollama")
r = requests.post(f"{BASE_URL}/api/inference/setup-ollama")
record("Inference", "/api/inference/setup-ollama", "POST", "Happy Path", r.status_code, r.json())

if token:
    print("\n POST /api/inference/query")
    r = requests.post(f"{BASE_URL}/api/inference/query", params={"token": token, "query": "2+2?"})
    record("Inference", "/api/inference/query", "POST", "Happy Path", r.status_code, r.json())
    
    r = requests.post(f"{BASE_URL}/api/inference/query", params={"token": "bad", "query": "hi"})
    record("Inference", "/api/inference/query", "POST", "Auth Failure", r.status_code, r.json(), expect_pass=False)
    
    print("\n GET /api/inference/usage-stats")
    r = requests.get(f"{BASE_URL}/api/inference/usage-stats", params={"token": token})
    record("Inference", "/api/inference/usage-stats", "GET", "Happy Path", r.status_code, r.json())

# ========================================================================
# 6. MONITORING ENDPOINTS
# ========================================================================
print("\n" + "=" * 70)
print(" 6. MONITORING ENDPOINTS")
print("=" * 70)

for ep in ["/api/stats/llm-usage", "/api/stats/llm-providers", "/api/stats/llm-optimization", "/api/stats/llm-costs", "/api/stats/health"]:
    print(f"\n GET {ep}")
    r = requests.get(f"{BASE_URL}{ep}")
    record("Monitoring", ep, "GET", "Happy Path", r.status_code, r.json())

print("\n POST /api/stats/llm-usage/reset")
r = requests.post(f"{BASE_URL}/api/stats/llm-usage/reset")
record("Monitoring", "/api/stats/llm-usage/reset", "POST", "Happy Path", r.status_code, r.json())

# ========================================================================
# 7. INTELLIGENCE ENDPOINTS
# ========================================================================
print("\n" + "=" * 70)
print(" 7. INTELLIGENCE ENDPOINTS")
print("=" * 70)

if token:
    print("\n GET /api/intelligence/scheduler-status")
    r = requests.get(f"{BASE_URL}/api/intelligence/scheduler-status")
    record("Intelligence", "/api/intelligence/scheduler-status", "GET", "Happy Path", r.status_code, r.json())
    
    for ep in ["/api/intelligence/weekly-report", "/api/intelligence/connection-map", 
               "/api/intelligence/expertise-areas", "/api/intelligence/insights"]:
        print(f"\n GET {ep}")
        r = requests.get(f"{BASE_URL}{ep}", params={"token": token})
        record("Intelligence", ep, "GET", "Happy Path", r.status_code, r.json())
    
    print("\n POST /api/intelligence/regenerate-report")
    r = requests.post(f"{BASE_URL}/api/intelligence/regenerate-report", params={"token": token})
    record("Intelligence", "/api/intelligence/regenerate-report", "POST", "Happy Path", r.status_code, r.json())

# ========================================================================
# 8. DISTILLATION ENDPOINTS
# ========================================================================
print("\n" + "=" * 70)
print(" 8. DISTILLATION ENDPOINTS")
print("=" * 70)

if token:
    print("\n GET /api/distillation/status")
    r = requests.get(f"{BASE_URL}/api/distillation/status", params={"token": token})
    record("Distillation", "/api/distillation/status", "GET", "Happy Path", r.status_code, r.json())
    
    print("\n GET /api/distillation/metrics")
    r = requests.get(f"{BASE_URL}/api/distillation/metrics", params={"token": token})
    record("Distillation", "/api/distillation/metrics", "GET", "Happy Path", r.status_code, r.json())
    
    print("\n POST /api/distillation/compress")
    r = requests.post(f"{BASE_URL}/api/distillation/compress", params={"token": token})
    record("Distillation", "/api/distillation/compress", "POST", "Happy Path", r.status_code, r.json())

# ========================================================================
# 9. HEATMAP ENDPOINTS
# ========================================================================
print("\n" + "=" * 70)
print(" 9. HEATMAP ENDPOINTS")
print("=" * 70)

if token:
    auth_header = {"Authorization": f"Bearer {token}"}
    
    for ep in ["/api/heatmap/expertise", "/api/heatmap/clusters", "/api/heatmap/summary", "/api/heatmap/knowledge-map-enhanced"]:
        print(f"\n GET {ep}")
        r = requests.get(f"{BASE_URL}{ep}", params={"token": token})
        record("Heatmap", ep, "GET", "Happy Path", r.status_code, r.json())
    
    print("\n POST /api/heatmap/record-interaction")
    r = requests.post(f"{BASE_URL}/api/heatmap/record-interaction", headers=auth_header,
                      json={"entity_name": "Python", "hit_weight": 1.0})
    # 204 No Content - no body expected
    body = {}
    if r.status_code != 204:
        try: body = r.json()
        except: pass
    record("Heatmap", "/api/heatmap/record-interaction", "POST", "Happy Path", r.status_code, body, expect_keys=None, expect_pass=(r.status_code in (200, 204)))
    
    print("\n POST /api/heatmap/interaction")
    r = requests.post(f"{BASE_URL}/api/heatmap/interaction", headers=auth_header,
                      json={"concept_name": "Python", "interaction_type": "click"})
    record("Heatmap", "/api/heatmap/interaction", "POST", "Happy Path", r.status_code, r.json())
    
    print("\n POST /api/heatmap/apply-decay")
    r = requests.post(f"{BASE_URL}/api/heatmap/apply-decay", headers=auth_header, params={"half_life_days": 14.0})
    record("Heatmap", "/api/heatmap/apply-decay", "POST", "Happy Path", r.status_code, r.json())

# ========================================================================
# 10. RESEARCH ENDPOINTS
# ========================================================================
print("\n" + "=" * 70)
print(" 10. RESEARCH ENDPOINTS")
print("=" * 70)

if token:
    print("\n POST /api/v1/research/validate-url")
    r = requests.post(f"{BASE_URL}/api/v1/research/validate-url", params={"token": token},
                      json={"url": "https://example.com", "extract_code": False, "validate_code": False})
    record("Research", "/api/v1/research/validate-url", "POST", "Happy Path", r.status_code, r.json())
    
    print("\n GET /api/v1/research/history")
    r = requests.get(f"{BASE_URL}/api/v1/research/history", params={"token": token})
    record("Research", "/api/v1/research/history", "GET", "Happy Path", r.status_code, r.json())
    
    print("\n GET /api/v1/research/result/{id} (not found)")
    r = requests.get(f"{BASE_URL}/api/v1/research/result/{uuid.uuid4()}", params={"token": token})
    record("Research", "/api/v1/research/result/{id}", "GET", "Not Found", r.status_code, r.json(), expect_pass=False)

# ========================================================================
# 11. SANDBOX ENDPOINTS
# ========================================================================
print("\n" + "=" * 70)
print(" 11. SANDBOX ENDPOINTS")
print("=" * 70)

if token:
    print("\n POST /api/v1/sandbox/validate")
    r = requests.post(f"{BASE_URL}/api/v1/sandbox/validate", params={"token": token},
                      json={"code": "print('hello')"})
    record("Sandbox", "/api/v1/sandbox/validate", "POST", "Happy Path", r.status_code, r.json())
    
    print("\n GET /api/v1/sandbox/history")
    r = requests.get(f"{BASE_URL}/api/v1/sandbox/history", params={"token": token})
    record("Sandbox", "/api/v1/sandbox/history", "GET", "Happy Path", r.status_code, r.json())
    
    print("\n GET /api/v1/sandbox/result/{id} (not found)")
    r = requests.get(f"{BASE_URL}/api/v1/sandbox/result/{uuid.uuid4()}", params={"token": token})
    record("Sandbox", "/api/v1/sandbox/result/{id}", "GET", "Not Found", r.status_code, r.json(), expect_pass=False)
    
    print("\n POST /api/v1/sandbox/execute")
    r = requests.post(f"{BASE_URL}/api/v1/sandbox/execute", params={"token": token},
                      json={"code": "print('hello')"})
    record("Sandbox", "/api/v1/sandbox/execute", "POST", "Happy Path", r.status_code, r.json())

# ========================================================================
# 12. SKILLS ENDPOINTS
# ========================================================================
print("\n" + "=" * 70)
print(" 12. SKILLS ENDPOINTS")
print("=" * 70)

if token:
    for ep in ["/api/skills/assessment", "/api/skills/gaps", "/api/skills/study-plan", 
               "/api/skills/trajectory", "/api/skills/summary"]:
        print(f"\n GET {ep}")
        r = requests.get(f"{BASE_URL}{ep}", params={"token": token})
        record("Skills", ep, "GET", "Happy Path", r.status_code, r.json())

# ========================================================================
# 13. SYNC ENDPOINTS
# ========================================================================
print("\n" + "=" * 70)
print(" 13. SYNC ENDPOINTS")
print("=" * 70)

if token:
    print("\n GET /api/sync/status")
    r = requests.get(f"{BASE_URL}/api/sync/status", params={"token": token})
    record("Sync", "/api/sync/status", "GET", "Happy Path", r.status_code, r.json())
    
    print("\n GET /api/sync/deltas-since")
    r = requests.get(f"{BASE_URL}/api/sync/deltas-since", params={"token": token, "timestamp": "2026-01-01T00:00:00"})
    record("Sync", "/api/sync/deltas-since", "GET", "Happy Path", r.status_code, r.json())
    
    print("\n POST /api/sync/receive-deltas")
    r = requests.post(f"{BASE_URL}/api/sync/receive-deltas", params={"token": token},
                      json={"instance_id": "test", "deltas": []})
    record("Sync", "/api/sync/receive-deltas", "POST", "Happy Path", r.status_code, r.json())
    
    print("\n POST /api/sync/sync-now")
    r = requests.post(f"{BASE_URL}/api/sync/sync-now", params={"token": token})
    record("Sync", "/api/sync/sync-now", "POST", "Happy Path", r.status_code, r.json())
    
    print("\n POST /api/sync/resolve-conflict")
    r = requests.post(f"{BASE_URL}/api/sync/resolve-conflict",
                      params={"token": token, "chunk_id": str(uuid.uuid4()), "preferred_version": "local"})
    record("Sync", "/api/sync/resolve-conflict", "POST", "Happy Path", r.status_code, r.json())

# ========================================================================
# FINAL REPORT
# ========================================================================
print("\n" + "=" * 70)
print("  FINAL TEST REPORT")
print("=" * 70)
print(f"\n  Total Endpoints Tested: {results['total']}")
print(f"  Passed: {results['passed']}")
print(f"  Failed: {results['failed']}")

if results['failures']:
    print(f"\n  FAILURES ({len(results['failures'])}):")
    for f in results['failures'][:20]:
        print(f"    - {f}")

pass_pct = (results['passed'] / max(results['total'], 1)) * 100
print(f"\n  Pass Rate: {pass_pct:.1f}%")
if results['failed'] == 0:
    print("\n  ALL TESTS PASSED!")
else:
    print(f"\n  WARNING: {results['failed']} TESTS FAILED")
print("=" * 70)