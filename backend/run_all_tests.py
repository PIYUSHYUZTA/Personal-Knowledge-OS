"""
One-shot test runner: starts server with SQLite, runs all tests, reports results.
"""
import subprocess
import sys
import time
import os
import urllib.request
import json
import signal

# Ensure we're in the backend directory
os.chdir(os.path.dirname(os.path.abspath(__file__)))

# Kill any existing processes
subprocess.run(["taskkill", "/f", "/im", "python.exe"], capture_output=True)
subprocess.run(["taskkill", "/f", "/im", "uvicorn.exe"], capture_output=True)
time.sleep(1)

# Remove old SQLite database
for f in ["data/test.db", "data/test.db-wal", "data/test.db-shm"]:
    try:
        os.remove(f)
    except FileNotFoundError:
        pass

# Ensure data directory exists
os.makedirs("data", exist_ok=True)

# Start the server
print("=" * 70)
print("Starting PKOS API server with SQLite...")
print("=" * 70)

server = subprocess.Popen(
    [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"],
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
)

# Wait for server to start
for i in range(10):
    time.sleep(2)
    try:
        resp = urllib.request.urlopen("http://localhost:8000/health", timeout=3)
        if resp.status == 200:
            print(f"✅ Server started successfully (attempt {i+1})")
            break
    except Exception:
        if i == 9:
            print("❌ Server failed to start")
            server.kill()
            sys.exit(1)
        print(f"  Waiting for server... (attempt {i+1})")

# Now run the comprehensive test script
print("\n" + "=" * 70)
print("RUNNING COMPREHENSIVE ENDPOINT TESTS")
print("=" * 70)

# Change to project root for test script
os.chdir("..")

result = subprocess.run(
    [sys.executable, "backend/test_comprehensive.py"],
    capture_output=True, text=True
)

print(result.stdout)
if result.stderr:
    print("STDERR:", result.stderr[:2000])

# Parse the final report from output
lines = result.stdout.split('\n')
for i, line in enumerate(lines):
    if 'Total Endpoints Tested:' in line:
        total = line.split(':')[1].strip()
        passed = lines[i+1].split(':')[1].strip()
        failed = lines[i+2].split(':')[1].strip()
        print(f"\n{'='*70}")
        print(f"  FINAL RESULTS: {total} total | {passed} passed | {failed} failed")
        print(f"{'='*70}")

# Cleanup
os.chdir("backend")
server.kill()
server.wait()
print("\nServer stopped. Tests complete.")