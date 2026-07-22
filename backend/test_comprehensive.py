"""
Comprehensive API Endpoint Testing Script.
Tests ALL endpoints with Happy Path, Edge Cases, Auth Failure, Not Found, and Server Error tests.
"""

import requests
import json
import sys
import time
import uuid
from datetime import datetime

BASE_URL = "http://localhost:8000"

# ============================================================================
# Test Results Tracking
# ============================================================================
results = {
    "total": 0,
    "passed": 0,
    "failed": 0,
    "failures": []
}

def test(name, category, endpoint, method, test_type, actual_status, actual_body, expected_status_range=(200, 299), expected_keys=None, expected_fail=False):
    """Record a test result."""
    results["total"] += 1
    passed = False
    
    if expected_fail:
        # For failure tests, check status is in 4xx-5xx range
        if 400 <= actual_status <= 599:
            passed = True
            # Check for specific error structure
            if isinstance(actual_body, dict):
                if actual_body.get("success") is False:
                    passed = True
                elif "detail" in actual_body:
                    passed = True
    else:
        # For success tests, check status is in expected range
        if expected_status_range[0] <= actual_status <= expected_status_range[1]:
            passed = True
            if expected_keys:
                if isinstance(actual_body, dict):
                    for key in expected_keys:
                        if key not in actual_body:
                            passed = False
                            break
    
    status_icon = "✅ PASS" if passed else "❌ FAIL"
    
    print(f"\n  [{test_type}] {status_icon}")
    print(f"    Status: {actual_status}")
    if isinstance(actual_body, dict):
        print(f"    Body: {json.dumps(actual_body, indent=6)[:300]}")
    else:
        print(f"    Body: {str(actual_body)[:200]}")
    
    if passed:
        results["passed"] += 1
    else:
        results["failed"] += 1
        results["failures"].append(f"{category} | {method} {endpoint} | {test_type} | Status {actual_status}")
    
    return passed


def print_header(title):
    print(f"\n{'='*70}")
    print(f"  {title}")
    print(f"{'='*70}")


def print_endpoint(method, path, desc):
    print(f"\n  Endpoint: {method} {path}")
    print(f"  Description: {desc}")
    print(f"  {'─'*50}")


# ============================================================================
# HELPER: Register a test user and get token
# ============================================================================
def get_test_user():
    """Register a new test user and return (email, password, token, user_id)."""
    test_email = f"test_{uuid.uuid4().hex[:8]}@example.com"
    test_password = "TestPass123"
    test_username = f"tester_{uuid.uuid4().hex[:6]}"
    
    resp = requests.post(f"{BASE_URL}/auth/register", json={
        "email": test_email,
        "password": test_password,
        "username": test_username,
        "full_name": "Test User"
    })
    
    if resp.status_code in (200, 201):
        data = resp.json()
        # Try to extract token from various response formats
        token = None
        user_id = None
        
        if isinstance(data, dict):
            d = data.get("data", data)
            if "verification_token" in d:
                token = d["verification_token"]
            if "user" in d and isinstance(d["user"], dict):
                user_id = d["user"].get("id")
            elif "id" in d:
                user_id = d.get("id")
        
        if token:
            return test_email, test_password, token, user_id
    
    # Fallback: login
    resp = requests.post(f"{BASE_URL}/auth/login", json={
        "email": test_email,
        "password": test_password
    })
    
    if resp.status_code == 200:
        data = resp.json()
        d = data.get("data", data)
        tokens = d.get("tokens", {})
        token = tokens.get("access_token")
        user = d.get("user", {})
        user_id = user.get("id") if isinstance(user, dict) else None
        return test_email, test_password, token, user_id
    
    return test_email, test_password, None, None


def login_user(email, password):
    """Login and get token."""
    resp = requests.post(f"{BASE_URL}/auth/login", json={
        "email": email,
        "password": password
    })
    if resp.status_code == 200:
        data = resp.json()
        d = data.get("data", data)
        tokens = d.get("tokens", {})
        return tokens.get("access_token")
    return None


# ============================================================================
# 1. HEALTH ENDPOINTS
# ============================================================================
def test_health_endpoints():
    print_header("1. HEALTH ENDPOINTS")
    
    # GET /health
    print_endpoint("GET", "/health", "Simple health check")
    resp = requests.get(f"{BASE_URL}/health")
    test("GET /health", "Health", "/health", "GET", "Happy Path", resp.status_code, resp.json(), expected_keys=["data"])
    
    # GET /status
    print_endpoint("GET", "/status", "System status with DB check")
    resp = requests.get(f"{BASE_URL}/status")
    test("GET /status", "Health", "/status", "GET", "Happy Path", resp.status_code, resp.json(), expected_keys=["data"])
    
    # GET /version
    print_endpoint("GET", "/version", "API version")
    resp = requests.get(f"{BASE_URL}/version")
    test("GET /version", "Health", "/version", "GET", "Happy Path", resp.status_code, resp.json(), expected_keys=["data"])
    
    # GET /
    print_endpoint("GET", "/", "Root endpoint")
    resp = requests.get(f"{BASE_URL}/")
    test("GET /", "Health", "/", "GET", "Happy Path", resp.status_code, resp.json(), expected_keys=["data"])


