import logging
import os
from collections.abc import AsyncIterator
from typing import Annotated
from uuid import uuid4

import httpx
import pytest
import structlog
from fastapi import Depends, FastAPI
from sqlalchemy import text

from app.core.security import create_access_token, hash_password
from app.domain.entities import User
from app.domain.enums import UserRole
from app.gateway.dependencies import require_roles
from app.infrastructure.db.session import get_async_engine, get_session_maker
from app.main import create_app
from app.seed_admin import seed_admin


@pytest.fixture
async def auth_app_and_client() -> AsyncIterator[
    tuple[FastAPI, httpx.AsyncClient, list[str]]
]:
    """Create FastAPI app with DB lifespan state and clean up created users."""
    app = create_app()
    engine = get_async_engine()
    session_maker = get_session_maker(engine)
    app.state.db_engine = engine
    app.state.db_session_maker = session_maker
    created_usernames: list[str] = []

    admin_guard = require_roles(UserRole.ADMIN)

    @app.get("/api/_test/admin-only")
    async def _admin_only(
        user: Annotated[User, Depends(admin_guard)],
    ) -> dict[str, str]:
        return {"id": str(user.id), "role": user.role.value}

    @app.get("/api/_test/boom")
    async def _boom() -> dict[str, str]:
        raise RuntimeError("Simulated internal sqlalchemy asyncpg failure")

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        try:
            yield app, client, created_usernames
        finally:
            if created_usernames:
                async with session_maker() as cleanup:
                    for uname in created_usernames:
                        await cleanup.execute(
                            text("DELETE FROM users WHERE lower(username) = :uname"),
                            {"uname": uname.lower()},
                        )
                    await cleanup.commit()
            await engine.dispose()


async def test_health_and_metrics_remain_public(
    auth_app_and_client: tuple[FastAPI, httpx.AsyncClient, list[str]],
) -> None:
    _, client, _ = auth_app_and_client
    health = await client.get("/api/health")
    assert health.status_code == 200
    health_data = health.json()
    assert health_data["status"] == "ok"
    assert isinstance(health_data["version"], str) and health_data["version"]

    metrics = await client.get("/metrics")
    assert metrics.status_code == 200


