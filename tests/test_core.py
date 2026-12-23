"""Regression tests that do not need a real driver session.

Run from the repository root (any checkout folder name works):

    python -m unittest discover -s tests
"""

from __future__ import annotations

import ctypes
import importlib.util
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock


_PACKAGE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The repository folder name changed with the repo rename and differs between
# checkouts (ADDriveMCP, addriver-mcp-server, addriver-mcp-server-main).
# Register the repo root as the ADDriveMCP package explicitly instead of relying
# on the checkout folder name, matching what launcher.py does at runtime.
if "ADDriveMCP" not in sys.modules:
    _spec = importlib.util.spec_from_file_location(
        "ADDriveMCP",
        os.path.join(_PACKAGE_DIR, "__init__.py"),
        submodule_search_locations=[_PACKAGE_DIR],
    )
    _pkg = importlib.util.module_from_spec(_spec)
    sys.modules["ADDriveMCP"] = _pkg
    _spec.loader.exec_module(_pkg)

from ADDriveMCP.core import driver, result, tools_kernel, tools_memory, tools_process_query, tools_scan, tools_snapshot  # noqa: E402


class AddressParsingTests(unittest.TestCase):
    def test_unprefixed_values_are_hexadecimal(self):
        self.assertEqual(tools_memory._addr("10"), 0x10)
        self.assertEqual(tools_memory._addr("140000000"), 0x140000000)

    def test_prefixed_values(self):
        self.assertEqual(tools_memory._addr("0x10"), 0x10)
        self.assertEqual(tools_memory._addr("0X10"), 0x10)
        self.assertEqual(tools_memory._addr("dec:10"), 10)

    def test_negative_offsets(self):
        self.assertEqual(tools_memory._addr("-0x18"), -0x18)
        self.assertEqual(tools_memory._addr("-dec:8"), -8)

    def test_empty_address_is_rejected(self):
        with self.assertRaises(ValueError):
            tools_memory._addr("   ")

    def test_numeric_values_are_decimal_not_hex(self):
        # JSON numbers from MCP clients must keep their plain integer
        # meaning: 4096 stays 4096, it is not re-parsed as 0x4096.
        self.assertEqual(tools_memory._addr(4096), 4096)
        self.assertEqual(tools_memory._addr(-4096), -4096)
        self.assertEqual(tools_memory._addr(4096.0), 4096)

    def test_bool_and_fractional_float_addresses_are_rejected(self):
        with self.assertRaises(ValueError):
            tools_memory._addr(True)
        with self.assertRaises(ValueError):
            tools_memory._addr(1.5)

    def test_offset_list_accepts_array_and_single_number(self):
        self.assertEqual(tools_memory._parse_offsets([0x10, "0x20", 32]), [0x10, 0x20, 32])
        self.assertEqual(tools_memory._parse_offsets(288), [288])

    def test_offset_list_accepts_mixed_separators(self):
        self.assertEqual(
            tools_memory._parse_offsets("0x10, -0x18;0x8"),
            [0x10, -0x18, 0x8],
        )
        self.assertEqual(tools_memory._parse_offsets(""), [])


class HexParsingTests(unittest.TestCase):
    def test_accepts_spaced_and_compact_hex(self):
        self.assertEqual(tools_memory._parse_hex("90 90"), b"\x90\x90")
        self.assertEqual(tools_memory._parse_hex("9090"), b"\x90\x90")
        self.assertEqual(tools_memory._parse_hex("90\n90\r\n"), b"\x90\x90")

    def test_odd_length_is_rejected(self):
        with self.assertRaises(ValueError):
            tools_memory._parse_hex("909")

    def test_empty_input_yields_empty_bytes(self):
        # Tools must reject this explicitly instead of reporting a successful
        # zero-byte write.
        self.assertEqual(tools_memory._parse_hex("   "), b"")


class HexdumpTests(unittest.TestCase):
    def test_lines_contain_address_hex_and_ascii(self):
        lines = tools_memory._hexdump_lines(0x1000, b"AB\x00C", width=16)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("0000000000001000  41 42 00 43"))
        self.assertTrue(lines[0].endswith("AB.C"))

    def test_width_is_clamped(self):
        lines = tools_memory._hexdump_lines(0, b"\x00" * 8, width=999)
        self.assertEqual(len(lines), 1)

    def test_empty_data_produces_no_lines(self):
        self.assertEqual(tools_memory._hexdump_lines(0, b""), [])


