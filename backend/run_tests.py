"""
Test runner that starts the server with SQLite, runs comprehensive tests, and reports results.
"""
import subprocess
import sys
import time
import os
import signal
import json

# Change to backend directory
os.chdir(os.path.join(os.path.dirname(__file__), "backend"))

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

# Start uvicorn server
print("Starting server...")
server = subprocess.Popen(
    [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"],
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
)

# Wait for server to start
time.sleep(3)

# Check if server is running
import urllib.request
try:
    resp = urllib.request.urlopen("http://localhost:8000/health", timeout=5)
    print(f"Server is running (status: {resp.status})")
except Exception as e:
    print(f"Server failed to start: {e}")
    server.kill()
    sys.exit(1)

# Run the comprehensive tests
print("\n" + "=" * 70)
print("Running comprehensive tests...")
print("=" * 70 + "\n")

os.chdir("..")  # Back to root dir
result = subprocess.run([sys.executable, "backend/test_comprehensive.py"], capture_output=True, text=True)
print(result.stdout)
if result.stderr:
    print("STDERR:", result.stderr[:500])

# Cleanup
server.kill()
server.wait()
print("\nServer stopped. Tests complete.")