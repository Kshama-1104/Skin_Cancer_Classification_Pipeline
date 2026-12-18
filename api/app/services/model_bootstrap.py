"""Model artifact S3 bootstrap with mandatory SHA-256 verification and atomic placement."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any, Optional, Tuple
import uuid

from api.app.core.config import Settings
from api.app.core.logging import get_logger


LOGGER = get_logger("model_bootstrap")
CHUNK_SIZE = 65_536


def parse_s3_location(settings: Settings) -> Optional[Tuple[str, str]]:
    """Resolve `(bucket, key)` from `MODEL_S3_URI` or `S3_BUCKET_NAME` + `MODEL_S3_KEY`."""
    if settings.model_s3_uri:
        raw = settings.model_s3_uri.strip()
        if not raw.startswith("s3://") or len(raw) <= 5:
            raise ValueError(f"Invalid MODEL_S3_URI: {raw!r}; expected s3://<bucket>/<key>")
        rest = raw[5:]
        if "/" not in rest:
            raise ValueError(f"Invalid MODEL_S3_URI: {raw!r}; missing object key")
        bucket, key = rest.split("/", 1)
        if not bucket.strip() or not key.strip():
            raise ValueError(f"Invalid MODEL_S3_URI: {raw!r}")
        return bucket.strip(), key.lstrip("/")

    if settings.model_s3_key and settings.model_s3_key.strip():
        if not settings.s3_bucket_name:
            raise RuntimeError("S3_BUCKET_NAME must be configured when MODEL_S3_KEY is set.")
        return settings.s3_bucket_name.strip(), settings.model_s3_key.strip().lstrip("/")

    return None


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest().lower()


def ensure_model_checkpoint_available(settings: Settings, *, s3_client: Any = None) -> Optional[Path]:
    """Download configured model artifact from S3 atomically when missing or checksum-stale."""
    location = parse_s3_location(settings)
    if location is None:
        return None
    if not settings.model_path:
        raise RuntimeError("MODEL_PATH must be set alongside MODEL_S3_URI or MODEL_S3_KEY.")

    target = Path(settings.model_path)
    if not target.is_absolute():
        target = (settings.repo_root / target).resolve()

    expected_sha = settings.model_sha256.strip().lower() if settings.model_sha256 else None
    if settings.verify_sha256 and not expected_sha:
        raise RuntimeError("MODEL_SHA256 is required before downloading model artifacts from S3.")

    if target.is_file():
        if expected_sha is None:
            return target
        actual = _file_sha256(target)
        if actual == expected_sha:
            return target
        LOGGER.warning("Existing local model checkpoint failed SHA-256 check; re-fetching from S3.")

    bucket, key = location
    if s3_client is None:
        import boto3
        from botocore.config import Config

        session_kwargs: dict[str, Any] = {}
        cfg_kwargs: dict[str, Any] = {
            "region_name": settings.s3_region,
            "retries": {"max_attempts": 4, "mode": "standard"},
        }
        if settings.s3_force_path_style:
            cfg_kwargs["s3"] = {"addressing_style": "path"}
        if settings.s3_access_key_id and settings.s3_secret_access_key:
            session_kwargs["aws_access_key_id"] = settings.s3_access_key_id
            session_kwargs["aws_secret_access_key"] = settings.s3_secret_access_key
        if settings.s3_endpoint_url:
            session_kwargs["endpoint_url"] = settings.s3_endpoint_url
            session_kwargs["use_ssl"] = settings.s3_use_ssl
        s3_client = boto3.client("s3", config=Config(**cfg_kwargs), **session_kwargs)

    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f".{target.name}.bootstrap-{uuid.uuid4().hex}")
    digest = hashlib.sha256()
    resp = s3_client.get_object(Bucket=bucket, Key=key)
    body = resp["Body"]
    try:
        with open(tmp_path, "wb") as fout:
            while True:
                chunk = body.read(CHUNK_SIZE)
                if not chunk:
                    break
                digest.update(chunk)
                fout.write(chunk)
        actual_sha = digest.hexdigest().lower()
        if expected_sha and actual_sha != expected_sha:
            raise ValueError(
                f"Downloaded model artifact failed SHA-256 verification: expected {expected_sha}, got {actual_sha}"
            )
        os.replace(tmp_path, target)
        LOGGER.info("Bootstrapped verified model checkpoint from s3://%s/%s (sha256=%s)", bucket, key, actual_sha[:12])
        return target
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    finally:
        try:
            body.close()
        except Exception:
            pass
