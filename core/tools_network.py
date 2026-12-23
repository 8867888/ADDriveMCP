"""WebSocket and HTTP tools via ADDriver V8.0."""

from __future__ import annotations

import ctypes

from . import driver
from . import result
from .tools_memory import _parse_hex

MAX_HTTP_BUFFER = 16 * 1024 * 1024


def _validate_http_sizes(out_buf_size: int, hdr_buf_size: int = 0) -> str | None:
    if out_buf_size <= 0 or out_buf_size > MAX_HTTP_BUFFER:
        return f"out_buf_size must be between 1 and {MAX_HTTP_BUFFER}"
    if hdr_buf_size < 0 or hdr_buf_size > MAX_HTTP_BUFFER:
        return f"hdr_buf_size must be between 0 and {MAX_HTTP_BUFFER}"
    return None


def register(mcp):
    # ---- WebSocket ----
    @mcp.tool()
    def ws_connect(host: str, port: int, path: str = "/") -> str:
        """Connect to a WebSocket server via driver. host: IP or domain name."""
        try:
            if port < 1 or port > 65535:
                return result.fail("port out of range")
            ret = driver.call(driver.DrvWsConnect, host.encode("utf-8"), port, path.encode("utf-8"))
            if ret != 1:
                return result.fail("ws connect failed", code=ret, data={"host": host, "port": port, "path": path})
            return result.ok({"host": host, "port": port, "path": path, "connected": True})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def ws_send(hex_data: str, is_binary: bool = False) -> str:
        """Send data frame over WebSocket. hex_data: hex payload."""
        try:
            data = _parse_hex(hex_data)
            if not data:
                return result.fail("hex_data must not be empty")
            buf = ctypes.create_string_buffer(data, len(data))
            ret = driver.call(driver.DrvWsSend, buf, len(data), 1 if is_binary else 0)
            if ret != 1:
                return result.fail("ws send failed", code=ret, data={"size": len(data)})
            return result.ok({"sent": len(data), "is_binary": is_binary})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def ws_disconnect() -> str:
        """Disconnect current WebSocket connection."""
        try:
            driver.call(driver.DrvWsDisconnect)
            return result.ok({"disconnected": True})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def ws_status() -> str:
        """Query WebSocket connection status. Returns 1 if connected, 0 if not."""
        try:
            status = driver.call(driver.DrvWsStatus)
            return result.ok({"connected": status == 1, "status": int(status)})
        except Exception as exc:
            return result.exception(exc)

    # ---- HTTP ----
    @mcp.tool()
    def http_get(host: str, port: int, path: str = "/", out_buf_size: int = 65536) -> str:
        """HTTP GET request via driver. Returns response body as hex and text."""
        try:
            error = _validate_http_sizes(out_buf_size)
            if error:
                return result.fail(error)
            buf = ctypes.create_string_buffer(out_buf_size)
            out_len = ctypes.c_int(0)
            ret = driver.call(
                driver.DrvHttpGet,
                host.encode("utf-8"),
                port,
                path.encode("utf-8"),
                buf,
                out_buf_size,
                ctypes.byref(out_len),
            )
            if ret != 1:
                return result.fail("http get failed", code=ret, data={"host": host, "port": port, "path": path})
            body_len = max(0, min(out_len.value, out_buf_size))
            body = bytes(buf.raw[:body_len]) if body_len > 0 else b""
            text = ""
            try:
                text = body.decode("utf-8")
            except UnicodeDecodeError:
                text = body.decode("latin-1", errors="replace")
            return result.ok(
                {
                    "host": host,
                    "port": port,
                    "path": path,
                    "body_size": body_len,
                    "hex": body.hex(" ").upper() if body_len <= 8192 else body[:8192].hex(" ").upper() + " ...[truncated]",
                    "text": text[:8192] if body_len <= 8192 else text[:8192] + "...[truncated]",
                }
            )
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def http_post(host: str, port: int, path: str = "/", post_hex: str = "", out_buf_size: int = 65536) -> str:
        """HTTP POST request via driver. post_hex: hex-encoded POST body."""
        try:
            error = _validate_http_sizes(out_buf_size)
            if error:
                return result.fail(error)
            post_data = _parse_hex(post_hex) if post_hex else b""
            post_buf = ctypes.create_string_buffer(post_data, len(post_data)) if post_data else None
            resp_buf = ctypes.create_string_buffer(out_buf_size)
            out_len = ctypes.c_int(0)
            ret = driver.call(
                driver.DrvHttpPost,
                host.encode("utf-8"),
                port,
                path.encode("utf-8"),
                post_buf,
                len(post_data),
                resp_buf,
                out_buf_size,
                ctypes.byref(out_len),
            )
            if ret != 1:
                return result.fail("http post failed", code=ret, data={"host": host, "port": port, "path": path})
            body_len = max(0, min(out_len.value, out_buf_size))
            body = bytes(resp_buf.raw[:body_len]) if body_len > 0 else b""
            text = ""
            try:
                text = body.decode("utf-8")
            except UnicodeDecodeError:
                text = body.decode("latin-1", errors="replace")
            return result.ok(
                {
                    "host": host,
                    "port": port,
                    "path": path,
                    "post_size": len(post_data),
                    "body_size": body_len,
                    "hex": body.hex(" ").upper() if body_len <= 8192 else body[:8192].hex(" ").upper() + " ...[truncated]",
                    "text": text[:8192] if body_len <= 8192 else text[:8192] + "...[truncated]",
                }
            )
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def http_get_ex(host: str, port: int, path: str = "/", headers: str = "", out_buf_size: int = 65536, hdr_buf_size: int = 4096) -> str:
        """HTTP GET with custom headers. Returns body hex/text and response headers."""
        try:
            error = _validate_http_sizes(out_buf_size, hdr_buf_size)
            if error:
                return result.fail(error)
            headers = headers or ""
            body_buf = ctypes.create_string_buffer(out_buf_size)
            out_len = ctypes.c_int(0)
            hdr_buf = ctypes.create_string_buffer(hdr_buf_size)
            hdr_len = ctypes.c_int(0)
            headers_c = headers.encode("utf-8") if headers else None
            ret = driver.call(
                driver.DrvHttpGetEx,
                host.encode("utf-8"),
                port,
                path.encode("utf-8"),
                headers_c,
                body_buf,
                out_buf_size,
                ctypes.byref(out_len),
                hdr_buf,
                hdr_buf_size,
                ctypes.byref(hdr_len),
            )
            if ret != 1:
                return result.fail("http get ex failed", code=ret, data={"host": host, "port": port, "path": path})
            body_len = max(0, min(out_len.value, out_buf_size))
            hdr_len_value = max(0, min(hdr_len.value, hdr_buf_size))
            body = bytes(body_buf.raw[:body_len]) if body_len > 0 else b""
            resp_headers = bytes(hdr_buf.raw[:hdr_len_value]).decode("utf-8", errors="replace") if hdr_len_value > 0 else ""
            text = ""
            try:
                text = body.decode("utf-8")
            except UnicodeDecodeError:
                text = body.decode("latin-1", errors="replace")
            return result.ok(
                {
                    "host": host,
                    "port": port,
                    "path": path,
                    "request_headers": headers,
                    "response_headers": resp_headers,
                    "body_size": body_len,
                    "hex": body.hex(" ").upper() if body_len <= 4096 else body[:4096].hex(" ").upper() + " ...[truncated]",
                    "text": text[:4096] if body_len <= 4096 else text[:4096] + "...[truncated]",
                }
            )
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def http_post_ex(
        host: str,
        port: int,
        path: str = "/",
        headers: str = "",
        post_hex: str = "",
        out_buf_size: int = 65536,
        hdr_buf_size: int = 4096,
    ) -> str:
        """HTTP POST with custom headers. Returns body hex/text and response headers."""
        try:
            error = _validate_http_sizes(out_buf_size, hdr_buf_size)
            if error:
                return result.fail(error)
            headers = headers or ""
            post_data = _parse_hex(post_hex) if post_hex else b""
            post_buf = ctypes.create_string_buffer(post_data, len(post_data)) if post_data else None
            body_buf = ctypes.create_string_buffer(out_buf_size)
            out_len = ctypes.c_int(0)
            hdr_buf = ctypes.create_string_buffer(hdr_buf_size)
            hdr_len = ctypes.c_int(0)
            headers_c = headers.encode("utf-8") if headers else None
            ret = driver.call(
                driver.DrvHttpPostEx,
                host.encode("utf-8"),
                port,
                path.encode("utf-8"),
                headers_c,
                post_buf,
                len(post_data),
                body_buf,
                out_buf_size,
                ctypes.byref(out_len),
                hdr_buf,
                hdr_buf_size,
                ctypes.byref(hdr_len),
            )
            if ret != 1:
                return result.fail("http post ex failed", code=ret, data={"host": host, "port": port, "path": path})
            body_len = max(0, min(out_len.value, out_buf_size))
            hdr_len_value = max(0, min(hdr_len.value, hdr_buf_size))
            body = bytes(body_buf.raw[:body_len]) if body_len > 0 else b""
            resp_headers = bytes(hdr_buf.raw[:hdr_len_value]).decode("utf-8", errors="replace") if hdr_len_value > 0 else ""
            text = ""
            try:
                text = body.decode("utf-8")
            except UnicodeDecodeError:
                text = body.decode("latin-1", errors="replace")
            return result.ok(
                {
                    "host": host,
                    "port": port,
                    "path": path,
                    "request_headers": headers,
                    "response_headers": resp_headers,
                    "post_size": len(post_data),
                    "body_size": body_len,
                    "hex": body.hex(" ").upper() if body_len <= 4096 else body[:4096].hex(" ").upper() + " ...[truncated]",
                    "text": text[:4096] if body_len <= 4096 else text[:4096] + "...[truncated]",
                }
            )
        except Exception as exc:
            return result.exception(exc)