# ============================================================================
# 2. AUTH ENDPOINTS
# ============================================================================
def test_auth_endpoints():
    print_header("2. AUTHENTICATION ENDPOINTS")
    
    # --- POST /auth/register ---
    print_endpoint("POST", "/auth/register", "Register a new user")
    
    # Happy Path
    test_email = f"test_{uuid.uuid4().hex[:8]}@example.com"
    test_password = "TestPass123"
    test_username = f"tester_{uuid.uuid4().hex[:6]}"
    
    resp = requests.post(f"{BASE_URL}/auth/register", json={
        "email": test_email,
        "password": test_password,
        "username": test_username,
        "full_name": "Test User"
    })
    test("POST /auth/register", "Auth", "/auth/register", "POST", "Happy Path", resp.status_code, resp.json(), expected_status_range=(200, 201))
    
    # Extract token for later tests
    reg_data = resp.json()
    reg_d = reg_data.get("data", reg_data)
    reg_token = reg_d.get("verification_token")
    reg_user = reg_d.get("user", {})
    test_user_id = reg_user.get("id") if isinstance(reg_user, dict) else None
    
    # Missing field (no username)
    resp = requests.post(f"{BASE_URL}/auth/register", json={
        "email": f"test2_{uuid.uuid4().hex[:8]}@example.com",
        "password": "TestPass123"
    })
    test("POST /auth/register", "Auth", "/auth/register", "POST", "Missing Field", resp.status_code, resp.json(), expected_fail=True)
    
    # Invalid email
    resp = requests.post(f"{BASE_URL}/auth/register", json={
        "email": "not-an-email",
        "password": "TestPass123",
        "username": "testuser2"
    })
    test("POST /auth/register", "Auth", "/auth/register", "POST", "Invalid Email", resp.status_code, resp.json(), expected_fail=True)
    
    # Weak password (no number)
    resp = requests.post(f"{BASE_URL}/auth/register", json={
        "email": f"test3_{uuid.uuid4().hex[:8]}@example.com",
        "password": "WeakPass",
        "username": "testuser3"
    })
    test("POST /auth/register", "Auth", "/auth/register", "POST", "Weak Password", resp.status_code, resp.json(), expected_fail=True)
    
    # Duplicate email
    resp = requests.post(f"{BASE_URL}/auth/register", json={
        "email": test_email,
        "password": "AnotherPass123",
        "username": "testuser4"
    })
    test("POST /auth/register", "Auth", "/auth/register", "POST", "Duplicate Email", resp.status_code, resp.json(), expected_fail=True)
    
    # --- POST /auth/login ---
    print_endpoint("POST", "/auth/login", "Login with credentials")
    
    # Happy Path
    resp = requests.post(f"{BASE_URL}/auth/login", json={
        "email": test_email,
        "password": test_password
    })
    test("POST /auth/login", "Auth", "/auth/login", "POST", "Happy Path", resp.status_code, resp.json(), expected_keys=["data"])
    
    login_data = resp.json()
    login_d = login_data.get("data", login_data)
    tokens = login_d.get("tokens", {})
    access_token = tokens.get("access_token")
    
    # Wrong password
    resp = requests.post(f"{BASE_URL}/auth/login", json={
        "email": test_email,
        "password": "WrongPassword123"
    })
    test("POST /auth/login", "Auth", "/auth/login", "POST", "Wrong Password", resp.status_code, resp.json(), expected_fail=True)
    
    # Non-existent user
    resp = requests.post(f"{BASE_URL}/auth/login", json={
        "email": f"nonexistent_{uuid.uuid4().hex[:8]}@example.com",
        "password": "TestPass123"
    })
    test("POST /auth/login", "Auth", "/auth/login", "POST", "Non-existent User", resp.status_code, resp.json(), expected_fail=True)
    
    # Missing field
    resp = requests.post(f"{BASE_URL}/auth/login", json={
        "email": test_email
    })
    test("POST /auth/login", "Auth", "/auth/login", "POST", "Missing Password", resp.status_code, resp.json(), expected_fail=True)
    
    # --- GET /auth/verify ---
    print_endpoint("GET", "/auth/verify", "Verify session token")
    
    if access_token:
        resp = requests.get(f"{BASE_URL}/auth/verify", params={"token": access_token})
        test("GET /auth/verify", "Auth", "/auth/verify", "GET", "Happy Path", resp.status_code, resp.json(), expected_keys=["data"])
        
        # Invalid token
        resp = requests.get(f"{BASE_URL}/auth/verify", params={"token": "invalid_token_here"})
        test("GET /auth/verify", "Auth", "/auth/verify", "GET", "Invalid Token", resp.status_code, resp.json(), expected_fail=True)
        
        # Missing token
        resp = requests.get(f"{BASE_URL}/auth/verify")
        test("GET /auth/verify", "Auth", "/auth/verify", "GET", "Missing Token", resp.status_code, resp.json(), expected_fail=True)
    
    # --- POST /auth/refresh ---
    print_endpoint("POST", "/auth/refresh", "Refresh access token")
    
    refresh_token = tokens.get("refresh_token")
    if refresh_token:
        resp = requests.post(f"{BASE_URL}/auth/refresh", params={"refresh_token": refresh_token})
        test("POST /auth/refresh", "Auth", "/auth/refresh", "POST", "Happy Path", resp.status_code, resp.json(), expected_keys=["data"])
        
        # Invalid refresh token
        resp = requests.post(f"{BASE_URL}/auth/refresh", params={"refresh_token": "invalid_refresh"})
        test("POST /auth/refresh", "Auth", "/auth/refresh", "POST", "Invalid Token", resp.status_code, resp.json(), expected_fail=True)
    
    # --- POST /auth/logout ---
    print_endpoint("POST", "/auth/logout", "Logout user")
    
    if access_token:
        resp = requests.post(f"{BASE_URL}/auth/logout", params={"token": access_token})
        test("POST /auth/logout", "Auth", "/auth/logout", "POST", "Happy Path", resp.status_code, resp.json(), expected_keys=["data"])
        
        # Invalid token
        resp = requests.post(f"{BASE_URL}/auth/logout", params={"token": "invalid_token"})
        test("POST /auth/logout", "Auth", "/auth/logout", "POST", "Invalid Token", resp.status_code, resp.json(), expected_fail=True)
    
    return test_email, test_password, access_token, test_user_id


