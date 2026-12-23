"""Regression tests for release 1.2.5 backend/API bugfixes (BUG-01..05, BUG-07..11, bounded readline)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import io
import logging
from pathlib import Path
import subprocess
import sys
import uuid
import zipfile

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError

from api.app.api_keys.service import APIKeyService
from api.app.auth.service import AuthService
from api.app.core.config import Settings
from api.app.core.exceptions import AuthenticationError, ConflictError
from api.app.core.logging import configure_logging
from api.app.db.models import APIKey, RefreshTokenSession, ResearchArtifact, ResearchJob, UsageRecord, User
from api.app.main import create_app
from api.app.research.enhancement_service import ArtifactWriteSpec
from api.app.research.job_manager import ResearchJobManager
from api.app.research.storage import S3StorageBackend
from api.tests.conftest import (
    build_unit_settings,
    make_image_bytes,
    register_login_and_create_api_key,
    register_mock_model,
)


def test_bug01_rotate_key_rejects_revoked_expired_downgraded_and_concurrent_race(tmp_path: Path) -> None:
    app = create_app(
        custom_settings=build_unit_settings(
            database_url=f"sqlite:///{tmp_path / 'bug01.db'}",
            max_active_api_keys_per_user=2,
            api_key_rate_limit_enabled=False,
        )
    )
    with TestClient(app) as client:
        dev = register_login_and_create_api_key(client, email="rot@example.org", key_name="primary")
        key_id = dev["api_key_id"]
        headers = dev["jwt_headers"]

        # 1. Revoked key cannot be rotated (prevents resurrection & quota bypass)
        assert client.delete(f"/api/v1/api-keys/{key_id}", headers=headers).status_code == 200
        rev_rot = client.post(f"/api/v1/api-keys/{key_id}/rotate", headers=headers)
        assert rev_rot.status_code == 409, rev_rot.text
        assert len(client.get("/api/v1/api-keys", headers=headers).json()["keys"]) == 1

        # 2. Expired key cannot be rotated without a new expires_in_days; succeeds when supplied
        exp_create = client.post(
            "/api/v1/api-keys",
            json={"name": "expiring", "expires_in_days": 1},
            headers=headers,
        )
        assert exp_create.status_code == 201
        exp_id = exp_create.json()["id"]
        with app.state.session_factory() as db:
            row = db.get(APIKey, uuid.UUID(exp_id))
            assert row is not None
            row.expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
            db.commit()

        assert client.post(f"/api/v1/api-keys/{exp_id}/rotate", headers=headers).status_code == 409
        renewed = client.post(
            f"/api/v1/api-keys/{exp_id}/rotate",
            json={"expires_in_days": 7},
            headers=headers,
        )
        assert renewed.status_code == 200, renewed.text
        renewed_id = renewed.json()["id"]

        # 3. Concurrent rotations on the same active key mint exactly one replacement
        def _try_rotate(_: int) -> bool:
            with app.state.session_factory() as db:
                u = db.get(User, uuid.UUID(dev["user"]["id"]))
                assert u is not None
                try:
                    APIKeyService.rotate_key(
                        db,
                        key_id=uuid.UUID(renewed_id),
                        user=u,
                        expires_in_days=None,
                        settings=app.state.settings,
                    )
                    db.commit()
                    return True
                except ConflictError:
                    db.rollback()
                    return False

        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = list(pool.map(_try_rotate, range(4)))
        assert outcomes.count(True) == 1
        assert outcomes.count(False) == 3

        # 4. Downgraded role cannot rotate key carrying scopes no longer allowed for role
        with app.state.session_factory() as db:
            res_user = AuthService.create_user_with_role(
                db,
                email="downgraded@example.org",
                password="StrongPassword123",
                full_name="Downgraded",
                role="researcher",
                is_verified=True,
            )
            res_key, _ = APIKeyService.create_key(
                db,
                user=res_user,
                name="res-exec",
                scopes=["predict:write", "research:execute"],
                expires_in_days=None,
                settings=app.state.settings,
            )
            res_user.role = "developer"
            db.commit()
            res_uid = res_user.id
            res_kid = res_key.id

        res_tok = client.post(
            "/api/v1/auth/login",
            json={"email": "downgraded@example.org", "password": "StrongPassword123"},
        ).json()["access_token"]
        downgrade_rot = client.post(
            f"/api/v1/api-keys/{res_kid}/rotate",
            headers={"Authorization": f"Bearer {res_tok}"},
        )
        assert downgrade_rot.status_code == 403, downgrade_rot.text
        with app.state.session_factory() as db:
            persisted = db.get(APIKey, res_kid)
            assert persisted is not None and persisted.is_active is True
            assert db.get(User, res_uid) is not None


def test_bug02_refresh_cas_prevents_concurrent_reuse(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app = create_app(
        custom_settings=build_unit_settings(database_url=f"sqlite:///{tmp_path / 'bug02.db'}")
    )
    with TestClient(app) as client:
        auth = register_login_and_create_api_key(client, email="refresh@example.org")
        refresh_tok = str(auth["refresh_token"])

        # Simulate losing the CAS UPDATE to a concurrent rotation between SELECT and UPDATE
        real_execute = None

        with app.state.session_factory() as db:
            real_execute = db.execute

            class _FakeCasResult:
                rowcount = 0

            call_count = {"n": 0}

            def _stale_cas(stmt, *args, **kwargs):
                sql_str = str(stmt)
                if "UPDATE refresh_token_sessions" in sql_str and "replaced_by_id IS NULL" in sql_str:
                    call_count["n"] += 1
                    return _FakeCasResult()
                return real_execute(stmt, *args, **kwargs)

            monkeypatch.setattr(db, "execute", _stale_cas)
            with pytest.raises(AuthenticationError, match="reuse detected"):
                AuthService.refresh(db, refresh_token=refresh_tok, settings=app.state.settings)
            assert call_count["n"] == 1

        # Family was revoked and only the original session row remains (no orphaned replacement)
        with app.state.session_factory() as db:
            sessions = list(db.scalars(select(RefreshTokenSession)))
            assert len(sessions) == 1
            assert sessions[0].revoked_at is not None


def test_bug03_admin_downloads_other_users_s3_artifact(tmp_path: Path) -> None:
    class _MetaEnforcingFakeS3:
        def __init__(self) -> None:
            self.objects: dict[str, tuple[bytes, dict[str, str], str]] = {}

        def list_objects_v2(self, Bucket: str, Prefix: str = "", MaxKeys: int = 1000) -> dict:
            del Bucket, Prefix, MaxKeys
            return {"KeyCount": 0, "Contents": [], "IsTruncated": False}

        def put_object(self, Bucket: str, Key: str, Body: bytes, ContentType: str, Metadata: dict, **kw) -> None:
            del Bucket, kw
            self.objects[Key] = (Body, dict(Metadata), ContentType)

        def head_object(self, Bucket: str, Key: str) -> dict:
            del Bucket
            body, meta, ctype = self.objects[Key]
            return {"ContentLength": len(body), "Metadata": dict(meta), "ContentType": ctype}

        def get_object(self, Bucket: str, Key: str) -> dict:
            del Bucket
            body, meta, ctype = self.objects[Key]
            return {"Body": io.BytesIO(body), "Metadata": dict(meta), "ContentType": ctype}

    fake_s3 = S3StorageBackend(
        bucket="unit-test-bucket",
        region_name="ap-southeast-2",
        key_prefix="research",
        client=_MetaEnforcingFakeS3(),
    )
    app = create_app(
        custom_settings=build_unit_settings(
            database_url=f"sqlite:///{tmp_path / 'bug03.db'}",
            research_storage_dir=tmp_path / "unused",
            enable_embedded_research_worker=False,
        )
    )
    app.state.research_job_manager.storage = fake_s3

    with TestClient(app) as client:
        with app.state.session_factory() as db:
            owner = AuthService.create_user_with_role(
                db, email="owner_s3@example.org", password="StrongPassword123", full_name="Owner", role="researcher"
            )
            admin = AuthService.create_user_with_role(
                db, email="admin_s3@example.org", password="StrongPassword123", full_name="Admin", role="admin"
            )
            other = AuthService.create_user_with_role(
                db, email="other_s3@example.org", password="StrongPassword123", full_name="Other", role="researcher"
            )
            job = ResearchJob(
                user_id=owner.id,
                request_id="req-s3-admin",
                job_type="enhancement_batch",
                status="completed",
                parameters={},
            )
            db.add(job)
            db.flush()
            rel_key = f"jobs/{job.id}/artifacts/report.json"
            stored = fake_s3.put_bytes(
                rel_key,
                b'{"ok": true}',
                content_type="application/json",
                metadata={"user_id": str(owner.id), "job_id": str(job.id)},
            )
            art = ResearchArtifact(
                job_id=job.id,
                user_id=owner.id,
                artifact_type="enhancement_manifest_json",
                filename="report.json",
                content_type="application/json",
                storage_rel_path=rel_key,
                size_bytes=stored.size_bytes,
                sha256_checksum=stored.sha256,
            )
            db.add(art)
            db.commit()
            jid, aid = job.id, art.id
            del admin, other

        adm_tok = client.post(
            "/api/v1/auth/login", json={"email": "admin_s3@example.org", "password": "StrongPassword123"}
        ).json()["access_token"]
        other_tok = client.post(
            "/api/v1/auth/login", json={"email": "other_s3@example.org", "password": "StrongPassword123"}
        ).json()["access_token"]

        adm_dl = client.get(
            f"/api/v1/research/jobs/{jid}/artifacts/{aid}",
            headers={"Authorization": f"Bearer {adm_tok}"},
        )
        assert adm_dl.status_code == 200, adm_dl.text
        assert adm_dl.content == b'{"ok": true}'
        assert adm_dl.headers["X-Content-SHA256"] == stored.sha256

        other_dl = client.get(
            f"/api/v1/research/jobs/{jid}/artifacts/{aid}",
            headers={"Authorization": f"Bearer {other_tok}"},
        )
        assert other_dl.status_code == 403


def test_bug04_repeated_client_request_id_does_not_suppress_usage_records(tmp_path: Path) -> None:
    app = create_app(
        custom_settings=build_unit_settings(database_url=f"sqlite:///{tmp_path / 'bug04.db'}")
    )
    with TestClient(app) as client:
        register_mock_model(app.state.inference_service.registry, model_id="m_usage")
        u1 = register_login_and_create_api_key(client, email="u1@example.org", key_name="k1")
        u2 = register_login_and_create_api_key(client, email="u2@example.org", key_name="k2")
        png = make_image_bytes("PNG", (32, 32))

        for headers in (u1["api_key_headers"], u1["api_key_headers"], u2["api_key_headers"]):
            resp = client.post(
                "/api/v1/predict",
                headers={**headers, "X-Request-ID": "fixed-client-id-123"},
                files={"image": ("a.png", png, "image/png")},
            )
            assert resp.status_code == 200, resp.text
            assert resp.headers["X-Request-ID"] == "fixed-client-id-123"

        with app.state.session_factory() as db:
            rows = list(db.scalars(select(UsageRecord)))
            assert len(rows) == 3
            assert len({r.request_id for r in rows}) == 3
            assert all(r.request_id != "fixed-client-id-123" for r in rows)


def test_bug05_plaintext_formatter_redacts_exception_traceback() -> None:
    logger = configure_logging(level="ERROR", json_format=False)
    stream = io.StringIO()
    orig_handler = logger.handlers[0]
    orig_stream = orig_handler.stream
    orig_handler.setStream(stream)
    try:
        try:
            try:
                raise ValueError(
                    "connect postgresql+psycopg://admin:SuperSecretDbPw!@rds:5432/app failed"
                )
            except ValueError as root:
                raise RuntimeError(
                    "caller token sk_live_abcdef123456_secretvalue leaked"
                ) from root
        except RuntimeError:
            logging.getLogger("skin_cancer_api.bug05_test").exception("Unhandled failure")
    finally:
        orig_handler.setStream(orig_stream)

    output = stream.getvalue()
    assert "SuperSecretDbPw!" not in output
    assert "sk_live_abcdef123456_secretvalue" not in output
    assert "[REDACTED]" in output
    assert "[REDACTED_API_KEY]" in output


def test_bug07_and_bug08_storage_preserved_on_commit_failures(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "bug0708.db"
    settings = build_unit_settings(
        database_url=f"sqlite:///{db_path}",
        research_storage_dir=tmp_path / "storage",
        enable_embedded_research_worker=False,
    )
    app = create_app(custom_settings=settings)
    with TestClient(app) as client:
        del client
        mgr: ResearchJobManager = app.state.research_job_manager
        with app.state.session_factory() as db:
            owner = AuthService.create_user_with_role(
                db, email="st@example.org", password="StrongPassword123", full_name="ST", role="researcher"
            )
            db.commit()
            owner_id = owner.id

        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w") as zf:
            zf.writestr("img.png", make_image_bytes("PNG", (32, 32)))

        # BUG-07: exhausted OperationalError retries in _commit_completed_job returns False
        with app.state.session_factory() as db:
            owner = db.get(User, owner_id)
            assert owner is not None
            job = mgr.submit_job(
                user=owner,
                api_key_id=None,
                request_id="req-bug07",
                job_type="enhancement_batch",
                parameters={"preset_id": None, "seed": 1, "parameters": {}},
                staged_input_bytes=zbuf.getvalue(),
            )
            jid = job.id
            input_key = f"{job.workspace_rel_dir}/inputs/input.zip"

        with app.state.session_factory() as db:
            jrow = db.get(ResearchJob, jid)
            assert jrow is not None
            jrow.status = "running"
            jrow.worker_id = mgr.worker_id
            db.commit()

        def _always_fail_store(*args, **kwargs):
            del args, kwargs
            raise OperationalError("INSERT", {}, Exception("rds down"))

        monkeypatch.setattr(mgr, "_store_artifacts", _always_fail_store)
        monkeypatch.setattr("api.app.research.job_manager.time.sleep", lambda _: None)
        committed = mgr._commit_completed_job(
            job_id=jid,
            result_summary={"ok": True},
            artifacts=[ArtifactWriteSpec("enhancement_manifest_json", "m.json", "application/json", b"{}")],
            eval_payload_dict=None,
            duration_ms=1.0,
        )
        assert committed is False
        assert mgr.storage.exists(input_key) is True

        # BUG-08: commit failure inside request_cancel (queued) leaves staged input intact
        with app.state.session_factory() as db:
            owner = db.get(User, owner_id)
            assert owner is not None
            qjob = mgr.submit_job(
                user=owner,
                api_key_id=None,
                request_id="req-bug08",
                job_type="enhancement_batch",
                parameters={"preset_id": None, "seed": 1, "parameters": {}},
                staged_input_bytes=zbuf.getvalue(),
            )
            q_input_key = f"{qjob.workspace_rel_dir}/inputs/input.zip"
            q_id = qjob.id

        with app.state.session_factory() as db:
            owner = db.get(User, owner_id)
            assert owner is not None

            def _boom_commit():
                raise OperationalError("COMMIT", {}, Exception("db blip"))

            monkeypatch.setattr(db, "commit", _boom_commit)
            with pytest.raises(OperationalError):
                mgr.request_cancel(db, job_id=q_id, user=owner)
        assert mgr.storage.exists(q_input_key) is True


def test_bug09_bug10_bug11_registration_race_http_headers_and_worker_role(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = create_app(
        custom_settings=build_unit_settings(database_url=f"sqlite:///{tmp_path / 'bug91011.db'}")
    )
    with TestClient(app) as client:
        # BUG-10: Allow header preserved on 405 Method Not Allowed
        m405 = client.delete("/health")
        assert m405.status_code == 405
        assert "allow" in {k.lower() for k in m405.headers.keys()}

        # BUG-09: IntegrityError during register_user flush maps cleanly to 409 conflict
        from sqlalchemy.orm import Session as _Session

        real_flush = _Session.flush

        def _dup_email_flush(self, objects=None):
            if any(isinstance(o, User) and o.email == "race@example.org" for o in self.new):
                raise IntegrityError("INSERT INTO users", {}, Exception("duplicate key"))
            return real_flush(self, objects=objects)

        monkeypatch.setattr(_Session, "flush", _dup_email_flush)
        race_resp = client.post(
            "/api/v1/auth/register",
            json={"email": "race@example.org", "password": "StrongPassword123", "full_name": "Race"},
        )
        assert race_resp.status_code == 409
        assert race_resp.json()["error_code"] == "conflict"

    # BUG-11: validate_runtime_security(role="worker") rejects RESEARCH_ROLE_MODE=api
    ca_file = tmp_path / "ca.pem"
    ca_file.write_text("-----BEGIN CERTIFICATE-----\nTEST\n-----END CERTIFICATE-----\n", encoding="utf-8")
    bad_worker = Settings(
        app_env="staging",
        database_url="postgresql+psycopg://u:p@rds.internal:5432/app",
        db_ssl_mode="verify-full",
        db_ssl_root_cert=str(ca_file),
        jwt_secret_key="staging-jwt-secret-key-at-least-32-characters",
        api_key_pepper="staging-api-key-pepper-at-least-32-characters",
        research_role_mode="api",
        enable_embedded_research_worker=False,
        enable_repo_verified_model=False,
    )
    with pytest.raises(RuntimeError, match="RESEARCH_ROLE_MODE=api"):
        bad_worker.validate_runtime_security(role="worker")


def test_bounded_readline_handles_long_stdout_and_stderr_lines(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "readline.db"
    settings = build_unit_settings(
        database_url=f"sqlite:///{db_path}",
        research_storage_dir=tmp_path / "storage",
        research_worker_execution_mode="process",
        research_job_timeout_seconds=30.0,
        enable_embedded_research_worker=False,
    )
    app = create_app(custom_settings=settings)
    with TestClient(app) as client:
        del client
        mgr: ResearchJobManager = app.state.research_job_manager
        with app.state.session_factory() as db:
            owner = AuthService.create_user_with_role(
                db, email="rl_line@example.org", password="StrongPassword123", full_name="RL", role="researcher"
            )
            db.commit()
            owner_id = owner.id

        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w") as zf:
            zf.writestr("img.png", make_image_bytes("PNG", (32, 32)))
        with app.state.session_factory() as db:
            owner = db.get(User, owner_id)
            assert owner is not None
            job = mgr.submit_job(
                user=owner,
                api_key_id=None,
                request_id="req-readline",
                job_type="enhancement_batch",
                parameters={"preset_id": None, "seed": 1, "parameters": {}},
                staged_input_bytes=zbuf.getvalue(),
            )
            jid = job.id

        orig_popen = subprocess.Popen

        def _long_line_popen(cmd, **kwargs):
            del cmd
            return orig_popen(
                [
                    sys.executable,
                    "-c",
                    (
                        "import json, sys; "
                        "sys.stdout.write('A' * 12000 + '\\n'); "
                        "sys.stdout.write(json.dumps({'type': 'progress', 'pct': 55.0, 'stage': 'after_overflow'}) + '\\n'); "
                        "sys.stdout.flush(); "
                        "sys.stderr.write('B' * 12000 + '\\n'); "
                        "sys.stderr.flush(); "
                        "sys.exit(2)"
                    ),
                ],
                **kwargs,
            )

        monkeypatch.setattr("api.app.research.job_manager.subprocess.Popen", _long_line_popen)
        mgr.claim_and_run_once_for_tests()
        with app.state.session_factory() as db:
            done = db.get(ResearchJob, jid)
            assert done is not None
            assert done.status == "failed"
            assert done.progress_percent == 55.0
