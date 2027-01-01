"""Unit tests for scripts/perf_smoke.py (no external network calls)."""

from __future__ import annotations

import unittest

from scripts.perf_smoke import percentile, summarize_latencies


class PerfSmokeTests(unittest.TestCase):
    def test_percentile_empty_and_single(self) -> None:
        self.assertIsNone(percentile([], 50.0))
        self.assertEqual(percentile([42.1259], 95.0), 42.126)

    def test_percentile_interpolation_and_bounds(self) -> None:
        vals = [10.0, 20.0, 30.0, 40.0, 50.0]
        self.assertEqual(percentile(vals, 50.0), 30.0)
        self.assertEqual(percentile(vals, 0.0), 10.0)
        self.assertEqual(percentile(vals, 100.0), 50.0)
        self.assertEqual(percentile(vals, 95.0), 48.0)
        with self.assertRaises(ValueError):
            percentile(vals, 101.0)

    def test_summarize_latencies_separates_stats(self) -> None:
        empty = summarize_latencies([])
        self.assertEqual(empty["count"], 0)
        self.assertIsNone(empty["p95"])

        summary = summarize_latencies([12.0, 18.0, 30.0, 40.0])
        self.assertEqual(summary["count"], 4)
        self.assertEqual(summary["min"], 12.0)
        self.assertEqual(summary["max"], 40.0)
        self.assertEqual(summary["p50"], 24.0)

    def test_run_batch_computes_throughput_and_success_rate(self) -> None:
        from unittest.mock import patch
        from scripts.perf_smoke import _run_batch

        with patch("scripts.perf_smoke._http_request", return_value=(200, 15.0, {"inference_time_ms": 4.2})):
            res = _run_batch("http://example.invalid/api/v1/predict", iterations=6, concurrency=3)
        self.assertEqual(res["statuses"], {"200": 6})
        self.assertEqual(res["success_rate"], 1.0)
        self.assertGreater(res["requests_per_second"], 0.0)
        self.assertEqual(res["server_inference_ms"]["p50"], 4.2)


if __name__ == "__main__":
    unittest.main()