class RenderBudgetTests(unittest.TestCase):
    def test_small_payload_is_not_truncated(self):
        text, truncated = tools_memory._hex_limited(b"\x01\x02")
        self.assertFalse(truncated)
        self.assertEqual(text, "01 02")

    def test_oversized_payload_is_truncated(self):
        oversized = b"\x01" * (tools_memory.MAX_RENDER_BYTES + 1)
        text, truncated = tools_memory._hex_limited(oversized)
        self.assertTrue(truncated)
        self.assertEqual(len(text), tools_memory.MAX_RENDER_BYTES * 3 - 1)


class ChunkedIoTests(unittest.TestCase):
    def setUp(self):
        self._original_call = driver.call
        self._original_initialized = driver._initialized
        driver._initialized = True

    def tearDown(self):
        driver.call = self._original_call
        driver._initialized = self._original_initialized

    def test_read_chunked_splits_at_transfer_limit(self):
        requests = []

        def fake_call(function, pid, address, buffer, size, mode):
            requests.append((address, size))
            ctypes.memmove(buffer, b"\x41" * size, size)
            return 1

        driver.call = fake_call
        total_size = tools_memory.MAX_DATA_SIZE + 10
        data, failed_at = tools_memory._read_chunked(4, 0x1000, total_size)

        self.assertIsNone(failed_at)
        self.assertEqual(len(data), total_size)
        self.assertEqual(
            [size for _, size in requests],
            [tools_memory.MAX_DATA_SIZE, 10],
        )
        self.assertEqual(requests[1][0], 0x1000 + tools_memory.MAX_DATA_SIZE)

    def test_read_chunked_reports_failure_address(self):
        driver.call = lambda *arguments: 0
        data, failed_at = tools_memory._read_chunked(4, 0x2000, 32)
        self.assertEqual(data, b"")
        self.assertEqual(failed_at, 0x2000)

    def test_write_chunked_stops_at_failed_chunk(self):
        written_lengths = []

        def fake_call(function, pid, address, buffer, size, mode):
            written_lengths.append(size)
            return 0 if len(written_lengths) == 2 else 1

        driver.call = fake_call
        payload = b"\x90" * (tools_memory.MAX_DATA_SIZE + 10)
        written, failed_at = tools_memory._write_chunked(4, 0x3000, payload)

        self.assertEqual(written, tools_memory.MAX_DATA_SIZE)
        self.assertEqual(failed_at, 0x3000 + tools_memory.MAX_DATA_SIZE)

    def test_write_chunked_rejects_empty_payload_before_calling_driver(self):
        calls = []
        driver.call = lambda *arguments: calls.append(arguments) or 1
        written, failed_at = tools_memory._write_chunked(4, 0x3000, b"")
        self.assertEqual((written, failed_at), (0, None))
        self.assertEqual(calls, [])

    def test_read_requires_initialized_driver(self):
        driver._initialized = False
        with self.assertRaises(RuntimeError):
            tools_memory._read(4, 0x1000, 4)

    def test_negative_mode_is_rejected(self):
        with self.assertRaises(ValueError):
            tools_memory._check_mode(-1)


class ResultJsonTests(unittest.TestCase):
    @staticmethod
    def _reject_constant(token):
        raise AssertionError(f"non-standard JSON constant: {token}")

    def test_non_finite_floats_are_null(self):
        text = result.ok({"nan": float("nan"), "inf": float("-inf"), "ok": 1.5})
        payload = json.loads(text, parse_constant=self._reject_constant)
        self.assertIsNone(payload["data"]["nan"])
        self.assertIsNone(payload["data"]["inf"])
        self.assertEqual(payload["data"]["ok"], 1.5)

    def test_nested_values_are_sanitized(self):
        text = result.ok({"items": [{"value": float("inf")}]})
        payload = json.loads(text, parse_constant=self._reject_constant)
        self.assertIsNone(payload["data"]["items"][0]["value"])


