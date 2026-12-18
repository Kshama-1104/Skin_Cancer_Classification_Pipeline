"""Comprehensive Phase 3 integration tests: Auth/Scopes, Enhancement, Optimization, Eval, Compare, Jobs, Usage."""

from __future__ import annotations

import base64
import io
from pathlib import Path
import time
import uuid
import zipfile

from fastapi.testclient import TestClient
import numpy as np
from PIL import Image
import pytest
from sqlalchemy import select
import torch
import torch.nn as nn

from api.app.auth.service import AuthService
from api.app.db.models import UsageRecord
from api.app.main import create_app
from api.tests.conftest import (
    build_unit_settings,
    make_image_bytes,
    register_login_and_create_api_key,
    register_mock_model,
)
from api.tests.unit.test_phase3_jobs_eval_compare_security import ClassSensitiveMockNet
from skin_cancer_pipeline.optimization.enhancement import EnhancementParams, enhance_image_array


def _zip_bytes(entries: list[tuple[str, bytes]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries:
            zf.writestr(name, data)
    return buf.getvalue()


def _wait_for_job_terminal(
    client: TestClient,
    *,
    job_id: str,
    headers: dict[str, str],
    timeout_s: float = 150.0,
) -> dict:
    deadline = time.monotonic() + timeout_s
    data: dict = {}
    while time.monotonic() < deadline:
        resp = client.get(f"/api/v1/research/jobs/{job_id}", headers=headers)
        assert resp.status_code == 200, resp.text
        data = resp.json()
        if data["status"] in {"completed", "failed", "cancelled"}:
            return data
        time.sleep(0.25)
    raise AssertionError(f"Job {job_id} did not finish within {timeout_s}s: {data}")


def _create_user_and_tokens(
    app,
    client: TestClient,
    *,
    email: str,
    role: str,
    scopes: list[str] | None = None,
) -> dict:
    with app.state.session_factory() as db:
        AuthService.create_user_with_role(
            db,
            email=email,
            password="StrongPassword123",
            full_name=f"{role.title()} User",
            role=role,
        )
        db.commit()
    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "StrongPassword123"},
    ).json()
    jwt_headers = {"Authorization": f"Bearer {login['access_token']}"}
    key_resp = client.post(
        "/api/v1/api-keys",
        json={
            "name": f"{role}-key",
            "scopes": scopes or ["research:read", "research:write", "research:execute"],
        },
        headers=jwt_headers,
    )
    assert key_resp.status_code == 201, key_resp.text
    key_data = key_resp.json()
    return {
        "user": login["user"],
        "jwt_headers": jwt_headers,
        "api_key_headers": {"Authorization": f"Bearer {key_data['api_key']}"},
        "api_key_id": key_data["id"],
    }


