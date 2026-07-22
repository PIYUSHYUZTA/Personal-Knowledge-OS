"""
Start server with SQLite, run comprehensive tests, report results.
"""
import subprocess
import sys
import time
import os
import urllib.request
import json

# Kill existing processes
subprocess.run(["taskkill", "/f", "/im", "python.exe"], capture_output=True)
subprocess.run(["taskkill", "/f", "/im", "uvicorn.exe"], capture_output=True)
time.sleep(1)

# Remove old DB
for f in ["data/test.db", "data/test.db-wal", "data/test.db-shm"]:
    try:
        os.remove(f)
    except FileNotFoundError:
        pass

# Make sure data dir exists
os.makedirs("data", exist_ok=True)

# Start server
print("Starting server...")
server = subprocess.Popen(
    [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"],
)
time.sleep(5)

# Test server
try:
    resp = urllib.request.urlopen("http://localhost:8000/health", timeout=5)
    print(f"Server running: {resp.status}")
except Exception as e:
    print(f"Server failed to start: {e}")
    server.kill()
    sys.exit(1)

# Run tests
print("\n" + "=" * 70)
print("Running comprehensive tests...")
print("=" * 70 + "\n")

os.chdir("..")
result = subprocess.run(
    [sys.executable, "backend/test_comprehensive.py"],
    capture_output=True, text=True
)
print(result.stdout)
if result.stderr:
    print("STDERR:", result.stderr[:1000])

# Cleanup
server.kill()
server.wait()
print("\nServer stopped. Tests complete.")