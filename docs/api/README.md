# Skin Cancer AI Platform API Guide (Phases 1, 2 & 3)

This guide covers installation, PostgreSQL & Docker Compose setup, Alembic migrations, developer authentication, API key management, protected inference, research services (enhancement, hybrid optimization, checkpoint evaluation, comparison, and persistent jobs), and testing for `api/`.

> **Academic Research Disclaimer:** This software and all associated model weights are strictly for **academic research and educational purposes**. Outputs represent experimental softmax probabilities and are **not** clinical risk scores or diagnostic determinations.

---

## 1. Related Documents

- [Phase 1 Repository & Inference Audit](PHASE_1_AUDIT.md)
- [Phase 2 Pre-Implementation Audit](PHASE_2_AUDIT.md)
- [Phase 2 Authentication & Security Architecture](PHASE_2_AUTHENTICATION.md)
- [Phase 3 Research Codebase Audit](PHASE_3_AUDIT.md)
- [Phase 3 Research Services Architecture](PHASE_3_ARCHITECTURE.md)
- [Phase 3 Research API Guide](PHASE_3_RESEARCH_API.md)
- [Phase 3 Research Security & Authorization](PHASE_3_SECURITY.md)
- [API Reference](API_REFERENCE.md)
- [Legacy Flask Inference Guide](../guides/inference.md)

---

## 2. Installation

Requires **Python 3.11+**. From the repository root:

```powershell
python -m venv api\.venv
.\api\.venv\Scripts\Activate.ps1
pip install --upgrade pip
pip install --extra-index-url https://download.pytorch.org/whl/cpu -r api\requirements.txt
```

---

## 3. PostgreSQL & Docker Compose Setup

### 1. Start PostgreSQL

[api/docker-compose.yml](../../api/docker-compose.yml) starts `postgres:16-alpine` bound exclusively to `127.0.0.1:5432` (never exposed publicly by default) with a persistent named volume (`api_postgres_data`) and `pg_isready` health check:

```powershell
$env:POSTGRES_USER = "skincancer"
$env:POSTGRES_PASSWORD = "CHANGE_ME_LOCAL_DB_PASSWORD"
$env:POSTGRES_DB = "skin_cancer_api"
docker compose -f api/docker-compose.yml up -d postgres
```

### 2. Configure Environment

Copy [api/.env.example](../../api/.env.example) to `.env` in the repository root and replace all `CHANGE_ME_*` values (`POSTGRES_PASSWORD`, `DATABASE_URL`, `JWT_SECRET_KEY`, `API_KEY_PEPPER`).

In `production` or `staging` environments, `Settings.validate_runtime_security()` fails closed if `JWT_SECRET_KEY` or `API_KEY_PEPPER` is missing, shorter than 32 characters, or contains `CHANGE_ME`/`REPLACE_WITH`, or if `DATABASE_URL` points to SQLite.

### 3. Run Alembic Migrations

```powershell
$env:DATABASE_URL = "postgresql+psycopg://skincancer:CHANGE_ME_LOCAL_DB_PASSWORD@127.0.0.1:5432/skin_cancer_api"
.\api\.venv\Scripts\python.exe -m alembic -c api\alembic.ini upgrade head
```

To verify rollback/re-apply safety on a test database:

```powershell
.\api\.venv\Scripts\python.exe -m alembic -c api\alembic.ini downgrade base
.\api\.venv\Scripts\python.exe -m alembic -c api\alembic.ini upgrade head
```

### 4. Start FastAPI

```powershell
.\api\.venv\Scripts\python.exe -m uvicorn api.app.main:app --host 127.0.0.1 --port 8000
```

Or run both PostgreSQL and the API container via Docker Compose (make sure `.env` or exported variables provide strong secrets):

```bash
docker compose -f api/docker-compose.yml up --build -d
```

---

## 4. End-to-End Developer Walkthrough

```bash
# 1. Register a developer account (always assigned role="developer")
curl -s -X POST http://127.0.0.1:8000/api/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{"email":"dev@example.org","password":"StrongPassword123","full_name":"Dev User"}'

# 2. Login to obtain short-lived access_token and rotating refresh_token
curl -s -X POST http://127.0.0.1:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"dev@example.org","password":"StrongPassword123"}'

# 3. Create an API key (full raw secret returned ONCE; store immediately)
curl -s -X POST http://127.0.0.1:8000/api/v1/api-keys \
  -H "Authorization: Bearer <ACCESS_TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{"name":"cli-client","scopes":["predict:write"],"expires_in_days":90}'

# 4. Call the protected prediction endpoint with your API key
curl -s -X POST http://127.0.0.1:8000/api/v1/predict \
  -H "Authorization: Bearer <API_KEY>" \
  -F "image=@skin cancer checker/1.png"

# 5. View your usage records and summary
curl -s http://127.0.0.1:8000/api/v1/usage/me/summary \
  -H "Authorization: Bearer <ACCESS_TOKEN>"
curl -s "http://127.0.0.1:8000/api/v1/usage/me?limit=20&offset=0" \
  -H "Authorization: Bearer <ACCESS_TOKEN>"
```

---

## 5. Testing

```powershell
# Run full Phase 1 + Phase 2 + PostgreSQL/Alembic + Real Model suite
.\api\.venv\Scripts\python.exe -m pytest -c api\pytest.ini api\tests -v

# Run repository Markdown, link, and Python syntax integrity checks
.\api\.venv\Scripts\python.exe scripts\validate_repo.py
```

PostgreSQL integration tests use `TEST_POSTGRES_URL` (defaulting to `postgresql+psycopg://skincancer:test_pg_password_2026@127.0.0.1:5432/skin_cancer_api`) and automatically skip if PostgreSQL is unreachable.