class SnapshotDiffTests(unittest.TestCase):
    def test_changed_bytes_are_grouped(self):
        diffs = tools_snapshot._diff_ranges(b"AAAA", b"ABBA")
        self.assertEqual(len(diffs), 1)
        self.assertEqual(diffs[0]["offset"], 1)
        self.assertEqual(diffs[0]["size"], 2)
        self.assertEqual(diffs[0]["old_hex"], "41 41")
        self.assertEqual(diffs[0]["new_hex"], "42 42")

    def test_grown_region_only_reports_the_new_tail(self):
        diffs = tools_snapshot._diff_ranges(b"AA", b"AAB")
        self.assertEqual(diffs, [{"offset": 2, "size": 1, "old_hex": "", "new_hex": "42"}])

    def test_shrunk_region_only_reports_the_old_tail(self):
        diffs = tools_snapshot._diff_ranges(b"AAB", b"AA")
        self.assertEqual(diffs, [{"offset": 2, "size": 1, "old_hex": "42", "new_hex": ""}])


class InitRouteTests(unittest.TestCase):
    def test_invalid_route_is_rejected_before_any_driver_call(self):
        for bad in (-1, 2, "1", True, None):
            with self.subTest(route=bad):
                ok, msg = driver.init_driver(route=bad)
                self.assertFalse(ok)
                self.assertIn("invalid route", msg)

    def test_config_resolution_falls_back_to_example(self):
        def exists(path):
            return str(path).endswith("config.example.txt")

        with mock.patch.object(driver.os.path, "exists", side_effect=exists):
            resolved = driver._resolve_config_path()
        self.assertTrue(resolved.endswith("config.example.txt"))

        with mock.patch.object(driver.os.path, "exists", return_value=True):
            resolved = driver._resolve_config_path()
        self.assertTrue(resolved.endswith("config.txt"))
        self.assertFalse(resolved.endswith("config.example.txt"))

        with mock.patch.object(driver.os.path, "exists", return_value=False):
            resolved = driver._resolve_config_path()
        self.assertTrue(resolved.endswith("config.txt"))

    def test_overseas_route_calls_setroute_before_verifycard(self):
        calls = []

        def fake_call(fn, *args):
            calls.append((fn, args))
            return 200

        with mock.patch.object(driver, "call", side_effect=fake_call), \
            mock.patch.object(driver, "_initialized", False), \
            mock.patch("builtins.open", mock.mock_open(read_data="card")), \
            mock.patch.object(driver.os.path, "exists", return_value=True):
            ok, _msg = driver.init_driver(route=1)
        self.assertTrue(ok)
        self.assertEqual([fn for fn, _args in calls], [driver.SetRoute, driver.VerifyCard])
        self.assertEqual(calls[0][1], (1,))

    def test_default_route_skips_setroute(self):
        calls = []

        def fake_call(fn, *args):
            calls.append((fn, args))
            return 200

        with mock.patch.object(driver, "call", side_effect=fake_call), \
            mock.patch.object(driver, "_initialized", False), \
            mock.patch("builtins.open", mock.mock_open(read_data="card")), \
            mock.patch.object(driver.os.path, "exists", return_value=True):
            ok, _msg = driver.init_driver(route=0)
        self.assertTrue(ok)
        self.assertEqual([fn for fn, _args in calls], [driver.VerifyCard])


class ProcessQueryTests(unittest.TestCase):
    SAMPLE = [
        {"pid": 101, "parent_pid": 4, "threads": 3, "name": "Notepad.exe"},
        {"pid": 202, "parent_pid": 4, "threads": 9, "name": "chrome.exe"},
        {"pid": 303, "parent_pid": 4, "threads": 9, "name": "chrome.exe"},
    ]

    def test_match_full_name_case_and_path_insensitive(self):
        matches = tools_process_query._match_processes(self.SAMPLE, r"C:\Windows\NOTEPAD.EXE")
        self.assertEqual([m["pid"] for m in matches], [101])

    def test_match_without_exe_suffix_returns_all_same_name(self):
        matches = tools_process_query._match_processes(self.SAMPLE, "Chrome")
        self.assertEqual([m["pid"] for m in matches], [202, 303])

    def test_no_match_returns_empty(self):
        self.assertEqual(tools_process_query._match_processes(self.SAMPLE, "missing.exe"), [])
        self.assertEqual(tools_process_query._match_processes(self.SAMPLE, "   "), [])

    @unittest.skipUnless(os.name == "nt", "Toolhelp snapshot needs Windows")
    def test_snapshot_smoke_finds_current_process(self):
        processes = tools_process_query._iter_processes()
        self.assertTrue(any(p["pid"] == os.getpid() for p in processes))


