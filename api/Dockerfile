# Core AI Platform API (Phases 1–4) — ECS Fargate (X86_64) & Local Docker Image
# Build from the repository root:
#   docker build --platform linux/amd64 --build-arg APP_VERSION=<VERSION> -f api/Dockerfile -t skin-cancer-ai-staging-api:<VERSION> .

FROM --platform=linux/amd64 python:3.11-slim

# Apply Debian security updates immediately to remediate base OS CVEs (openssl, glibc, shadow, libzstd)
RUN apt-get update && \
    apt-get upgrade -y --no-install-recommends && \
    rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOST=0.0.0.0 \
    PORT=8000 \
    TORCH_DEVICE=cpu \
    OMP_NUM_THREADS=1 \
    MKL_NUM_THREADS=1 \
    DB_SSL_ROOT_CERT=/app/certs/rds-global-bundle.pem \
    PGSSLROOTCERT=/app/certs/rds-global-bundle.pem \
    ENABLE_REPO_VERIFIED_MODEL=true

WORKDIR /app

# Create non-root user and prepare writable mount points cleanly without post-COPY chown duplication
RUN groupadd --system appgroup && useradd --system --gid appgroup --create-home appuser && \
    mkdir -p /models /app/api_research_storage /app/certs && \
    chown appuser:appgroup /app /models /app/api_research_storage

# Install CPU-only PyTorch/torchvision strictly from the official PyTorch CPU index first,
# install API/AWS dependencies, upgrade patched Python packages while validating compatibility via
# `pip check`, and strip build-only `pip` / `ensurepip` from the final runtime image.
COPY --chown=appuser:appgroup api/requirements.txt /app/api/requirements.txt
RUN pip install --no-cache-dir --upgrade pip "setuptools>=84.1.0" "wheel>=0.46.2" && \
    grep -E '^(torch|torchvision)([<>=!~ ]|$)' /app/api/requirements.txt > /tmp/torch-cpu.txt && \
    grep -Ev '^(torch|torchvision)([<>=!~ ]|$)' /app/api/requirements.txt > /tmp/reqs-core.txt && \
    pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu -r /tmp/torch-cpu.txt && \
    pip install --no-cache-dir -r /tmp/reqs-core.txt && \
    pip install --no-cache-dir --upgrade "filelock>=4.3.0" "jaraco.context>=6.1.0" "setuptools>=84.1.0" "wheel>=0.46.2" && \
    pip check && \
    python -m pip uninstall -y pip && \
    rm -rf /usr/local/lib/python3.11/ensurepip /tmp/torch-cpu.txt /tmp/reqs-core.txt

# Bundle official AWS RDS global CA certificates for PostgreSQL sslmode=verify-full and validate PEM store
RUN python -c "import pathlib, ssl, urllib.request; \
    data = urllib.request.urlopen('https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem', timeout=30).read(); \
    assert b'BEGIN CERTIFICATE' in data; \
    out = pathlib.Path('/app/certs/rds-global-bundle.pem'); \
    out.write_bytes(data); \
    ctx = ssl.create_default_context(cafile=str(out)); \
    assert ctx.cert_store_stats().get('x509_ca', 0) > 0" && \
    chmod 0444 /app/certs/rds-global-bundle.pem

# Copy API package, migrations, shared package, HPO presets, inference utilities, and verified MobileNetV3 checkpoint (12.48 MiB)
COPY --chown=appuser:appgroup api/__init__.py /app/api/__init__.py
COPY --chown=appuser:appgroup api/alembic.ini /app/api/alembic.ini
COPY --chown=appuser:appgroup api/alembic /app/api/alembic
COPY --chown=appuser:appgroup api/app /app/api/app
COPY --chown=appuser:appgroup skin_cancer_pipeline /app/skin_cancer_pipeline
COPY --chown=appuser:appgroup ["skin cancer metaheriquest/hpo_best_image_enhancement.json", "/app/skin cancer metaheriquest/hpo_best_image_enhancement.json"]
COPY --chown=appuser:appgroup ["skin cancer metaheriquest/Enhancement_HPO_sample_then_full-20251028T033052Z-1-001.zip", "/app/skin cancer metaheriquest/Enhancement_HPO_sample_then_full-20251028T033052Z-1-001.zip"]
COPY --chown=appuser:appgroup ["skin cancer deploy web page/inference_utils.py", "/app/skin cancer deploy web page/inference_utils.py"]
COPY --chown=appuser:appgroup ["skin cancer deploy web page/labels.json", "/app/skin cancer deploy web page/labels.json"]
COPY --chown=appuser:appgroup ["VIT/vit-87.88%/final_vit_pytorch.pt", "/app/VIT/vit-87.88%/final_vit_pytorch.pt"]

# Inject application version from build metadata (overridden at runtime by ECS APP_VERSION)
ARG APP_VERSION=0.0.0-dev
ENV APP_VERSION=${APP_VERSION}

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

CMD ["uvicorn", "api.app.main:app", "--host", "0.0.0.0", "--port", "8000", "--timeout-keep-alive", "75", "--no-server-header"]