async def test_register_success_duplicate_validation_and_role_ignored(
    auth_app_and_client: tuple[FastAPI, httpx.AsyncClient, list[str]],
) -> None:
    app, client, created = auth_app_and_client
    username = f"RegUser_{uuid4().hex[:6]}"
    password = "StrongPassword123!"
    created.append(username)

    # Extra role/status/total_points fields must be ignored -> PLAYER / ACTIVE
    resp = await client.post(
        "/api/auth/register",
        json={
            "username": username,
            "password": password,
            "password_confirm": password,
            "role": "ADMIN",
            "status": "BLOCKED",
            "total_points": 9999,
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["username"] == username
    assert body["role"] == "PLAYER"
    assert body["status"] == "ACTIVE"

    # Verify in PostgreSQL directly
    async with app.state.db_session_maker() as session:
        row = (
            await session.execute(
                text(
                    "SELECT role, status, total_points FROM users WHERE lower(username) = :uname"
                ),
                {"uname": username.lower()},
            )
        ).one()
        assert tuple(row) == ("PLAYER", "ACTIVE", 0)

    # Duplicate username (same case and different case) -> 409
    dup_resp = await client.post(
        "/api/auth/register",
        json={
            "username": username.lower(),
            "password": password,
            "password_confirm": password,
        },
    )
    assert dup_resp.status_code == 409
    assert dup_resp.json()["error"]["code"] == "CONFLICT"

    # Invalid username -> 422
    bad_user_resp = await client.post(
        "/api/auth/register",
        json={
            "username": "ab",
            "password": password,
            "password_confirm": password,
        },
    )
    assert bad_user_resp.status_code == 422

    # Short password -> 422 and password is NOT echoed in response body
    short_pw = "abc12"
    bad_pw_resp = await client.post(
        "/api/auth/register",
        json={
            "username": f"Valid_{uuid4().hex[:6]}",
            "password": short_pw,
            "password_confirm": short_pw,
        },
    )
    assert bad_pw_resp.status_code == 422
    assert short_pw not in bad_pw_resp.text

    # Mismatched password_confirm -> 422
    mismatch_resp = await client.post(
        "/api/auth/register",
        json={
            "username": f"Valid_{uuid4().hex[:6]}",
            "password": password,
            "password_confirm": "OtherPassword123!",
        },
    )
    assert mismatch_resp.status_code == 422

    # Missing required field (Pydantic RequestValidationError) -> 422 without password echo
    pydantic_pw = "SecretPydanticPw99!"
    missing_field_resp = await client.post(
        "/api/auth/register",
        json={
            "username": f"Valid_{uuid4().hex[:6]}",
            "password": pydantic_pw,
        },
    )
    assert missing_field_resp.status_code == 422
    assert pydantic_pw not in missing_field_resp.text
    assert "input" not in missing_field_resp.text


async def test_login_and_blocked_account_scenarios(
    auth_app_and_client: tuple[FastAPI, httpx.AsyncClient, list[str]],
) -> None:
    app, client, created = auth_app_and_client
    username = f"LoginUser_{uuid4().hex[:6]}"
    password = "LoginPass123!"
    created.append(username)

    reg = await client.post(
        "/api/auth/register",
        json={
            "username": username,
            "password": password,
            "password_confirm": password,
        },
    )
    assert reg.status_code == 201

    # Success
    ok_resp = await client.post(
        "/api/auth/login",
        json={"username": username.lower(), "password": password},
    )
    assert ok_resp.status_code == 200
    data = ok_resp.json()
    assert data["token_type"] == "bearer"
    assert isinstance(data["access_token"], str) and data["access_token"]
    assert data["user"]["username"] == username
    assert data["user"]["role"] == "PLAYER"

    # Wrong password -> 401
    wrong_pw_resp = await client.post(
        "/api/auth/login",
        json={"username": username, "password": "WrongPassword123!"},
    )
    assert wrong_pw_resp.status_code == 401

    # Nonexistent login -> identical 401 status and body
    missing_resp = await client.post(
        "/api/auth/login",
        json={"username": f"NoSuch_{uuid4().hex[:6]}", "password": password},
    )
    assert missing_resp.status_code == 401
    assert missing_resp.json() == wrong_pw_resp.json()

    # Block user directly in PostgreSQL
    async with app.state.db_session_maker() as session:
        await session.execute(
            text("UPDATE users SET status = 'BLOCKED' WHERE lower(username) = :uname"),
            {"uname": username.lower()},
        )
        await session.commit()

    # Blocked + wrong password -> identical 401 (СЦ-02 И1)
    blocked_wrong = await client.post(
        "/api/auth/login",
        json={"username": username, "password": "WrongPassword123!"},
    )
    assert blocked_wrong.status_code == 401
    assert blocked_wrong.json() == wrong_pw_resp.json()

    # Blocked + valid password -> 403 (СЦ-02 И2)
    blocked_ok = await client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
    )
    assert blocked_ok.status_code == 403
    assert blocked_ok.json()["error"]["code"] == "ACCOUNT_BLOCKED"


async def test_me_token_validation_and_immediate_block_revocation(
    auth_app_and_client: tuple[FastAPI, httpx.AsyncClient, list[str]],
) -> None:
    app, client, created = auth_app_and_client
    username = f"MeUser_{uuid4().hex[:6]}"
    password = "MePassword123!"
    created.append(username)

    await client.post(
        "/api/auth/register",
        json={"username": username, "password": password, "password_confirm": password},
    )
    login_resp = await client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
    )
    token = login_resp.json()["access_token"]
    user_id = login_resp.json()["user"]["id"]

    # Valid token -> 200
    me_ok = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_ok.status_code == 200
    assert me_ok.json()["id"] == user_id
    assert me_ok.json()["username"] == username

    # Missing token -> 401
    assert (await client.get("/api/auth/me")).status_code == 401

    # Malformed token -> 401
    assert (
        await client.get("/api/auth/me", headers={"Authorization": "Bearer bad.token.value"})
    ).status_code == 401

    # Forged signature -> 401
    forged = create_access_token(
        user_id=uuid4(),
        role=UserRole.PLAYER,
        secret_key="wrong-secret-key-at-least-32-bytes!!",
        expire_minutes=60,
    )
    assert (
        await client.get("/api/auth/me", headers={"Authorization": f"Bearer {forged}"})
    ).status_code == 401

    # Expired token -> 401
    expired = create_access_token(
        user_id=uuid4(),
        role=UserRole.PLAYER,
        expire_minutes=-10,
    )
    assert (
        await client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired}"})
    ).status_code == 401

    # Nonexistent / deleted user token -> 401
    ghost = create_access_token(user_id=uuid4(), role=UserRole.PLAYER, expire_minutes=60)
    assert (
        await client.get("/api/auth/me", headers={"Authorization": f"Bearer {ghost}"})
    ).status_code == 401

    # Block user in DB -> previously issued token immediately gets 403
    async with app.state.db_session_maker() as session:
        await session.execute(
            text("UPDATE users SET status = 'BLOCKED' WHERE id = :uid"),
            {"uid": user_id},
        )
        await session.commit()

    blocked_me = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert blocked_me.status_code == 403

    # Unblock user in DB -> same token works again (200)
    async with app.state.db_session_maker() as session:
        await session.execute(
            text("UPDATE users SET status = 'ACTIVE' WHERE id = :uid"),
            {"uid": user_id},
        )
        await session.commit()

    unblocked_me = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert unblocked_me.status_code == 200