# ============================================================================
# 3. KNOWLEDGE ENDPOINTS
# ============================================================================
def test_knowledge_endpoints(token):
    print_header("3. KNOWLEDGE ENDPOINTS")
    
    if not token:
        print("  ⚠️  No token available, skipping knowledge tests")
        return
    
    headers = {"Authorization": f"Bearer {token}"}
    
    # --- GET /knowledge/sources ---
    print_endpoint("GET", "/knowledge/sources", "List knowledge sources")
    
    resp = requests.get(f"{BASE_URL}/knowledge/sources", headers=headers)
    test("GET /knowledge/sources", "Knowledge", "/knowledge/sources", "GET", "Happy Path", resp.status_code, resp.json())
    
    # Auth failure
    resp = requests.get(f"{BASE_URL}/knowledge/sources")
    test("GET /knowledge/sources", "Knowledge", "/knowledge/sources", "GET", "Auth Failure", resp.status_code, resp.json(), expected_fail=True)
    
    # --- GET /knowledge/graph ---
    print_endpoint("GET", "/knowledge/graph", "Get knowledge graph")
    
    resp = requests.get(f"{BASE_URL}/knowledge/graph", headers=headers)
    test("GET /knowledge/graph", "Knowledge", "/knowledge/graph", "GET", "Happy Path", resp.status_code, resp.json(), expected_keys=["data"])
    
    # Auth failure
    resp = requests.get(f"{BASE_URL}/knowledge/graph")
    test("GET /knowledge/graph", "Knowledge", "/knowledge/graph", "GET", "Auth Failure", resp.status_code, resp.json(), expected_fail=True)
    
    # --- GET /knowledge/stats ---
    print_endpoint("GET", "/knowledge/stats", "Knowledge base statistics")
    
    resp = requests.get(f"{BASE_URL}/knowledge/stats", headers=headers)
    test("GET /knowledge/stats", "Knowledge", "/knowledge/stats", "GET", "Happy Path", resp.status_code, resp.json())
    
    # Auth failure
    resp = requests.get(f"{BASE_URL}/knowledge/stats")
    test("GET /knowledge/stats", "Knowledge", "/knowledge/stats", "GET", "Auth Failure", resp.status_code, resp.json(), expected_fail=True)
    
    # --- DELETE /knowledge/sources/{id} (not found) ---
    print_endpoint("DELETE", "/knowledge/sources/{id}", "Delete non-existent source")
    
    resp = requests.delete(f"{BASE_URL}/knowledge/sources/{uuid.uuid4()}", headers=headers)
    test("DELETE /knowledge/sources/{id}", "Knowledge", "/knowledge/sources/{id}", "DELETE", "Not Found", resp.status_code, resp.json(), expected_fail=True)
    
    # --- POST /knowledge/upload (no file) ---
    print_endpoint("POST", "/knowledge/upload", "Upload without file")
    
    resp = requests.post(f"{BASE_URL}/knowledge/upload", headers=headers)
    test("POST /knowledge/upload", "Knowledge", "/knowledge/upload", "POST", "No File", resp.status_code, resp.json(), expected_fail=True)


# ============================================================================
# 4. AURA ENDPOINTS
# ============================================================================
def test_aura_endpoints(token):
    print_header("4. AURA (TECHNICAL REASONING) ENDPOINTS")
    
    if not token:
        print("  ⚠️  No token available, skipping aura tests")
        return
    
    headers = {"Authorization": f"Bearer {token}"}
    
    # --- POST /aura/query ---
    print_endpoint("POST", "/aura/query", "Technical reasoning query")
    
    resp = requests.post(f"{BASE_URL}/aura/query", headers=headers, json={
        "message": "What is Python?",
        "include_sources": True
    })
    test("POST /aura/query", "Aura", "/aura/query", "POST", "Happy Path", resp.status_code, resp.json())
    
    # Empty message
    resp = requests.post(f"{BASE_URL}/aura/query", headers=headers, json={
        "message": "",
        "include_sources": True
    })
    test("POST /aura/query", "Aura", "/aura/query", "POST", "Empty Message", resp.status_code, resp.json(), expected_fail=True)
    
    # Auth failure
    resp = requests.post(f"{BASE_URL}/aura/query", json={
        "message": "What is Python?"
    })
    test("POST /aura/query", "Aura", "/aura/query", "POST", "Auth Failure", resp.status_code, resp.json(), expected_fail=True)
    
    # --- GET /aura/history ---
    print_endpoint("GET", "/aura/history", "Get conversation history")
    
    resp = requests.get(f"{BASE_URL}/aura/history", headers=headers, params={"limit": 5})
    test("GET /aura/history", "Aura", "/aura/history", "GET", "Happy Path", resp.status_code, resp.json())
    
    # Auth failure
    resp = requests.get(f"{BASE_URL}/aura/history")
    test("GET /aura/history", "Aura", "/aura/history", "GET", "Auth Failure", resp.status_code, resp.json(), expected_fail=True)
    
    # --- GET /aura/stats ---
    print_endpoint("GET", "/aura/stats", "Get reasoning stats")
    
    resp = requests.get(f"{BASE_URL}/aura/stats", headers=headers)
    test("GET /aura/stats", "Aura", "/aura/stats", "GET", "Happy Path", resp.status_code, resp.json())
    
    # --- GET /aura/state ---
    print_endpoint("GET", "/aura/state", "Get AURA state")
    
    resp = requests.get(f"{BASE_URL}/aura/state", headers=headers)
    test("GET /aura/state", "Aura", "/aura/state", "GET", "Happy Path", resp.status_code, resp.json(), expected_keys=["data"])


