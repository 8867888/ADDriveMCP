"""Snapshots for comparing process memory changes, persisted to disk.

Snapshots live in memory for fast diffing but are also written to a
`.snapshots/` directory next to the package (override with the
ADDRIVE_SNAPSHOT_DIR environment variable), so they survive MCP server
restarts. On first use after startup they are lazily reloaded from disk;
corrupt or incomplete files are skipped.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
import threading
from pathlib import Path

from . import result
from .tools_memory import _addr, _hex, _read_chunked


_SNAPSHOT_DIR = Path(
    os.environ.get(
        "ADDRIVE_SNAPSHOT_DIR",
        str(Path(__file__).resolve().parent.parent / ".snapshots"),
    )
)
_snapshots: dict[str, dict] = {}
_snapshots_lock = threading.RLock()
_loaded = False
MAX_SNAPSHOT_SIZE = 16 * 1024 * 1024
MAX_SNAPSHOTS = 32


def _snapshot_dir() -> Path:
    return Path(_SNAPSHOT_DIR)


def _ensure_loaded_locked() -> None:
    """Load persisted snapshots from disk. Caller must hold _snapshots_lock."""
    global _loaded
    if _loaded:
        return
    _loaded = True
    snap_dir = _snapshot_dir()
    if not snap_dir.is_dir():
        return
    candidates = []
    for meta_path in snap_dir.glob("*.json"):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8-sig"))
            snapshot_id = str(meta["snapshot_id"])
            data = (snap_dir / f"{snapshot_id}.bin").read_bytes()
            if len(data) != int(meta["size"]):
                continue
            if hashlib.sha256(data).hexdigest() != meta.get("sha256"):
                continue
            snap = dict(meta)
            snap["data"] = data
            candidates.append(snap)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    # If more than the cap survived on disk, keep the newest ones.
    candidates.sort(key=lambda s: float(s.get("created_at", 0)), reverse=True)
    for snap in candidates[:MAX_SNAPSHOTS]:
        _snapshots.setdefault(str(snap["snapshot_id"]), snap)


def _ensure_loaded() -> None:
    with _snapshots_lock:
        _ensure_loaded_locked()


def _persist_locked(snap: dict) -> None:
    """Write one snapshot's data + metadata files atomically. Lock held by caller."""
    snap_dir = _snapshot_dir()
    snap_dir.mkdir(parents=True, exist_ok=True)
    snapshot_id = str(snap["snapshot_id"])
    data_tmp = snap_dir / f"{snapshot_id}.bin.tmp"
    meta_tmp = snap_dir / f"{snapshot_id}.json.tmp"
    data_tmp.write_bytes(snap["data"])
    os.replace(data_tmp, snap_dir / f"{snapshot_id}.bin")
    meta = {key: value for key, value in snap.items() if key != "data"}
    meta["snapshot_id"] = snapshot_id
    meta_tmp.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    os.replace(meta_tmp, snap_dir / f"{snapshot_id}.json")


def _delete_files(snapshot_id: str) -> None:
    snap_dir = _snapshot_dir()
    for suffix in (".bin", ".json"):
        try:
            (snap_dir / f"{snapshot_id}{suffix}").unlink(missing_ok=True)
        except OSError:
            pass


def _diff_ranges(old: bytes, new: bytes) -> list[dict]:
    ranges = []
    i = 0
    limit = min(len(old), len(new))
    while i < limit:
        if old[i] == new[i]:
            i += 1
            continue
        start = i
        while i < limit and old[i] != new[i]:
            i += 1
        ranges.append(
            {
                "offset": start,
                "size": i - start,
                "old_hex": _hex(old[start:i]),
                "new_hex": _hex(new[start:i]),
            }
        )
    # A length change only affects one side, so report that side alone instead
    # of slicing both buffers at the same offset.
    if len(new) > limit:
        tail = new[limit:]
        ranges.append({"offset": limit, "size": len(tail), "old_hex": "", "new_hex": _hex(tail)})
    elif len(old) > limit:
        tail = old[limit:]
        ranges.append({"offset": limit, "size": len(tail), "old_hex": _hex(tail), "new_hex": ""})
    return ranges


def _resolve_snapshot_id(key: str) -> str | None:
    """Resolve a snapshot by id, falling back to a unique snapshot name."""
    with _snapshots_lock:
        _ensure_loaded_locked()
        if key in _snapshots:
            return key
        matches = [snapshot_id for snapshot_id, snap in _snapshots.items() if snap.get("name") == key]
    return matches[0] if len(matches) == 1 else None


