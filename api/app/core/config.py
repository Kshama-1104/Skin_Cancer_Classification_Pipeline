"""Environment-driven configuration for the Skin Cancer Classification Platform API (Phases 1 & 2)."""

from __future__ import annotations

from functools import lru_cache
import ipaddress
from pathlib import Path
import re
import secrets
import tempfile
from typing import List, Optional, Tuple

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

from api.app.core.secrets import apply_secrets_manager_overrides


DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_LOCAL_APP_VERSION = "0.0.0-dev"
VERIFIED_STATE_DICT_REL_PATH = "VIT/vit-87.88%/final_vit_pytorch.pt"
VERIFIED_STATE_DICT_SHA256 = "5768d0cc2816a752db522cbae0216f22b48907f0c521004efc3c274a023b0589"
VERIFIED_TORCHSCRIPT_RELEASE_SHA256 = "0b3587b54eba1e30be58ae0b3c2f8b37fb31bdca7c3163305c42fbc405bb9371"

RESEARCH_DISCLAIMER = (
    "Strictly for academic research and educational use only. "
    "Not a certified medical device and must not be used for clinical diagnosis, "
    "medical screening, or patient care. Confidence values represent model softmax "
    "probabilities on research weights, not clinical diagnostic certainty or medical risk."
)

ALLOWED_JWT_ALGORITHMS = ("HS256",)