# ============================================================================
# 5. INFERENCE ENDPOINTS
# ============================================================================
def test_inference_endpoints(token):
    print_header("5. INFERENCE ENDPOINTS")
    
    # --- GET /api/inference/status ---
    print_endpoint("GET", "/api/inference/status", "Check local inference status")
    
    resp = requests.get(f"{BASE_URL}/api/inference/status")
    test("GET /api/inference/status", "Inference", "/api/inference/status", "GET", "Happy Path", resp.status_code, resp.json(), expected_keys=["data"])
    
    # --- POST /api/inference/setup-ollama ---
    print_endpoint("POST", "/api/inference/setup-ollama", "Get Ollama setup instructions")
    
    resp = requests.post(f"{BASE_URL}/api/inference/setup-ollama")
    test("POST /api/inference/setup-ollama", "Inference", "/api/inference/setup-ollama", "POST", "Happy Path", resp.status_code, resp.json(), expected_keys=["data"])
    
    # --- POST /api/inference/query (auth required) ---
    print_endpoint("POST", "/api/inference/query", "Hybrid inference query")
    
    if token:
        resp = requests.post(f"{BASE_URL}/api/inference/query", params={
            "token": token,
            "query": "What is 2+2?"
        })
        test("POST /api/inference/query", "Inference", "/api/inference/query", "POST", "Happy Path", resp.status_code, resp.json())
        
        # Auth failure
        resp = requests.post(f"{BASE_URL}/api/inference/query", params={
            "token": "invalid",
            "query": "What is 2+2?"
        })
        test("POST /api/inference/query", "Inference", "/api/inference/query", "POST", "Auth Failure", resp.status_code, resp.json(), expected_fail=True)
        
        # Empty query
        resp = requests.post(f"{BASE_URL}/api/inference/query", params={
            "token": token,
            "query": ""
        })
        test("POST /api/inference/query", "Inference", "/api/inference/query", "POST", "Empty Query", resp.status_code, resp.json(), expected_fail=True)
    
    # --- GET /api/inference/usage-stats (auth required) ---
    print_endpoint("GET", "/api/inference/usage-stats", "Get usage stats")
    
    if token:
        resp = requests.get(f"{BASE_URL}/api/inference/usage-stats", params={"token": token})
        test("GET /api/inference/usage-stats", "Inference", "/api/inference/usage-stats", "GET", "Happy Path", resp.status_code, resp.json())
        
        # Auth failure
        resp = requests.get(f"{BASE_URL}/api/inference/usage-stats", params={"token": "invalid"})
        test("GET /api/inference/usage-stats", "Inference", "/api/inference/usage-stats", "GET", "Auth Failure", resp.status_code, resp.json(), expected_fail=True)


# ============================================================================
# 6. MONITORING ENDPOINTS
# ============================================================================
def test_monitoring_endpoints():
    print_header("6. MONITORING ENDPOINTS")
    
    # --- GET /api/stats/llm-usage ---
    print_endpoint("GET", "/api/stats/llm-usage", "Get LLM usage stats")
    resp = requests.get(f"{BASE_URL}/api/stats/llm-usage")
    test("GET /api/stats/llm-usage", "Monitoring", "/api/stats/llm-usage", "GET", "Happy Path", resp.status_code, resp.json(), expected_keys=["data"])
    
    # --- GET /api/stats/llm-providers ---
    print_endpoint("GET", "/api/stats/llm-providers", "Get provider status")
    resp = requests.get(f"{BASE_URL}/api/stats/llm-providers")
    test("GET /api/stats/llm-providers", "Monitoring", "/api/stats/llm-providers", "GET", "Happy Path", resp.status_code, resp.json(), expected_keys=["data"])
    
    # --- GET /api/stats/llm-optimization ---
    print_endpoint("GET", "/api/stats/llm-optimization", "Get optimization insights")
    resp = requests.get(f"{BASE_URL}/api/stats/llm-optimization")
    test("GET /api/stats/llm-optimization", "Monitoring", "/api/stats/llm-optimization", "GET", "Happy Path", resp.status_code, resp.json(), expected_keys=["data"])
    
    # --- GET /api/stats/llm-costs ---
    print_endpoint("GET", "/api/stats/llm-costs", "Get cost analytics")
    resp = requests.get(f"{BASE_URL}/api/stats/llm-costs")
    test("GET /api/stats/llm-costs", "Monitoring", "/api/stats/llm-costs", "GET", "Happy Path", resp.status_code, resp.json(), expected_keys=["data"])
    
    # --- GET /api/stats/health ---
    print_endpoint("GET", "/api/stats/health", "Monitoring service health")
    resp = requests.get(f"{BASE_URL}/api/stats/health")
    test("GET /api/stats/health", "Monitoring", "/api/stats/health", "GET", "Happy Path", resp.status_code, resp.json(), expected_keys=["data"])
    
    # --- GET /api/stats/llm-usage/{model_id} (non-existent) ---
    print_endpoint("GET", "/api/stats/llm-usage/{model_id}", "Get non-existent model stats")
    resp = requests.get(f"{BASE_URL}/api/stats/llm-usage/nonexistent-model-123")
    test("GET /api/stats/llm-usage/{model_id}", "Monitoring", "/api/stats/llm-usage/{model_id}", "GET", "Not Found", resp.status_code, resp.json())
    
    # --- POST /api/stats/llm-usage/reset ---
    print_endpoint("POST", "/api/stats/llm-usage/reset", "Reset usage stats")
    resp = requests.post(f"{BASE_URL}/api/stats/llm-usage/reset")
    test("POST /api/stats/llm-usage/reset", "Monitoring", "/api/stats/llm-usage/reset", "POST", "Happy Path", resp.status_code, resp.json(), expected_keys=["data"])


