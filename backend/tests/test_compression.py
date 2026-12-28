import pytest
import gzip
from fastapi import FastAPI
from fastapi.responses import Response
from fastapi.testclient import TestClient
from app.middleware.compression import SafeCompressionMiddleware

# Setup a dummy app for compression tests
test_app = FastAPI()
test_app.add_middleware(SafeCompressionMiddleware, minimum_size=1000)

@test_app.get("/json-large")
def get_large_json():
    # Return JSON payload > 1000 bytes
    return {"data": "a" * 1200}

@test_app.get("/json-small")
def get_small_json():
    # Return JSON payload < 1000 bytes
    return {"data": "a" * 10}

@test_app.get("/text-large")
def get_large_text():
    # Return text payload > 1000 bytes
    return Response(content="a" * 1200, media_type="text/plain")

@test_app.get("/compressed-png")
def get_png():
    # Return PNG image > 1000 bytes
    return Response(content=b"\x89PNG\r\n\x1a\n" + b"a" * 1200, media_type="image/png")

@test_app.get("/compressed-zip")
def get_zip():
    # Return ZIP archive > 1000 bytes
    return Response(content=b"PK\x03\x04" + b"a" * 1200, media_type="application/zip")

@test_app.get("/pre-encoded")
def get_pre_encoded():
    # Return a payload that already has Content-Encoding header
    content = gzip.compress(b"already compressed data" * 100)
    return Response(
        content=content,
        headers={"Content-Encoding": "gzip"},
        media_type="application/json"
    )

client = TestClient(test_app)

def test_large_json_compressed():
    # Request with Accept-Encoding: gzip
    headers = {"Accept-Encoding": "gzip"}
    response = client.get("/json-large", headers=headers)
    assert response.status_code == 200
    assert response.headers.get("content-encoding") == "gzip"
    # Verify the response parses correctly as JSON
    assert response.json()["data"] == "a" * 1200

def test_large_json_uncompressed_no_header():
    # Request without Accept-Encoding: gzip
    headers = {"Accept-Encoding": "identity"}
    response = client.get("/json-large", headers=headers)
    assert response.status_code == 200
    assert "content-encoding" not in response.headers
    assert response.json()["data"] == "a" * 1200

def test_small_json_not_compressed():
    # Below 1000 bytes should not be compressed
    headers = {"Accept-Encoding": "gzip"}
    response = client.get("/json-small", headers=headers)
    assert response.status_code == 200
    assert "content-encoding" not in response.headers
    assert response.json()["data"] == "a" * 10

def test_large_text_compressed():
    headers = {"Accept-Encoding": "gzip"}
    response = client.get("/text-large", headers=headers)
    assert response.status_code == 200
    assert response.headers.get("content-encoding") == "gzip"
    assert response.text == "a" * 1200

def test_png_not_double_compressed():
    # Pre-compressed content type (image/png) should NOT be compressed
    headers = {"Accept-Encoding": "gzip"}
    response = client.get("/compressed-png", headers=headers)
    assert response.status_code == 200
    assert "content-encoding" not in response.headers
    assert response.content.startswith(b"\x89PNG")

def test_zip_not_double_compressed():
    # Pre-compressed content type (application/zip) should NOT be compressed
    headers = {"Accept-Encoding": "gzip"}
    response = client.get("/compressed-zip", headers=headers)
    assert response.status_code == 200
    assert "content-encoding" not in response.headers
    assert response.content.startswith(b"PK")

def test_pre_encoded_not_double_compressed():
    # Already encoded response should pass through unchanged
    headers = {"Accept-Encoding": "gzip"}
    response = client.get("/pre-encoded", headers=headers)
    assert response.status_code == 200
    assert response.headers.get("content-encoding") == "gzip"
    # If not double-compressed, response.content is automatically decompressed to the original string.
    assert b"already compressed data" in response.content
