"""Shared JSON result helpers for MCP tools."""

import json
import math
from typing import Any


def _json_safe(value: Any) -> Any:
    """Replace floats that strict JSON cannot represent.

    Reading arbitrary memory as float/double can legitimately produce NaN or
    +/-Infinity.  ``json.dumps`` writes those as bare ``NaN``/``Infinity``
    tokens, which strict parsers (JSON.parse, Go, Rust) reject.  Emit ``null``
    instead; every tool that parses floating point also returns the raw bytes,
    so no information is lost.
    """
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def _dumps(payload: dict) -> str:
    return json.dumps(_json_safe(payload), ensure_ascii=False, allow_nan=False)


def ok(data=None, message: str = "ok", code=0) -> str:
    return _dumps(
        {
            "ok": True,
            "code": code,
            "message": message,
            "data": {} if data is None else data,
        }
    )


def fail(message: str, code="error", data=None) -> str:
    return _dumps(
        {
            "ok": False,
            "code": code,
            "message": message,
            "data": {} if data is None else data,
        }
    )


def exception(exc: Exception, code="exception") -> str:
    return fail(str(exc), code=code)