def register(mcp):
    @mcp.tool()
    def snapshot_memory(pid: int, address: str, size: int, mode: int = 0, name: str = "") -> str:
        """Take a snapshot of a process memory range and persist it to disk
        (.snapshots/ by default), so it survives server restarts.
        name is a human-readable label; the snapshot always gets its own id."""
        try:
            if size <= 0 or size > MAX_SNAPSHOT_SIZE:
                return result.fail("snapshot size out of range", data={"size": size, "max_size": MAX_SNAPSHOT_SIZE})
            addr = _addr(address)
            data, failed_at = _read_chunked(pid, addr, size, mode)
            if failed_at is not None:
                return result.fail(
                    "snapshot read failed" if not data else "partial snapshot refused",
                    data={"pid": pid, "address": f"0x{addr:X}", "read": len(data), "failed_at": f"0x{failed_at:X}"},
                )
            snapshot_id = uuid.uuid4().hex[:12]
            snapshot_name = name.strip()
            snapshot_sha256 = hashlib.sha256(data).hexdigest()
            snap = {
                "snapshot_id": snapshot_id,
                "pid": pid,
                "address": addr,
                "size": size,
                "mode": mode,
                "name": snapshot_name,
                "created_at": time.time(),
                "sha256": snapshot_sha256,
                "data": data,
            }
            with _snapshots_lock:
                _ensure_loaded_locked()
                if len(_snapshots) >= MAX_SNAPSHOTS:
                    return result.fail("snapshot limit reached", data={"max_snapshots": MAX_SNAPSHOTS})
                _persist_locked(snap)
                _snapshots[snapshot_id] = snap
            return result.ok(
                {
                    "snapshot_id": snapshot_id,
                    "name": snapshot_name,
                    "pid": pid,
                    "address": f"0x{addr:X}",
                    "size": size,
                    "sha256": snapshot_sha256,
                    "persisted": True,
                }
            )
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def compare_memory(snapshot_id: str, max_diffs: int = 256) -> str:
        """Compare current memory against a previous snapshot. snapshot_id accepts an id or a unique name."""
        try:
            resolved_id = _resolve_snapshot_id(snapshot_id)
            if resolved_id is None:
                return result.fail("snapshot not found", data={"snapshot_id": snapshot_id})
            with _snapshots_lock:
                snap = dict(_snapshots[resolved_id])
            data, failed_at = _read_chunked(snap["pid"], snap["address"], snap["size"], snap["mode"])
            if failed_at is not None:
                return result.fail("compare read failed", data={"snapshot_id": snapshot_id, "failed_at": f"0x{failed_at:X}"})
            old = snap["data"]
            diffs = _diff_ranges(old, data)
            changed = bool(diffs)
            max_diffs = min(max(0, max_diffs), 4096)
            return result.ok(
                {
                    "snapshot_id": resolved_id,
                    "name": snap.get("name", ""),
                    "pid": snap["pid"],
                    "address": f"0x{snap['address']:X}",
                    "size": snap["size"],
                    "changed": changed,
                    "old_sha256": snap["sha256"],
                    "new_sha256": hashlib.sha256(data).hexdigest(),
                    "diff_count": len(diffs),
                    "diffs": diffs[:max_diffs],
                    "diffs_truncated": len(diffs) > max_diffs,
                }
            )
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def list_memory_snapshots() -> str:
        """List snapshots (in-memory plus those persisted on disk from earlier runs)."""
        try:
            _ensure_loaded()
            items = []
            with _snapshots_lock:
                snapshot_items = list(_snapshots.items())
            for snapshot_id, snap in snapshot_items:
                items.append(
                    {
                        "snapshot_id": snapshot_id,
                        "name": snap.get("name", ""),
                        "pid": snap["pid"],
                        "address": f"0x{snap['address']:X}",
                        "size": snap["size"],
                        "mode": snap["mode"],
                        "created_at": snap["created_at"],
                        "sha256": snap["sha256"],
                    }
                )
            return result.ok({"count": len(items), "snapshots": items})
        except Exception as exc:
            return result.exception(exc)

    @mcp.tool()
    def delete_memory_snapshot(snapshot_id: str) -> str:
        """Delete a snapshot by id or unique name, including its on-disk files."""
        try:
            resolved_id = _resolve_snapshot_id(snapshot_id)
            if resolved_id is None:
                return result.fail("snapshot not found", data={"snapshot_id": snapshot_id})
            with _snapshots_lock:
                removed = _snapshots.pop(resolved_id, None) is not None
                if removed:
                    _delete_files(resolved_id)
            if not removed:
                return result.fail("snapshot not found", data={"snapshot_id": snapshot_id})
            return result.ok({"snapshot_id": resolved_id})
        except Exception as exc:
            return result.exception(exc)
