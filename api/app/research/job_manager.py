"""PostgreSQL lease-coordinated research job manager with process-isolated execution."""

from __future__ import annotations

from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time
from typing import Dict, List, Optional
import uuid

from sqlalchemy import func, select, update
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from api.app.core.config import Settings
from api.app.core.exceptions import (
    AuthorizationError,
    ConflictError,
    QuotaExceededError,
    ResourceNotFoundError,
    ValidationApiError,
)
from api.app.core.logging import get_logger
from api.app.db.models import EvaluationRun, ResearchArtifact, ResearchJob, User
from api.app.research.enhancement_service import (
    ArtifactWriteSpec,
    JobCancelledSignal,
    execute_batch_enhancement_job,
)
from api.app.research.evaluation_service import execute_evaluation_job
from api.app.research.optimization_service import execute_optimization_job
from api.app.research.schemas import (
    EnhancementParametersInput,
    EvaluationProtocolInput,
    OptimizationRequestParameters,
)
from api.app.research.security import (
    compute_bytes_sha256,
    extract_and_validate_image_zip,
    organize_labeled_evaluation_dataset,
    safe_remove_directory,
    safe_resolve_storage_path,
)
from api.app.research.storage import StorageBackend, build_storage_backend, validate_job_storage_key
from api.app.services.image_service import ImageValidationService
from api.app.services.legacy_bridge import load_inference_utils
from api.app.services.model_registry import ModelRegistry, RegisteredModel


LOGGER = get_logger("research_job_manager")
TERMINAL_STATUSES = {"completed", "failed", "cancelled"}

_COMMON_CHILD_ENV_ALLOWLIST = ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "TZ")
_WIN32_CHILD_ENV_ALLOWLIST = (
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "COMSPEC",
    "WINDIR",
    "OS",
    "PATHEXT",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
)
_FORBIDDEN_CHILD_ENV_PREFIXES = ("AWS_", "S3_", "RDS_", "DB_")
_FORBIDDEN_CHILD_ENV_EXACT = frozenset({"DATABASE_URL", "JWT_SECRET_KEY", "API_KEY_PEPPER"})


def build_child_process_env(
    *,
    child_tmp_dir: Path,
    source_env: Optional[Dict[str, str]] = None,
) -> Dict[str, str]:
    """Construct a least-privilege environment allowlist for isolated research child processes."""
    parent_env = os.environ if source_env is None else source_env
    child_env: Dict[str, str] = {}

    allowed_keys = list(_COMMON_CHILD_ENV_ALLOWLIST)
    if sys.platform == "win32":
        allowed_keys.extend(_WIN32_CHILD_ENV_ALLOWLIST)

    for key in allowed_keys:
        val = parent_env.get(key)
        if val is not None and val != "":
            child_env[key] = val

    child_tmp_dir.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        try:
            os.chmod(child_tmp_dir, 0o700)
        except OSError:
            pass

    for sub_name in ("mpl", "torch", "cache"):
        sub_dir = child_tmp_dir / sub_name
        sub_dir.mkdir(parents=True, exist_ok=True)
        if sys.platform != "win32":
            try:
                os.chmod(sub_dir, 0o700)
            except OSError:
                pass

    tmp_str = str(child_tmp_dir)
    child_env.update(
        {
            "TMPDIR": tmp_str,
            "TEMP": tmp_str,
            "TMP": tmp_str,
            "MPLCONFIGDIR": str(child_tmp_dir / "mpl"),
            "TORCH_HOME": str(child_tmp_dir / "torch"),
            "XDG_CACHE_HOME": str(child_tmp_dir / "cache"),
            "OMP_NUM_THREADS": "1",
            "MKL_NUM_THREADS": "1",
            "OPENBLAS_NUM_THREADS": "1",
            "NUMEXPR_NUM_THREADS": "1",
            "PYTHONUNBUFFERED": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONNOUSERSITE": "1",
        }
    )

    for key in list(child_env.keys()):
        upper = key.upper()
        if upper in _FORBIDDEN_CHILD_ENV_EXACT or upper.startswith(_FORBIDDEN_CHILD_ENV_PREFIXES):
            child_env.pop(key, None)
    return child_env


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _db_utcnow(db: Session) -> datetime:
    """Use database server time on PostgreSQL to avoid worker clock skew."""
    dialect = db.bind.dialect.name if db.bind is not None else "sqlite"
    if dialect == "postgresql":
        server_now = db.scalar(select(func.now()))
        if isinstance(server_now, datetime):
            return _as_utc(server_now) or datetime.now(timezone.utc)
    return datetime.now(timezone.utc)


def _terminate_process_tree(proc: subprocess.Popen, grace_seconds: float) -> bool:
    """Gracefully terminate a child process tree, then force-kill after `grace_seconds`.

    Returns True only when the child process has genuinely exited (`proc.poll() is not None`).
    """
    if proc.poll() is not None:
        return True
    try:
        if sys.platform != "win32":
            os.killpg(proc.pid, signal.SIGTERM)
        else:
            proc.terminate()
    except Exception:
        pass

    deadline = time.monotonic() + max(0.1, grace_seconds)
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return True
        time.sleep(0.05)

    if proc.poll() is None:
        try:
            if sys.platform != "win32":
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
        except Exception:
            pass
    try:
        proc.wait(timeout=5.0)
    except Exception:
        pass
    return proc.poll() is not None