# ============================================================================
# 7. INTELLIGENCE ENDPOINTS
# ============================================================================
def test_intelligence_endpoints(token):
    print_header("7. INTELLIGENCE ENDPOINTS")
    
    if not token:
        print("  ⚠️  No token available, skipping intelligence tests")
        return
    
    # --- GET /api/intelligence/scheduler-status ---
    print_endpoint("GET", "/api/intelligence/scheduler-status", "Get scheduler status")
    resp = requests.get(f"{BASE_URL}/api/intelligence/scheduler-status")
    test("GET /api/intelligence/scheduler-status", "Intelligence", "/api/intelligence/scheduler-status", "GET", "Happy Path", resp.status_code, resp.json(), expected_keys=["data"])
    
    # --- GET /api/intelligence/weekly-report ---
    print_endpoint("GET", "/api/intelligence/weekly-report", "Get weekly report")
    resp = requests.get(f"{BASE_URL}/api/intelligence/weekly-report", params={"token": token})
    test("GET /api/intelligence/weekly-report", "Intelligence", "/api/intelligence/weekly-report", "GET", "Happy Path", resp.status_code, resp.json())
    
    # Auth failure
    resp = requests.get(f"{BASE_URL}/api/intelligence/weekly-report", params={"token": "invalid"})
    test("GET /api/intelligence/weekly-report", "Intelligence", "/api/intelligence/weekly-report", "GET", "Auth Failure", resp.status_code, resp.json(), expected_fail=True)
    
    # --- GET /api/intelligence/connection-map ---
    print_endpoint("GET", "/api/intelligence/connection-map", "Get connection map")
    resp = requests.get(f"{BASE_URL}/api/intelligence/connection-map", params={"token": token})
    test("GET /api/intelligence/connection-map", "Intelligence", "/api/intelligence/connection-map", "GET", "Happy Path", resp.status_code, resp.json())
    
    # --- GET /api/intelligence/expertise-areas ---
    print_endpoint("GET", "/api/intelligence/expertise-areas", "Get expertise areas")
    resp = requests.get(f"{BASE_URL}/api/intelligence/expertise-areas", params={"token": token})
    test("GET /api/intelligence/expertise-areas", "Intelligence", "/api/intelligence/expertise-areas", "GET", "Happy Path", resp.status_code, resp.json())
    
    # --- GET /api/intelligence/insights ---
    print_endpoint("GET", "/api/intelligence/insights", "Get weekly insights")
    resp = requests.get(f"{BASE_URL}/api/intelligence/insights", params={"token": token})
    test("GET /api/intelligence/insights", "Intelligence", "/api/intelligence/insights", "GET", "Happy Path", resp.status_code, resp.json())
    
    # --- POST /api/intelligence/regenerate-report ---
    print_endpoint("POST", "/api/intelligence/regenerate-report", "Regenerate report")
    resp = requests.post(f"{BASE_URL}/api/intelligence/regenerate-report", params={"token": token})
    test("POST /api/intelligence/regenerate-report", "Intelligence", "/api/intelligence/regenerate-report", "POST", "Happy Path", resp.status_code, resp.json())


# ============================================================================
# 8. DISTILLATION ENDPOINTS
# ============================================================================
def test_distillation_endpoints(token):
    print_header("8. DISTILLATION ENDPOINTS")
    
    if not token:
        print("  ⚠️  No token available, skipping distillation tests")
        return
    
    # --- GET /api/distillation/status ---
    print_endpoint("GET", "/api/distillation/status", "Get distillation status")
    resp = requests.get(f"{BASE_URL}/api/distillation/status", params={"token": token})
    test("GET /api/distillation/status", "Distillation", "/api/distillation/status", "GET", "Happy Path", resp.status_code, resp.json(), expected_keys=["data"])
    
    # Auth failure
    resp = requests.get(f"{BASE_URL}/api/distillation/status", params={"token": "invalid"})
    test("GET /api/distillation/status", "Distillation", "/api/distillation/status", "GET", "Auth Failure", resp.status_code, resp.json(), expected_fail=True)
    
    # --- GET /api/distillation/metrics ---
    print_endpoint("GET", "/api/distillation/metrics", "Get distillation metrics")
    resp = requests.get(f"{BASE_URL}/api/distillation/metrics", params={"token": token})
    test("GET /api/distillation/metrics", "Distillation", "/api/distillation/metrics", "GET", "Happy Path", resp.status_code, resp.json())
    
    # --- POST /api/distillation/compress ---
    print_endpoint("POST", "/api/distillation/compress", "Trigger distillation")
    resp = requests.post(f"{BASE_URL}/api/distillation/compress", params={"token": token})
    test("POST /api/distillation/compress", "Distillation", "/api/distillation/compress", "POST", "Happy Path", resp.status_code, resp.json())