def test_phase3_rbac_scopes_single_and_batch_enhancement_and_parity(tmp_path: Path) -> None:
    db_path = tmp_path / "phase3_enh.db"
    settings = build_unit_settings(
        database_url=f"sqlite:///{db_path}",
        research_storage_dir=tmp_path / "storage",
    )
    app = create_app(custom_settings=settings)
    with TestClient(app) as client:
        dev = register_login_and_create_api_key(client, email="dev_p3@example.org")
        res1 = _create_user_and_tokens(app, client, email="res1@example.org", role="researcher")
        res2 = _create_user_and_tokens(app, client, email="res2@example.org", role="researcher")
        read_only = client.post(
            "/api/v1/api-keys",
            json={"name": "ro-key", "scopes": ["research:read"]},
            headers=res1["jwt_headers"],
        ).json()
        ro_headers = {"Authorization": f"Bearer {read_only['api_key']}"}
        write_only = client.post(
            "/api/v1/api-keys",
            json={"name": "wo-key", "scopes": ["research:write"]},
            headers=res1["jwt_headers"],
        ).json()
        wo_headers = {"Authorization": f"Bearer {write_only['api_key']}"}

        # Unauthenticated & developer role strictly blocked
        assert client.get("/api/v1/research/benchmarks").status_code == 401
        assert client.get("/api/v1/research/benchmarks", headers=dev["jwt_headers"]).status_code == 403
        assert (
            client.post(
                "/api/v1/research/enhancement",
                headers=dev["jwt_headers"],
                files={"image": ("x.png", make_image_bytes("PNG", (32, 32)), "image/png")},
            ).status_code
            == 403
        )

        # Scope checks on researcher API keys
        assert client.get("/api/v1/research/enhancement/presets", headers=ro_headers).status_code == 200
        assert (
            client.post(
                "/api/v1/research/compare",
                headers=ro_headers,
                json={"historical_benchmark_ids": ["track4a_vit_base_best"]},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/research/enhancement",
                headers=wo_headers,
                files={"image": ("x.png", make_image_bytes("PNG", (32, 32)), "image/png")},
            ).status_code
            == 403
        )

        # Single-image enhancement parity vs direct `enhance_image_array`
        rng = np.random.default_rng(11)
        arr = rng.integers(15, 240, size=(36, 36, 3), dtype=np.uint8)
        png_buf = io.BytesIO()
        Image.fromarray(arr, mode="RGB").save(png_buf, format="PNG")
        raw_png = png_buf.getvalue()

        params_payload = (
            '{"clahe_prob":0.75,"clahe_clip":3.0,"clahe_tile_size":16,'
            '"brightness":1.1,"contrast":1.2,"saturation":1.15,"hue":0.05,'
            '"blur_sigma":0.25,"sharpen":1.0,"noise_std":0.015,"unsharp_prob":0.8}'
        )
        resp = client.post(
            "/api/v1/research/enhancement",
            headers={**res1["api_key_headers"], "X-Request-ID": "enh-parity-req-1"},
            files={"image": ("lesion.png", raw_png, "image/png")},
            data={"params_json": params_payload, "seed": "77"},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        decoded = np.asarray(
            Image.open(io.BytesIO(base64.b64decode(body["enhanced_image_base64"]))).convert("RGB"),
            dtype=np.uint8,
        )
        expected = enhance_image_array(
            arr,
            EnhancementParams(
                clahe_prob=0.75,
                clahe_clip=3.0,
                clahe_tile=(16, 16),
                brightness=1.1,
                contrast=1.2,
                saturation=1.15,
                hue=0.05,
                blur_sigma=0.25,
                sharpen=1.0,
                noise_std=0.015,
                unsharp_prob=0.8,
            ),
            seed=77,
        )
        assert np.array_equal(decoded, expected)

        # Invalid image & out-of-bounds parameter rejected
        assert (
            client.post(
                "/api/v1/research/enhancement",
                headers=res1["api_key_headers"],
                files={"image": ("bad.png", b"not-an-image", "image/png")},
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/api/v1/research/enhancement",
                headers=res1["api_key_headers"],
                files={"image": ("ok.png", raw_png, "image/png")},
                data={"brightness": "4.5"},
            ).status_code
            == 422
        )

        # Batch enhancement async job + artifact download + ownership isolation
        batch_zip = _zip_bytes([("img1.png", raw_png), ("sub/img2.png", raw_png)])
        sub = client.post(
            "/api/v1/research/enhancement/batch",
            headers=res1["jwt_headers"],
            files={"archive": ("batch.zip", batch_zip, "application/zip")},
            data={"preset_id": "hybrid_hpo_11d_full", "seed": "42"},
        )
        assert sub.status_code == 202, sub.text
        job_id = sub.json()["job_id"]
        done = _wait_for_job_terminal(client, job_id=job_id, headers=res1["jwt_headers"])
        assert done["status"] == "completed", done

        results = client.get(f"/api/v1/research/jobs/{job_id}/results", headers=res1["jwt_headers"])
        assert results.status_code == 200
        art_zip = next(a for a in results.json()["artifacts"] if a["artifact_type"] == "enhanced_images_zip")

        # Cross-user forbidden from status/results/artifact/cancel
        assert client.get(f"/api/v1/research/jobs/{job_id}", headers=res2["jwt_headers"]).status_code == 403
        assert (
            client.get(
                f"/api/v1/research/jobs/{job_id}/artifacts/{art_zip['id']}",
                headers=res2["jwt_headers"],
            ).status_code
            == 403
        )

        dl = client.get(
            f"/api/v1/research/jobs/{job_id}/artifacts/{art_zip['id']}",
            headers=res1["jwt_headers"],
        )
        assert dl.status_code == 200
        with zipfile.ZipFile(io.BytesIO(dl.content), "r") as zf:
            assert set(zf.namelist()) == {"img1.png", "sub/img2.png"}


def test_phase3_optimization_evaluation_comparison_and_usage_idempotency(tmp_path: Path) -> None:
    db_path = tmp_path / "phase3_full.db"
    settings = build_unit_settings(
        database_url=f"sqlite:///{db_path}",
        research_storage_dir=tmp_path / "storage",
        research_max_pop_size=8,
        research_max_iterations=4,
    )
    app = create_app(custom_settings=settings)
    with TestClient(app) as client:
        register_mock_model(
            app.state.inference_service.registry,
            model_id="binary_mock_eval",
            labels=["benign", "malignant"],
            module=ClassSensitiveMockNet(),
        )
        res = _create_user_and_tokens(app, client, email="opt_eval@example.org", role="researcher")

        # Algorithms metadata & resource-limit enforcement
        algos = client.get("/api/v1/research/optimization/algorithms", headers=res["api_key_headers"])
        assert algos.status_code == 200
        assert len(algos.json()["algorithms"]) == 7

        rng = np.random.default_rng(33)
        img_a = io.BytesIO()
        Image.fromarray(rng.integers(20, 230, (32, 32, 3), dtype=np.uint8), "RGB").save(img_a, "PNG")
        opt_zip = _zip_bytes([("a.png", img_a.getvalue())])

        over_limit = client.post(
            "/api/v1/research/optimization",
            headers=res["api_key_headers"],
            files={"archive": ("opt.zip", opt_zip, "application/zip")},
            data={"algorithm": "pso", "pop_size": "20", "max_iter": "2"},
        )
        assert over_limit.status_code == 422

        opt_sub = client.post(
            "/api/v1/research/optimization",
            headers={**res["api_key_headers"], "X-Request-ID": "opt-submit-1"},
            files={"archive": ("opt.zip", opt_zip, "application/zip")},
            data={
                "algorithm": "hybrid_adaptive",
                "pop_size": "4",
                "max_iter": "2",
                "seed": "42",
                "eval_max_side": "32",
                "include_sensitivity": "true",
                "sensitivity_param": "clahe_clip",
            },
        )
        assert opt_sub.status_code == 202, opt_sub.text
        opt_job_id = opt_sub.json()["job_id"]
        opt_done = _wait_for_job_terminal(client, job_id=opt_job_id, headers=res["api_key_headers"])
        assert opt_done["status"] == "completed", opt_done

        opt_res = client.get(f"/api/v1/research/jobs/{opt_job_id}/results", headers=res["api_key_headers"]).json()
        assert len(opt_res["result_summary"]["convergence_history"]) == 3
        conv_art = next(a for a in opt_res["artifacts"] if a["artifact_type"] == "convergence_svg")
        svg_dl = client.get(
            f"/api/v1/research/jobs/{opt_job_id}/artifacts/{conv_art['id']}",
            headers=res["api_key_headers"],
        )
        assert svg_dl.status_code == 200
        assert "<svg" in svg_dl.text

        # Unknown model evaluation rejected cleanly
        dark = make_image_bytes("PNG", (32, 32), color=(20, 20, 20))
        bright = make_image_bytes("PNG", (32, 32), color=(235, 235, 235))
        eval_zip = _zip_bytes(
            [
                ("benign/b1.png", dark),
                ("benign/b2.png", dark),
                ("malignant/m1.png", bright),
                ("malignant/m2.png", bright),
            ]
        )
        assert (
            client.post(
                "/api/v1/research/evaluate",
                headers=res["api_key_headers"],
                files={"archive": ("eval.zip", eval_zip, "application/zip")},
                data={"model_id": "nonexistent_model", "dataset_id": "unit_ds"},
            ).status_code
            == 404
        )

        # Valid evaluation job
        eval_sub = client.post(
            "/api/v1/research/evaluate",
            headers={**res["api_key_headers"], "X-Request-ID": "eval-submit-1"},
            files={"archive": ("eval.zip", eval_zip, "application/zip")},
            data={
                "model_id": "binary_mock_eval",
                "dataset_id": "d.zip",
                "evaluation_split": "val",
                "split_protocol": "80/20 (2637 train / 660 val)",
                "preprocessing": "224x224 resize_crop ImageNet deterministic val",
            },
        )
        assert eval_sub.status_code == 202, eval_sub.text
        eval_job_id = eval_sub.json()["job_id"]
        eval_done = _wait_for_job_terminal(client, job_id=eval_job_id, headers=res["api_key_headers"])
        assert eval_done["status"] == "completed", eval_done
        eval_summary = client.get(
            f"/api/v1/research/jobs/{eval_job_id}/results",
            headers=res["api_key_headers"],
        ).json()["result_summary"]
        assert eval_summary["accuracy"] == 1.0
        assert eval_summary["sensitivity"] == 1.0
        assert eval_summary["specificity"] == 1.0
        assert eval_summary["roc_auc"] == 1.0

        # Evaluate identical dataset on a second registered model and verify pixel-hash comparability
        register_mock_model(
            app.state.inference_service.registry,
            model_id="binary_mock_eval_2",
            labels=["benign", "malignant"],
            module=ClassSensitiveMockNet(),
        )
        eval_sub2 = client.post(
            "/api/v1/research/evaluate",
            headers={**res["api_key_headers"], "X-Request-ID": "eval-submit-2"},
            files={"archive": ("eval.zip", eval_zip, "application/zip")},
            data={
                "model_id": "binary_mock_eval_2",
                "dataset_id": "d.zip",
                "evaluation_split": "val",
                "split_protocol": "80/20 (2637 train / 660 val)",
                "preprocessing": "224x224 resize_crop ImageNet deterministic val",
            },
        )
        assert eval_sub2.status_code == 202, eval_sub2.text
        eval_done2 = _wait_for_job_terminal(
            client, job_id=eval_sub2.json()["job_id"], headers=res["api_key_headers"]
        )
        assert eval_done2["status"] == "completed", eval_done2
        run_id_2 = client.get(
            f"/api/v1/research/jobs/{eval_sub2.json()['job_id']}/results",
            headers=res["api_key_headers"],
        ).json()["result_summary"]["evaluation_run_id"]

        run_id = eval_summary["evaluation_run_id"]
        cmp_ok = client.post(
            "/api/v1/research/compare",
            headers=res["api_key_headers"],
            json={"evaluation_run_ids": [run_id, run_id_2]},
        )
        assert cmp_ok.status_code == 200, cmp_ok.text
        assert cmp_ok.json()["overall_comparable"] is True

        # Comparing user uploaded run against unhashed historical benchmark & Track 5 must be flagged incompatible
        cmp_mix = client.post(
            "/api/v1/research/compare",
            headers=res["api_key_headers"],
            json={
                "evaluation_run_ids": [run_id],
                "historical_benchmark_ids": ["track4a_mobilenetv3_vit8788", "track5_14class_vit_best"],
            },
        )
        assert cmp_mix.status_code == 200
        assert cmp_mix.json()["overall_comparable"] is False
        assert len(cmp_mix.json()["comparable_groups"]) == 3

        # Polling jobs/results repeatedly must NOT create extra UsageRecord rows
        for _ in range(4):
            assert client.get(f"/api/v1/research/jobs/{eval_job_id}", headers=res["api_key_headers"]).status_code == 200

        with app.state.session_factory() as db:
            records = list(
                db.scalars(
                    select(UsageRecord).where(UsageRecord.user_id == uuid.UUID(res["user"]["id"]))
                )
            )
            endpoints = [r.endpoint for r in records]
            assert all("/jobs/" not in ep for ep in endpoints)
            assert any(r.operation_type == "optimization_submit" and str(r.job_id) == opt_job_id for r in records)
            assert any(r.operation_type == "evaluation_submit" and str(r.job_id) == eval_job_id for r in records)