class ResearchJobManager:
    """Coordinates PostgreSQL-persisted research jobs across bounded isolated worker processes."""

    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: sessionmaker[Session],
        image_service: ImageValidationService,
        model_registry: ModelRegistry,
        storage: Optional[StorageBackend] = None,
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.image_service = image_service
        self.model_registry = model_registry
        self.storage: StorageBackend = storage or build_storage_backend(settings)
        self.worker_id = f"worker-{os.getpid()}-{uuid.uuid4().hex[:10]}"

        self._executor: Optional[ThreadPoolExecutor] = None
        self._dispatcher_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()

        self._lock = threading.Lock()
        self._user_quota_locks: Dict[uuid.UUID, threading.Lock] = {}
        self._cancel_events: Dict[uuid.UUID, threading.Event] = {}
        self._active_futures: Dict[uuid.UUID, Future] = {}
        self._last_maintenance_monotonic = 0.0

    @property
    def storage_root(self) -> Path:
        root = self.settings.resolved_research_storage_dir
        root.mkdir(parents=True, exist_ok=True)
        if sys.platform != "win32":
            try:
                os.chmod(root, 0o700)
            except Exception:
                pass
        return root

    def _get_user_quota_lock(self, user_id: uuid.UUID) -> threading.Lock:
        with self._lock:
            lock = self._user_quota_locks.get(user_id)
            if lock is None:
                lock = threading.Lock()
                self._user_quota_locks[user_id] = lock
            return lock

    def init_api_mode(self) -> None:
        """Verify storage backend readiness for API-only containers without starting workers."""
        try:
            self.storage.ensure_ready()
        except Exception as exc:
            LOGGER.warning("Research storage readiness check skipped/deferred: %s", exc)

    def start(self) -> None:
        """Initialize storage, recover expired leases only, and start dispatcher."""
        self.storage.ensure_ready()
        self._stop_event.clear()
        self._wake_event.clear()
        self._executor = ThreadPoolExecutor(
            max_workers=self.settings.research_worker_concurrency,
            thread_name_prefix="research-supervisor",
        )
        recovered = self.recover_stale_jobs()
        expired = self.cleanup_expired_artifacts()
        aborted_mpu = self.storage.cleanup_stale_multipart_uploads(
            prefix="jobs/",
            older_than_seconds=self.settings.s3_stale_multipart_hours * 3600,
        )
        self._last_maintenance_monotonic = time.monotonic()
        if recovered or expired or aborted_mpu:
            LOGGER.info(
                "Startup lease recovery completed (expired_jobs_recovered=%d, expired_artifacts_cleaned=%d, aborted_multipart=%d)",
                recovered,
                expired,
                aborted_mpu,
            )
        self._dispatcher_thread = threading.Thread(
            target=self._dispatch_loop,
            name="research-job-dispatcher",
            daemon=True,
        )
        self._dispatcher_thread.start()

    def shutdown(self) -> None:
        """Signal active jobs cleanly, wait for child workers to terminate, and close pool."""
        self._stop_event.set()
        self._wake_event.set()
        if self._dispatcher_thread is not None and self._dispatcher_thread.is_alive():
            self._dispatcher_thread.join(timeout=8.0)
        if self._executor is not None:
            self._executor.shutdown(wait=True, cancel_futures=True)
            self._executor = None

    def wake(self) -> None:
        self._wake_event.set()

    def recover_stale_jobs(self, *, stale_after_seconds: Optional[float] = None) -> int:
        """Safely recover ONLY running jobs whose lease has genuinely expired via atomic CAS."""
        fallback_threshold = (
            self.settings.research_job_stale_seconds
            if stale_after_seconds is None
            else max(1.0, stale_after_seconds)
        )
        recovered_count = 0

        try:
            with self.session_factory() as db:
                now = _db_utcnow(db)
                fallback_cutoff = now - timedelta(seconds=fallback_threshold)
                dialect = db.bind.dialect.name if db.bind is not None else "sqlite"

                stmt = select(ResearchJob).where(
                    ResearchJob.status == "running",
                    (
                        (ResearchJob.lease_expires_at <= now)
                        | (
                            ResearchJob.lease_expires_at.is_(None)
                            & (
                                (ResearchJob.heartbeat_at <= fallback_cutoff)
                                | (
                                    ResearchJob.heartbeat_at.is_(None)
                                    & (ResearchJob.started_at <= fallback_cutoff)
                                )
                            )
                        )
                    ),
                )
                if dialect == "postgresql":
                    stmt = stmt.with_for_update(skip_locked=True)

                expired_jobs = list(db.scalars(stmt))
                jobs_to_cleanup: List[ResearchJob] = []
                for job in expired_jobs:
                    prev_wid = job.worker_id
                    prev_hb = job.heartbeat_at

                    if job.cancel_requested:
                        values = {
                            "status": "cancelled",
                            "completed_at": now,
                            "lease_expires_at": None,
                            "worker_pid": None,
                            "current_stage": "cancelled_after_lease_expiry",
                        }
                        cleanup_ws = True
                    elif job.attempt_count < job.max_attempts and self._staged_inputs_exist(job):
                        values = {
                            "status": "queued",
                            "worker_id": None,
                            "worker_pid": None,
                            "lease_expires_at": None,
                            "current_stage": "requeued_after_lease_expiry",
                        }
                        cleanup_ws = False
                    else:
                        values = {
                            "status": "failed",
                            "completed_at": now,
                            "lease_expires_at": None,
                            "worker_id": None,
                            "worker_pid": None,
                            "error_code": "stale_job_recovered",
                            "error_message": "Job lease expired after worker interruption or crash.",
                            "current_stage": "failed",
                        }
                        cleanup_ws = True

                    cas_stmt = (
                        update(ResearchJob)
                        .where(
                            ResearchJob.id == job.id,
                            ResearchJob.status == "running",
                            ResearchJob.worker_id == prev_wid,
                            ResearchJob.heartbeat_at == prev_hb,
                        )
                        .values(**values)
                    )
                    res = db.execute(cas_stmt)
                    if res.rowcount == 1:
                        recovered_count += 1
                        if cleanup_ws:
                            jobs_to_cleanup.append(job)
                if recovered_count:
                    db.commit()
                    for job in jobs_to_cleanup:
                        self._cleanup_job_inputs(job)
        except SQLAlchemyError as exc:
            LOGGER.warning("Lease recovery skipped due to database error: %s", exc)
        return recovered_count

    def cleanup_expired_artifacts(self, *, batch_limit: Optional[int] = None) -> int:
        """Delete bounded batch of expired artifacts not tied to active queued/running jobs."""
        limit = batch_limit or self.settings.research_cleanup_batch_limit
        cleaned = 0
        candidate_job_ids: set[uuid.UUID] = set()
        try:
            with self.session_factory() as db:
                now = _db_utcnow(db)
                stmt = (
                    select(ResearchArtifact)
                    .join(ResearchJob, ResearchArtifact.job_id == ResearchJob.id)
                    .where(
                        ResearchArtifact.expires_at.is_not(None),
                        ResearchArtifact.expires_at <= now,
                        ResearchJob.status.notin_(("queued", "running")),
                    )
                    .order_by(ResearchArtifact.expires_at.asc())
                    .limit(limit)
                )
                rows = list(db.scalars(stmt))
                for row in rows:
                    try:
                        self.storage.delete_object(row.storage_rel_path)
                    except OSError as exc:
                        LOGGER.warning("Failed to remove expired artifact file for %s: %s", row.id, exc)
                    except Exception as exc:
                        LOGGER.warning("Unexpected artifact path cleanup error for %s: %s", row.id, exc)
                    candidate_job_ids.add(row.job_id)
                    db.delete(row)
                    cleaned += 1
                if cleaned:
                    db.commit()

            if self.storage.backend_name == "local":
                for jid in candidate_job_ids:
                    self._prune_empty_job_dirs(jid)
        except SQLAlchemyError as exc:
            LOGGER.warning("Periodic artifact cleanup failed on database query: %s", exc)
        return cleaned

    def _prune_empty_job_dirs(self, job_id: uuid.UUID) -> None:
        try:
            job_dir = safe_resolve_storage_path(self.storage_root, f"jobs/{job_id}")
            art_dir = job_dir / "artifacts"
            if art_dir.is_dir() and not any(art_dir.iterdir()):
                art_dir.rmdir()
            if job_dir.is_dir() and not any(job_dir.iterdir()):
                job_dir.rmdir()
        except Exception:
            pass

    def submit_job(
        self,
        *,
        user: User,
        api_key_id: Optional[uuid.UUID],
        request_id: str,
        job_type: str,
        parameters: dict,
        staged_input_bytes: Optional[bytes] = None,
        staged_input_filename: str = "input.zip",
    ) -> ResearchJob:
        """Atomically enforce per-user quotas (under row/user lock) and stage a queued job."""
        job_id = uuid.uuid4()
        rel_workspace = f"jobs/{job_id}/workspace"
        input_key = f"{rel_workspace}/inputs/{staged_input_filename}"

        user_lock = self._get_user_quota_lock(user.id)
        with user_lock:
            with self.session_factory() as db:
                now = _db_utcnow(db)
                dialect = db.bind.dialect.name if db.bind is not None else "sqlite"
                if dialect == "postgresql":
                    # Lock owner user row to serialize concurrent submissions per user across instances
                    db.scalar(select(User.id).where(User.id == user.id).with_for_update())

                queued_count = int(
                    db.scalar(
                        select(func.count())
                        .select_from(ResearchJob)
                        .where(ResearchJob.user_id == user.id, ResearchJob.status == "queued")
                    )
                    or 0
                )
                if queued_count >= self.settings.research_max_user_queued_jobs:
                    raise QuotaExceededError(
                        f"Queued job limit reached ({self.settings.research_max_user_queued_jobs}). "
                        "Wait for pending jobs to start or cancel unneeded jobs."
                    )

                active_count = int(
                    db.scalar(
                        select(func.count())
                        .select_from(ResearchJob)
                        .where(ResearchJob.user_id == user.id, ResearchJob.status == "running")
                    )
                    or 0
                )
                if active_count >= self.settings.research_max_user_active_jobs:
                    raise QuotaExceededError(
                        f"Active running job limit reached ({self.settings.research_max_user_active_jobs})."
                    )

                retained_bytes = int(
                    db.scalar(
                        select(func.coalesce(func.sum(ResearchArtifact.size_bytes), 0)).where(
                            ResearchArtifact.user_id == user.id,
                            (
                                ResearchArtifact.expires_at.is_(None)
                                | (ResearchArtifact.expires_at > now)
                            ),
                        )
                    )
                    or 0
                )
                if retained_bytes >= self.settings.research_max_user_artifact_bytes:
                    raise QuotaExceededError("Retained artifact storage quota exceeded for this account.")

                staged_uploaded = False
                try:
                    job_params = dict(parameters or {})
                    if staged_input_bytes is not None:
                        stored_input = self.storage.put_bytes(
                            input_key,
                            staged_input_bytes,
                            content_type="application/zip",
                            metadata={
                                "user_id": str(user.id),
                                "job_id": str(job_id),
                                "job_type": job_type,
                            },
                        )
                        staged_uploaded = True
                        job_params.setdefault("_staged_input_sha256", stored_input.sha256)

                    job = ResearchJob(
                        id=job_id,
                        user_id=user.id,
                        api_key_id=api_key_id,
                        request_id=request_id,
                        job_type=job_type,
                        status="queued",
                        progress_percent=0.0,
                        current_stage="queued",
                        cancel_requested=False,
                        attempt_count=0,
                        max_attempts=2,
                        parameters=job_params,
                        workspace_rel_dir=rel_workspace,
                        created_at=now,
                        expires_at=now + timedelta(hours=self.settings.research_artifact_ttl_hours),
                    )
                    db.add(job)
                    db.commit()
                    db.refresh(job)
                except Exception:
                    db.rollback()
                    if staged_uploaded:
                        try:
                            self.storage.delete_prefix(f"{rel_workspace}/")
                        except Exception:
                            pass
                    raise

        self.wake()
        return job

    def get_job_for_user(self, db: Session, *, job_id: uuid.UUID, user: User) -> ResearchJob:
        job = db.scalar(select(ResearchJob).where(ResearchJob.id == job_id))
        if job is None:
            raise ResourceNotFoundError(f"Research job '{job_id}' was not found.")
        if job.user_id != user.id and user.role != "admin":
            raise AuthorizationError("You do not have permission to access this research job.")
        _ = job.artifacts
        return job

    def request_cancel(self, db: Session, *, job_id: uuid.UUID, user: User) -> ResearchJob:
        job = self.get_job_for_user(db, job_id=job_id, user=user)
        if job.status in {"completed", "failed"}:
            raise ConflictError(f"Cannot cancel job in terminal status '{job.status}'.")
        if job.status == "cancelled":
            return job

        now = _db_utcnow(db)
        job.cancel_requested = True
        should_cleanup_inputs = False
        if job.status == "queued":
            res = db.execute(
                update(ResearchJob)
                .where(ResearchJob.id == job.id, ResearchJob.status == "queued")
                .values(
                    status="cancelled",
                    cancel_requested=True,
                    current_stage="cancelled",
                    completed_at=now,
                    lease_expires_at=None,
                )
            )
            should_cleanup_inputs = res.rowcount == 1
        else:
            db.execute(
                update(ResearchJob)
                .where(ResearchJob.id == job.id)
                .values(cancel_requested=True)
            )
            if job.workspace_rel_dir and self.storage.backend_name == "local":
                try:
                    ws = safe_resolve_storage_path(self.storage_root, job.workspace_rel_dir)
                    ws.mkdir(parents=True, exist_ok=True)
                    (ws / "CANCELLED").write_text("1", encoding="utf-8")
                except Exception:
                    pass
        db.commit()
        if should_cleanup_inputs:
            self._cleanup_job_inputs(job)
        db.refresh(job)

        with self._lock:
            ev = self._cancel_events.get(job_id)
            if ev is not None:
                ev.set()
        return job

    def get_artifact_for_user(
        self,
        db: Session,
        *,
        job_id: uuid.UUID,
        artifact_id: uuid.UUID,
        user: User,
    ) -> tuple[ResearchArtifact, StorageBackend]:
        self.get_job_for_user(db, job_id=job_id, user=user)
        artifact = db.scalar(
            select(ResearchArtifact).where(
                ResearchArtifact.id == artifact_id,
                ResearchArtifact.job_id == job_id,
            )
        )
        if artifact is None:
            raise ResourceNotFoundError(f"Artifact '{artifact_id}' was not found for job '{job_id}'.")
        validate_job_storage_key(artifact.storage_rel_path, job_id=job_id, allowed_area="artifacts")
        if not self.storage.exists(artifact.storage_rel_path):
            raise ResourceNotFoundError("Artifact file is no longer available in private storage.")
        return artifact, self.storage

    def _run_periodic_maintenance(self) -> None:
        now_mono = time.monotonic()
        if (now_mono - self._last_maintenance_monotonic) < self.settings.research_cleanup_interval_seconds:
            return
        self._last_maintenance_monotonic = now_mono
        self.recover_stale_jobs()
        self.cleanup_expired_artifacts()
        self.storage.cleanup_stale_multipart_uploads(
            prefix="jobs/",
            older_than_seconds=self.settings.s3_stale_multipart_hours * 3600,
        )

    def _dispatch_loop(self) -> None:
        is_memory_sqlite = self.settings.database_url in ("sqlite://", "sqlite:///:memory:")
        while not self._stop_event.is_set():
            try:
                if is_memory_sqlite and not self._wake_event.is_set():
                    self._wake_event.wait()
                if self._stop_event.is_set():
                    break

                self._prune_completed_futures()
                if not is_memory_sqlite:
                    self._run_periodic_maintenance()

                with self._lock:
                    active_count = len(self._active_futures)
                capacity = self.settings.research_worker_concurrency - active_count
                dispatched_any = False
                for _ in range(max(0, capacity)):
                    claimed_id = self._claim_next_job()
                    if claimed_id is None:
                        break
                    dispatched_any = True
                    self._launch_job_future(claimed_id)
                if not dispatched_any:
                    if is_memory_sqlite:
                        self._wake_event.clear()
                    else:
                        self._wake_event.wait(timeout=0.25)
                        self._wake_event.clear()
            except Exception as exc:
                LOGGER.warning("Research dispatcher transient error (will retry): %s", exc)
                self._wake_event.wait(timeout=0.5)
                self._wake_event.clear()

    def _prune_completed_futures(self) -> None:
        with self._lock:
            done_ids = [jid for jid, fut in self._active_futures.items() if fut.done()]
            for jid in done_ids:
                self._active_futures.pop(jid, None)
                self._cancel_events.pop(jid, None)

    def _claim_next_job(self) -> Optional[uuid.UUID]:
        """Atomically claim one queued job using PostgreSQL SKIP LOCKED + conditional CAS + lease."""
        with self.session_factory() as db:
            dialect = db.bind.dialect.name if db.bind is not None else "sqlite"
            now = _db_utcnow(db)
            lease_exp = now + timedelta(seconds=self.settings.research_lease_seconds)

            stmt = (
                select(ResearchJob.id)
                .where(ResearchJob.status == "queued", ResearchJob.cancel_requested.is_(False))
                .order_by(ResearchJob.created_at.asc())
                .limit(1)
            )
            if dialect == "postgresql":
                stmt = stmt.with_for_update(skip_locked=True)

            candidate_id = db.scalar(stmt)
            if candidate_id is None:
                return None

            res = db.execute(
                update(ResearchJob)
                .where(
                    ResearchJob.id == candidate_id,
                    ResearchJob.status == "queued",
                    ResearchJob.cancel_requested.is_(False),
                )
                .values(
                    status="running",
                    worker_id=self.worker_id,
                    worker_pid=None,
                    started_at=now,
                    heartbeat_at=now,
                    lease_expires_at=lease_exp,
                    attempt_count=ResearchJob.attempt_count + 1,
                    current_stage="starting",
                )
            )
            db.commit()
            if res.rowcount != 1:
                return None
            return candidate_id

    def claim_and_run_once_for_tests(self) -> Optional[uuid.UUID]:
        """Synchronously claim and supervise one queued job (deterministic test helper)."""
        claimed = self._claim_next_job()
        if claimed is None:
            return None
        cancel_ev = threading.Event()
        with self._lock:
            self._cancel_events[claimed] = cancel_ev
        try:
            self._supervise_job(claimed, cancel_ev)
        finally:
            with self._lock:
                self._cancel_events.pop(claimed, None)
        return claimed

    def _launch_job_future(self, job_id: uuid.UUID) -> None:
        if self._executor is None:
            return
        cancel_ev = threading.Event()
        with self._lock:
            self._cancel_events[job_id] = cancel_ev
        fut = self._executor.submit(self._supervise_job, job_id, cancel_ev)
        with self._lock:
            self._active_futures[job_id] = fut

    def _supervise_job(self, job_id: uuid.UUID, cancel_ev: threading.Event) -> None:
        """Supervise a claimed job with isolated process timeout, lease heartbeat, and cleanup."""
        try:
            if self.settings.research_worker_execution_mode == "process":
                self._supervise_process_job(job_id, cancel_ev)
            else:
                self._execute_in_thread_mode(job_id, cancel_ev)
        finally:
            with self._lock:
                self._active_futures.pop(job_id, None)
                self._cancel_events.pop(job_id, None)

    def _renew_lease(self, job_id: uuid.UUID) -> bool:
        """Renew worker lease atomically; returns False if ownership was lost or job cancelled."""
        try:
            with self.session_factory() as db:
                now = _db_utcnow(db)
                lease_exp = now + timedelta(seconds=self.settings.research_lease_seconds)
                res = db.execute(
                    update(ResearchJob)
                    .where(
                        ResearchJob.id == job_id,
                        ResearchJob.status == "running",
                        ResearchJob.worker_id == self.worker_id,
                    )
                    .values(heartbeat_at=now, lease_expires_at=lease_exp)
                )
                cancel_flag = db.scalar(
                    select(ResearchJob.cancel_requested).where(ResearchJob.id == job_id)
                )
                db.commit()
                if cancel_flag:
                    return False
                return res.rowcount == 1
        except SQLAlchemyError as exc:
            LOGGER.warning("Transient DB failure renewing lease for job %s: %s", job_id, exc)
            return True  # Allow bounded grace before lease actually expires

    def _build_subprocess_eval_meta(
        self,
        *,
        registered: RegisteredModel,
        workspace_path: Path,
    ) -> dict:
        import torch

        spec = registered.spec
        if spec.backend == "pytorch_mock" or spec.source_reference == "unit-test-in-memory":
            snap_path = workspace_path / "mock_model_snapshot.pt"
            scripted = torch.jit.script(registered.module.cpu())
            scripted.save(str(snap_path))
            utils = load_inference_utils(self.settings.deploy_dir)
            snap_sha = utils.compute_file_sha256(str(snap_path))
            pp = spec.preprocess_cfg
            return {
                "kind": "staged_torchscript",
                "snapshot_path": str(snap_path),
                "snapshot_sha256": snap_sha,
                "model_id": spec.model_id,
                "display_name": spec.display_name,
                "architecture": spec.architecture,
                "task": spec.task,
                "backend": spec.backend,
                "version": spec.version,
                "num_classes": spec.num_classes,
                "labels": spec.labels,
                "label_mapping_verified": spec.label_mapping_verified,
                "preprocess_description": spec.preprocess_description,
                "source_reference": spec.source_reference,
                "expected_sha256": spec.expected_sha256,
                "actual_sha256": spec.actual_sha256,
                "sha256_verified": spec.sha256_verified,
                "notes": spec.notes,
                "preprocess_cfg": {
                    "image_size": pp.image_size,
                    "resize_size": pp.resize_size,
                    "mode": pp.mode,
                    "normalize_mode": pp.normalize_mode,
                    "mean": list(pp.mean),
                    "std": list(pp.std),
                },
            }

        return {"kind": "registry", "model_id": spec.model_id}

    def _subprocess_settings_overrides(self) -> dict:
        s = self.settings
        return {
            "app_env": s.app_env,
            "repo_root": str(s.repo_root),
            "research_storage_dir": str(s.resolved_research_storage_dir),
            "model_path": s.model_path,
            "model_sha256": s.model_sha256,
            "model_id": s.model_id,
            "model_display_name": s.model_display_name,
            "model_architecture": s.model_architecture,
            "model_labels_path": s.model_labels_path,
            "model_labels_verified": s.model_labels_verified,
            "model_num_classes": s.model_num_classes,
            "enable_repo_verified_model": s.enable_repo_verified_model,
            "verify_sha256": s.verify_sha256,
            "torch_device": s.torch_device,
            "preprocess_mode": s.preprocess_mode,
            "image_size": s.image_size,
            "resize_size": s.resize_size,
            "normalize_mode": s.normalize_mode,
            "mean": s.mean,
            "std": s.std,
            "max_upload_bytes": s.max_upload_bytes,
            "max_image_pixels": s.max_image_pixels,
            "max_image_dimension": s.max_image_dimension,
            "min_image_dimension": s.min_image_dimension,
            "research_max_archive_bytes": s.research_max_archive_bytes,
            "research_max_archive_uncompressed_bytes": s.research_max_archive_uncompressed_bytes,
            "research_max_archive_files": s.research_max_archive_files,
            "research_max_pop_size": s.research_max_pop_size,
            "research_max_iterations": s.research_max_iterations,
            "research_max_opt_images": s.research_max_opt_images,
            "research_max_eval_images": s.research_max_eval_images,
        }

    def _supervise_process_job(self, job_id: uuid.UUID, cancel_ev: threading.Event) -> None:
        t0 = time.perf_counter()
        with self.session_factory() as db:
            job = db.scalar(select(ResearchJob).where(ResearchJob.id == job_id))
            if job is None or job.status != "running" or job.worker_id != self.worker_id:
                return
            job_type = job.job_type
            params_dict = dict(job.parameters or {})
            workspace_rel = job.workspace_rel_dir
            owner_user_id = job.user_id

        if not workspace_rel:
            self._mark_job_failed(job_id, error_code="missing_workspace", error_message="Job workspace is unavailable.")
            return

        input_key = f"{workspace_rel}/inputs/input.zip"
        expected_input_sha = params_dict.pop("_staged_input_sha256", None)
        local_scratch = Path(tempfile.mkdtemp(prefix=f"sc-job-{job_id}-"))
        if sys.platform != "win32":
            try:
                os.chmod(local_scratch, 0o700)
            except OSError:
                pass
        input_zip = local_scratch / "inputs" / "input.zip"
        extracted_dir = local_scratch / "extracted"
        output_dir = local_scratch / "outputs"
        child_tmp_dir = local_scratch / "tmp"
        cancel_file = local_scratch / "CANCELLED"
        spec_path = local_scratch / "worker_spec.json"

        proc: Optional[subprocess.Popen] = None
        clean_terminal_storage = False
        try:
            self.storage.download_to_file(
                input_key,
                input_zip,
                expected_sha256=str(expected_input_sha) if expected_input_sha else None,
                expected_user_id=owner_user_id,
                expected_job_id=job_id,
            )

            eval_model_meta = None
            if job_type == "evaluation":
                registered = self.model_registry.get_verified(params_dict.get("model_id"))
                eval_model_meta = self._build_subprocess_eval_meta(
                    registered=registered,
                    workspace_path=local_scratch,
                )

            worker_spec = {
                "job_id": str(job_id),
                "job_type": job_type,
                "parameters": params_dict,
                "input_zip": str(input_zip),
                "extracted_dir": str(extracted_dir),
                "output_dir": str(output_dir),
                "cancel_file": str(cancel_file),
                "memory_limit_mb": self.settings.research_process_memory_limit_mb,
                "settings_overrides": self._subprocess_settings_overrides(),
                "eval_model": eval_model_meta,
            }
            spec_path.write_text(json.dumps(worker_spec), encoding="utf-8")

            child_env = build_child_process_env(child_tmp_dir=child_tmp_dir)
            popen_kwargs: Dict[str, object] = {
                "stdout": subprocess.PIPE,
                "stderr": subprocess.PIPE,
                "text": True,
                "cwd": str(self.settings.repo_root),
                "env": child_env,
                "shell": False,
            }
            if sys.platform == "win32":
                popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
            else:
                popen_kwargs["start_new_session"] = True

            proc = subprocess.Popen(
                [sys.executable, "-m", "api.app.research.worker_process", "--spec", str(spec_path)],
                **popen_kwargs,
            )

            with self.session_factory() as db:
                db.execute(
                    update(ResearchJob)
                    .where(ResearchJob.id == job_id, ResearchJob.worker_id == self.worker_id)
                    .values(worker_pid=proc.pid)
                )
                db.commit()

            def _read_stdout_progress() -> None:
                if proc is None or proc.stdout is None:
                    return
                skip_overflow = False
                while True:
                    raw_line = proc.stdout.readline(4096)
                    if not raw_line:
                        break
                    if skip_overflow:
                        if raw_line.endswith("\n"):
                            skip_overflow = False
                        continue
                    if len(raw_line) >= 4096 and not raw_line.endswith("\n"):
                        skip_overflow = True
                        continue
                    line = raw_line.strip()
                    if not line:
                        continue
                    try:
                        msg = json.loads(line)
                        if msg.get("type") == "progress":
                            self._update_progress(job_id, float(msg["pct"]), str(msg["stage"]))
                    except Exception:
                        pass

            stderr_tail: deque[str] = deque(maxlen=16)

            def _drain_stderr_bounded() -> None:
                if proc is None or proc.stderr is None:
                    return
                try:
                    while True:
                        raw_line = proc.stderr.readline(4096)
                        if not raw_line:
                            break
                        trimmed = raw_line.strip()[:200]
                        if trimmed:
                            stderr_tail.append(trimmed)
                except Exception:
                    pass

            reader = threading.Thread(target=_read_stdout_progress, daemon=True)
            stderr_reader = threading.Thread(target=_drain_stderr_bounded, daemon=True)
            reader.start()
            stderr_reader.start()

            deadline = time.monotonic() + self.settings.research_job_timeout_seconds
            hb_period = min(
                self.settings.research_heartbeat_interval_seconds,
                max(0.2, self.settings.research_lease_seconds / 3.0),
            )
            next_hb = time.monotonic() + hb_period
            timed_out = False
            cancelled = False
            shutdown_interrupted = False

            while proc.poll() is None:
                now_mono = time.monotonic()
                if now_mono >= deadline:
                    timed_out = True
                    try:
                        cancel_file.write_text("1", encoding="utf-8")
                    except Exception:
                        pass
                    _terminate_process_tree(proc, self.settings.research_timeout_grace_seconds)
                    break

                if cancel_ev.is_set() or (
                    self.storage.backend_name == "local"
                    and (self.storage_root / workspace_rel / "CANCELLED").is_file()
                ):
                    cancelled = True
                    try:
                        cancel_file.write_text("1", encoding="utf-8")
                    except Exception:
                        pass
                    _terminate_process_tree(proc, self.settings.research_timeout_grace_seconds)
                    break

                if self._stop_event.is_set():
                    shutdown_interrupted = True
                    try:
                        cancel_file.write_text("1", encoding="utf-8")
                    except Exception:
                        pass
                    _terminate_process_tree(proc, self.settings.research_timeout_grace_seconds)
                    break

                if now_mono >= next_hb:
                    if not self._renew_lease(job_id):
                        cancelled = True
                        try:
                            cancel_file.write_text("1", encoding="utf-8")
                        except Exception:
                            pass
                        _terminate_process_tree(proc, self.settings.research_timeout_grace_seconds)
                        break
                    next_hb = now_mono + hb_period

                time.sleep(0.05)

            reader.join(timeout=2.0)
            stderr_reader.join(timeout=2.0)
            del stderr_tail
            child_terminated = proc.poll() is not None
            if not child_terminated:
                child_terminated = _terminate_process_tree(proc, self.settings.research_timeout_grace_seconds)

            if not child_terminated:
                LOGGER.error(
                    "Child process (pid=%s) for job %s did not terminate; retaining lease until expiry.",
                    proc.pid,
                    job_id,
                )
                return

            if timed_out:
                clean_terminal_storage = True
                self._mark_job_failed(
                    job_id,
                    error_code="job_timeout",
                    error_message="Research job exceeded maximum execution time limit and process was terminated.",
                )
                return

            if cancelled or cancel_ev.is_set() or proc.returncode == 3:
                clean_terminal_storage = True
                self._mark_job_cancelled(job_id)
                return

            if shutdown_interrupted:
                self._requeue_interrupted_job(job_id)
                return

            if proc.returncode == 0 and (output_dir / "worker_output.json").is_file():
                out_payload = json.loads((output_dir / "worker_output.json").read_text(encoding="utf-8"))
                artifacts = [
                    ArtifactWriteSpec(
                        artifact_type=a["artifact_type"],
                        filename=a["filename"],
                        content_type=a["content_type"],
                        data=Path(a["file_path"]).read_bytes(),
                    )
                    for a in out_payload.get("artifacts", [])
                ]
                duration_ms = round((time.perf_counter() - t0) * 1000.0, 3)
                committed = self._commit_completed_job(
                    job_id=job_id,
                    result_summary=out_payload["result_summary"],
                    artifacts=artifacts,
                    eval_payload_dict=out_payload.get("eval_payload"),
                    duration_ms=duration_ms,
                )
                clean_terminal_storage = committed
                if not committed:
                    LOGGER.error(
                        "Exhausted DB retries committing completed job %s; preserving staged inputs for lease recovery.",
                        job_id,
                    )
                return

            err_code = "job_execution_error"
            err_msg = "Isolated worker process failed to complete research job."
            err_file = output_dir / "worker_error.json"
            if err_file.is_file():
                err_obj = json.loads(err_file.read_text(encoding="utf-8"))
                err_code = str(err_obj.get("error_code", err_code))
                err_msg = str(err_obj.get("error_message", err_msg))
            clean_terminal_storage = True
            self._mark_job_failed(job_id, error_code=err_code, error_message=err_msg)
        except Exception as exc:
            err_code = getattr(exc, "error_code", "job_execution_error")
            err_msg = getattr(exc, "message", None) or "Research job supervision failed."
            LOGGER.warning("Research job %s supervision failure (%s): %s", job_id, err_code, exc)
            if proc is not None and proc.poll() is None:
                if not _terminate_process_tree(proc, 0.5):
                    LOGGER.error("Child process (pid=%s) survived cleanup; retaining lease.", proc.pid)
                    return
            clean_terminal_storage = True
            self._mark_job_failed(job_id, error_code=err_code, error_message=err_msg)
        finally:
            safe_remove_directory(local_scratch)
            if clean_terminal_storage:
                try:
                    self.storage.delete_prefix(f"{workspace_rel}/")
                except Exception:
                    pass

    def _execute_in_thread_mode(self, job_id: uuid.UUID, cancel_ev: threading.Event) -> None:
        """Fallback in-process mode explicitly selected only when configured to `thread`."""
        t0 = time.perf_counter()
        with self.session_factory() as db:
            job = db.scalar(select(ResearchJob).where(ResearchJob.id == job_id))
            if job is None or job.status != "running" or job.worker_id != self.worker_id:
                return
            job_type = job.job_type
            params_dict = dict(job.parameters or {})
            workspace_rel = job.workspace_rel_dir
            owner_user_id = job.user_id

        if not workspace_rel:
            self._mark_job_failed(job_id, error_code="missing_workspace", error_message="Job workspace is unavailable.")
            return

        input_key = f"{workspace_rel}/inputs/input.zip"
        expected_input_sha = params_dict.pop("_staged_input_sha256", None)
        local_scratch = Path(tempfile.mkdtemp(prefix=f"sc-thread-{job_id}-"))
        extracted_dir = local_scratch / "extracted"

        try:
            raw_zip = self.storage.read_bytes(
                input_key,
                expected_sha256=str(expected_input_sha) if expected_input_sha else None,
                expected_user_id=owner_user_id,
                expected_job_id=job_id,
            )

            def _check_cancel() -> bool:
                return cancel_ev.is_set() or self._stop_event.is_set() or not self._renew_lease(job_id)

            def _progress(pct: float, stage: str) -> None:
                self._update_progress(job_id, pct, stage)

            artifacts: List[ArtifactWriteSpec] = []
            result_summary: dict = {}
            eval_payload_dict = None

            if job_type == "enhancement_batch":
                staged = extract_and_validate_image_zip(
                    raw_zip_bytes=raw_zip,
                    dest_dir=extracted_dir,
                    image_service=self.image_service,
                    settings=self.settings,
                    max_files=self.settings.research_max_archive_files,
                    preserve_subdirs=True,
                )
                enh_params = EnhancementParametersInput.model_validate(params_dict["parameters"])
                result_summary, artifacts = execute_batch_enhancement_job(
                    staged_files=staged,
                    params_schema=enh_params,
                    preset_id=params_dict.get("preset_id"),
                    seed=int(params_dict.get("seed", 42)),
                    check_cancelled=_check_cancel,
                    on_progress=_progress,
                )
            elif job_type == "optimization":
                staged = extract_and_validate_image_zip(
                    raw_zip_bytes=raw_zip,
                    dest_dir=extracted_dir,
                    image_service=self.image_service,
                    settings=self.settings,
                    max_files=self.settings.research_max_opt_images,
                    preserve_subdirs=False,
                )
                opt_params = OptimizationRequestParameters.model_validate(params_dict)
                result_summary, artifacts = execute_optimization_job(
                    staged_files=staged,
                    params=opt_params,
                    check_cancelled=_check_cancel,
                    on_progress=_progress,
                )
            elif job_type == "evaluation":
                registered = self.model_registry.get_verified(params_dict.get("model_id"))
                staged = extract_and_validate_image_zip(
                    raw_zip_bytes=raw_zip,
                    dest_dir=extracted_dir,
                    image_service=self.image_service,
                    settings=self.settings,
                    max_files=self.settings.research_max_eval_images,
                    preserve_subdirs=True,
                )
                dataset = organize_labeled_evaluation_dataset(
                    staged,
                    expected_num_classes=registered.spec.num_classes,
                    expected_labels=registered.spec.labels,
                )
                protocol = EvaluationProtocolInput.model_validate(params_dict["protocol"])
                eval_payload, artifacts = execute_evaluation_job(
                    job_id=job_id,
                    registered_model=registered,
                    dataset=dataset,
                    protocol=protocol,
                    settings=self.settings,
                    check_cancelled=_check_cancel,
                    on_progress=_progress,
                )
                eval_payload_dict = eval_payload.model_dump(mode="json")
                result_summary = eval_payload_dict

            self._commit_completed_job(
                job_id=job_id,
                result_summary=result_summary,
                artifacts=artifacts,
                eval_payload_dict=eval_payload_dict,
                duration_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            )
        except JobCancelledSignal:
            self._mark_job_cancelled(job_id)
        except Exception as exc:
            err_code = getattr(exc, "error_code", "job_execution_error")
            err_msg = getattr(exc, "message", None) or "Research job execution failed."
            self._mark_job_failed(job_id, error_code=err_code, error_message=err_msg)
        finally:
            safe_remove_directory(local_scratch)
            try:
                self.storage.delete_prefix(f"{workspace_rel}/")
            except Exception:
                pass

    def _update_progress(self, job_id: uuid.UUID, pct: float, stage: str) -> None:
        try:
            with self.session_factory() as db:
                now = _db_utcnow(db)
                lease_exp = now + timedelta(seconds=self.settings.research_lease_seconds)
                db.execute(
                    update(ResearchJob)
                    .where(
                        ResearchJob.id == job_id,
                        ResearchJob.status == "running",
                        ResearchJob.worker_id == self.worker_id,
                    )
                    .values(
                        progress_percent=min(99.0, max(0.0, float(pct))),
                        current_stage=stage[:120],
                        heartbeat_at=now,
                        lease_expires_at=lease_exp,
                    )
                )
                db.commit()
        except SQLAlchemyError as exc:
            LOGGER.warning("Transient DB failure updating progress for %s: %s", job_id, exc)

    def _commit_completed_job(
        self,
        *,
        job_id: uuid.UUID,
        result_summary: dict,
        artifacts: List[ArtifactWriteSpec],
        eval_payload_dict: Optional[dict],
        duration_ms: float,
    ) -> bool:
        """Persist completion, artifacts, and EvaluationRun atomically with transient DB retry."""
        for attempt in range(3):
            uploaded_keys: List[str] = []
            try:
                with self.session_factory() as db:
                    now = _db_utcnow(db)
                    job = db.scalar(select(ResearchJob).where(ResearchJob.id == job_id))
                    if job is None or job.status != "running" or job.worker_id != self.worker_id:
                        return True
                    if job.cancel_requested:
                        job.status = "cancelled"
                        job.current_stage = "cancelled"
                        job.completed_at = now
                        job.lease_expires_at = None
                        job.worker_pid = None
                        db.commit()
                        return True

                    self._store_artifacts(db, job=job, specs=artifacts, uploaded_keys=uploaded_keys)
                    if eval_payload_dict is not None:
                        proto = eval_payload_dict["protocol"]
                        db.add(
                            EvaluationRun(
                                id=uuid.UUID(eval_payload_dict["evaluation_run_id"]),
                                job_id=job.id,
                                user_id=job.user_id,
                                model_id=eval_payload_dict["model_id"],
                                model_architecture=eval_payload_dict["model_architecture"],
                                checkpoint_sha256=eval_payload_dict["checkpoint_sha256"],
                                dataset_id=proto["dataset_id"],
                                dataset_sha256=eval_payload_dict["dataset_sha256"],
                                num_classes=len(eval_payload_dict["classes"]),
                                class_names=eval_payload_dict["classes"],
                                split_protocol=proto["split_protocol"],
                                evaluation_split=proto["evaluation_split"],
                                preprocessing=proto["preprocessing"],
                                stochastic_val_aug=bool(proto["stochastic_val_aug"]),
                                num_samples=int(eval_payload_dict["num_samples"]),
                                accuracy=float(eval_payload_dict["accuracy"]),
                                macro_precision=float(eval_payload_dict["macro_precision"]),
                                macro_recall=float(eval_payload_dict["macro_recall"]),
                                macro_f1=float(eval_payload_dict["macro_f1"]),
                                weighted_f1=float(eval_payload_dict["weighted_f1"]),
                                roc_auc=eval_payload_dict.get("roc_auc"),
                                sensitivity=eval_payload_dict.get("sensitivity"),
                                specificity=eval_payload_dict.get("specificity"),
                                inference_seconds=float(eval_payload_dict["inference_seconds"]),
                                metrics_payload=eval_payload_dict,
                            )
                        )

                    job.status = "completed"
                    job.progress_percent = 100.0
                    job.current_stage = "completed"
                    job.result_summary = result_summary
                    job.execution_duration_ms = duration_ms
                    job.completed_at = now
                    job.heartbeat_at = now
                    job.lease_expires_at = None
                    job.worker_pid = None
                    db.commit()
                    return True
            except OperationalError as exc:
                for key in uploaded_keys:
                    try:
                        self.storage.delete_object(key)
                    except Exception:
                        pass
                LOGGER.warning("DB OperationalError committing job %s (attempt %d/3): %s", job_id, attempt + 1, exc)
                time.sleep(0.25 * (attempt + 1))
            except Exception:
                for key in uploaded_keys:
                    try:
                        self.storage.delete_object(key)
                    except Exception:
                        pass
                raise
        return False

    def _mark_job_cancelled(self, job_id: uuid.UUID) -> None:
        try:
            with self.session_factory() as db:
                now = _db_utcnow(db)
                db.execute(
                    update(ResearchJob)
                    .where(
                        ResearchJob.id == job_id,
                        ResearchJob.status.in_(("queued", "running")),
                        (ResearchJob.worker_id == self.worker_id) | ResearchJob.worker_id.is_(None),
                    )
                    .values(
                        status="cancelled",
                        current_stage="cancelled",
                        completed_at=now,
                        lease_expires_at=None,
                        worker_pid=None,
                    )
                )
                db.commit()
        except SQLAlchemyError as exc:
            LOGGER.warning("Transient DB failure marking job %s cancelled: %s", job_id, exc)

    def _mark_job_failed(self, job_id: uuid.UUID, *, error_code: str, error_message: str) -> None:
        try:
            with self.session_factory() as db:
                now = _db_utcnow(db)
                res = db.execute(
                    update(ResearchJob)
                    .where(
                        ResearchJob.id == job_id,
                        ResearchJob.status.notin_(tuple(TERMINAL_STATUSES)),
                        (ResearchJob.worker_id == self.worker_id) | ResearchJob.worker_id.is_(None),
                    )
                    .values(
                        status="failed",
                        error_code=error_code[:64],
                        error_message=error_message[:500],
                        current_stage="failed",
                        completed_at=now,
                        lease_expires_at=None,
                        worker_pid=None,
                    )
                )
                job_to_cleanup: Optional[ResearchJob] = None
                if res.rowcount == 1:
                    job_to_cleanup = db.scalar(select(ResearchJob).where(ResearchJob.id == job_id))
                db.commit()
                if job_to_cleanup is not None:
                    self._cleanup_job_inputs(job_to_cleanup)
        except SQLAlchemyError as exc:
            LOGGER.warning("Transient DB failure marking job %s failed: %s", job_id, exc)

    def _requeue_interrupted_job(self, job_id: uuid.UUID) -> None:
        """Safely release lease after worker shutdown once child process has confirmed exit."""
        try:
            with self.session_factory() as db:
                now = _db_utcnow(db)
                job = db.scalar(select(ResearchJob).where(ResearchJob.id == job_id))
                if job is None or job.status != "running" or job.worker_id != self.worker_id:
                    return
                if job.cancel_requested:
                    self._mark_job_cancelled(job_id)
                    return
                if job.attempt_count < job.max_attempts and self._staged_inputs_exist(job):
                    db.execute(
                        update(ResearchJob)
                        .where(
                            ResearchJob.id == job_id,
                            ResearchJob.status == "running",
                            ResearchJob.worker_id == self.worker_id,
                        )
                        .values(
                            status="queued",
                            worker_id=None,
                            worker_pid=None,
                            lease_expires_at=None,
                            current_stage="requeued_on_shutdown",
                        )
                    )
                    db.commit()
                    return
                db.execute(
                    update(ResearchJob)
                    .where(
                        ResearchJob.id == job_id,
                        ResearchJob.status == "running",
                        ResearchJob.worker_id == self.worker_id,
                    )
                    .values(
                        status="failed",
                        error_code="worker_shutdown_interrupted",
                        error_message="Worker shut down and maximum retry attempts were exhausted.",
                        current_stage="failed",
                        completed_at=now,
                        lease_expires_at=None,
                        worker_pid=None,
                    )
                )
                db.commit()
        except SQLAlchemyError as exc:
            LOGGER.warning("Transient DB failure requeuing interrupted job %s: %s", job_id, exc)

    def _staged_inputs_exist(self, job: ResearchJob) -> bool:
        if not job.workspace_rel_dir:
            return False
        try:
            return self.storage.exists(f"{job.workspace_rel_dir}/inputs/input.zip")
        except Exception:
            return False

    def _cleanup_job_inputs(self, job: ResearchJob) -> None:
        if not job.workspace_rel_dir:
            return
        try:
            self.storage.delete_prefix(f"{job.workspace_rel_dir}/")
        except Exception:
            pass

    def _store_artifacts(
        self,
        db: Session,
        *,
        job: ResearchJob,
        specs: List[ArtifactWriteSpec],
        uploaded_keys: Optional[List[str]] = None,
    ) -> None:
        if not specs:
            return
        art_dir_rel = f"jobs/{job.id}/artifacts"
        for spec in specs:
            safe_name = Path(spec.filename).name
            rel_path = f"{art_dir_rel}/{safe_name}"
            stored = self.storage.put_bytes(
                rel_path,
                spec.data,
                content_type=spec.content_type,
                metadata={
                    "user_id": str(job.user_id),
                    "job_id": str(job.id),
                    "artifact_type": spec.artifact_type,
                },
            )
            if uploaded_keys is not None:
                uploaded_keys.append(rel_path)
            db.add(
                ResearchArtifact(
                    job_id=job.id,
                    user_id=job.user_id,
                    artifact_type=spec.artifact_type,
                    filename=safe_name,
                    content_type=spec.content_type,
                    storage_rel_path=rel_path,
                    size_bytes=stored.size_bytes,
                    sha256_checksum=stored.sha256,
                    expires_at=job.expires_at,
                )
            )