class _FakeMCP:
    def __init__(self):
        self.tools = {}

    def tool(self):
        def decorator(fn):
            self.tools[fn.__name__] = fn
            return fn

        return decorator


class TimeBudgetTests(unittest.TestCase):
    def setUp(self):
        self._original_call = driver.call
        self._original_initialized = driver._initialized
        driver._initialized = True

    def tearDown(self):
        driver.call = self._original_call
        driver._initialized = self._original_initialized

    def test_deadline_validation(self):
        self.assertIsNone(tools_memory._make_deadline(0))
        with self.assertRaises(ValueError):
            tools_memory._make_deadline(-1)
        with self.assertRaises(ValueError):
            tools_memory._make_deadline(True)

    def test_read_chunked_stops_between_chunks_when_budget_spent(self):
        requests = []

        def fake_call(function, pid, address, buffer, size, mode):
            requests.append((address, size))
            ctypes.memmove(buffer, b"\x41" * size, size)
            return 1

        driver.call = fake_call
        past_deadline = time.monotonic() - 1
        total = tools_memory.MAX_DATA_SIZE + 10
        data, failed_at = tools_memory._read_chunked(4, 0x1000, total, 0, past_deadline)
        self.assertEqual(len(data), tools_memory.MAX_DATA_SIZE)
        self.assertEqual(failed_at, 0x1000 + tools_memory.MAX_DATA_SIZE)
        self.assertEqual(len(requests), 1)


class PatternScanSegmentTests(unittest.TestCase):
    def setUp(self):
        self._original_call = driver.call

        def fake_call(function, pid, pattern, results, max_results, start, end, rip):
            count = min(2, max_results)
            for i in range(count):
                results[i] = start + i * 16
            return count

        driver.call = fake_call

    def tearDown(self):
        driver.call = self._original_call

    def test_explicit_range_is_segmented(self):
        start = 0x1000
        end = start + tools_scan.SCAN_SEGMENT_SIZE + 16
        values, scanned_to, segments, budget = tools_scan._scan_range(
            4, "AA", start, end, 0, 32
        )
        self.assertEqual(segments, 2)
        self.assertEqual(scanned_to, end)
        self.assertFalse(budget)
        self.assertEqual(len(values), 4)

    def test_budget_stops_between_segments_with_resume_point(self):
        start = 0x1000
        end = start + tools_scan.SCAN_SEGMENT_SIZE * 3
        with mock.patch.object(tools_scan, "_budget_exceeded", return_value=True):
            values, scanned_to, segments, budget = tools_scan._scan_range(
                4, "AA", start, end, 0, 32, time_budget_ms=1000
            )
        self.assertTrue(budget)
        self.assertEqual(segments, 1)
        self.assertEqual(scanned_to, start + tools_scan.SCAN_SEGMENT_SIZE)
        self.assertEqual(len(values), 2)


class SnapshotPersistenceTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_dir = tools_snapshot._SNAPSHOT_DIR
        self._old_loaded = tools_snapshot._loaded
        self._old_snapshots = dict(tools_snapshot._snapshots)
        tools_snapshot._SNAPSHOT_DIR = Path(self._tmp.name) / "snaps"
        tools_snapshot._loaded = False
        tools_snapshot._snapshots.clear()
        self.fake_mcp = _FakeMCP()
        tools_snapshot.register(self.fake_mcp)
        self.tools = self.fake_mcp.tools

    def tearDown(self):
        tools_snapshot._SNAPSHOT_DIR = self._old_dir
        tools_snapshot._loaded = self._old_loaded
        tools_snapshot._snapshots.clear()
        tools_snapshot._snapshots.update(self._old_snapshots)
        self._tmp.cleanup()

    def test_snapshot_survives_simulated_restart(self):
        with mock.patch.object(tools_snapshot, "_read_chunked", return_value=(b"hello world", None)):
            created = json.loads(self.tools["snapshot_memory"](4, "0x1000", 11, 0, "before"))
        self.assertTrue(created["ok"], created)
        self.assertTrue(created["data"]["persisted"])
        snapshot_id = created["data"]["snapshot_id"]
        snap_dir = Path(self._tmp.name) / "snaps"
        self.assertTrue((snap_dir / f"{snapshot_id}.bin").exists())
        self.assertTrue((snap_dir / f"{snapshot_id}.json").exists())

        # Simulate a server restart: memory cleared, disk reload required.
        tools_snapshot._snapshots.clear()
        tools_snapshot._loaded = False
        listed = json.loads(self.tools["list_memory_snapshots"]())
        self.assertTrue(listed["ok"], listed)
        self.assertEqual(listed["data"]["count"], 1)
        self.assertEqual(listed["data"]["snapshots"][0]["name"], "before")

        with mock.patch.object(tools_snapshot, "_read_chunked", return_value=(b"hallo world", None)):
            compared = json.loads(self.tools["compare_memory"](snapshot_id))
        self.assertTrue(compared["ok"], compared)
        self.assertTrue(compared["data"]["changed"])

        deleted = json.loads(self.tools["delete_memory_snapshot"](snapshot_id))
        self.assertTrue(deleted["ok"], deleted)
        self.assertEqual(list(snap_dir.glob("*")), [])


