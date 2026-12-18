"""Object storage abstraction supporting local disk and Amazon S3 / MinIO."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import io
import os
from pathlib import Path, PurePosixPath
import shutil
import sys
from typing import Any, BinaryIO, Dict, Iterator, Optional, Protocol
import uuid

from api.app.core.config import Settings
from api.app.core.logging import get_logger
from api.app.research.security import safe_resolve_storage_path


LOGGER = get_logger("research_storage")
STREAM_CHUNK_SIZE = 65_536


class StorageIntegrityError(RuntimeError):
    """Raised when uploaded or downloaded object SHA-256 or ownership validation fails."""


@dataclass(frozen=True)
class StoredObjectMetadata:
    """Normalized metadata for an object persisted in Local or S3 storage."""

    key: str
    size_bytes: int
    sha256: str
    content_type: str
    metadata: Dict[str, str]


def sanitize_storage_key(key: str) -> str:
    """Normalize a relative storage key cleanly while rejecting traversal attempts."""
    if not key or "\x00" in key or "\\" in key or key.startswith("/"):
        raise ValueError(f"Invalid storage key: {key!r}")
    pure = PurePosixPath(key)
    parts = [p for p in pure.parts if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        raise ValueError(f"Unsafe storage key path traversal rejected: {key!r}")
    return "/".join(parts)


def validate_job_storage_key(
    key: str,
    *,
    job_id: uuid.UUID,
    allowed_area: Optional[str] = None,
) -> str:
    """Enforce that a key belongs strictly inside `jobs/{job_id}/...`."""
    normalized = sanitize_storage_key(key)
    expected_prefix = f"jobs/{job_id}/"
    if not normalized.startswith(expected_prefix):
        raise StorageIntegrityError(f"Storage key does not belong to job '{job_id}'.")
    if allowed_area:
        area_prefix = f"jobs/{job_id}/{sanitize_storage_key(allowed_area)}/"
        if not normalized.startswith(area_prefix):
            raise StorageIntegrityError(
                f"Storage key is outside permitted job area '{allowed_area}'."
            )
    return normalized


def _verify_sha256_match(actual_sha: str, expected_sha256: Optional[str], context: str) -> None:
    if expected_sha256 is not None:
        norm = expected_sha256.strip().lower()
        if actual_sha.lower() != norm:
            raise StorageIntegrityError(
                f"Storage SHA-256 mismatch for {context}: expected {norm}, got {actual_sha.lower()}"
            )


class StorageBackend(Protocol):
    """Unified interface for local filesystem and S3-compatible object storage."""

    backend_name: str

    def ensure_ready(self) -> None: ...

    def put_bytes(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str = "application/octet-stream",
        expected_sha256: Optional[str] = None,
        metadata: Optional[Dict[str, str]] = None,
    ) -> StoredObjectMetadata: ...

    def put_file(
        self,
        key: str,
        local_path: Path,
        *,
        content_type: str = "application/octet-stream",
        expected_sha256: Optional[str] = None,
        metadata: Optional[Dict[str, str]] = None,
    ) -> StoredObjectMetadata: ...

    def exists(self, key: str) -> bool: ...

    def head(self, key: str) -> Optional[StoredObjectMetadata]: ...

    def read_bytes(
        self,
        key: str,
        *,
        expected_sha256: Optional[str] = None,
        expected_user_id: Optional[uuid.UUID] = None,
        expected_job_id: Optional[uuid.UUID] = None,
    ) -> bytes: ...

    def download_to_file(
        self,
        key: str,
        dest_path: Path,
        *,
        expected_sha256: Optional[str] = None,
        expected_user_id: Optional[uuid.UUID] = None,
        expected_job_id: Optional[uuid.UUID] = None,
    ) -> StoredObjectMetadata: ...

    def stream_chunks(
        self,
        key: str,
        *,
        chunk_size: int = STREAM_CHUNK_SIZE,
        expected_sha256: Optional[str] = None,
        expected_user_id: Optional[uuid.UUID] = None,
        expected_job_id: Optional[uuid.UUID] = None,
    ) -> Iterator[bytes]: ...

    def delete_object(self, key: str) -> bool: ...

    def delete_prefix(self, prefix: str) -> int: ...

    def cleanup_stale_multipart_uploads(
        self,
        *,
        prefix: str = "",
        older_than_seconds: int = 86_400,
    ) -> int: ...


class LocalStorageBackend:
    """Private local-directory storage backend using atomic temp-swap writes."""

    backend_name = "local"

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def ensure_ready(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        if sys.platform != "win32":
            try:
                os.chmod(self.root, 0o700)
            except OSError:
                pass

    def _resolve(self, key: str) -> Path:
        normalized = sanitize_storage_key(key)
        return safe_resolve_storage_path(self.root, normalized)

    def put_bytes(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str = "application/octet-stream",
        expected_sha256: Optional[str] = None,
        metadata: Optional[Dict[str, str]] = None,
    ) -> StoredObjectMetadata:
        return self.put_stream(
            key,
            io.BytesIO(data),
            content_type=content_type,
            expected_sha256=expected_sha256,
            metadata=metadata,
        )

    def put_file(
        self,
        key: str,
        local_path: Path,
        *,
        content_type: str = "application/octet-stream",
        expected_sha256: Optional[str] = None,
        metadata: Optional[Dict[str, str]] = None,
    ) -> StoredObjectMetadata:
        with open(local_path, "rb") as handle:
            return self.put_stream(
                key,
                handle,
                content_type=content_type,
                expected_sha256=expected_sha256,
                metadata=metadata,
            )

    def put_stream(
        self,
        key: str,
        stream: BinaryIO,
        *,
        content_type: str = "application/octet-stream",
        expected_sha256: Optional[str] = None,
        metadata: Optional[Dict[str, str]] = None,
    ) -> StoredObjectMetadata:
        self.ensure_ready()
        norm_key = sanitize_storage_key(key)
        target = self._resolve(norm_key)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = target.with_name(f".{target.name}.tmp-{uuid.uuid4().hex}")
        digest = hashlib.sha256()
        total = 0
        try:
            with open(tmp_path, "wb") as out:
                while True:
                    chunk = stream.read(STREAM_CHUNK_SIZE)
                    if not chunk:
                        break
                    digest.update(chunk)
                    out.write(chunk)
                    total += len(chunk)
            sha = digest.hexdigest().lower()
            _verify_sha256_match(sha, expected_sha256, norm_key)
            if sys.platform != "win32":
                try:
                    os.chmod(tmp_path, 0o600)
                except OSError:
                    pass
            os.replace(tmp_path, target)
            return StoredObjectMetadata(
                key=norm_key,
                size_bytes=total,
                sha256=sha,
                content_type=content_type,
                metadata=dict(metadata or {}),
            )
        except Exception:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    def exists(self, key: str) -> bool:
        try:
            return self._resolve(key).is_file()
        except Exception:
            return False

    def head(self, key: str) -> Optional[StoredObjectMetadata]:
        target = self._resolve(key)
        if not target.is_file():
            return None
        digest = hashlib.sha256()
        size = 0
        with open(target, "rb") as fh:
            for chunk in iter(lambda: fh.read(STREAM_CHUNK_SIZE), b""):
                digest.update(chunk)
                size += len(chunk)
        return StoredObjectMetadata(
            key=sanitize_storage_key(key),
            size_bytes=size,
            sha256=digest.hexdigest().lower(),
            content_type="application/octet-stream",
            metadata={},
        )

    def read_bytes(
        self,
        key: str,
        *,
        expected_sha256: Optional[str] = None,
        expected_user_id: Optional[uuid.UUID] = None,
        expected_job_id: Optional[uuid.UUID] = None,
    ) -> bytes:
        del expected_user_id
        if expected_job_id is not None:
            validate_job_storage_key(key, job_id=expected_job_id)
        target = self._resolve(key)
        if not target.is_file():
            raise FileNotFoundError(f"Storage object not found: {key}")
        data = target.read_bytes()
        sha = hashlib.sha256(data).hexdigest().lower()
        _verify_sha256_match(sha, expected_sha256, key)
        return data

    def download_to_file(
        self,
        key: str,
        dest_path: Path,
        *,
        expected_sha256: Optional[str] = None,
        expected_user_id: Optional[uuid.UUID] = None,
        expected_job_id: Optional[uuid.UUID] = None,
    ) -> StoredObjectMetadata:
        del expected_user_id
        norm_key = (
            validate_job_storage_key(key, job_id=expected_job_id)
            if expected_job_id is not None
            else sanitize_storage_key(key)
        )
        src = self._resolve(norm_key)
        if not src.is_file():
            raise FileNotFoundError(f"Storage object not found: {norm_key}")
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_dest = dest_path.with_name(f".{dest_path.name}.dl-{uuid.uuid4().hex}")
        digest = hashlib.sha256()
        total = 0
        try:
            with open(src, "rb") as fin, open(tmp_dest, "wb") as fout:
                while True:
                    chunk = fin.read(STREAM_CHUNK_SIZE)
                    if not chunk:
                        break
                    digest.update(chunk)
                    fout.write(chunk)
                    total += len(chunk)
            sha = digest.hexdigest().lower()
            _verify_sha256_match(sha, expected_sha256, norm_key)
            os.replace(tmp_dest, dest_path)
            return StoredObjectMetadata(
                key=norm_key,
                size_bytes=total,
                sha256=sha,
                content_type="application/octet-stream",
                metadata={},
            )
        except Exception:
            try:
                tmp_dest.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    def stream_chunks(
        self,
        key: str,
        *,
        chunk_size: int = STREAM_CHUNK_SIZE,
        expected_sha256: Optional[str] = None,
        expected_user_id: Optional[uuid.UUID] = None,
        expected_job_id: Optional[uuid.UUID] = None,
    ) -> Iterator[bytes]:
        del expected_user_id
        if expected_job_id is not None:
            validate_job_storage_key(key, job_id=expected_job_id)
        target = self._resolve(key)
        if not target.is_file():
            raise FileNotFoundError(f"Storage object not found: {key}")
        digest = hashlib.sha256()
        with open(target, "rb") as fh:
            while True:
                chunk = fh.read(chunk_size)
                if not chunk:
                    break
                digest.update(chunk)
                yield chunk
        _verify_sha256_match(digest.hexdigest().lower(), expected_sha256, key)

    def delete_object(self, key: str) -> bool:
        target = self._resolve(key)
        if target.is_file():
            target.unlink(missing_ok=True)
            return True
        return False

    def delete_prefix(self, prefix: str) -> int:
        norm = sanitize_storage_key(prefix.rstrip("/"))
        target = self._resolve(norm)
        if target.is_dir():
            count = sum(1 for p in target.rglob("*") if p.is_file())
            shutil.rmtree(target, ignore_errors=True)
            return count
        if target.is_file():
            target.unlink(missing_ok=True)
            return 1
        return 0

    def cleanup_stale_multipart_uploads(
        self,
        *,
        prefix: str = "",
        older_than_seconds: int = 86_400,
    ) -> int:
        del prefix, older_than_seconds
        return 0


class S3StorageBackend:
    """Amazon S3 / MinIO storage backend with streaming I/O, SHA-256 verification, and atomic multipart."""

    backend_name = "s3"

    def __init__(
        self,
        *,
        bucket: str,
        region_name: str = "ap-south-1",
        key_prefix: str = "research",
        endpoint_url: Optional[str] = None,
        force_path_style: bool = False,
        access_key_id: Optional[str] = None,
        secret_access_key: Optional[str] = None,
        use_ssl: bool = True,
        sse_algorithm: str = "AES256",
        kms_key_id: Optional[str] = None,
        multipart_threshold_bytes: int = 8 * 1024 * 1024,
        multipart_chunk_bytes: int = 5 * 1024 * 1024,
        client: Any = None,
    ) -> None:
        self.bucket = bucket.strip()
        self.region_name = region_name
        self.key_prefix = sanitize_storage_key(key_prefix.strip("/")) if key_prefix and key_prefix.strip("/") else ""
        self.sse_algorithm = sse_algorithm
        self.kms_key_id = kms_key_id.strip() if kms_key_id and kms_key_id.strip() else None
        self.multipart_threshold_bytes = multipart_threshold_bytes
        self.multipart_chunk_bytes = multipart_chunk_bytes

        if client is not None:
            self._client = client
        else:
            import boto3
            from botocore.config import Config

            cfg_kwargs: Dict[str, Any] = {
                "region_name": self.region_name,
                "retries": {"max_attempts": 4, "mode": "standard"},
            }
            if force_path_style:
                cfg_kwargs["s3"] = {"addressing_style": "path"}
            session_kwargs: Dict[str, Any] = {}
            if access_key_id and secret_access_key:
                session_kwargs["aws_access_key_id"] = access_key_id
                session_kwargs["aws_secret_access_key"] = secret_access_key
            if endpoint_url:
                session_kwargs["endpoint_url"] = endpoint_url
                session_kwargs["use_ssl"] = use_ssl
            self._client = boto3.client("s3", config=Config(**cfg_kwargs), **session_kwargs)

    def _full_key(self, key: str) -> str:
        norm = sanitize_storage_key(key)
        return f"{self.key_prefix}/{norm}" if self.key_prefix else norm

    def _prefix_key(self, prefix: str) -> str:
        """Normalize a relative prefix while retaining its trailing slash for S3 IAM prefix matching."""
        return self._full_key(prefix.rstrip("/")) + "/"

    def ensure_ready(self) -> None:
        """Verify S3 bucket and prefix access via a minimal prefix-scoped list check."""
        self._client.list_objects_v2(
            Bucket=self.bucket,
            Prefix=self._prefix_key("jobs"),
            MaxKeys=1,
        )

    def _sse_kwargs(self) -> Dict[str, Any]:
        if not self.sse_algorithm or self.sse_algorithm.lower() == "none":
            return {}
        kwargs: Dict[str, Any] = {"ServerSideEncryption": self.sse_algorithm}
        if self.sse_algorithm == "aws:kms" and self.kms_key_id:
            kwargs["SSEKMSKeyId"] = self.kms_key_id
        return kwargs

    @staticmethod
    def _validate_ownership_metadata(
        meta: Dict[str, str],
        *,
        expected_user_id: Optional[uuid.UUID],
        expected_job_id: Optional[uuid.UUID],
        key: str,
    ) -> None:
        normalized = {str(k).lower(): str(v).strip() for k, v in (meta or {}).items()}
        if expected_user_id is not None:
            owner_meta = normalized.get("user_id", "")
            if not owner_meta or owner_meta != str(expected_user_id):
                raise StorageIntegrityError(
                    f"S3 object ownership validation failed (missing or mismatched user_id) for key '{key}'."
                )
        if expected_job_id is not None:
            job_meta = normalized.get("job_id", "")
            if not job_meta or job_meta != str(expected_job_id):
                raise StorageIntegrityError(
                    f"S3 object job validation failed (missing or mismatched job_id) for key '{key}'."
                )

    def put_bytes(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str = "application/octet-stream",
        expected_sha256: Optional[str] = None,
        metadata: Optional[Dict[str, str]] = None,
    ) -> StoredObjectMetadata:
        return self.put_stream(
            key,
            io.BytesIO(data),
            size_bytes=len(data),
            content_type=content_type,
            expected_sha256=expected_sha256,
            metadata=metadata,
        )

    def put_file(
        self,
        key: str,
        local_path: Path,
        *,
        content_type: str = "application/octet-stream",
        expected_sha256: Optional[str] = None,
        metadata: Optional[Dict[str, str]] = None,
    ) -> StoredObjectMetadata:
        size = local_path.stat().st_size
        with open(local_path, "rb") as fh:
            return self.put_stream(
                key,
                fh,
                size_bytes=size,
                content_type=content_type,
                expected_sha256=expected_sha256,
                metadata=metadata,
            )

    def put_stream(
        self,
        key: str,
        stream: BinaryIO,
        *,
        size_bytes: Optional[int] = None,
        content_type: str = "application/octet-stream",
        expected_sha256: Optional[str] = None,
        metadata: Optional[Dict[str, str]] = None,
    ) -> StoredObjectMetadata:
        norm_key = sanitize_storage_key(key)
        s3_key = self._full_key(norm_key)
        obj_meta = {str(k): str(v) for k, v in (metadata or {}).items()}

        if size_bytes is not None and size_bytes <= self.multipart_threshold_bytes:
            body = stream.read()
            sha = hashlib.sha256(body).hexdigest().lower()
            _verify_sha256_match(sha, expected_sha256, norm_key)
            obj_meta["sha256"] = sha
            self._client.put_object(
                Bucket=self.bucket,
                Key=s3_key,
                Body=body,
                ContentType=content_type,
                Metadata=obj_meta,
                **self._sse_kwargs(),
            )
            return StoredObjectMetadata(
                key=norm_key,
                size_bytes=len(body),
                sha256=sha,
                content_type=content_type,
                metadata=obj_meta,
            )

        # Streaming multipart upload with guaranteed abort cleanup on error
        first_chunk = stream.read(self.multipart_chunk_bytes)
        next_chunk = stream.read(self.multipart_chunk_bytes) if first_chunk else b""
        if not next_chunk:
            sha = hashlib.sha256(first_chunk).hexdigest().lower()
            _verify_sha256_match(sha, expected_sha256, norm_key)
            obj_meta["sha256"] = sha
            self._client.put_object(
                Bucket=self.bucket,
                Key=s3_key,
                Body=first_chunk,
                ContentType=content_type,
                Metadata=obj_meta,
                **self._sse_kwargs(),
            )
            return StoredObjectMetadata(
                key=norm_key,
                size_bytes=len(first_chunk),
                sha256=sha,
                content_type=content_type,
                metadata=obj_meta,
            )

        mpu = self._client.create_multipart_upload(
            Bucket=self.bucket,
            Key=s3_key,
            ContentType=content_type,
            Metadata=obj_meta,
            **self._sse_kwargs(),
        )
        upload_id = mpu["UploadId"]
        parts = []
        digest = hashlib.sha256()
        total = 0
        part_num = 1
        try:
            for chunk in (first_chunk, next_chunk):
                digest.update(chunk)
                total += len(chunk)
                resp = self._client.upload_part(
                    Bucket=self.bucket,
                    Key=s3_key,
                    PartNumber=part_num,
                    UploadId=upload_id,
                    Body=chunk,
                )
                parts.append({"ETag": resp["ETag"], "PartNumber": part_num})
                part_num += 1

            while True:
                chunk = stream.read(self.multipart_chunk_bytes)
                if not chunk:
                    break
                digest.update(chunk)
                total += len(chunk)
                resp = self._client.upload_part(
                    Bucket=self.bucket,
                    Key=s3_key,
                    PartNumber=part_num,
                    UploadId=upload_id,
                    Body=chunk,
                )
                parts.append({"ETag": resp["ETag"], "PartNumber": part_num})
                part_num += 1

            sha = digest.hexdigest().lower()
            _verify_sha256_match(sha, expected_sha256, norm_key)
            self._client.complete_multipart_upload(
                Bucket=self.bucket,
                Key=s3_key,
                UploadId=upload_id,
                MultipartUpload={"Parts": parts},
            )
        except Exception:
            try:
                self._client.abort_multipart_upload(Bucket=self.bucket, Key=s3_key, UploadId=upload_id)
            except Exception as abort_exc:
                LOGGER.warning("Failed aborting S3 multipart upload (%s): %s", upload_id, abort_exc)
            raise

        obj_meta["sha256"] = sha
        try:
            self._client.copy_object(
                Bucket=self.bucket,
                Key=s3_key,
                CopySource={"Bucket": self.bucket, "Key": s3_key},
                ContentType=content_type,
                Metadata=obj_meta,
                MetadataDirective="REPLACE",
                **self._sse_kwargs(),
            )
        except Exception:
            try:
                self._client.delete_object(Bucket=self.bucket, Key=s3_key)
            except Exception as cleanup_exc:
                LOGGER.warning("Failed cleaning up S3 object after metadata copy failure (%s): %s", s3_key, cleanup_exc)
            raise

        return StoredObjectMetadata(
            key=norm_key,
            size_bytes=total,
            sha256=sha,
            content_type=content_type,
            metadata=obj_meta,
        )

    def exists(self, key: str) -> bool:
        return self.head(key) is not None

    def head(self, key: str) -> Optional[StoredObjectMetadata]:
        from botocore.exceptions import ClientError

        norm = sanitize_storage_key(key)
        try:
            resp = self._client.head_object(Bucket=self.bucket, Key=self._full_key(norm))
        except ClientError as exc:
            code = str(exc.response.get("Error", {}).get("Code", ""))
            if code in ("404", "NoSuchKey", "NotFound"):
                return None
            raise
        meta = {str(k).lower(): str(v) for k, v in (resp.get("Metadata") or {}).items()}
        return StoredObjectMetadata(
            key=norm,
            size_bytes=int(resp.get("ContentLength", 0)),
            sha256=str(meta.get("sha256", "")),
            content_type=str(resp.get("ContentType", "application/octet-stream")),
            metadata=meta,
        )

    def read_bytes(
        self,
        key: str,
        *,
        expected_sha256: Optional[str] = None,
        expected_user_id: Optional[uuid.UUID] = None,
        expected_job_id: Optional[uuid.UUID] = None,
    ) -> bytes:
        chunks = list(
            self.stream_chunks(
                key,
                expected_sha256=expected_sha256,
                expected_user_id=expected_user_id,
                expected_job_id=expected_job_id,
            )
        )
        return b"".join(chunks)

    def download_to_file(
        self,
        key: str,
        dest_path: Path,
        *,
        expected_sha256: Optional[str] = None,
        expected_user_id: Optional[uuid.UUID] = None,
        expected_job_id: Optional[uuid.UUID] = None,
    ) -> StoredObjectMetadata:
        norm = (
            validate_job_storage_key(key, job_id=expected_job_id)
            if expected_job_id is not None
            else sanitize_storage_key(key)
        )
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_dest = dest_path.with_name(f".{dest_path.name}.dl-{uuid.uuid4().hex}")
        digest = hashlib.sha256()
        total = 0
        resp = self._client.get_object(Bucket=self.bucket, Key=self._full_key(norm))
        meta = {str(k).lower(): str(v) for k, v in (resp.get("Metadata") or {}).items()}
        self._validate_ownership_metadata(
            meta,
            expected_user_id=expected_user_id,
            expected_job_id=expected_job_id,
            key=norm,
        )
        body = resp["Body"]
        try:
            with open(tmp_dest, "wb") as fout:
                while True:
                    chunk = body.read(STREAM_CHUNK_SIZE)
                    if not chunk:
                        break
                    digest.update(chunk)
                    fout.write(chunk)
                    total += len(chunk)
            sha = digest.hexdigest().lower()
            _verify_sha256_match(sha, expected_sha256 or meta.get("sha256"), norm)
            os.replace(tmp_dest, dest_path)
            return StoredObjectMetadata(
                key=norm,
                size_bytes=total,
                sha256=sha,
                content_type=str(resp.get("ContentType", "application/octet-stream")),
                metadata=meta,
            )
        except Exception:
            try:
                tmp_dest.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        finally:
            try:
                body.close()
            except Exception:
                pass

    def stream_chunks(
        self,
        key: str,
        *,
        chunk_size: int = STREAM_CHUNK_SIZE,
        expected_sha256: Optional[str] = None,
        expected_user_id: Optional[uuid.UUID] = None,
        expected_job_id: Optional[uuid.UUID] = None,
    ) -> Iterator[bytes]:
        norm = (
            validate_job_storage_key(key, job_id=expected_job_id)
            if expected_job_id is not None
            else sanitize_storage_key(key)
        )
        resp = self._client.get_object(Bucket=self.bucket, Key=self._full_key(norm))
        meta = {str(k).lower(): str(v) for k, v in (resp.get("Metadata") or {}).items()}
        self._validate_ownership_metadata(
            meta,
            expected_user_id=expected_user_id,
            expected_job_id=expected_job_id,
            key=norm,
        )
        body = resp["Body"]
        digest = hashlib.sha256()
        try:
            while True:
                chunk = body.read(chunk_size)
                if not chunk:
                    break
                digest.update(chunk)
                yield chunk
            _verify_sha256_match(digest.hexdigest().lower(), expected_sha256 or meta.get("sha256"), norm)
        finally:
            try:
                body.close()
            except Exception:
                pass

    def delete_object(self, key: str) -> bool:
        norm = sanitize_storage_key(key)
        self._client.delete_object(Bucket=self.bucket, Key=self._full_key(norm))
        return True

    def delete_prefix(self, prefix: str) -> int:
        full_prefix = self._prefix_key(prefix)
        deleted = 0
        paginator = self._client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=full_prefix):
            objs = [{"Key": item["Key"]} for item in page.get("Contents", [])]
            if objs:
                self._client.delete_objects(Bucket=self.bucket, Delete={"Objects": objs, "Quiet": True})
                deleted += len(objs)
        return deleted

    def cleanup_stale_multipart_uploads(
        self,
        *,
        prefix: str = "",
        older_than_seconds: int = 86_400,
    ) -> int:
        full_prefix = self._full_key(prefix.rstrip("/")) if prefix.strip("/") else self.key_prefix
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=older_than_seconds)
        aborted = 0
        try:
            resp = self._client.list_multipart_uploads(Bucket=self.bucket, Prefix=full_prefix)
            for up in resp.get("Uploads", []):
                initiated = up.get("Initiated")
                if initiated is None:
                    continue
                if initiated.tzinfo is None:
                    initiated = initiated.replace(tzinfo=timezone.utc)
                if initiated <= cutoff:
                    self._client.abort_multipart_upload(
                        Bucket=self.bucket,
                        Key=up["Key"],
                        UploadId=up["UploadId"],
                    )
                    aborted += 1
        except Exception as exc:
            LOGGER.warning("S3 stale multipart upload cleanup skipped: %s", exc)
        return aborted


def build_storage_backend(settings: Settings) -> StorageBackend:
    """Instantiate LocalStorageBackend or S3StorageBackend from typed Settings."""
    if settings.storage_backend == "s3":
        if not settings.s3_bucket_name:
            raise RuntimeError("S3_BUCKET_NAME must be configured when STORAGE_BACKEND=s3.")
        return S3StorageBackend(
            bucket=settings.s3_bucket_name,
            region_name=settings.s3_region,
            key_prefix=settings.s3_key_prefix,
            endpoint_url=settings.s3_endpoint_url,
            force_path_style=settings.s3_force_path_style,
            access_key_id=settings.s3_access_key_id,
            secret_access_key=settings.s3_secret_access_key,
            use_ssl=settings.s3_use_ssl,
            sse_algorithm=settings.s3_sse_algorithm,
            kms_key_id=settings.s3_kms_key_id,
            multipart_threshold_bytes=settings.s3_multipart_threshold_bytes,
            multipart_chunk_bytes=settings.s3_multipart_chunk_bytes,
        )
    return LocalStorageBackend(settings.resolved_research_storage_dir)