async def test_rbac_guard_uses_db_role_and_enforces_roles(
    auth_app_and_client: tuple[FastAPI, httpx.AsyncClient, list[str]],
) -> None:
    app, client, created = auth_app_and_client
    password = "RbacPassword123!"
    uname = f"RbacUser_{uuid4().hex[:6]}"
    created.append(uname)

    await client.post(
        "/api/auth/register",
        json={"username": uname, "password": password, "password_confirm": password},
    )
    login_resp = await client.post("/api/auth/login", json={"username": uname, "password": password})
    token = login_resp.json()["access_token"]
    user_id = login_resp.json()["user"]["id"]

    # No token -> 401
    assert (await client.get("/api/_test/admin-only")).status_code == 401

    # PLAYER -> 403
    assert (
        await client.get("/api/_test/admin-only", headers={"Authorization": f"Bearer {token}"})
    ).status_code == 403

    # MODERATOR in DB -> 403
    async with app.state.db_session_maker() as session:
        await session.execute(
            text("UPDATE users SET role = 'MODERATOR' WHERE id = :uid"),
            {"uid": user_id},
        )
        await session.commit()

    assert (
        await client.get("/api/_test/admin-only", headers={"Authorization": f"Bearer {token}"})
    ).status_code == 403

    # Promote to ADMIN in DB -> existing token (issued with PLAYER) now gets 200
    async with app.state.db_session_maker() as session:
        await session.execute(
            text("UPDATE users SET role = 'ADMIN' WHERE id = :uid"),
            {"uid": user_id},
        )
        await session.commit()

    ok_admin = await client.get(
        "/api/_test/admin-only", headers={"Authorization": f"Bearer {token}"}
    )
    assert ok_admin.status_code == 200
    assert ok_admin.json()["role"] == "ADMIN"


async def test_seeded_admin_can_login_via_api(
    auth_app_and_client: tuple[FastAPI, httpx.AsyncClient, list[str]],
) -> None:
    app, client, created = auth_app_and_client
    admin_uname = f"SeedApiAdmin_{uuid4().hex[:6]}"
    admin_pw = "SeedApiAdminPass123!"
    created.append(admin_uname)

    code = await seed_admin(
        session_factory=app.state.db_session_maker,
        username=admin_uname,
        password=admin_pw,
    )
    assert code == 0

    login_resp = await client.post(
        "/api/auth/login",
        json={"username": admin_uname, "password": admin_pw},
    )
    assert login_resp.status_code == 200
    body = login_resp.json()
    assert body["user"]["role"] == "ADMIN"

    me_resp = await client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {body['access_token']}"},
    )
    assert me_resp.status_code == 200
    assert me_resp.json()["role"] == "ADMIN"


async def test_auth_logs_and_errors_never_leak_secrets_or_tracebacks(
    auth_app_and_client: tuple[FastAPI, httpx.AsyncClient, list[str]],
    caplog: pytest.LogCaptureFixture,
) -> None:
    _, client, created = auth_app_and_client
    username = f"LogSecUser_{uuid4().hex[:6]}"
    password = "VerySecretLogTest99!"
    created.append(username)

    with caplog.at_level(logging.DEBUG), structlog.testing.capture_logs() as cap_logs:
        reg_resp = await client.post(
            "/api/auth/register",
            json={"username": username, "password": password, "password_confirm": password},
        )
        assert reg_resp.status_code == 201

        bad_login = await client.post(
            "/api/auth/login",
            json={"username": username, "password": "WrongSecretLogTest99!"},
        )
        assert bad_login.status_code == 401

        ok_login = await client.post(
            "/api/auth/login",
            json={"username": username, "password": password},
        )
        assert ok_login.status_code == 200
        token = ok_login.json()["access_token"]

        me_resp = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert me_resp.status_code == 200

    all_logs = f"{cap_logs}\n{caplog.text}"
    assert password not in all_logs
    assert "WrongSecretLogTest99!" not in all_logs
    assert token not in all_logs
    assert "$argon2id$" not in all_logs

    # Simulated 500 internal error must not expose traceback or DB internals
    boom_resp = await client.get("/api/_test/boom")
    assert boom_resp.status_code == 500
    boom_text = boom_resp.text.lower()
    assert "traceback" not in boom_text
    assert "sqlalchemy" not in boom_text
    assert "asyncpg" not in boom_text
    assert boom_resp.json()["error"]["code"] == "INTERNAL_ERROR"


async def test_login_nonexistent_user_calls_dummy_verify_via_api(
    auth_app_and_client: tuple[FastAPI, httpx.AsyncClient, list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.modules.auth.service as service_mod
    from app.core.security import verify_password as real_verify

    _, client, _ = auth_app_and_client
    calls: list[str] = []

    async def spy_verify(pw: str, pw_hash: str) -> bool:
        calls.append(pw_hash)
        return await real_verify(pw, pw_hash)

    monkeypatch.setattr(service_mod, "verify_password", spy_verify)

    resp = await client.post(
        "/api/auth/login",
        json={"username": f"Ghost_{uuid4().hex[:6]}", "password": "SomePassword123!"},
    )
    assert resp.status_code == 401
    assert len(calls) == 1
    assert calls[0].startswith("$argon2id$")

    # Avoid unused import warnings if os/hash_password are referenced in future tests
    _ = os.environ.get("JWT_SECRET_KEY")
    _ = hash_password
