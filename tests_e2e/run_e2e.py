"""Opaque-box E2E test runner for HealthGuard AI (Tiers 1-4 & Sanity)."""

from __future__ import annotations

import argparse
import atexit
from datetime import datetime, timezone
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from typing import Any, Dict, List, Optional


ASD_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ASD_ROOT not in sys.path:
    sys.path.insert(0, ASD_ROOT)


def _bootstrap_session_env() -> str:
    """
    Pre-import bootstrap: create a session TemporaryDirectory and set HEALTHGUARD_DB_PATH
    BEFORE importing any d:\\ASD runtime module.
    """
    session_dir = tempfile.mkdtemp(prefix="hg_e2e_session_")
    atexit.register(lambda: shutil.rmtree(session_dir, ignore_errors=True))
    os.environ["HEALTHGUARD_DB_PATH"] = os.path.join(session_dir, "session_health_guard.db")
    os.environ["HEALTHGUARD_SKIP_MODEL_DOWNLOAD"] = "1"
    return session_dir


class _TrackingTestResult(unittest.TextTestResult):
    def __init__(self, stream, descriptions, verbosity):
        super().__init__(stream, descriptions, verbosity)
        self.records: List[Dict[str, Any]] = []
        self._start_times: Dict[str, float] = {}

    def startTest(self, test):
        self._start_times[test.id()] = time.perf_counter()
        super().startTest(test)

    def _elapsed(self, test) -> float:
        t0 = self._start_times.get(test.id(), time.perf_counter())
        return round(time.perf_counter() - t0, 4)

    def addSuccess(self, test):
        super().addSuccess(test)
        self.records.append({"id": test.id(), "status": "passed", "duration_sec": self._elapsed(test), "message": ""})

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.records.append(
            {
                "id": test.id(),
                "status": "failed",
                "duration_sec": self._elapsed(test),
                "message": self._exc_info_to_string(err, test),
            }
        )

    def addError(self, test, err):
        super().addError(test, err)
        self.records.append(
            {
                "id": test.id(),
                "status": "error",
                "duration_sec": self._elapsed(test),
                "message": self._exc_info_to_string(err, test),
            }
        )

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self.records.append({"id": test.id(), "status": "skipped", "duration_sec": self._elapsed(test), "message": str(reason)})


def build_json_report(
    *,
    mode: str,
    tiers_run: List[str],
    records: List[Dict[str, Any]],
    duration_sec: float,
) -> Dict[str, Any]:
    passed = sum(1 for r in records if r["status"] == "passed")
    failed = sum(1 for r in records if r["status"] == "failed")
    errors = sum(1 for r in records if r["status"] == "error")
    skipped = sum(1 for r in records if r["status"] == "skipped")
    return {
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mode": mode,
        "tiers_run": tiers_run,
        "summary": {
            "total": len(records),
            "passed": passed,
            "failed": failed,
            "errors": errors,
            "skipped": skipped,
            "duration_sec": round(duration_sec, 3),
        },
        "results": records,
    }


def _parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="HealthGuard AI Opaque-Box E2E Test Runner")
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--tier",
        choices=["1", "2", "3", "4", "all"],
        default=None,
        help="Run E2E tier 1, 2, 3, 4, or all (default if neither --tier nor --sanity is given).",
    )
    group.add_argument(
        "--sanity",
        action="store_true",
        help="Run fast harness self-checks only (independent of M1-M4 completion).",
    )
    parser.add_argument(
        "--json-report",
        type=str,
        default=None,
        help="Write machine-readable JSON summary report to this path.",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Verbose unittest output.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = _parse_args(argv)
    _bootstrap_session_env()

    if args.sanity:
        mode = "sanity"
        tiers_run = ["sanity"]
        modules = ["tests_e2e.test_sanity"]
    else:
        tier = args.tier or "all"
        mode = f"tier_{tier}"
        tier_map = {
            "1": ("1", "tests_e2e.test_tier1_core"),
            "2": ("2", "tests_e2e.test_tier2_boundary"),
            "3": ("3", "tests_e2e.test_tier3_pairwise"),
            "4": ("4", "tests_e2e.test_tier4_e2e"),
        }
        selected = ["1", "2", "3", "4"] if tier == "all" else [tier]
        tiers_run = selected
        modules = [tier_map[t][1] for t in selected]

    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for mod_name in modules:
        suite.addTests(loader.loadTestsFromName(mod_name))

    verbosity = 2 if args.verbose else 1
    runner = unittest.TextTestRunner(
        verbosity=verbosity,
        resultclass=_TrackingTestResult,
    )
    t0 = time.perf_counter()
    result: _TrackingTestResult = runner.run(suite)  # type: ignore[assignment]
    elapsed = time.perf_counter() - t0

    report = build_json_report(
        mode=mode,
        tiers_run=tiers_run,
        records=result.records,
        duration_sec=elapsed,
    )

    if args.json_report:
        out_path = os.path.abspath(args.json_report)
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)

    total = report["summary"]["total"]
    failed = report["summary"]["failed"]
    errors = report["summary"]["errors"]
    return 0 if (total > 0 and failed == 0 and errors == 0) else 1


if __name__ == "__main__":
    raise SystemExit(main())
