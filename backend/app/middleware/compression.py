import io
import gzip
import logging
from typing import Optional
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger(__name__)

# Content types that benefit from compression (beyond text/* already handled)
COMPRESSIBLE_CONTENT_TYPES = {
    "application/json",
    "application/javascript",
    "application/x-javascript",
    "application/xml",
    "application/xhtml+xml",
    "image/svg+xml",
    "application/vnd.api+json",
}

try:
    import brotli
    _HAS_BROTLI = True
except ImportError:
    _HAS_BROTLI = False
    logger.info("brotli not installed; falling back to gzip only")


def is_compressible(content_type: str) -> bool:
    """Return True if the given Content-Type should be compressed."""
    if not content_type:
        return False
    media_type = content_type.split(";")[0].strip().lower()
    if media_type == "text/event-stream":
        return False
    if media_type.startswith("text/"):
        return True
    return media_type in COMPRESSIBLE_CONTENT_TYPES


class SafeCompressionResponder:
    """
    ASGI responder that compresses response bodies using brotli (preferred)
    or gzip, only for compressible content types, respecting a minimum size
    threshold to avoid wasting CPU on tiny payloads.
    """

    def __init__(
        self,
        app: ASGIApp,
        minimum_size: int = 256,
        compresslevel: int = 6,
        brotli_quality: int = 5,
    ):
        self.app = app
        self.minimum_size = minimum_size
        self.compresslevel = compresslevel
        self.brotli_quality = brotli_quality
        self.initial_message: Optional[Message] = None
        self.content_type_is_excluded = False
        self.encoding: Optional[str] = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        encoding = self._pick_encoding(scope)
        initial_message: Optional[Message] = None
        content_type_is_excluded = False

        async def send_with_compression(message: Message) -> None:
            nonlocal initial_message, content_type_is_excluded

            message_type = message["type"]

            if message_type == "http.response.start":
                initial_message = message
                headers = MutableHeaders(raw=message["headers"])
                ct = headers.get("content-type", "")
                if not is_compressible(ct):
                    content_type_is_excluded = True
                return

            if message_type != "http.response.body":
                return

            body = message.get("body", b"")

            if (
                not content_type_is_excluded
                and encoding is not None
                and len(body) >= self.minimum_size
            ):
                compressed = self._compress(body, encoding)
                if compressed is not None:
                    headers = MutableHeaders(raw=initial_message["headers"])
                    headers["Content-Encoding"] = encoding.lower()
                    headers["Content-Length"] = str(len(compressed))
                    body = compressed

            await send(dict(initial_message or {}))
            await send({"type": "http.response.body", "body": body})

        await self.app(scope, receive, send_with_compression)

    def _pick_encoding(self, scope: Scope) -> Optional[str]:
        """Choose the best encoding the client accepts."""
        headers = Headers(scope=scope)
        accept = headers.get("Accept-Encoding", "").lower()
        if _HAS_BROTLI and "br" in accept:
            return "br"
        if "gzip" in accept:
            return "gzip"
        return None

    def _compress(self, body: bytes, encoding: str) -> Optional[bytes]:
        try:
            if encoding == "br" and _HAS_BROTLI:
                return brotli.compress(body, quality=self.brotli_quality)
            elif encoding == "gzip":
                buf = io.BytesIO()
                with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=self.compresslevel) as f:
                    f.write(body)
                return buf.getvalue()
        except Exception as e:
            logger.warning(f"Compression failed for {encoding}: {e}")
            return None
        return None


class SafeCompressionMiddleware:
    """
    ASGI middleware that compresses responses with brotli (preferred) or gzip.

    - Only compresses compressible content types (JSON, text/*, SVG, etc.)
    - Skips already-compressed payloads (images, PDFs, etc.)
    - Chooses the best encoding the client accepts (br > gzip)
    - Respects a configurable minimum size threshold
    """

    def __init__(
        self,
        app: ASGIApp,
        minimum_size: int = 256,
        compresslevel: int = 6,
        brotli_quality: int = 5,
    ):
        self.app = app
        self.minimum_size = minimum_size
        self.compresslevel = compresslevel
        self.brotli_quality = brotli_quality

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        accept = headers.get("Accept-Encoding", "").lower()
        has_supported = "br" in accept or "gzip" in accept
        if not has_supported:
            await self.app(scope, receive, send)
            return

        responder = SafeCompressionResponder(
            app=self.app,
            minimum_size=self.minimum_size,
            compresslevel=self.compresslevel,
            brotli_quality=self.brotli_quality,
        )
        await responder(scope, receive, send)
