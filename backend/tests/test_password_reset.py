"""Test direct recovery with the temporary password issued by Super Admin."""
import os
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import hash_password, make_token
from app.config import now_local
from app.db import engine, get_session
from app.models import AppUser, LoginEvent
from app.routers import admin, auth


@pytest.mark.asyncio
@pytest.mark.skipif(os.getenv("WEBGSO_RUN_DB_TESTS") != "1", reason="requires an initialized PostgreSQL database")
async def test_admin_temporary_password_can_be_used_for_a_single_direct_reset():
    app = FastAPI()
    app.include_router(auth.router)
    app.include_router(admin.router)

    def account(role):
        return AppUser(email=f"reset-{uuid4()}@example.test", name="Reset trial", role=role,
                       password_hash=hash_password("original-password"), status="active", created_at=now_local())

    async with engine.connect() as connection:
        transaction = await connection.begin()
        try:
            async def http_session():
                async with AsyncSession(bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False) as s:
                    yield s

            app.dependency_overrides[get_session] = http_session
            operator = account("super_admin")
            user = account("plant_user")
            async with AsyncSession(bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False) as s:
                s.add_all(LoginEvent(email=user.email, ts=now_local(), success=False)
                          for _ in range(auth.MAX_FAILURES))
                s.add_all([operator, user])
                await s.commit()

            def credentials(user):
                return {"Authorization": f"Bearer {make_token(user)}"}

            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                payload = {"email": user.email, "temporary_password": "original-password", "password": "changed-password"}
                assert (await client.post("/auth/forgot-password", json={"email": user.email})).status_code == 404
                assert (await client.post("/auth/reset-password", json=payload)).status_code == 400

                admin_path = f"/admin/users/{user.id}/reset-password"
                assert (await client.post(admin_path, headers=credentials(user))).status_code == 403
                issued = await client.post(admin_path, headers=credentials(operator))
                assert issued.status_code == 200
                payload["temporary_password"] = issued.json()["temporary_password"]
                assert (await client.get("/auth/me", headers=credentials(user))).status_code == 401

                assert (await client.post("/auth/reset-password", json={**payload, "temporary_password": "invalid"})).status_code == 400
                assert (await client.post("/auth/reset-password", json=payload)).status_code == 200
                assert (await client.post("/auth/reset-password", json=payload)).status_code == 400

                login = await client.post("/auth/login", json={"email": user.email, "password": payload["password"]})
                assert login.status_code == 200
                live = {"Authorization": f"Bearer {login.json()['token']}"}
                change = await client.put("/auth/me/password", headers=live,
                                          json={"current": payload["password"], "new": "another-password"})
                assert change.status_code == 200
                assert (await client.get("/auth/me", headers=live)).status_code == 401
                fresh = {"Authorization": f"Bearer {change.json()['token']}"}
                assert (await client.get("/auth/me", headers=fresh)).status_code == 200
        finally:
            await transaction.rollback()
    await engine.dispose()