class KernelToolValidationTests(unittest.TestCase):
    def setUp(self):
        self.fake_mcp = _FakeMCP()
        tools_kernel.register(self.fake_mcp)
        self.tools = self.fake_mcp.tools

    def test_read_msr_rejects_bad_index_before_driver(self):
        payload = json.loads(self.tools["read_msr"]("not-hex"))
        self.assertFalse(payload["ok"])

    def test_read_kernel_memory_rejects_user_address_before_driver(self):
        payload = json.loads(self.tools["read_kernel_memory"]("0x1000", 16))
        self.assertFalse(payload["ok"])

    def test_get_kernel_module_base_requires_name(self):
        payload = json.loads(self.tools["get_kernel_module_base"]("   "))
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["code"], "invalid_argument")

    def test_core_range_validation(self):
        with self.assertRaises(ValueError):
            tools_kernel._check_core(64)
        with self.assertRaises(ValueError):
            tools_kernel._check_msr_index(0x1_0000_0000)


class TransportConfigTests(unittest.TestCase):
    def test_http_transport_defaults_to_localhost_34567(self):
        if importlib.util.find_spec("mcp") is None:
            self.skipTest("mcp package not installed")
        from ADDriveMCP.core import server

        env = {"ADDRIVE_MCP_TRANSPORT": "streamable-http"}
        with mock.patch.dict(os.environ, env, clear=True), \
            mock.patch.object(type(server.mcp), "run") as run:
            server.main()
        run.assert_called_once()
        _args, kwargs = run.call_args
        self.assertEqual(kwargs.get("transport"), "streamable-http")
        self.assertEqual(kwargs.get("host"), "127.0.0.1")
        self.assertEqual(kwargs.get("port"), 34567)


class ExportMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(driver._map_path, "r", encoding="utf-8-sig") as f:
            cls.mapping = json.load(f)

    def test_export_ids_are_unique(self):
        exports = self.mapping["exports"]
        self.assertTrue(exports)
        self.assertEqual(
            len(exports),
            len(set(exports.values())),
            "two logical names share one export id; the map has been edited",
        )

    def test_dll_name_matches_the_configured_file(self):
        self.assertEqual(self.mapping["dll"], driver._dll_name)

    @unittest.skipUnless(os.name == "nt", "needs the Windows DLL")
    def test_every_bound_export_resolves(self):
        info = driver.get_dll_info()
        if not info["dll_exists"]:
            # The vendor DLL is not shipped in the repo; a fresh clone has
            # no driver to resolve against, so skip instead of failing.
            self.skipTest("ADOIOx64.dll not present in core/ (vendor binary, not in repo)")
        self.assertEqual(info["missing_exports"], {})

    @unittest.skipUnless(ctypes.sizeof(ctypes.c_void_p) == 8, "packed layout is x64-specific")
    def test_read_memory_batch_item_layout_matches_header(self):
        # ADOIO.h: packed {ULONG64; PVOID; ULONG; ULONG} == pointer + 16 bytes.
        self.assertEqual(ctypes.sizeof(driver.MEM_READ_BATCH_ITEM), ctypes.sizeof(ctypes.c_void_p) + 16)


if __name__ == "__main__":
    unittest.main()