class Settings(BaseSettings):
    """Typed runtime settings loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Skin Cancer Classification AI Platform API"
    app_version: str = Field(
        default=DEFAULT_LOCAL_APP_VERSION,
        validation_alias=AliasChoices("APP_VERSION", "app_version"),
    )
    app_env: str = Field(
        default="development",
        validation_alias=AliasChoices("ENVIRONMENT", "APP_ENV"),
        pattern="^(development|test|staging|production)$",
    )
    api_v1_prefix: str = "/api/v1"
    log_level: str = "INFO"
    log_json: bool = False

    host: str = "127.0.0.1"
    port: int = 8000
    cors_origins: str = Field(
        default="http://localhost:3000,http://127.0.0.1:8000",
        validation_alias=AliasChoices("CORS_ALLOWED_ORIGINS", "CORS_ORIGINS"),
    )
    enable_api_docs: Optional[bool] = None
    enable_hsts: bool = False
    hsts_max_age_seconds: int = Field(default=31_536_000, ge=0)

    repo_root: Path = DEFAULT_REPO_ROOT

    # Database (SQLAlchemy 2.x + PostgreSQL / isolated test DB)
    database_url: str = "sqlite:///./api_dev.db"
    db_pool_size: int = Field(default=5, ge=1)
    db_max_overflow: int = Field(default=10, ge=0)
    db_echo: bool = False
    db_ssl_mode: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("DB_SSL_MODE", "PGSSLMODE"),
    )
    db_ssl_root_cert: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("DB_SSL_ROOT_CERT", "PGSSLROOTCERT"),
    )

    # Authentication & JWT configuration (strong ephemeral fallback ONLY outside staging/production)
    jwt_secret_key: str = Field(default_factory=lambda: secrets.token_urlsafe(48))
    jwt_algorithm: str = Field(default="HS256", pattern="^HS256$")
    jwt_issuer: str = "skin-cancer-ai-platform"
    jwt_audience: str = "skin-cancer-ai-api"
    access_token_expire_minutes: int = Field(default=15, ge=1, le=1440)
    refresh_token_expire_days: int = Field(default=7, ge=1, le=90)

    # API Key security & beta registration policy
    api_key_pepper: str = Field(default_factory=lambda: secrets.token_urlsafe(48))
    api_key_prefix: str = "sk_live_"
    allow_unauthenticated_predict_in_dev: bool = False
    allow_public_registration: Optional[bool] = None
    require_email_verification: Optional[bool] = None
    max_active_api_keys_per_user: int = Field(default=10, ge=1, le=100)

    # Rate limiting (PostgreSQL-backed distributed counters + trusted-proxy client IP)
    auth_rate_limit_enabled: bool = True
    auth_rate_limit_requests: int = Field(default=20, ge=1)
    auth_rate_limit_window_seconds: int = Field(default=60, ge=1)
    predict_rate_limit_enabled: bool = True
    predict_rate_limit_requests: int = Field(default=60, ge=1)
    predict_rate_limit_ip_requests: int = Field(default=120, ge=1)
    predict_rate_limit_window_seconds: int = Field(default=60, ge=1)
    api_key_rate_limit_enabled: bool = True
    api_key_rate_limit_requests: int = Field(default=10, ge=1)
    api_key_rate_limit_window_seconds: int = Field(default=60, ge=1)
    rate_limit_fail_closed: bool = True
    rate_limit_cleanup_batch_limit: int = Field(default=200, ge=1, le=5000)
    trusted_proxy_cidrs: str = ""

    # Model loading & optional S3 bootstrap configuration
    model_path: Optional[str] = None
    model_sha256: Optional[str] = None
    model_s3_uri: Optional[str] = None
    model_s3_key: Optional[str] = None
    model_id: str = "scripted_mobilenet_v3_v1"
    model_display_name: str = "MobileNetV3-Large TorchScript (Binary Skin Lesion Classifier)"
    model_architecture: str = "mobilenet_v3_large_256"
    model_labels_path: Optional[str] = None
    model_labels_verified: bool = False
    model_num_classes: int = 2
    enable_repo_verified_model: bool = True
    verify_sha256: bool = True
    torch_device: str = Field(default="cpu", pattern="^(cpu|cuda|auto)$")
    inference_timeout_seconds: float = Field(default=30.0, gt=0.0)

    # Preprocessing configuration matching inference_utils.py
    preprocess_mode: str = Field(default="resize_crop", pattern="^(resize_crop|direct_resize)$")
    image_size: int = Field(default=224, gt=0)
    resize_size: int = Field(default=256, gt=0)
    normalize_mode: str = Field(default="imagenet", pattern="^(imagenet|unit)$")
    mean: str = "0.485,0.456,0.406"
    std: str = "0.229,0.224,0.225"

    # Upload & image security constraints
    max_upload_bytes: int = Field(default=16 * 1024 * 1024, gt=0)
    max_image_pixels: int = Field(default=25_000_000, gt=0)
    max_image_dimension: int = Field(default=8192, gt=0)
    min_image_dimension: int = Field(default=8, gt=0)

    # Phase 3 & 4 research storage, role separation, worker, lease, quota, and resource limits
    research_role_mode: str = Field(default="all", pattern="^(all|api|worker)$")
    enable_embedded_research_worker: Optional[bool] = None
    research_worker_health_file: Path = Field(
        default_factory=lambda: Path(tempfile.gettempdir()) / "skin_cancer_worker_health.json"
    )

    storage_backend: str = Field(default="local", pattern="^(local|s3)$")
    s3_bucket_name: Optional[str] = None
    s3_region: str = Field(
        default="ap-south-1",
        validation_alias=AliasChoices("S3_REGION", "AWS_REGION"),
    )
    s3_key_prefix: str = "research"
    s3_endpoint_url: Optional[str] = None
    s3_force_path_style: bool = False
    s3_access_key_id: Optional[str] = None
    s3_secret_access_key: Optional[str] = None
    s3_use_ssl: bool = True
    s3_sse_algorithm: str = Field(default="AES256", pattern="^(none|AES256|aws:kms)$")
    s3_kms_key_id: Optional[str] = None
    s3_multipart_threshold_bytes: int = Field(default=8 * 1024 * 1024, gt=0)
    s3_multipart_chunk_bytes: int = Field(default=5 * 1024 * 1024, ge=5 * 1024 * 1024)
    s3_stale_multipart_hours: int = Field(default=24, ge=1, le=720)

    aws_secrets_manager_secret_id: Optional[str] = None
    aws_secrets_manager_region: Optional[str] = None

    research_storage_dir: Path = Field(default=Path("api_research_storage"))
    research_worker_execution_mode: str = Field(default="process", pattern="^(process|thread)$")
    research_worker_concurrency: int = Field(default=2, ge=1, le=8)
    research_job_timeout_seconds: float = Field(default=120.0, gt=0.0, le=3600.0)
    research_timeout_grace_seconds: float = Field(default=2.0, ge=0.1, le=30.0)
    research_lease_seconds: float = Field(default=45.0, gt=0.0, le=3600.0)
    research_heartbeat_interval_seconds: float = Field(default=5.0, gt=0.0, le=300.0)
    research_job_stale_seconds: float = Field(default=45.0, gt=0.0)
    research_cleanup_interval_seconds: float = Field(default=300.0, gt=0.0)
    research_cleanup_batch_limit: int = Field(default=50, ge=1, le=500)
    research_artifact_ttl_hours: int = Field(default=24, ge=1, le=720)
    research_process_memory_limit_mb: Optional[int] = Field(default=None, ge=128, le=65536)
    research_max_user_queued_jobs: int = Field(default=5, ge=1, le=100)
    research_max_user_active_jobs: int = Field(default=2, ge=1, le=20)
    research_max_user_artifact_bytes: int = Field(default=128 * 1024 * 1024, gt=0)
    research_rate_limit_enabled: bool = True
    research_rate_limit_requests: int = Field(default=30, ge=1)
    research_rate_limit_window_seconds: int = Field(default=60, ge=1)
    research_max_archive_bytes: int = Field(default=32 * 1024 * 1024, gt=0)
    research_max_archive_uncompressed_bytes: int = Field(default=96 * 1024 * 1024, gt=0)
    research_max_archive_files: int = Field(default=100, ge=1, le=2000)
    research_max_pop_size: int = Field(default=24, ge=4, le=100)
    research_max_iterations: int = Field(default=20, ge=1, le=100)
    research_max_opt_images: int = Field(default=32, ge=1, le=500)
    research_max_eval_images: int = Field(default=200, ge=1, le=2000)

    @field_validator("app_version", mode="before")
    @classmethod
    def _normalize_app_version(cls, value: object) -> str:
        if value is None:
            return DEFAULT_LOCAL_APP_VERSION
        text = str(value).strip()
        return text or DEFAULT_LOCAL_APP_VERSION

    @field_validator("repo_root", mode="before")
    @classmethod
    def _resolve_repo_root(cls, value: str | Path) -> Path:
        return Path(value).resolve()

    @field_validator("trusted_proxy_cidrs", mode="before")
    @classmethod
    def _validate_trusted_proxy_cidrs(cls, value: object) -> str:
        if value is None:
            return ""
        raw = str(value).strip()
        if not raw:
            return ""
        for entry in raw.split(","):
            token = entry.strip()
            if token:
                ipaddress.ip_network(token, strict=False)
        return raw

    @property
    def trusted_proxy_networks(
        self,
    ) -> Tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
        nets: List[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
        for entry in self.trusted_proxy_cidrs.split(","):
            token = entry.strip()
            if token:
                nets.append(ipaddress.ip_network(token, strict=False))
        return tuple(nets)

    @property
    def resolved_research_storage_dir(self) -> Path:
        if self.research_storage_dir.is_absolute():
            return self.research_storage_dir.resolve()
        return (self.repo_root / self.research_storage_dir).resolve()

    @property
    def environment(self) -> str:
        return self.app_env

    @property
    def cors_origin_list(self) -> List[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def deploy_dir(self) -> Path:
        return (self.repo_root / "skin cancer deploy web page").resolve()

    @property
    def effective_api_docs_enabled(self) -> bool:
        if self.enable_api_docs is not None:
            return bool(self.enable_api_docs)
        return self.app_env != "production"

    @property
    def effective_allow_public_registration(self) -> bool:
        if self.allow_public_registration is not None:
            return bool(self.allow_public_registration)
        return self.app_env in ("development", "test")

    @property
    def effective_require_email_verification(self) -> bool:
        if self.require_email_verification is not None:
            return bool(self.require_email_verification)
        return self.app_env in ("staging", "production")

    @property
    def effective_embedded_worker_enabled(self) -> bool:
        if self.research_role_mode == "api":
            return False if self.enable_embedded_research_worker is None else bool(self.enable_embedded_research_worker)
        if self.research_role_mode == "worker":
            return True
        if self.enable_embedded_research_worker is not None:
            return bool(self.enable_embedded_research_worker)
        return True

    def resolve_db_tls_settings(self) -> tuple[Optional[str], Optional[str]]:
        """Resolve effective (sslmode, sslrootcert) across DATABASE_URL query params and settings."""
        url_obj = make_url(self.database_url)
        q_sslmode = url_obj.query.get("sslmode")
        q_rootcert = url_obj.query.get("sslrootcert")

        if isinstance(q_sslmode, (tuple, list)):
            q_sslmode = q_sslmode[-1] if q_sslmode else None
        if isinstance(q_rootcert, (tuple, list)):
            q_rootcert = q_rootcert[-1] if q_rootcert else None

        cfg_sslmode = self.db_ssl_mode.strip() if self.db_ssl_mode and self.db_ssl_mode.strip() else None
        if q_sslmode and cfg_sslmode and q_sslmode != cfg_sslmode:
            raise RuntimeError(
                f"Conflicting PostgreSQL TLS settings: DATABASE_URL sslmode={q_sslmode!r} vs DB_SSL_MODE={cfg_sslmode!r}."
            )
        effective_sslmode = q_sslmode or cfg_sslmode

        cfg_rootcert = (
            self.db_ssl_root_cert.strip()
            if self.db_ssl_root_cert and self.db_ssl_root_cert.strip()
            else None
        )
        if q_rootcert and cfg_rootcert and Path(q_rootcert) != Path(cfg_rootcert):
            raise RuntimeError("Conflicting PostgreSQL sslrootcert between DATABASE_URL and DB_SSL_ROOT_CERT.")
        effective_rootcert = q_rootcert or cfg_rootcert
        return effective_sslmode, effective_rootcert

    def validate_runtime_security(self, *, role: Optional[str] = None) -> None:
        """Fail closed when staging/production runs with weak, placeholder, or unsafe settings."""
        if "*" in self.cors_origin_list:
            raise RuntimeError("Wildcard '*' CORS origins are not permitted.")

        effective_sslmode, effective_rootcert = self.resolve_db_tls_settings()

        if self.storage_backend == "s3":
            if not self.s3_bucket_name or not self.s3_bucket_name.strip() or "CHANGE_ME" in self.s3_bucket_name:
                raise RuntimeError("S3_BUCKET_NAME must be configured when STORAGE_BACKEND=s3.")
            for cred_name, cred_val in (
                ("S3_ACCESS_KEY_ID", self.s3_access_key_id),
                ("S3_SECRET_ACCESS_KEY", self.s3_secret_access_key),
            ):
                if cred_val and "CHANGE_ME" in cred_val:
                    raise RuntimeError(f"{cred_name} must not use placeholder values.")

        if self.app_env in ("production", "staging"):
            for field_name, env_name, val in (
                ("jwt_secret_key", "JWT_SECRET_KEY", self.jwt_secret_key),
                ("api_key_pepper", "API_KEY_PEPPER", self.api_key_pepper),
            ):
                if field_name not in self.model_fields_set:
                    raise RuntimeError(
                        f"{env_name} must be explicitly configured in {self.app_env}; generated defaults are disabled."
                    )
                stripped = val.strip() if val else ""
                if not stripped or "CHANGE_ME" in val or "REPLACE_WITH" in val or len(stripped) < 32:
                    raise RuntimeError(
                        f"{env_name} must be explicitly configured with >= 32 characters in {self.app_env}."
                    )
            if (
                not self.database_url
                or self.database_url.startswith("sqlite")
                or "CHANGE_ME" in self.database_url
            ):
                raise RuntimeError(
                    f"DATABASE_URL must point to a configured PostgreSQL instance in {self.app_env}."
                )
            if effective_sslmode != "verify-full":
                raise RuntimeError(
                    f"PostgreSQL TLS requires sslmode=verify-full in {self.app_env} (got {effective_sslmode!r})."
                )
            if not effective_rootcert:
                raise RuntimeError(
                    f"DB_SSL_ROOT_CERT (or sslrootcert) pointing to the RDS CA bundle is required in {self.app_env}."
                )
            cert_file = Path(effective_rootcert)
            if not cert_file.is_file():
                raise RuntimeError(f"Configured PostgreSQL CA certificate file was not found: {cert_file}")
            cert_text = cert_file.read_text(encoding="utf-8", errors="ignore")
            if "BEGIN CERTIFICATE" not in cert_text:
                raise RuntimeError(f"Configured PostgreSQL CA certificate is invalid PEM: {cert_file}")

            if self.allow_unauthenticated_predict_in_dev:
                raise RuntimeError(
                    "ALLOW_UNAUTHENTICATED_PREDICT_IN_DEV cannot be enabled outside local development."
                )

            if not self.verify_sha256:
                raise RuntimeError(f"VERIFY_SHA256 must remain enabled in {self.app_env}.")
            if (self.model_path or self.model_s3_uri or self.model_s3_key) and (
                not self.model_sha256 or not re.fullmatch(r"[0-9a-fA-F]{64}", self.model_sha256.strip())
            ):
                raise RuntimeError(
                    f"MODEL_SHA256 must be a valid 64-character hex digest when configuring a model in {self.app_env}."
                )

            target_role = role or self.research_role_mode
            if target_role == "api":
                if self.research_role_mode != "api" or self.effective_embedded_worker_enabled:
                    raise RuntimeError(
                        f"API containers in {self.app_env} must set RESEARCH_ROLE_MODE=api and disable embedded workers."
                    )
            elif target_role == "worker" and self.research_role_mode == "api":
                raise RuntimeError(
                    f"Worker processes in {self.app_env} cannot run with RESEARCH_ROLE_MODE=api."
                )
            elif self.research_role_mode == "api" and self.enable_embedded_research_worker:
                raise RuntimeError("ENABLE_EMBEDDED_RESEARCH_WORKER cannot be true when RESEARCH_ROLE_MODE=api.")

            if self.storage_backend == "s3":
                if self.s3_sse_algorithm == "none":
                    raise RuntimeError(f"S3_SSE_ALGORITHM cannot be 'none' in {self.app_env}.")
                if not self.s3_use_ssl:
                    raise RuntimeError(f"S3_USE_SSL must be true when STORAGE_BACKEND=s3 in {self.app_env}.")
                if self.app_env == "production" and (self.s3_access_key_id or self.s3_secret_access_key):
                    raise RuntimeError(
                        "Static S3 access keys are disabled in production; use ECS IAM taskRoleArn credentials."
                    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Load optional AWS Secrets Manager overrides and return validated cached Settings."""
    apply_secrets_manager_overrides()
    settings = Settings()
    settings.validate_runtime_security()
    return settings
