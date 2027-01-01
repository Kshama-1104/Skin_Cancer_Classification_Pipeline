"""Phase 4 unit tests covering storage abstraction, API/worker split, PostgreSQL TLS, secrets, and model bootstrap."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import logging
from pathlib import Path
import threading
import uuid
import zipfile

from fastapi.testclient import TestClient
import pytest
import torch

from api.app.core.config import Settings
from api.app.core.logging import SensitiveDataFilter, configure_logging
from api.app.core.secrets import apply_secrets_manager_overrides
from api.app.db.base import Base
from api.app.db.models import ResearchJob, User
from api.app.db.session import create_db_engine, create_session_factory, resolve_postgres_connect_args
from api.app.main import create_app
from api.app.research.job_manager import ResearchJobManager
from api.app.research.storage import (
    LocalStorageBackend,
    S3StorageBackend,
    StorageIntegrityError,
    sanitize_storage_key,
    validate_job_storage_key,
)
from api.app.research.worker_daemon import check_worker_health
from api.app.services.image_service import ImageValidationService
from api.app.services.model_bootstrap import ensure_model_checkpoint_available
from api.app.services.model_registry import ModelRegistry
from api.tests.conftest import REPO_ROOT, build_unit_settings, make_image_bytes


class _InMemoryFakeS3Client:
    """Deterministic boto3-compatible S3 stub supporting put/get/head/delete/multipart."""

    def __init__(self) -> None:
        self.objects: dict[str, dict] = {}
        self.uploads: dict[str, dict] = {}
        self.aborted_uploads: list[str] = []
        self.head_bucket_calls: int = 0
        self.list_objects_v2_calls: list[dict] = []
        self._counter = 0

    def head_bucket(self, Bucket: str) -> dict:
        self.head_bucket_calls += 1
        return {"Bucket": Bucket}

    def list_objects_v2(self, Bucket: str, Prefix: str = "", MaxKeys: int = 1000) -> dict:
        self.list_objects_v2_calls.append({"Bucket": Bucket, "Prefix": Prefix, "MaxKeys": MaxKeys})
        matched = [{"Key": k} for k in list(self.objects.keys()) if k.startswith(Prefix)][:MaxKeys]
        return {
            "Name": Bucket,
            "Prefix": Prefix,
            "MaxKeys": MaxKeys,
            "KeyCount": len(matched),
            "IsTruncated": False,
            **({"Contents": matched} if matched else {}),
        }

    def put_object(self, Bucket: str, Key: str, Body: bytes, ContentType: str = "application/octet-stream", Metadata: dict | None = None, **kwargs) -> dict:
        self.objects[Key] = {
            "Body": Body,
            "ContentType": ContentType,
            "Metadata": dict(Metadata or {}),
            "SSE": kwargs.get("ServerSideEncryption"),
        }
        return {"ETag": '"etag-single"'}

    def create_multipart_upload(self, Bucket: str, Key: str, ContentType: str = "application/octet-stream", Metadata: dict | None = None, **kwargs) -> dict:
        self._counter += 1
        uid = f"mpu-{self._counter}"
        self.uploads[uid] = {
            "Key": Key,
            "ContentType": ContentType,
            "Metadata": dict(Metadata or {}),
            "Parts": {},
            "Initiated": datetime.now(timezone.utc),
        }
        return {"UploadId": uid}

    def upload_part(self, Bucket: str, Key: str, PartNumber: int, UploadId: str, Body: bytes) -> dict:
        self.uploads[UploadId]["Parts"][PartNumber] = Body
        return {"ETag": f'"etag-{PartNumber}"'}

    def complete_multipart_upload(self, Bucket: str, Key: str, UploadId: str, MultipartUpload: dict) -> dict:
        up = self.uploads.pop(UploadId)
        ordered = b"".join(up["Parts"][p["PartNumber"]] for p in MultipartUpload["Parts"])
        self.objects[Key] = {
            "Body": ordered,
            "ContentType": up["ContentType"],
            "Metadata": up["Metadata"],
        }
        return {"ETag": '"etag-mpu"'}

    def abort_multipart_upload(self, Bucket: str, Key: str, UploadId: str) -> dict:
        self.aborted_uploads.append(UploadId)
        self.uploads.pop(UploadId, None)
        return {}

    def list_multipart_uploads(self, Bucket: str, Prefix: str = "") -> dict:
        return {
            "Uploads": [
                {"Key": up["Key"], "UploadId": uid, "Initiated": up["Initiated"]}
                for uid, up in self.uploads.items()
                if up["Key"].startswith(Prefix)
            ]
        }

    def head_object(self, Bucket: str, Key: str) -> dict:
        from botocore.exceptions import ClientError

        obj = self.objects.get(Key)
        if obj is None:
            raise ClientError({"Error": {"Code": "404", "Message": "Not Found"}}, "HeadObject")
        return {
            "ContentLength": len(obj["Body"]),
            "ContentType": obj["ContentType"],
            "Metadata": dict(obj["Metadata"]),
        }

    def get_object(self, Bucket: str, Key: str) -> dict:
        from botocore.exceptions import ClientError

        obj = self.objects.get(Key)
        if obj is None:
            raise ClientError({"Error": {"Code": "NoSuchKey", "Message": "No such key"}}, "GetObject")
        return {
            "Body": io.BytesIO(obj["Body"]),
            "ContentType": obj["ContentType"],
            "Metadata": dict(obj["Metadata"]),
        }

    def delete_object(self, Bucket: str, Key: str) -> dict:
        self.objects.pop(Key, None)
        return {}

    def delete_objects(self, Bucket: str, Delete: dict) -> dict:
        for item in Delete.get("Objects", []):
            self.objects.pop(item["Key"], None)
        return {}

    def copy_object(
        self,
        Bucket: str,
        Key: str,
        CopySource: dict,
        ContentType: str = "application/octet-stream",
        Metadata: dict | None = None,
        MetadataDirective: str = "COPY",
        **kwargs,
    ) -> dict:
        from botocore.exceptions import ClientError

        del Bucket, kwargs
        src = self.objects.get(CopySource["Key"])
        if src is None:
            raise ClientError({"Error": {"Code": "NoSuchKey", "Message": "Source missing"}}, "CopyObject")
        new_meta = dict(Metadata or {}) if MetadataDirective == "REPLACE" else dict(src["Metadata"])
        self.objects[Key] = {
            "Body": src["Body"],
            "ContentType": ContentType if MetadataDirective == "REPLACE" else src["ContentType"],
            "Metadata": new_meta,
            "SSE": src.get("SSE"),
        }
        return {"CopyObjectResult": {"ETag": '"etag-copied"'}}

    def get_paginator(self, name: str):
        client = self

        class _Paginator:
            def paginate(self, Bucket: str, Prefix: str = ""):
                yield {
                    "Contents": [{"Key": k} for k in list(client.objects.keys()) if k.startswith(Prefix)]
                }

        return _Paginator()


def test_local_storage_atomic_checksum_and_key_guards(tmp_path: Path) -> None:
    backend = LocalStorageBackend(tmp_path / "storage")
    jid = uuid.uuid4()
    key = f"jobs/{jid}/artifacts/report.json"
    validate_job_storage_key(key, job_id=jid, allowed_area="artifacts")

    payload = b'{"accuracy": 0.9}'
    meta = backend.put_bytes(key, payload, content_type="application/json")
    assert meta.sha256 == hashlib.sha256(payload).hexdigest()
    assert backend.read_bytes(key, expected_sha256=meta.sha256, expected_job_id=jid) == payload
    assert b"".join(backend.stream_chunks(key, chunk_size=4, expected_sha256=meta.sha256)) == payload

    with pytest.raises(StorageIntegrityError):
        backend.read_bytes(key, expected_sha256="0" * 64)
    with pytest.raises(StorageIntegrityError):
        validate_job_storage_key(f"jobs/{uuid.uuid4()}/artifacts/x.json", job_id=jid)
    for bad_key in ("../escape.txt", "/abs/path.txt", "jobs\\win.txt", "a\x00b"):
        with pytest.raises(ValueError):
            sanitize_storage_key(bad_key)


def test_s3_storage_streaming_multipart_abort_and_ownership(tmp_path: Path) -> None:
    fake = _InMemoryFakeS3Client()
    s3 = S3StorageBackend(
        bucket="test-bucket",
        key_prefix="research",
        sse_algorithm="aws:kms",
        kms_key_id="arn:aws:kms:ap-south-1:111122223333:key/test",
        multipart_threshold_bytes=16,
        multipart_chunk_bytes=10,
        client=fake,
    )
    assert s3._prefix_key("jobs") == "research/jobs/"
    assert s3._prefix_key("jobs/") == "research/jobs/"
    s3.ensure_ready()
    assert fake.head_bucket_calls == 0
    assert fake.list_objects_v2_calls == [{"Bucket": "test-bucket", "Prefix": "research/jobs/", "MaxKeys": 1}]

    uid = uuid.uuid4()
    jid = uuid.uuid4()

    # Small single-part object preserves SHA-256 in head metadata
    small_key = f"jobs/{jid}/artifacts/small.bin"
    small_data = b"small-payload"
    small_stored = s3.put_bytes(
        small_key,
        small_data,
        content_type="text/plain",
        metadata={"user_id": str(uid), "job_id": str(jid)},
    )
    small_head = s3.head(small_key)
    assert small_head is not None and small_head.sha256 == small_stored.sha256
    assert small_head.metadata.get("sha256") == small_stored.sha256

    # Multipart object (> threshold) preserves consistent SHA-256 in head metadata without full buffering
    key = f"jobs/{jid}/artifacts/large.bin"
    big_data = b"A" * 35
    stored = s3.put_bytes(
        key,
        big_data,
        content_type="application/octet-stream",
        metadata={"user_id": str(uid), "job_id": str(jid)},
    )
    assert stored.size_bytes == 35
    mp_head = s3.head(key)
    assert mp_head is not None and mp_head.sha256 == stored.sha256
    assert mp_head.metadata.get("sha256") == stored.sha256

    dl_dest = tmp_path / "dl.bin"
    s3.download_to_file(
        key,
        dl_dest,
        expected_sha256=stored.sha256,
        expected_user_id=uid,
        expected_job_id=jid,
    )
    assert dl_dest.read_bytes() == big_data

    # Wrong owner or wrong job rejected
    with pytest.raises(StorageIntegrityError):
        s3.download_to_file(key, tmp_path / "other.bin", expected_user_id=uuid.uuid4(), expected_job_id=jid)
    with pytest.raises(StorageIntegrityError):
        s3.download_to_file(key, tmp_path / "other_job.bin", expected_user_id=uid, expected_job_id=uuid.uuid4())

    # Missing user_id / job_id ownership metadata MUST fail closed when expected_user_id/expected_job_id is supplied
    untagged_key = f"jobs/{jid}/artifacts/untagged.bin"
    untagged_stored = s3.put_bytes(untagged_key, b"no-owner-tags", content_type="application/octet-stream")
    with pytest.raises(StorageIntegrityError):
        s3.download_to_file(untagged_key, tmp_path / "untagged.bin", expected_user_id=uid, expected_job_id=jid)
    with pytest.raises(StorageIntegrityError):
        s3.read_bytes(untagged_key, expected_user_id=uid, expected_job_id=jid)
    with pytest.raises(StorageIntegrityError):
        list(s3.stream_chunks(untagged_key, expected_user_id=uid, expected_job_id=jid))
    # Explicit system/non-user-scoped read still allowed when expected_user_id/expected_job_id are omitted
    assert s3.read_bytes(untagged_key, expected_sha256=untagged_stored.sha256) == b"no-owner-tags"

    # Checksum mismatch aborts multipart upload without publishing key
    with pytest.raises(StorageIntegrityError):
        s3.put_bytes(f"jobs/{jid}/artifacts/bad.bin", b"B" * 35, expected_sha256="f" * 64)
    assert len(fake.aborted_uploads) == 1
    assert not s3.exists(f"jobs/{jid}/artifacts/bad.bin")

    # Stale multipart upload sweep cleans orphaned uploads
    stale = fake.create_multipart_upload(Bucket="test-bucket", Key="research/jobs/old/input.zip")
    fake.uploads[stale["UploadId"]]["Initiated"] = datetime.now(timezone.utc) - timedelta(hours=30)
    assert s3.cleanup_stale_multipart_uploads(older_than_seconds=3600) == 1


def test_api_role_disables_embedded_worker_and_enforces_prod_guard(tmp_path: Path) -> None:
    ca_file = tmp_path / "ca.pem"
    ca_file.write_text("-----BEGIN CERTIFICATE-----\nTEST\n-----END CERTIFICATE-----\n", encoding="utf-8")

    # Staging/production must fail closed if API tries to enable embedded worker
    with pytest.raises(RuntimeError, match="RESEARCH_ROLE_MODE=api"):
        Settings(
            app_env="production",
            database_url="postgresql+psycopg://u:p@db.internal:5432/app?sslmode=verify-full",
            db_ssl_root_cert=str(ca_file),
            jwt_secret_key="prod-jwt-secret-key-at-least-32-characters-long",
            api_key_pepper="prod-api-key-pepper-at-least-32-characters-long",
            research_role_mode="all",
        ).validate_runtime_security(role="api")

    api_settings = build_unit_settings(
        research_role_mode="api",
        enable_embedded_research_worker=False,
        research_storage_dir=tmp_path / "api_store",
    )
    app = create_app(custom_settings=api_settings)
    with TestClient(app) as client:
        mgr: ResearchJobManager = app.state.research_job_manager
        assert mgr._dispatcher_thread is None
        assert mgr._executor is None
        assert client.get("/health").status_code == 200


def test_supervisor_never_releases_lease_when_child_refuses_to_terminate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "lease_guard.db"
    settings = build_unit_settings(
        database_url=f"sqlite:///{db_file}",
        research_storage_dir=tmp_path / "store",
        research_job_timeout_seconds=0.2,
        research_timeout_grace_seconds=0.1,
    )
    engine = create_db_engine(settings)
    Base.metadata.create_all(bind=engine)
    sf = create_session_factory(engine)
    mgr = ResearchJobManager(
        settings=settings,
        session_factory=sf,
        image_service=ImageValidationService(settings),
        model_registry=ModelRegistry(settings),
    )

    with sf() as db:
        user = User(
            email="leaseguard@example.org",
            password_hash="hash",
            full_name="Lease Guard",
            role="researcher",
            is_active=True,
            is_verified=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as zf:
        zf.writestr("sample.png", make_image_bytes("PNG", (32, 32)))
    job = mgr.submit_job(
        user=user,
        api_key_id=None,
        request_id="req-lease-guard",
        job_type="optimization",
        parameters={"algorithm": "pso", "pop_size": 4, "max_iter": 1, "seed": 42},
        staged_input_bytes=zbuf.getvalue(),
    )

    class _ImmortalProc:
        pid = 999999
        returncode = None
        stdout = None
        stderr = None

        def poll(self):
            return None

        def terminate(self):
            pass

        def kill(self):
            pass

        def wait(self, timeout=None):
            return None

    monkeypatch.setattr("api.app.research.job_manager.subprocess.Popen", lambda *a, **kw: _ImmortalProc())
    monkeypatch.setattr("api.app.research.job_manager._terminate_process_tree", lambda proc, grace: False)

    claimed = mgr._claim_next_job()
    assert claimed == job.id
    mgr._supervise_process_job(job.id, threading.Event())

    with sf() as db:
        row = db.get(ResearchJob, job.id)
        assert row is not None
        assert row.status == "running"
        assert row.worker_id == mgr.worker_id
        assert row.lease_expires_at is not None

    engine.dispose()


def test_postgres_tls_validation_enforced_in_staging_and_production(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DB_SSL_MODE", raising=False)
    monkeypatch.delenv("PGSSLMODE", raising=False)
    monkeypatch.delenv("DB_SSL_ROOT_CERT", raising=False)
    monkeypatch.delenv("PGSSLROOTCERT", raising=False)
    ca_file = tmp_path / "rds-ca.pem"
    ca_file.write_text("-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n", encoding="utf-8")
    bad_ca = tmp_path / "not-pem.txt"
    bad_ca.write_text("not a cert", encoding="utf-8")

    base_kwargs = {
        "app_env": "production",
        "research_role_mode": "worker",
        "jwt_secret_key": "prod-jwt-secret-key-at-least-32-characters-long",
        "api_key_pepper": "prod-api-key-pepper-at-least-32-characters-long",
    }

    # Missing sslmode rejected
    with pytest.raises(RuntimeError, match="verify-full"):
        Settings(database_url="postgresql+psycopg://u:p@db.internal:5432/app", db_ssl_root_cert=str(ca_file), **base_kwargs).validate_runtime_security()

    # Weak sslmode=require rejected
    with pytest.raises(RuntimeError, match="verify-full"):
        Settings(database_url="postgresql+psycopg://u:p@db.internal:5432/app?sslmode=require", db_ssl_root_cert=str(ca_file), **base_kwargs).validate_runtime_security()

    # Missing or invalid CA rejected
    with pytest.raises(RuntimeError, match="DB_SSL_ROOT_CERT"):
        Settings(database_url="postgresql+psycopg://u:p@db.internal:5432/app?sslmode=verify-full", **base_kwargs).validate_runtime_security()
    with pytest.raises(RuntimeError, match="invalid PEM"):
        Settings(database_url="postgresql+psycopg://u:p@db.internal:5432/app?sslmode=verify-full", db_ssl_root_cert=str(bad_ca), **base_kwargs).validate_runtime_security()

    # Valid verify-full + valid PEM CA passes and propagates connect_args
    good = Settings(
        database_url="postgresql+psycopg://u:p@db.internal:5432/app",
        db_ssl_mode="verify-full",
        db_ssl_root_cert=str(ca_file),
        **base_kwargs,
    )
    good.validate_runtime_security()
    assert resolve_postgres_connect_args(good) == {"sslmode": "verify-full", "sslrootcert": str(ca_file)}


def test_secrets_manager_override_log_redaction_and_model_bootstrap(tmp_path: Path) -> None:
    class _FakeSM:
        def get_secret_value(self, SecretId: str) -> dict:
            assert SecretId == "skin-cancer/prod"
            return {
                "SecretString": json.dumps(
                    {
                        "DATABASE_URL": "postgresql+psycopg://u:SuperSecretDbPass!@db:5432/app?sslmode=verify-full",
                        "JWT_SECRET_KEY": "fetched-jwt-secret-key-at-least-32-chars",
                        "IGNORED_UNSAFE": "nope",
                    }
                )
            }

    env = {"AWS_SECRETS_MANAGER_SECRET_ID": "skin-cancer/prod", "JWT_SECRET_KEY": ""}
    count = apply_secrets_manager_overrides(env, client=_FakeSM())
    assert count == 2
    assert "SuperSecretDbPass!" in env["DATABASE_URL"]
    assert "IGNORED_UNSAFE" not in env

    # Log filter scrubs credentials cleanly
    logger = configure_logging(level="INFO", json_format=True)
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.addFilter(SensitiveDataFilter())
    logger.addHandler(handler)
    try:
        logger.warning(
            "Auth failure db=postgresql+psycopg://u:SuperSecretDbPass!@db:5432/app key=sk_live_abcdefgh12345 Authorization=Bearer tok12345"
        )
        logged = stream.getvalue()
        assert "SuperSecretDbPass!" not in logged
        assert "sk_live_abcdefgh12345" not in logged
        assert "tok12345" not in logged
    finally:
        logger.removeHandler(handler)

    # Model checkpoint S3 bootstrap verifies SHA-256 atomically
    fake_s3 = _InMemoryFakeS3Client()
    model_bytes = b"torchscript-binary-payload"
    good_sha = hashlib.sha256(model_bytes).hexdigest()
    fake_s3.put_object(Bucket="models-bkt", Key="models/v1.pt", Body=model_bytes)

    s = build_unit_settings(
        storage_backend="s3",
        s3_bucket_name="models-bkt",
        model_s3_key="models/v1.pt",
        model_path=str(tmp_path / "cache" / "v1.pt"),
        model_sha256=good_sha,
    )
    booted = ensure_model_checkpoint_available(s, s3_client=fake_s3)
    assert booted is not None and booted.read_bytes() == model_bytes

    bad_s = build_unit_settings(
        storage_backend="s3",
        s3_bucket_name="models-bkt",
        model_s3_key="models/v1.pt",
        model_path=str(tmp_path / "cache" / "bad.pt"),
        model_sha256="0" * 64,
    )
    with pytest.raises(ValueError, match="failed SHA-256 verification"):
        ensure_model_checkpoint_available(bad_s, s3_client=fake_s3)
    assert not (tmp_path / "cache" / "bad.pt").exists()

    # Healthcheck marker validation
    hp = tmp_path / "worker_health.json"
    hp.write_text(json.dumps({"running": True, "timestamp": datetime.now(timezone.utc).isoformat()}), encoding="utf-8")
    ws = build_unit_settings(database_url=f"sqlite:///{tmp_path / 'hc.db'}", research_worker_health_file=hp)
    eng = create_db_engine(ws)
    Base.metadata.create_all(bind=eng)
    eng.dispose()
    assert check_worker_health(ws) == 0
    hp.write_text(json.dumps({"running": True, "timestamp": (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()}), encoding="utf-8")
    assert check_worker_health(ws) == 1


def test_trusted_proxy_ip_extraction_and_rate_limit_spoof_protection() -> None:
    from pydantic import ValidationError
    from starlette.requests import Request

    from api.app.auth.rate_limit import extract_client_ip

    def _make_req(client_host: str | None, xff: str | None = None) -> Request:
        headers = []
        if xff is not None:
            headers.append((b"x-forwarded-for", xff.encode("latin-1")))
        scope = {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/auth/login",
            "headers": headers,
            "client": (client_host, 12345) if client_host is not None else None,
        }
        return Request(scope)

    # 1. Local dev / no trusted proxy: X-Forwarded-For is ignored completely
    no_proxy_cfg = build_unit_settings(trusted_proxy_cidrs="")
    assert extract_client_ip(_make_req("198.51.100.10", "1.2.3.4"), settings=no_proxy_cfg) == "198.51.100.10"
    assert extract_client_ip(_make_req("127.0.0.1", "8.8.8.8"), settings=no_proxy_cfg) == "127.0.0.1"
    assert extract_client_ip(_make_req(None, "8.8.8.8"), settings=no_proxy_cfg) == "unknown"

    # 2. Direct client NOT inside TRUSTED_PROXY_CIDRS cannot spoof X-Forwarded-For
    alb_cfg = build_unit_settings(trusted_proxy_cidrs="10.20.0.0/16")
    assert extract_client_ip(_make_req("198.51.100.10", "1.2.3.4"), settings=alb_cfg) == "198.51.100.10"

    # 3. Direct peer IS inside TRUSTED_PROXY_CIDRS (ALB ENI): takes right-most non-trusted hop
    assert (
        extract_client_ip(_make_req("10.20.1.5", "1.2.3.4, 203.0.113.99"), settings=alb_cfg)
        == "203.0.113.99"
    )
    assert extract_client_ip(_make_req("10.20.1.5", None), settings=alb_cfg) == "10.20.1.5"
    assert extract_client_ip(_make_req("10.20.1.5", "   "), settings=alb_cfg) == "10.20.1.5"
    assert extract_client_ip(_make_req("10.20.1.5", "garbage, 203.0.113.5"), settings=alb_cfg) == "203.0.113.5"
    assert extract_client_ip(_make_req("10.20.1.5", "203.0.113.5, garbage"), settings=alb_cfg) == "10.20.1.5"

    # 4. Multiple forwarded hops through two trusted proxies
    multi_cfg = build_unit_settings(trusted_proxy_cidrs="10.20.0.0/16, 172.16.0.0/12")
    assert (
        extract_client_ip(_make_req("10.20.2.8", "9.9.9.9, 203.0.113.50, 172.16.4.8"), settings=multi_cfg)
        == "203.0.113.50"
    )

    # 5. Malformed CIDR fails validation cleanly
    with pytest.raises(ValidationError):
        build_unit_settings(trusted_proxy_cidrs="not-a-valid-cidr")

    # 6. End-to-end auth rate limit cannot be bypassed by rotating X-Forwarded-For without trusted proxy
    app = create_app(
        custom_settings=build_unit_settings(
            auth_rate_limit_enabled=True,
            auth_rate_limit_requests=2,
            auth_rate_limit_window_seconds=60,
            trusted_proxy_cidrs="",
        )
    )
    with TestClient(app) as client:
        for idx in range(2):
            r = client.post(
                "/api/v1/auth/login",
                json={"email": "nobody@example.org", "password": "WrongPassword123"},
                headers={"X-Forwarded-For": f"10.0.0.{idx + 1}"},
            )
            assert r.status_code == 401
        blocked = client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.org", "password": "WrongPassword123"},
            headers={"X-Forwarded-For": "199.199.199.199"},
        )
        assert blocked.status_code == 429
        assert blocked.json()["error_code"] == "rate_limit_exceeded"


def test_production_requires_explicit_jwt_and_pepper_secrets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ca_file = tmp_path / "rds-ca.pem"
    ca_file.write_text("-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n", encoding="utf-8")

    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    monkeypatch.delenv("API_KEY_PEPPER", raising=False)

    base_prod = {
        "app_env": "production",
        "database_url": "postgresql+psycopg://u:Str0ngPgPass!@db.internal:5432/app",
        "db_ssl_mode": "verify-full",
        "db_ssl_root_cert": str(ca_file),
        "research_role_mode": "api",
        "enable_embedded_research_worker": False,
        "_env_file": None,
    }

    # 1. Production with both explicit secrets succeeds
    Settings(
        jwt_secret_key="explicit-prod-jwt-secret-key-at-least-32-chars",
        api_key_pepper="explicit-prod-api-key-pepper-at-least-32-chars",
        **base_prod,
    ).validate_runtime_security(role="api")

    # 2. Production with missing JWT secret fails (generated default_factory is rejected)
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        Settings(
            api_key_pepper="explicit-prod-api-key-pepper-at-least-32-chars",
            **base_prod,
        ).validate_runtime_security(role="api")

    # 3. Production with missing API key pepper fails (generated default_factory is rejected)
    with pytest.raises(RuntimeError, match="API_KEY_PEPPER"):
        Settings(
            jwt_secret_key="explicit-prod-jwt-secret-key-at-least-32-chars",
            **base_prod,
        ).validate_runtime_security(role="api")

    # 4. Production with empty or whitespace-only secrets fails
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        Settings(
            jwt_secret_key="",
            api_key_pepper="explicit-prod-api-key-pepper-at-least-32-chars",
            **base_prod,
        ).validate_runtime_security(role="api")
    with pytest.raises(RuntimeError, match="API_KEY_PEPPER"):
        Settings(
            jwt_secret_key="explicit-prod-jwt-secret-key-at-least-32-chars",
            api_key_pepper=" " * 40,
            **base_prod,
        ).validate_runtime_security(role="api")

    # 5. Production with placeholder secrets fails
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        Settings(
            jwt_secret_key="CHANGE_ME_JWT_SECRET_KEY_AT_LEAST_32_CHARS",
            api_key_pepper="explicit-prod-api-key-pepper-at-least-32-chars",
            **base_prod,
        ).validate_runtime_security(role="api")
    with pytest.raises(RuntimeError, match="API_KEY_PEPPER"):
        Settings(
            jwt_secret_key="explicit-prod-jwt-secret-key-at-least-32-chars",
            api_key_pepper="REPLACE_WITH_REAL_PEPPER_AT_LEAST_32_CHARS",
            **base_prod,
        ).validate_runtime_security(role="api")

    # 6. Environment-based Settings() with both secrets omitted (relying on default_factory) fails in staging/production
    for env_name in ("staging", "production"):
        monkeypatch.setenv("ENVIRONMENT", env_name)
        monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:Str0ngPgPass!@db.internal:5432/app")
        monkeypatch.setenv("DB_SSL_MODE", "verify-full")
        monkeypatch.setenv("DB_SSL_ROOT_CERT", str(ca_file))
        monkeypatch.setenv("RESEARCH_ROLE_MODE", "worker")
        s = Settings(_env_file=None)
        assert "jwt_secret_key" not in s.model_fields_set
        assert "api_key_pepper" not in s.model_fields_set
        with pytest.raises(RuntimeError, match="generated defaults are disabled"):
            s.validate_runtime_security(role="worker")

    # 7. Development and test environments remain compatible with generated default secrets
    for dev_env in ("development", "test"):
        dev_settings = Settings(app_env=dev_env, _env_file=None)
        dev_settings.validate_runtime_security()


def test_terraform_ecs_roles_secrets_and_alb_https_guard() -> None:
    tf_dir = REPO_ROOT / "infra" / "terraform"
    ecs_tf = (tf_dir / "ecs.tf").read_text(encoding="utf-8")
    iam_tf = (tf_dir / "iam.tf").read_text(encoding="utf-8")
    alb_tf = (tf_dir / "alb.tf").read_text(encoding="utf-8")
    vars_tf = (tf_dir / "variables.tf").read_text(encoding="utf-8")

    def _block(text: str, header: str) -> str:
        start = text.index(header)
        end = text.find('\nresource "', start + len(header))
        return text[start:] if end == -1 else text[start:end]

    api_td = _block(ecs_tf, 'resource "aws_ecs_task_definition" "api"')
    worker_td = _block(ecs_tf, 'resource "aws_ecs_task_definition" "worker"')
    migrate_td = _block(ecs_tf, 'resource "aws_ecs_task_definition" "migrate"')

    # Fix 1: Each ECS task definition keeps its own least-privilege execution + task role
    assert "execution_role_arn       = aws_iam_role.ecs_task_execution.arn" in api_td
    assert "task_role_arn            = aws_iam_role.api_task.arn" in api_td
    assert "execution_role_arn       = aws_iam_role.ecs_task_execution.arn" in worker_td
    assert "task_role_arn            = aws_iam_role.worker_task.arn" in worker_td
    assert "execution_role_arn       = aws_iam_role.ecs_task_execution.arn" in migrate_td
    assert "task_role_arn            = aws_iam_role.migrate_task.arn" in migrate_td

    # Fix 2: local.common_secrets includes all three Secrets Manager secrets and is attached to API & Worker only
    for secret_name in ("DATABASE_URL", "JWT_SECRET_KEY", "API_KEY_PEPPER"):
        assert f'name = "{secret_name}"' in ecs_tf
    assert "secrets = local.common_secrets" in api_td
    assert "secrets = local.common_secrets" in worker_td
    assert "secrets = local.common_secrets" not in migrate_td
    assert "aws_secretsmanager_secret.database_url.arn" in migrate_td
    assert "aws_secretsmanager_secret.jwt_secret_key" not in migrate_td
    assert "aws_secretsmanager_secret.api_key_pepper" not in migrate_td

    # Migration IAM role has zero S3 permissions
    migrate_policy = _block(iam_tf, 'data "aws_iam_policy_document" "migrate_task_secrets"')
    assert '"s3:' not in migrate_policy

    # Fix 3: ALB requires ACM cert in production and non-wildcard CIDRs for non-prod HTTP smoke checks
    assert 'var.environment != "production" || local.has_acm_cert' in alb_tf
    assert 'tonumber(split("/", trimspace(cidr))[1]) >= 8' in alb_tf
    assert "cidrhost(trimspace(cidr), 0)" in vars_tf
    assert ":acm:" in vars_tf

    # Option D: enable_ephemeral_runtime defaults to false and cannot be disabled in production
    assert 'variable "enable_ephemeral_runtime"' in vars_tf
    assert "var.environment != \"production\" || var.enable_ephemeral_runtime" in vars_tf

    # Standalone SG egress rules only on api and worker (no inline egress rule conflict)
    vpc_tf = (tf_dir / "vpc.tf").read_text(encoding="utf-8")
    api_sg_block = _block(vpc_tf, 'resource "aws_security_group" "api"')
    worker_sg_block = _block(vpc_tf, 'resource "aws_security_group" "worker"')
    assert "egress {" not in api_sg_block
    assert "egress {" not in worker_sg_block
    assert 'resource "aws_vpc_security_group_egress_rule" "api_https"' in vpc_tf
    assert 'resource "aws_vpc_security_group_egress_rule" "worker_https"' in vpc_tf

    # Stage 5E-18B: API, worker, and migrate task definitions use independent non-empty image tags
    assert 'variable "container_image_tag"' not in vars_tf
    assert "local.image_uri" not in ecs_tf
    for var_name in ("api_image_tag", "worker_image_tag", "migrate_image_tag"):
        assert f'variable "{var_name}"' in vars_tf
        assert f"trimspace(var.{var_name})" in vars_tf
    assert "image     = local.api_image_uri" in api_td
    assert '{ name = "APP_VERSION", value = trimspace(var.api_image_tag) }' in api_td
    assert "image       = local.worker_image_uri" in worker_td
    assert "image     = local.migrate_image_uri" in migrate_td

    # Stage B2: Terraform uses partial S3 backend config with gitignored backend.hcl
    versions_tf = (tf_dir / "versions.tf").read_text(encoding="utf-8")
    assert 'backend "s3" {}' in versions_tf
    assert "scapi-tfstate-" not in versions_tf
    backend_example = (tf_dir / "backend.hcl.example").read_text(encoding="utf-8")
    assert "CHANGE_ME_TERRAFORM_STATE_BUCKET" in backend_example
    assert "use_lockfile = true" in backend_example
    gitignore_text = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "backend.hcl" in gitignore_text
    assert "!backend.hcl.example" in gitignore_text

    # Stage 5E-18D: ECS circuit breakers with auto-rollback and OCI-safe ECR lifecycle policy
    api_svc = _block(ecs_tf, 'resource "aws_ecs_service" "api"')
    worker_svc = _block(ecs_tf, 'resource "aws_ecs_service" "worker"')
    for svc_block in (api_svc, worker_svc):
        assert "deployment_circuit_breaker {" in svc_block
        cb_block = _block(svc_block, "deployment_circuit_breaker")
        assert "enable   = true" in cb_block
        assert "rollback = true" in cb_block

    s3_tf = (tf_dir / "s3.tf").read_text(encoding="utf-8")
    ecr_lifecycle = _block(s3_tf, 'resource "aws_ecr_lifecycle_policy" "api"')
    assert 'tagStatus   = "any"' not in ecr_lifecycle
    assert 'tagStatus      = "tagged"' in ecr_lifecycle
    assert 'tagPatternList = ["*"]' in ecr_lifecycle
    assert "countNumber    = 20" in ecr_lifecycle
    assert 'tagStatus   = "untagged"' in ecr_lifecycle
    assert "countNumber = 100" in ecr_lifecycle


def test_dockerfile_dockerignore_and_alembic_tls_readiness(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dockerignore_text = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8")
    for pattern in (".git/", ".venv/", "infra/", ".env", "*.tfvars", "*.tfstate", "*.db", "__pycache__/"):
        assert pattern in dockerignore_text
    assert "VIT/" not in dockerignore_text
    assert "skin_cancer_pipeline/" not in dockerignore_text

    dockerfile_text = (REPO_ROOT / "api" / "Dockerfile").read_text(encoding="utf-8")
    assert "FROM --platform=linux/amd64 python:3.11-slim" in dockerfile_text
    assert "--index-url https://download.pytorch.org/whl/cpu" in dockerfile_text
    assert "--extra-index-url" not in dockerfile_text
    assert "ENABLE_REPO_VERIFIED_MODEL=true" in dockerfile_text
    assert "DB_SSL_ROOT_CERT=/app/certs/rds-global-bundle.pem" in dockerfile_text
    assert "PGSSLROOTCERT=/app/certs/rds-global-bundle.pem" in dockerfile_text
    assert "COPY --chown=appuser:appgroup" in dockerfile_text
    assert "chown -R" not in dockerfile_text
    assert "USER appuser" in dockerfile_text
    assert '"--timeout-keep-alive", "75"' in dockerfile_text
    assert "apt-get upgrade -y --no-install-recommends" in dockerfile_text
    assert "rm -rf /var/lib/apt/lists/*" in dockerfile_text
    # Floating imperative upgrades are replaced by hash-verified lockfiles.
    assert "filelock>=4.3.0" not in dockerfile_text
    assert "jaraco.context>=6.1.0" not in dockerfile_text
    assert "setuptools>=84.1.0" not in dockerfile_text
    assert "wheel>=0.46.2" not in dockerfile_text
    assert "--require-hashes --no-deps -r /app/api/requirements-torch-cpu.lock" in dockerfile_text
    assert "--require-hashes --no-deps -r /app/api/requirements.lock" in dockerfile_text
    requirements_lock_text = (REPO_ROOT / "api" / "requirements.lock").read_text(encoding="utf-8")
    for pinned in (
        "filelock==4.7.0",
        "jaraco.context==6.1.2",
        "setuptools==84.2.1",
        "wheel==0.48.0",
    ):
        assert f"{pinned} \\" in requirements_lock_text or f"\n{pinned}\n" in requirements_lock_text
    assert "pip check" in dockerfile_text
    assert "python -m pip uninstall -y pip" in dockerfile_text
    assert "ARG APP_VERSION=0.0.0-dev" in dockerfile_text
    assert "ENV APP_VERSION=${APP_VERSION}" in dockerfile_text

    # Stage B2: FastAPI Settings reads APP_VERSION from environment and falls back cleanly
    monkeypatch.delenv("APP_VERSION", raising=False)
    assert Settings().app_version == "0.0.0-dev"
    monkeypatch.setenv("APP_VERSION", "   ")
    assert Settings().app_version == "0.0.0-dev"
    monkeypatch.setenv("APP_VERSION", " 1.2.3 ")
    assert Settings().app_version == "1.2.3"
    monkeypatch.delenv("APP_VERSION", raising=False)

    alembic_env_text = (REPO_ROOT / "api" / "alembic" / "env.py").read_text(encoding="utf-8")
    assert "resolve_postgres_connect_args" in alembic_env_text
    assert "connect_args=connect_args" in alembic_env_text

    # Verify Alembic TLS helper fails closed in staging/prod without verify-full/cert
    # while succeeding without JWT_SECRET_KEY or API_KEY_PEPPER (matching ECS migrate task)
    ca_file = tmp_path / "rds-ca.pem"
    ca_file.write_text("-----BEGIN CERTIFICATE-----\nTEST\n-----END CERTIFICATE-----\n", encoding="utf-8")

    monkeypatch.setenv("ENVIRONMENT", "staging")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@rds.internal:5432/app")
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    monkeypatch.delenv("API_KEY_PEPPER", raising=False)
    monkeypatch.delenv("PGSSLMODE", raising=False)
    monkeypatch.delenv("PGSSLROOTCERT", raising=False)
    monkeypatch.setenv("DB_SSL_MODE", "require")
    monkeypatch.setenv("DB_SSL_ROOT_CERT", str(ca_file))
    with pytest.raises(RuntimeError, match="verify-full"):
        resolve_postgres_connect_args(Settings())

    monkeypatch.setenv("DB_SSL_MODE", "verify-full")
    assert resolve_postgres_connect_args(Settings()) == {
        "sslmode": "verify-full",
        "sslrootcert": str(ca_file),
    }

    # Local dev / SQLite remains compatible without TLS
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.delenv("DB_SSL_MODE", raising=False)
    monkeypatch.delenv("PGSSLMODE", raising=False)
    monkeypatch.delenv("DB_SSL_ROOT_CERT", raising=False)
    monkeypatch.delenv("PGSSLROOTCERT", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@localhost:5432/app")
    assert resolve_postgres_connect_args(Settings()) == {}


def test_s3_ensure_ready_iam_prefix_error_semantics_and_api_worker_startup(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from botocore.exceptions import ClientError, EndpointConnectionError

    from api.app.research.worker_daemon import run_worker_daemon

    class _IAMScopedS3Client(_InMemoryFakeS3Client):
        def __init__(self, *, mode: str = "iam_strict") -> None:
            super().__init__()
            self.mode = mode

        def head_bucket(self, Bucket: str) -> dict:
            self.head_bucket_calls += 1
            raise ClientError({"Error": {"Code": "403", "Message": "Forbidden"}}, "HeadBucket")

        def list_objects_v2(self, Bucket: str, Prefix: str = "", MaxKeys: int = 1000) -> dict:
            self.list_objects_v2_calls.append({"Bucket": Bucket, "Prefix": Prefix, "MaxKeys": MaxKeys})
            if self.mode == "access_denied":
                raise ClientError({"Error": {"Code": "AccessDenied", "Message": "Access Denied"}}, "ListObjectsV2")
            if self.mode == "network_error":
                raise EndpointConnectionError(endpoint_url="https://s3.ap-southeast-2.amazonaws.com")
            if not (Prefix.startswith("research/jobs/") or Prefix.startswith("models/")):
                raise ClientError({"Error": {"Code": "AccessDenied", "Message": "Access Denied"}}, "ListObjectsV2")
            return {"Name": Bucket, "Prefix": Prefix, "MaxKeys": MaxKeys, "KeyCount": 0, "IsTruncated": False}

    strict_client = _IAMScopedS3Client(mode="iam_strict")
    s3 = S3StorageBackend(bucket="staging-research-bucket", key_prefix="research", client=strict_client)
    assert s3._prefix_key("jobs") == "research/jobs/"
    assert s3._prefix_key("jobs/") == "research/jobs/"
    s3.ensure_ready()
    assert strict_client.head_bucket_calls == 0
    assert strict_client.list_objects_v2_calls == [
        {"Bucket": "staging-research-bucket", "Prefix": "research/jobs/", "MaxKeys": 1}
    ]
    assert strict_client.objects == {}

    # Empty key_prefix still preserves trailing slash ("jobs/")
    root_client = _InMemoryFakeS3Client()
    S3StorageBackend(bucket="b2", key_prefix="", client=root_client).ensure_ready()
    assert root_client.head_bucket_calls == 0
    assert root_client.list_objects_v2_calls == [{"Bucket": "b2", "Prefix": "jobs/", "MaxKeys": 1}]

    # AccessDenied and network failures propagate cleanly without fallback to head_bucket
    denied_client = _IAMScopedS3Client(mode="access_denied")
    with pytest.raises(ClientError) as denied_exc:
        S3StorageBackend(bucket="staging-research-bucket", key_prefix="research", client=denied_client).ensure_ready()
    assert denied_exc.value.response["Error"]["Code"] == "AccessDenied"
    assert denied_client.head_bucket_calls == 0

    net_client = _IAMScopedS3Client(mode="network_error")
    with pytest.raises(EndpointConnectionError):
        S3StorageBackend(bucket="staging-research-bucket", key_prefix="research", client=net_client).ensure_ready()
    assert net_client.head_bucket_calls == 0

    # API startup: succeeds without S3 warning when prefix check passes; warns safely if AccessDenied
    api_db = tmp_path / "api_ready.db"
    api_settings = build_unit_settings(
        database_url=f"sqlite:///{api_db}",
        research_role_mode="api",
        enable_embedded_research_worker=False,
        storage_backend="s3",
        s3_bucket_name="staging-research-bucket",
        s3_key_prefix="research",
    )
    ok_api_client = _IAMScopedS3Client(mode="iam_strict")
    monkeypatch.setattr(
        "api.app.research.storage.S3StorageBackend",
        lambda **kw: S3StorageBackend(**{**kw, "client": ok_api_client}),
    )
    capsys.readouterr()
    api_app = create_app(custom_settings=api_settings)
    with TestClient(api_app) as client:
        assert client.get("/health").status_code == 200
    ok_stderr = capsys.readouterr().err
    assert ok_api_client.head_bucket_calls == 0
    assert ok_api_client.list_objects_v2_calls[-1] == {
        "Bucket": "staging-research-bucket",
        "Prefix": "research/jobs/",
        "MaxKeys": 1,
    }
    assert "HeadBucket" not in ok_stderr and "AccessDenied" not in ok_stderr

    denied_api_client = _IAMScopedS3Client(mode="access_denied")
    monkeypatch.setattr(
        "api.app.research.storage.S3StorageBackend",
        lambda **kw: S3StorageBackend(**{**kw, "client": denied_api_client}),
    )
    api_app_warn = create_app(custom_settings=api_settings)
    with TestClient(api_app_warn) as client:
        assert client.get("/health").status_code == 200
    warn_stderr = capsys.readouterr().err
    assert "Research storage readiness check skipped/deferred" in warn_stderr
    assert "ListObjectsV2" in warn_stderr

    # Worker daemon startup: passes strict prefix-scoped IAM check (no bucket-root 403 crash)
    worker_db = tmp_path / "worker_ready.db"
    worker_settings = build_unit_settings(
        database_url=f"sqlite:///{worker_db}",
        research_role_mode="worker",
        enable_repo_verified_model=False,
        storage_backend="s3",
        s3_bucket_name="staging-research-bucket",
        s3_key_prefix="research",
    )
    w_engine = create_db_engine(worker_settings)
    Base.metadata.create_all(bind=w_engine)
    w_engine.dispose()

    worker_s3_client = _IAMScopedS3Client(mode="iam_strict")
    monkeypatch.setattr(
        "api.app.research.storage.S3StorageBackend",
        lambda **kw: S3StorageBackend(**{**kw, "client": worker_s3_client}),
    )
    class _SingleLoopEvent(threading.Event):
        def wait(self, timeout: float | None = None) -> bool:
            del timeout
            self.set()
            return True

    monkeypatch.setattr(
        "api.app.research.worker_daemon.threading",
        type("_ThreadingShim", (), {"Event": _SingleLoopEvent})(),
    )
    assert run_worker_daemon(custom_settings=worker_settings) == 0
    assert worker_s3_client.head_bucket_calls == 0
    assert worker_s3_client.list_objects_v2_calls == [
        {"Bucket": "staging-research-bucket", "Prefix": "research/jobs/", "MaxKeys": 1}
    ]