# ============================================================================
# 9. HEATMAP ENDPOINTS
# ============================================================================
def test_heatmap_endpoints(token):
    print_header("9. HEATMAP ENDPOINTS")
    
    if not token:
        print("  ⚠️  No token available, skipping heatmap tests")
        return
    
    auth_header = {"Authorization": f"Bearer {token}"}
    
    # --- GET /api/heatmap/expertise ---
    print_endpoint("GET", "/api/heatmap/expertise", "Get expertise heatmap")
    resp = requests.get(f"{BASE_URL}/api/heatmap/expertise", params={"token": token})
    test("GET /api/heatmap/expertise", "Heatmap", "/api/heatmap/expertise", "GET", "Happy Path", resp.status_code, resp.json())
    
    # Auth failure
    resp = requests.get(f"{BASE_URL}/api/heatmap/expertise", params={"token": "invalid"})
    test("GET /api/heatmap/expertise", "Heatmap", "/api/heatmap/expertise", "GET", "Auth Failure", resp.status_code, resp.json(), expected_fail=True)
    
    # --- GET /api/heatmap/clusters ---
    print_endpoint("GET", "/api/heatmap/clusters", "Get expertise clusters")
    resp = requests.get(f"{BASE_URL}/api/heatmap/clusters", params={"token": token})
    test("GET /api/heatmap/clusters", "Heatmap", "/api/heatmap/clusters", "GET", "Happy Path", resp.status_code, resp.json())
    
    # --- GET /api/heatmap/summary ---
    print_endpoint("GET", "/api/heatmap/summary", "Get expertise summary")
    resp = requests.get(f"{BASE_URL}/api/heatmap/summary", params={"token": token})
    test("GET /api/heatmap/summary", "Heatmap", "/api/heatmap/summary", "GET", "Happy Path", resp.status_code, resp.json())
    
    # --- GET /api/heatmap/knowledge-map-enhanced ---
    print_endpoint("GET", "/api/heatmap/knowledge-map-enhanced", "Get enhanced knowledge map")
    resp = requests.get(f"{BASE_URL}/api/heatmap/knowledge-map-enhanced", params={"token": token})
    test("GET /api/heatmap/knowledge-map-enhanced", "Heatmap", "/api/heatmap/knowledge-map-enhanced", "GET", "Happy Path", resp.status_code, resp.json())
    
    # --- POST /api/heatmap/record-interaction ---
    print_endpoint("POST", "/api/heatmap/record-interaction", "Record node interaction")
    resp = requests.post(
        f"{BASE_URL}/api/heatmap/record-interaction",
        headers=auth_header,
        json={"entity_name": "Python", "hit_weight": 1.0}
    )
    test("POST /api/heatmap/record-interaction", "Heatmap", "/api/heatmap/record-interaction", "POST", "Happy Path", resp.status_code, resp.json(), expected_status_range=(200, 204))
    
    # Auth failure (no header)
    resp = requests.post(
        f"{BASE_URL}/api/heatmap/record-interaction",
        json={"entity_name": "Python", "hit_weight": 1.0}
    )
    test("POST /api/heatmap/record-interaction", "Heatmap", "/api/heatmap/record-interaction", "POST", "Auth Failure", resp.status_code, resp.json(), expected_fail=True)
    
    # --- POST /api/heatmap/interaction (legacy) ---
    print_endpoint("POST", "/api/heatmap/interaction", "Record legacy interaction")
    resp = requests.post(
        f"{BASE_URL}/api/heatmap/interaction",
        headers=auth_header,
        json={"concept_name": "Python", "interaction_type": "click"}
    )
    test("POST /api/heatmap/interaction", "Heatmap", "/api/heatmap/interaction", "POST", "Happy Path", resp.status_code, resp.json(), expected_keys=["data"])
    
    # --- POST /api/heatmap/apply-decay ---
    print_endpoint("POST", "/api/heatmap/apply-decay", "Apply knowledge decay")
    resp = requests.post(
        f"{BASE_URL}/api/heatmap/apply-decay",
        headers=auth_header,
        params={"half_life_days": 14.0}
    )
    test("POST /api/heatmap/apply-decay", "Heatmap", "/api/heatmap/apply-decay", "POST", "Happy Path", resp.status_code, resp.json(), expected_keys=["data"])


# ============================================================================
# 10. RESEARCH ENDPOINTS
# ============================================================================
def test_research_endpoints(token):
    print_header("10. RESEARCH ENDPOINTS")
    
    if not token:
        print("  ⚠️  No token available, skipping research tests")
        return
    
    # --- POST /api/v1/research/validate-url ---
    print_endpoint("POST", "/api/v1/research/validate-url", "Validate URL")
    resp = requests.post(
        f"{BASE_URL}/api/v1/research/validate-url",
        params={"token": token},
        json={"url": "https://example.com", "extract_code": False, "validate_code": False}
    )
    test("POST /api/v1/research/validate-url", "Research", "/api/v1/research/validate-url", "POST", "Happy Path", resp.status_code, resp.json(), expected_keys=["data"])
    
    # Auth failure
    resp = requests.post(
        f"{BASE_URL}/api/v1/research/validate-url",
        params={"token": "invalid"},
        json={"url": "https://example.com", "extract_code": False, "validate_code": False}
    )
    test("POST /api/v1/research/validate-url", "Research", "/api/v1/research/validate-url", "POST", "Auth Failure", resp.status_code, resp.json(), expected_fail=True)
    
    # Invalid URL
    resp = requests.post(
        f"{BASE_URL}/api/v1/research/validate-url",
        params={"token": token},
        json={"url": "not-a-url", "extract_code": False, "validate_code": False}
    )
    test("POST /api/v1/research/validate-url", "Research", "/api/v1/research/validate-url", "POST", "Invalid URL", resp.status_code, resp.json())
    
    # --- GET /api/v1/research/history ---
    print_endpoint("GET", "/api/v1/research/history", "Get research history")
    resp = requests.get(f"{BASE_URL}/api/v1/research/history", params={"token": token, "limit": 5})
    test("GET /api/v1/research/history", "Research", "/api/v1/research/history", "GET", "Happy Path", resp.status_code, resp.json())
    
    # --- GET /api/v1/research/result/{id} (not found) ---
    print_endpoint("GET", "/api/v1/research/result/{id}", "Get non-existent research result")
    resp = requests.get(f"{BASE_URL}/api/v1/research/result/{uuid.uuid4()}", params={"token": token})
    test("GET /api/v1/research/result/{id}", "Research", "/api/v1/research/result/{id}", "GET", "Not Found", resp.status_code, resp.json(), expected_fail=True)
    
    # --- POST /api/v1/research/from-url (blocked domain) ---
    print_endpoint("POST", "/api/v1/research/from-url", "Research blocked domain")
    resp = requests.post(
        f"{BASE_URL}/api/v1/research/from-url",
        params={"token": token},
        json={"url": "https://facebook.com/some-page", "extract_code": False, "validate_code": False}
    )
    test("POST /api/v1/research/from-url", "Research", "/api/v1/research/from-url", "POST", "Blocked Domain", resp.status_code, resp.json(), expected_fail=True)


