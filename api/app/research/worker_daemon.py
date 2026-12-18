"""Dedicated ECS / container daemon entrypoint for isolated research workers."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import signal
import sys
import threading
import time
from typing import Optional

from api.app.core.config import Settings, get_settings
from api.app.core.logging import configure_logging, get_logger
from api.app.core.secrets import apply_secrets_manager_overrides
from api.app.db.session import check_database_connection, create_db_engine, create_session_factory


LOGGER = get_logger("worker_daemon")


def _write_health_marker(path: Path, payload: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.tmp")
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        os.replace(tmp, path)
    except Exception:
        pass


def check_worker_health(settings: Settings, *, max_age_seconds: float = 30.0) -> int:
    """Exit 0 when worker heartbeat file is fresh and PostgreSQL connectivity succeeds."""
    health_path = settings.research_worker_health_file
    if not health_path.is_file():
        return 1
    try:
        payload = json.loads(health_path.read_text(encoding="utf-8"))
        ts_raw = str(payload.get("timestamp", ""))
        ts = datetime.fromisoformat(ts_raw)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - ts).total_seconds()
        if age > max_age_seconds or not payload.get("running", False):
            return 1
    except Exception:
        return 1

    engine = create_db_engine(settings)
    try:
        return 0 if check_database_connection(engine) else 1
    finally:
        engine.dispose()


def run_worker_daemon(custom_settings: Optional[Settings] = None) -> int:
    """Start standalone research worker loop with SIGTERM/SIGINT graceful lease handoff."""
    if custom_settings is None:
        apply_secrets_manager_overrides()
        settings = get_settings()
    else:
        settings = custom_settings

    settings.validate_runtime_security(role="worker")
    configure_logging(level=settings.log_level, json_format=settings.log_json)

    engine = create_db_engine(settings)
    if not check_database_connection(engine):
        LOGGER.error("Database connectivity check failed on worker startup.")
        engine.dispose()
        return 1

    from api.app.research.job_manager import ResearchJobManager
    from api.app.services.image_service import ImageValidationService
    from api.app.services.model_bootstrap import ensure_model_checkpoint_available
    from api.app.services.model_registry import ModelRegistry

    session_factory = create_session_factory(engine)
    image_service = ImageValidationService(settings=settings)
    model_registry = ModelRegistry(settings)

    try:
        ensure_model_checkpoint_available(settings)
        model_registry.load_and_verify_configured_models()
    except Exception as exc:
        LOGGER.error("Worker checkpoint bootstrap/model verification failed: %s", exc)
        if settings.app_env in ("production", "staging"):
            engine.dispose()
            return 1

    manager = ResearchJobManager(
        settings=settings,
        session_factory=session_factory,
        image_service=image_service,
        model_registry=model_registry,
    )
    stop_signal = threading.Event()

    def _handle_signal(signum: int, frame) -> None:
        del frame
        LOGGER.info("Worker daemon received signal %s; initiating graceful shutdown...", signum)
        stop_signal.set()

    signal.signal(signal.SIGINT, _handle_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_signal)

    LOGGER.info(
        "Starting dedicated research worker daemon (worker_id=%s, concurrency=%d, storage=%s)...",
        manager.worker_id,
        settings.research_worker_concurrency,
        manager.storage.backend_name,
    )
    manager.start()

    try:
        while not stop_signal.is_set():
            dispatcher_alive = (
                manager._dispatcher_thread is not None and manager._dispatcher_thread.is_alive()
            )
            _write_health_marker(
                settings.research_worker_health_file,
                {
                    "worker_id": manager.worker_id,
                    "running": dispatcher_alive,
                    "storage": manager.storage.backend_name,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                },
            )
            stop_signal.wait(timeout=5.0)
    finally:
        _write_health_marker(
            settings.research_worker_health_file,
            {
                "worker_id": manager.worker_id,
                "running": False,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            },
        )
        manager.shutdown()
        model_registry.clear()
        engine.dispose()
        LOGGER.info("Worker daemon shutdown complete (worker_id=%s).", manager.worker_id)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Dedicated research worker daemon.")
    parser.add_argument(
        "--healthcheck",
        action="store_true",
        help="Verify worker heartbeat freshness and database connectivity, then exit.",
    )
    args = parser.parse_args(argv)
    if args.healthcheck:
        apply_secrets_manager_overrides()
        settings = Settings()
        settings.validate_runtime_security(role="worker")
        return check_worker_health(settings)
    return run_worker_daemon()


if __name__ == "__main__":
    sys.exit(main())
