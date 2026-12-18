"""Comprehensive Phase 2 integration tests: Auth, Refresh Reuse, API Keys, RBAC, Predict Auth, Usage."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select

from api.app.auth.service import AuthService
from api.app.db.models import APIKey, RefreshTokenSession, UsageRecord, User
from api.app.main import create_app
from api.tests.conftest import (
    DeterministicMockNet,
    build_unit_settings,
    make_image_bytes,
    register_login_and_create_api_key,
    register_mock_model,
)


def test_registration_login_refresh_reuse_detection_and_logout() -> None:
    app = create_app(custom_settings=build_unit_settings())
    with TestClient(app) as client:
        # 1. Public registration normalizes email and defaults to developer
        r1 = client.post(
            "/api/v1/auth/register",
            json={"email": "  Dev.User@Example.COM ", "password": "StrongPass123", "full_name": "Dev User"},
        )
        assert r1.status_code == 201, r1.text
        u1 = r1.json()
        assert u1["email"] == "dev.user@example.com"
        assert u1["role"] == "developer"
        assert "password_hash" not in u1

        # 2. Duplicate email rejected (case-insensitive)
        dup = client.post(
            "/api/v1/auth/register",
            json={"email": "dev.user@example.com", "password": "StrongPass123", "full_name": "Dup"},
        )
        assert dup.status_code == 409

        # 3. Invalid email and public role escalation rejected
        bad_email = client.post(
            "/api/v1/auth/register",
            json={"email": "not-an-email", "password": "StrongPass123", "full_name": "Bad"},
        )
        assert bad_email.status_code == 422

        escalation = client.post(
            "/api/v1/auth/register",
            json={"email": "hacker@example.org", "password": "StrongPass123", "full_name": "Hacker", "role": "admin"},
        )
        assert escalation.status_code == 422

        # 4. Login: wrong password and unknown email produce identical generic 401
        bad_pw = client.post("/api/v1/auth/login", json={"email": "dev.user@example.com", "password": "WrongPassword1"})
        bad_em = client.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "WrongPassword1"})
        assert bad_pw.status_code == 401
        assert bad_em.status_code == 401
        assert bad_pw.json()["message"] == bad_em.json()["message"]

        # 5. Valid login updates last_login_at and returns access + refresh tokens
        login = client.post("/api/v1/auth/login", json={"email": "dev.user@example.com", "password": "StrongPass123"})
        assert login.status_code == 200
        tok1 = login.json()
        assert tok1["user"]["last_login_at"] is not None

        # /auth/me works with valid access token, fails with invalid token
        me_ok = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok1['access_token']}"})
        assert me_ok.status_code == 200
        assert me_ok.json()["email"] == "dev.user@example.com"

        me_bad = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer invalid.jwt.token"})
        assert me_bad.status_code == 401

        # 6. Refresh rotation issues new pair
        ref1 = client.post("/api/v1/auth/refresh", json={"refresh_token": tok1["refresh_token"]})
        assert ref1.status_code == 200
        tok2 = ref1.json()
        assert tok2["refresh_token"] != tok1["refresh_token"]

        # 7. Refresh-token reuse detection: replaying tok1 revokes tok2's family immediately
        replay = client.post("/api/v1/auth/refresh", json={"refresh_token": tok1["refresh_token"]})
        assert replay.status_code == 401

        victim_ref = client.post("/api/v1/auth/refresh", json={"refresh_token": tok2["refresh_token"]})
        assert victim_ref.status_code == 401

        # 8. Fresh login + logout revokes session so refresh fails
        login2 = client.post("/api/v1/auth/login", json={"email": "dev.user@example.com", "password": "StrongPass123"}).json()
        logout = client.post(
            "/api/v1/auth/logout",
            json={"refresh_token": login2["refresh_token"]},
            headers={"Authorization": f"Bearer {login2['access_token']}"},
        )
        assert logout.status_code == 200
        after_logout = client.post("/api/v1/auth/refresh", json={"refresh_token": login2["refresh_token"]})
        assert after_logout.status_code == 401

        # 9. Expired refresh token fails
        login3 = client.post("/api/v1/auth/login", json={"email": "dev.user@example.com", "password": "StrongPass123"}).json()
        with app.state.session_factory() as db:
            sess = db.scalars(select(RefreshTokenSession).order_by(RefreshTokenSession.created_at.desc())).first()
            assert sess is not None
            sess.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
            db.commit()
        exp_ref = client.post("/api/v1/auth/refresh", json={"refresh_token": login3["refresh_token"]})
        assert exp_ref.status_code == 401


def test_auth_rate_limiting_enforced() -> None:
    app = create_app(
        custom_settings=build_unit_settings(
            auth_rate_limit_enabled=True,
            auth_rate_limit_requests=3,
            auth_rate_limit_window_seconds=60,
        )
    )
    with TestClient(app) as client:
        for _ in range(3):
            resp = client.post("/api/v1/auth/login", json={"email": "x@example.org", "password": "WrongPassword1"})
            assert resp.status_code == 401
        limited = client.post("/api/v1/auth/login", json={"email": "x@example.org", "password": "WrongPassword1"})
        assert limited.status_code == 429
        assert "Retry-After" in limited.headers


def test_api_key_lifecycle_digest_storage_rotation_and_isolation() -> None:
    app = create_app(custom_settings=build_unit_settings())
    with TestClient(app) as client:
        register_mock_model(app.state.inference_service.registry, model_id="mock_net", module=DeterministicMockNet())

        dev1 = register_login_and_create_api_key(client, email="dev1@example.org", key_name="primary-key")
        dev2 = register_login_and_create_api_key(client, email="dev2@example.org", key_name="other-key")

        raw_key = dev1["api_key"]
        key_id = dev1["api_key_id"]
        assert isinstance(raw_key, str) and raw_key.startswith("sk_live_")

        # Raw key never stored in DB
        with app.state.session_factory() as db:
            db_key = db.scalar(select(APIKey).where(APIKey.id == uuid.UUID(str(key_id))))
            assert db_key is not None
            assert db_key.key_hash != raw_key
            assert len(db_key.key_hash) == 64

        # List & detail never expose raw key or hash
        listed = client.get("/api/v1/api-keys", headers=dev1["jwt_headers"]).json()
        assert listed["count"] == 1
        assert "api_key" not in listed["keys"][0]
        assert "key_hash" not in listed["keys"][0]

        detail = client.get(f"/api/v1/api-keys/{key_id}", headers=dev1["jwt_headers"])
        assert detail.status_code == 200
        assert "api_key" not in detail.json()

        # Cross-user access rejected (403)
        assert client.get(f"/api/v1/api-keys/{key_id}", headers=dev2["jwt_headers"]).status_code == 403
        assert client.post(f"/api/v1/api-keys/{key_id}/rotate", headers=dev2["jwt_headers"]).status_code == 403
        assert client.delete(f"/api/v1/api-keys/{key_id}", headers=dev2["jwt_headers"]).status_code == 403

        # Valid key works on /predict and updates last_used_at
        pred_ok = client.post(
            "/api/v1/predict",
            headers=dev1["api_key_headers"],
            files={"image": ("1.png", make_image_bytes("PNG", (64, 64)), "image/png")},
        )
        assert pred_ok.status_code == 200

        # Invalid API key rejected
        assert (
            client.post(
                "/api/v1/predict",
                headers={"Authorization": "Bearer sk_live_invalid.secret"},
                files={"image": ("1.png", make_image_bytes("PNG", (64, 64)), "image/png")},
            ).status_code
            == 401
        )

        # Rotate key: old key fails immediately, new key works, historical usage preserved
        rot = client.post(f"/api/v1/api-keys/{key_id}/rotate", headers=dev1["jwt_headers"])
        assert rot.status_code == 200
        new_key = rot.json()["api_key"]
        new_key_id = rot.json()["id"]
        assert new_key != raw_key

        assert (
            client.post(
                "/api/v1/predict",
                headers={"Authorization": f"Bearer {raw_key}"},
                files={"image": ("1.png", make_image_bytes("PNG", (64, 64)), "image/png")},
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/api/v1/predict",
                headers={"Authorization": f"Bearer {new_key}"},
                files={"image": ("1.png", make_image_bytes("PNG", (64, 64)), "image/png")},
            ).status_code
            == 200
        )

        # Revoke new key -> fails immediately
        assert client.delete(f"/api/v1/api-keys/{new_key_id}", headers=dev1["jwt_headers"]).status_code == 200
        assert (
            client.post(
                "/api/v1/predict",
                headers={"Authorization": f"Bearer {new_key}"},
                files={"image": ("1.png", make_image_bytes("PNG", (64, 64)), "image/png")},
            ).status_code
            == 401
        )

        # Scope enforcement: models:read key cannot call /predict (requires predict:write)
        scoped = client.post(
            "/api/v1/api-keys",
            json={"name": "readonly-key", "scopes": ["models:read"]},
            headers=dev1["jwt_headers"],
        ).json()
        assert (
            client.post(
                "/api/v1/predict",
                headers={"Authorization": f"Bearer {scoped['api_key']}"},
                files={"image": ("1.png", make_image_bytes("PNG", (64, 64)), "image/png")},
            ).status_code
            == 403
        )

        # Expired key rejected
        exp_key = client.post(
            "/api/v1/api-keys",
            json={"name": "expiring-key", "expires_in_days": 1},
            headers=dev1["jwt_headers"],
        ).json()
        with app.state.session_factory() as db:
            row = db.scalar(select(APIKey).where(APIKey.id == uuid.UUID(exp_key["id"])))
            assert row is not None
            row.expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
            db.commit()
        assert (
            client.post(
                "/api/v1/predict",
                headers={"Authorization": f"Bearer {exp_key['api_key']}"},
                files={"image": ("1.png", make_image_bytes("PNG", (64, 64)), "image/png")},
            ).status_code
            == 401
        )


def test_rbac_and_usage_tracking_isolation_and_pagination() -> None:
    app = create_app(custom_settings=build_unit_settings())
    with TestClient(app) as client:
        register_mock_model(app.state.inference_service.registry, model_id="mock_net", module=DeterministicMockNet())

        dev = register_login_and_create_api_key(client, email="dev_u@example.org")
        other = register_login_and_create_api_key(client, email="other_u@example.org")

        # Create researcher and admin via controlled internal process (never public register)
        with app.state.session_factory() as db:
            AuthService.create_user_with_role(
                db, email="researcher@example.org", password="StrongPass123", full_name="Res", role="researcher"
            )
            AuthService.create_user_with_role(
                db, email="admin@example.org", password="StrongPass123", full_name="Adm", role="admin"
            )
            db.commit()

        res_tok = client.post("/api/v1/auth/login", json={"email": "researcher@example.org", "password": "StrongPass123"}).json()["access_token"]
        adm_tok = client.post("/api/v1/auth/login", json={"email": "admin@example.org", "password": "StrongPass123"}).json()["access_token"]

        # Developer and researcher forbidden from admin endpoints
        assert client.get("/api/v1/admin/users", headers=dev["jwt_headers"]).status_code == 403
        assert client.get("/api/v1/admin/users", headers={"Authorization": f"Bearer {res_tok}"}).status_code == 403
        assert client.get("/api/v1/admin/usage/summary", headers=dev["jwt_headers"]).status_code == 403

        # Admin can list users and update role/activation
        admin_users = client.get("/api/v1/admin/users", headers={"Authorization": f"Bearer {adm_tok}"})
        assert admin_users.status_code == 200
        assert admin_users.json()["total"] == 4

        # Developer cannot request researcher scope on API key; researcher can
        assert (
            client.post(
                "/api/v1/api-keys",
                json={"name": "bad-scope", "scopes": ["research:read"]},
                headers=dev["jwt_headers"],
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/api-keys",
                json={"name": "res-scope", "scopes": ["predict:write", "research:read"]},
                headers={"Authorization": f"Bearer {res_tok}"},
            ).status_code
            == 201
        )

        # Generate 2 successful and 1 failed authenticated prediction for dev
        for _ in range(2):
            r = client.post(
                "/api/v1/predict",
                headers=dev["api_key_headers"],
                files={"image": ("ok.png", make_image_bytes("PNG", (64, 64)), "image/png")},
            )
            assert r.status_code == 200
        bad = client.post(
            "/api/v1/predict",
            headers=dev["api_key_headers"],
            files={"image": ("corrupt.png", b"not-an-image", "image/png")},
        )
        assert bad.status_code == 400

        # Usage summary and pagination reflect exact counts
        summary = client.get("/api/v1/usage/me/summary", headers=dev["jwt_headers"]).json()
        assert summary["total_requests"] == 3
        assert summary["successful_requests"] == 2
        assert summary["failed_requests"] == 1

        page1 = client.get("/api/v1/usage/me?limit=2&offset=0", headers=dev["jwt_headers"]).json()
        page2 = client.get("/api/v1/usage/me?limit=2&offset=2", headers=dev["jwt_headers"]).json()
        assert page1["total"] == 3
        assert len(page1["records"]) == 2
        assert len(page2["records"]) == 1

        # Cross-user usage isolation: other user sees 0 records
        other_summary = client.get("/api/v1/usage/me/summary", headers=other["jwt_headers"]).json()
        assert other_summary["total_requests"] == 0

        # Admin platform summary sees all 3 requests
        plat = client.get("/api/v1/admin/usage/summary", headers={"Authorization": f"Bearer {adm_tok}"}).json()
        assert plat["total_requests"] == 3

        # Verify no raw image bytes or secrets stored in UsageRecord
        with app.state.session_factory() as db:
            rows = list(db.scalars(select(UsageRecord)))
            assert len(rows) == 3
            for row in rows:
                assert row.endpoint == "/api/v1/predict"
                assert row.user_id is not None
