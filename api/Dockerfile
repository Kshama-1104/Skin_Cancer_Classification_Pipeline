# Core AI Platform API (Phases 1–4) — ECS Fargate (X86_64) & Local Docker Image
# Build from the repository root:
#   docker build --platform linux/amd64 --build-arg APP_VERSION=<VERSION> -f api/Dockerfile -t skin-cancer-ai-staging-api:<VERSION> .

FROM --platform=linux/amd64 python:3.11-slim@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d

# Use HTTPS Debian repositories (avoids silent HTTP:80 failures), apply security updates,
# and verify shadow (DSA-6714-1 / CVE-2026-150246) is patched before cleaning apt lists.
RUN sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources && \
    apt-get update && \
    apt-get upgrade -y --no-install-recommends && \
    dpkg --compare-versions "$(dpkg-query -W -f='${Version}' passwd)" ge '1:4.17.5-0+deb13u1' && \
    dpkg --compare-versions "$(dpkg-query -W -f='${Version}' login.defs)" ge '1:4.17.5-0+deb13u1' && \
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

# Bundle official AWS RDS global CA certificates for PostgreSQL sslmode=verify-full and verify pinned SHA-256 + PEM store.
# When AWS rotates global-bundle.pem, refresh and review the pinned digest intentionally.
RUN python -c "import hashlib, pathlib, ssl, urllib.request; \
    expected = '90a6f1a7978a1b1b096dca6c57511ca48d3b8cf052f8e704baf358f34ea2f21b'; \
    data = urllib.request.urlopen('https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem', timeout=30).read(); \
    actual = hashlib.sha256(data).hexdigest(); \
    assert actual == expected, f'RDS CA bundle SHA-256 mismatch: {actual} != {expected}'; \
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

# Remove unused Essential perl-base (zero runtime refs or reverse Depends; eliminates unpatched
# Debian source-package perl CVEs including CVE-2026-151128 and CVE-2026-151129).
# Note: apt/dpkg package installation is intentionally unavailable in this immutable runtime image.
RUN dpkg --purge --force-remove-essential perl-base && \
    ! command -v perl && \
    ! dpkg-query -W perl-base >/dev/null 2>&1

# Inject application version from build metadata (overridden at runtime by ECS APP_VERSION)
ARG APP_VERSION=0.0.0-dev
ENV APP_VERSION=${APP_VERSION}

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

CMD ["uvicorn", "api.app.main:app", "--host", "0.0.0.0", "--port", "8000", "--timeout-keep-alive", "75", "--no-server-header"]
