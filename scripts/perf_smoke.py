#!/usr/bin/env python3
"""Repeatable performance smoke-test CLI for the Skin Cancer AI API (stdlib only).

Measures /health, /ready, /api/v1/models, optional unauthorized 401 check, and optional
authenticated POST /api/v1/predict (reading SKIN_CANCER_API_KEY from env only — never
printed or logged). Reports p50/p95/p99 server inference_time_ms separately from total
client roundtrip latency.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple


def percentile(values: List[float], pct: float) -> Optional[float]:
    """Compute linear-interpolated percentile (0..100) for a non-empty list."""
    if not values:
        return None
    if not (0.0 <= pct <= 100.0):
        raise ValueError("pct must be in [0, 100]")
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 3)
    rank = (len(ordered) - 1) * (pct / 100.0)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return round(ordered[lo], 3)
    weight = rank - lo
    return round(ordered[lo] * (1.0 - weight) + ordered[hi] * weight, 3)


def summarize_latencies(samples_ms: List[float]) -> Dict[str, Any]:
    """Return count, min, max, p50, p95, and p99 latency summary."""
    if not samples_ms:
        return {"count": 0, "min": None, "max": None, "p50": None, "p95": None, "p99": None}
    return {
        "count": len(samples_ms),
        "min": round(min(samples_ms), 3),
        "max": round(max(samples_ms), 3),
        "p50": percentile(samples_ms, 50.0),
        "p95": percentile(samples_ms, 95.0),
        "p99": percentile(samples_ms, 99.0),
    }


def _http_request(
    url: str,
    *,
    method: str = "GET",
    headers: Optional[Dict[str, str]] = None,
    body: Optional[bytes] = None,
    timeout: float = 30.0,
) -> Tuple[int, float, Optional[Dict[str, Any]]]:
    req = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = resp.status
            raw = resp.read()
    except urllib.error.HTTPError as err:
        status = err.code
        raw = err.read()
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    parsed: Optional[Dict[str, Any]] = None
    try:
        obj = json.loads(raw.decode("utf-8"))
        if isinstance(obj, dict):
            parsed = obj
    except Exception:
        parsed = None
    return status, elapsed_ms, parsed


def _build_multipart_image(image_path: str, model_id: Optional[str] = None) -> Tuple[bytes, str]:
    boundary = "----scapiPerfSmokeBoundary7d9e3f"
    with open(image_path, "rb") as fh:
        data = fh.read()
    parts: List[bytes] = []
    if model_id:
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="model_id"\r\n\r\n'
            f"{model_id}\r\n".encode("utf-8")
        )
    parts.append(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="image"; filename="{os.path.basename(image_path)}"\r\n'
        f"Content-Type: image/png\r\n\r\n".encode("utf-8")
        + data
        + f"\r\n--{boundary}--\r\n".encode("utf-8")
    )
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def _run_batch(
    url: str,
    *,
    iterations: int,
    concurrency: int,
    method: str = "GET",
    headers: Optional[Dict[str, str]] = None,
    body: Optional[bytes] = None,
    timeout: float = 30.0,
) -> Dict[str, Any]:
    statuses: Dict[str, int] = {}
    rtts: List[float] = []
    infer_ms: List[float] = []
    workers = max(1, min(concurrency, iterations))
    t0 = time.perf_counter()

    def _one(_: int) -> Tuple[int, float, Optional[Dict[str, Any]]]:
        return _http_request(url, method=method, headers=headers, body=body, timeout=timeout)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for code, ms, parsed in pool.map(_one, range(iterations)):
            statuses[str(code)] = statuses.get(str(code), 0) + 1
            rtts.append(ms)
            if parsed and isinstance(parsed.get("inference_time_ms"), (int, float)):
                infer_ms.append(float(parsed["inference_time_ms"]))

    wall_s = max(time.perf_counter() - t0, 1e-6)
    ok_count = sum(v for k, v in statuses.items() if k.startswith("2"))
    result: Dict[str, Any] = {
        "statuses": statuses,
        "success_rate": round(ok_count / iterations, 4) if iterations else 0.0,
        "requests_per_second": round(iterations / wall_s, 2),
        "roundtrip_ms": summarize_latencies(rtts),
    }
    if infer_ms:
        result["server_inference_ms"] = summarize_latencies(infer_ms)
    return result


def run_smoke(
    base_url: str,
    *,
    iterations: int = 3,
    concurrency: int = 1,
    image_path: Optional[str] = None,
    model_id: Optional[str] = None,
    api_key: Optional[str] = None,
    timeout: float = 30.0,
) -> Dict[str, Any]:
    """Execute public GET benchmarks and optional unauth/auth predict smoke checks."""
    base = base_url.rstrip("/")
    eff_conc = max(1, concurrency)
    report: Dict[str, Any] = {
        "base_url": base,
        "iterations": iterations,
        "concurrency": eff_conc,
        "endpoints": {},
    }

    for path in ("/health", "/ready", "/api/v1/models"):
        report["endpoints"][path] = _run_batch(
            f"{base}{path}", iterations=iterations, concurrency=eff_conc, timeout=timeout
        )

    if image_path:
        body, ctype = _build_multipart_image(image_path, model_id)
        unauth_code, unauth_ms, _ = _http_request(
            f"{base}/api/v1/predict",
            method="POST",
            headers={"Content-Type": ctype},
            body=body,
            timeout=timeout,
        )
        report["unauthenticated_predict"] = {"status": unauth_code, "roundtrip_ms": round(unauth_ms, 3)}

        if api_key:
            report["endpoints"]["/api/v1/predict"] = _run_batch(
                f"{base}/api/v1/predict",
                iterations=iterations,
                concurrency=eff_conc,
                method="POST",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": ctype},
                body=body,
                timeout=timeout,
            )

    return report


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Repeatable Skin Cancer AI API performance smoke test.")
    parser.add_argument("--base-url", required=True, help="Target API base URL (e.g. http://127.0.0.1:8000).")
    parser.add_argument("--iterations", type=int, default=3, help="Requests per endpoint.")
    parser.add_argument("--concurrency", type=int, default=1, help="Concurrent worker threads per endpoint.")
    parser.add_argument("--image", default=None, help="Optional non-identifiable PNG test fixture.")
    parser.add_argument("--model-id", default=None, help="Optional verified model_id.")
    args = parser.parse_args(argv)
    api_key = os.environ.get("SKIN_CANCER_API_KEY") or None
    result = run_smoke(
        args.base_url,
        iterations=max(1, args.iterations),
        concurrency=max(1, args.concurrency),
        image_path=args.image,
        model_id=args.model_id,
        api_key=api_key,
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
