"""AWS Secrets Manager bootstrap helper supporting ECS injection and optional SDK loading."""

from __future__ import annotations

import json
import os
from typing import Any, Dict, Mapping, MutableMapping, Optional

from api.app.core.logging import get_logger


LOGGER = get_logger("secrets")

ALLOWED_SECRET_ENV_KEYS = frozenset(
    {
        "DATABASE_URL",
        "JWT_SECRET_KEY",
        "API_KEY_PEPPER",
        "API_KEY_PREFIX",
        "MODEL_SHA256",
        "MODEL_PATH",
        "MODEL_S3_URI",
        "MODEL_S3_KEY",
        "S3_KMS_KEY_ID",
        "CORS_ALLOWED_ORIGINS",
    }
)


def fetch_secrets_manager_payload(
    *,
    secret_id: str,
    region_name: Optional[str] = None,
    client: Any = None,
) -> Dict[str, str]:
    """Fetch and parse a JSON key/value secret from AWS Secrets Manager without logging secrets."""
    if not secret_id or not secret_id.strip():
        raise ValueError("secret_id must be non-empty.")

    if client is None:
        import boto3

        client = boto3.client("secretsmanager", region_name=region_name or os.environ.get("AWS_REGION"))

    response = client.get_secret_value(SecretId=secret_id.strip())
    raw_secret = response.get("SecretString")
    if not raw_secret or not isinstance(raw_secret, str):
        raise RuntimeError("AWS Secrets Manager response did not include a UTF-8 SecretString.")

    try:
        parsed = json.loads(raw_secret)
    except json.JSONDecodeError as exc:
        raise RuntimeError("AWS Secrets Manager payload must be a valid JSON object.") from exc

    if not isinstance(parsed, Mapping):
        raise RuntimeError("AWS Secrets Manager JSON payload must be an object mapping keys to strings.")

    extracted: Dict[str, str] = {}
    for key, value in parsed.items():
        if key in ALLOWED_SECRET_ENV_KEYS and value is not None and str(value).strip():
            extracted[str(key)] = str(value)
    return extracted


def apply_secrets_manager_overrides(
    environ: Optional[MutableMapping[str, str]] = None,
    *,
    client: Any = None,
    overwrite: bool = False,
) -> int:
    """Populate allowed runtime environment variables from Secrets Manager when configured.

    When ECS Fargate injects individual environment variables natively via `executionRoleArn`
    and `secrets:` container definitions, `AWS_SECRETS_MANAGER_SECRET_ID` is unset and this
    function cleanly performs a no-op.
    """
    target_env = os.environ if environ is None else environ
    secret_id = target_env.get("AWS_SECRETS_MANAGER_SECRET_ID", "").strip()
    if not secret_id:
        return 0

    region = (
        target_env.get("AWS_SECRETS_MANAGER_REGION", "").strip()
        or target_env.get("AWS_REGION", "").strip()
        or target_env.get("S3_REGION", "").strip()
        or None
    )
    loaded = fetch_secrets_manager_payload(secret_id=secret_id, region_name=region, client=client)
    applied = 0
    for key, val in loaded.items():
        if overwrite or not target_env.get(key):
            target_env[key] = val
            applied += 1
    LOGGER.info("Applied %d secret configuration key(s) from Secrets Manager.", applied)
    return applied