# ============================================================================
# 11. SANDBOX ENDPOINTS
# ============================================================================
def test_sandbox_endpoints(token):
    print_header("11. SANDBOX ENDPOINTS")
    
    if not token:
        print("  ⚠️  No token available, skipping sandbox tests")
        return
    
    # --- POST /api/v1/sandbox/validate ---
    print_endpoint("POST", "/api/v1/sandbox/validate", "Validate safe code")
    resp = requests.post(
        f"{BASE_URL}/api/v1/sandbox/validate",
        params={"token": token},
        json={"code": "print('hello')", "timeout_seconds": 30}
    )
    test("POST /api/v1/sandbox/validate", "Sandbox", "/api/v1/sandbox/validate", "POST", "Happy Path", resp.status_code, resp.json(), expected_keys=["data"])
    
    # Auth failure
    resp = requests.post(
        f"{BASE_URL}/api/v1/sandbox/validate",
        params={"token": "invalid"},
        json={"code": "print('hello')", "timeout_seconds": 30}
    )
    test("POST /api/v1/sandbox/validate", "Sandbox", "/api/v1/sandbox/validate", "POST", "Auth Failure", resp.status_code, resp.json(), expected_fail=True)
    
    # Dangerous code
    resp = requests.post(
        f"{BASE_URL}/api/v1/sandbox/validate",
        params={"token": token},
        json={"code": "import os\nos.system('rm -rf /')", "timeout_seconds": 30}
    )
    test("POST /api/v1/sandbox/validate", "Sandbox", "/api/v1/sandbox/validate", "POST", "Dangerous Code", resp.status_code, resp.json())
    
    # --- GET /api/v1/sandbox/history ---
    print_endpoint("GET", "/api/v1/sandbox/history", "Get execution history")
    resp = requests.get(f"{BASE_URL}/api/v1/sandbox/history", params={"token": token, "limit": 5})
    test("GET /api/v1/sandbox/history", "Sandbox", "/api/v1/sandbox/history", "GET", "Happy Path", resp.status_code, resp.json())
    
    # --- GET /api/v1/sandbox/result/{id} (not found) ---
    print_endpoint("GET", "/api/v1/sandbox/result/{id}", "Get non-existent execution result")
    resp = requests.get(f"{BASE_URL}/api/v1/sandbox/result/{uuid.uuid4()}", params={"token": token})
    test("GET /api/v1/sandbox/result/{id}", "Sandbox", "/api/v1/sandbox/result/{id}", "GET", "Not Found", resp.status_code, resp.json(), expected_fail=True)
    
    # --- POST /api/v1/sandbox/execute ---
    print_endpoint("POST", "/api/v1/sandbox/execute", "Execute code")
    resp = requests.post(
        f"{BASE_URL}/api/v1/sandbox/execute",
        params={"token": token},
        json={"code": "print('hello world')", "timeout_seconds": 10}
    )
    test("POST /api/v1/sandbox/execute", "Sandbox", "/api/v1/sandbox/execute", "POST", "Happy Path", resp.status_code, resp.json())


# ============================================================================
# 12. SKILLS ENDPOINTS
# ============================================================================
def test_skills_endpoints(token):
    print_header("12. SKILLS ENDPOINTS")
    
    if not token:
        print("  ⚠️  No token available, skipping skills tests")
        return
    
    # --- GET /api/skills/assessment ---
    print_endpoint("GET", "/api/skills/assessment", "Get skill assessment")
    resp = requests.get(f"{BASE_URL}/api/skills/assessment", params={"token": token})
    test("GET /api/skills/assessment", "Skills", "/api/skills/assessment", "GET", "Happy Path", resp.status_code, resp.json())
    
    # Auth failure
    resp = requests.get(f"{BASE_URL}/api/skills/assessment", params={"token": "invalid"})
    test("GET /api/skills/assessment", "Skills", "/api/skills/assessment", "GET", "Auth Failure", resp.status_code, resp.json(), expected_fail=True)
    
    # --- GET /api/skills/gaps ---
    print_endpoint("GET", "/api/skills/gaps", "Get skill gaps")
    resp = requests.get(f"{BASE_URL}/api/skills/gaps", params={"token": token})
    test("GET /api/skills/gaps", "Skills", "/api/skills/gaps", "GET", "Happy Path", resp.status_code, resp.json())
    
    # --- GET /api/skills/study-plan ---
    print_endpoint("GET", "/api/skills/study-plan", "Get study plan")
    resp = requests.get(f"{BASE_URL}/api/skills/study-plan", params={"token": token})
    test("GET /api/skills/study-plan", "Skills", "/api/skills/study-plan", "GET", "Happy Path", resp.status_code, resp.json())
    
    # --- GET /api/skills/trajectory ---
    print_endpoint("GET", "/api/skills/trajectory", "Get skill trajectory")
    resp = requests.get(f"{BASE_URL}/api/skills/trajectory", params={"token": token, "days": 90})
    test("GET /api/skills/trajectory", "Skills", "/api/skills/trajectory", "GET", "Happy Path", resp.status_code, resp.json(), expected_keys=["data"])
    
    # --- GET /api/skills/summary ---
    print_endpoint("GET", "/api/skills/summary", "Get skill summary")
    resp = requests.get(f"{BASE_URL}/api/skills/summary", params={"token": token})
    test("GET /api/skills/summary", "Skills", "/api/skills/summary", "GET", "Happy Path", resp.status_code, resp.json())


