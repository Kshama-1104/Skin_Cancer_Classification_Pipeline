# Core AI Platform API (`api/`)

Modular FastAPI platform providing verified PyTorch skin lesion classification inference (Phase 1) together with PostgreSQL-backed developer accounts, Argon2id + JWT authentication, refresh-token rotation with reuse detection, HMAC-SHA256 API keys, RBAC, and usage tracking (Phase 2).

> **Academic Research Disclaimer:** This API is strictly for academic research and educational purposes. It is **not** certified for clinical diagnosis, screening, or patient care.

## Local Quickstart (PostgreSQL + Alembic + FastAPI)

From the repository root:

```powershell
# 1. Start PostgreSQL (bound to 127.0.0.1:5432 only)
$env:POSTGRES_USER = "skincancer"
$env:POSTGRES_PASSWORD = "CHANGE_ME_LOCAL_DB_PASSWORD"
$env:POSTGRES_DB = "skin_cancer_api"
docker compose -f api/docker-compose.yml up -d postgres

# 2. Set up Python environment & install dependencies
python -m venv api\.venv
.\api\.venv\Scripts\Activate.ps1
pip install --extra-index-url https://download.pytorch.org/whl/cpu -r api\requirements.txt

# 3. Configure environment and run Alembic migrations
copy api\.env.example .env
# Edit .env with PostgreSQL password and >=32-char JWT_SECRET_KEY / API_KEY_PEPPER
$env:DATABASE_URL = "postgresql+psycopg://skincancer:CHANGE_ME_LOCAL_DB_PASSWORD@127.0.0.1:5432/skin_cancer_api"
alembic -c api\alembic.ini upgrade head

# 4. Start the API
uvicorn api.app.main:app --host 127.0.0.1 --port 8000
```

- Swagger UI: `http://127.0.0.1:8000/docs`
- Documentation Hub: [docs/api/README.md](../docs/api/README.md)
- API Reference: [docs/api/API_REFERENCE.md](../docs/api/API_REFERENCE.md)
- Phase 2 Architecture & Flows: [docs/api/PHASE_2_AUTHENTICATION.md](../docs/api/PHASE_2_AUTHENTICATION.md)
- Phase 2 Audit: [docs/api/PHASE_2_AUDIT.md](../docs/api/PHASE_2_AUDIT.md)

## Running Tests

```powershell
# Full suite (Phase 1 regression + Phase 2 auth/API-keys/RBAC/usage + PostgreSQL/Alembic + real model)
api\.venv\Scripts\python.exe -m pytest -c api\pytest.ini api\tests -v

# Isolated tests without PostgreSQL or real model artifact
api\.venv\Scripts\python.exe -m pytest -c api\pytest.ini api\tests -m "not real_model and not postgres" -v

# PostgreSQL & Alembic migration integration test
api\.venv\Scripts\python.exe -m pytest -c api\pytest.ini api\tests -m "postgres" -v
```