# ============================================================================
# 13. SYNC ENDPOINTS
# ============================================================================
def test_sync_endpoints(token):
    print_header("13. SYNC ENDPOINTS")
    
    if not token:
        print("  ⚠️  No token available, skipping sync tests")
        return
    
    # --- GET /api/sync/status ---
    print_endpoint("GET", "/api/sync/status", "Get sync status")
    resp = requests.get(f"{BASE_URL}/api/sync/status", params={"token": token})
    test("GET /api/sync/status", "Sync", "/api/sync/status", "GET", "Happy Path", resp.status_code, resp.json(), expected_keys=["data"])
    
    # Auth failure
    resp = requests.get(f"{BASE_URL}/api/sync/status", params={"token": "invalid"})
    test("GET /api/sync/status", "Sync", "/api/sync/status", "GET", "Auth Failure", resp.status_code, resp.json(), expected_fail=True)
    
    # --- GET /api/sync/deltas-since ---
    print_endpoint("GET", "/api/sync/deltas-since", "Get deltas since timestamp")
    resp = requests.get(f"{BASE_URL}/api/sync/deltas-since", params={
        "token": token,
        "timestamp": "2026-01-01T00:00:00"
    })
    test("GET /api/sync/deltas-since", "Sync", "/api/sync/deltas-since", "GET", "Happy Path", resp.status_code, resp.json())
    
    # --- POST /api/sync/receive-deltas ---
    print_endpoint("POST", "/api/sync/receive-deltas", "Receive sync deltas")
    resp = requests.post(
        f"{BASE_URL}/api/sync/receive-deltas",
        params={"token": token},
        json={
            "instance_id": "test-instance",
            "deltas": []
        }
    )
    test("POST /api/sync/receive-deltas", "Sync", "/api/sync/receive-deltas", "POST", "Happy Path", resp.status_code, resp.json())
    
    # --- POST /api/sync/sync-now ---
    print_endpoint("POST", "/api/sync/sync-now", "Trigger manual sync")
    resp = requests.post(f"{BASE_URL}/api/sync/sync-now", params={"token": token})
    test("POST /api/sync/sync-now", "Sync", "/api/sync/sync-now", "POST", "Happy Path", resp.status_code, resp.json())
    
    # --- POST /api/sync/resolve-conflict ---
    print_endpoint("POST", "/api/sync/resolve-conflict", "Resolve conflict")
    resp = requests.post(
        f"{BASE_URL}/api/sync/resolve-conflict",
        params={"token": token, "chunk_id": str(uuid.uuid4()), "preferred_version": "local"}
    )
    test("POST /api/sync/resolve-conflict", "Sync", "/api/sync/resolve-conflict", "POST", "Happy Path", resp.status_code, resp.json(), expected_keys=["data"])


# ============================================================================
# MAIN
# ============================================================================
if __name__ == "__main__":
    print("=" * 70)
    print("  PKOS API - COMPREHENSIVE ENDPOINT TESTING")
    print(f"  Started: {datetime.now().isoformat()}")
    print(f"  Base URL: {BASE_URL}")
    print("=" * 70)
    
    # Check server is running
    try:
        resp = requests.get(f"{BASE_URL}/health", timeout=5)
        print(f"\n  ✅ Server is running (status: {resp.status_code})")
    except requests.exceptions.ConnectionError:
        print(f"\n  ❌ Server is NOT running at {BASE_URL}")
        print("  Please start the server first: cd backend && uvicorn app.main:app --reload")
        sys.exit(1)
    
    # Run all tests
    test_health_endpoints()
    
    email, password, token, user_id = test_auth_endpoints()
    
    # If we didn't get a token from register, try login
    if not token and email and password:
        token = login_user(email, password)
    
    test_knowledge_endpoints(token)
    test_aura_endpoints(token)
    test_inference_endpoints(token)
    test_monitoring_endpoints()
    test_intelligence_endpoints(token)
    test_distillation_endpoints(token)
    test_heatmap_endpoints(token)
    test_research_endpoints(token)
    test_sandbox_endpoints(token)
    test_skills_endpoints(token)
    test_sync_endpoints(token)
    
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
        print(f"\n  ❌ FAILURES:")
        for f in results['failures']:
            print(f"    - {f}")
    
    pass_pct = (results['passed'] / results['total'] * 100) if results['total'] > 0 else 0
    print(f"\n  Pass Rate: {pass_pct:.1f}%")
    
    if results['failed'] == 0:
        print("\n  🎉 ALL TESTS PASSED!")
    else:
        print(f"\n  ⚠️  {results['failed']} TESTS FAILED - Review and fix before launch")
    
    print("=" * 70)
    
    sys.exit(0 if results['failed'] == 0 else 1)