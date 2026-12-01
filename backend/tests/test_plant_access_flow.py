"""Run with WEBGSO_RUN_DB_TESTS=1 against an initialized WebGSO PostgreSQL database."""
import csv
import os
from io import BytesIO, StringIO
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import hash_password
from app.config import now_local
from app.db import engine, get_session
from app.models import AppUser, Plant, PollAttempt
from app.routers import admin, auth, data, reports


@pytest.mark.asyncio
@pytest.mark.skipif(os.getenv("WEBGSO_RUN_DB_TESTS") != "1", reason="requires an initialized PostgreSQL database")
async def test_saved_plant_access_and_branding(monkeypatch):
    app = FastAPI()
    for module in (admin, auth, data, reports):
        app.include_router(module.router, prefix="/api/v1")
    password = str(uuid4())
    encoded = hash_password(password)
    async with engine.connect() as connection:
        tx = await connection.begin()
        try:
            def session():
                return AsyncSession(bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False)

            async def http_session():
                async with session() as s:
                    yield s

            app.dependency_overrides[get_session] = http_session
            monkeypatch.setattr(reports, "SessionLocal", session)

            async with session() as s:
                admin_user, plant_user = [
                    AppUser(email=f"webgso-test-{uuid4()}@example.test", name="Test account",
                            password_hash=encoded, role=role, status="active", created_at=now_local())
                    for role in ("super_admin", "plant_user")
                ]
                first, second = [
                    Plant(mnemonic=uuid4().hex[:8], name="Test plant", polling_enabled=False)
                    for _ in range(2)
                ]
                s.add_all([admin_user, plant_user, first, second])
                await s.flush()
                s.add_all(PollAttempt(plant_id=plant.id, category="rolling", url="http://example.test",
                                     started_at=now_local(), http_status=200, is_valid=True)
                          for plant in (first, second))
                await s.commit()

            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1/") as client:
                async def login(account):
                    response = await client.post("auth/login", json={"email": account.email, "password": password})
                    assert response.status_code == 200
                    return {"Authorization": f"Bearer {response.json()['token']}"}

                admin_headers = await login(admin_user)
                saved_logos = {}
                for plant, color in ((first, "#115533"), (second, "#884422")):
                    output = BytesIO()
                    Image.new("RGB", (40, 16), color).save(output, format="PNG")
                    image = output.getvalue()
                    saved_logo = await client.put(f"admin/plants/{plant.mnemonic}/logo", headers=admin_headers, content=image)
                    assert saved_logo.status_code == 200
                    saved_logos[plant.mnemonic] = saved_logo.json()["logo"]
                    assert saved_logos[plant.mnemonic].startswith("data:image/png;base64,")

                user_path = f"admin/users/{plant_user.id}"
                saved_role = await client.put(user_path, headers=admin_headers, json={"role": "gso"})
                assert saved_role.status_code == 200
                assert (await client.get("auth/me", headers=await login(plant_user))).json()["role"] == "gso"

                for assigned, denied in ((first, second), (second, first)):
                    selected = assigned.mnemonic
                    payload = {"role": "plant_user", "plants": [selected.upper()]}
                    saved = await client.put(user_path, headers=admin_headers, json=payload)
                    assert saved.status_code == 200
                    assert saved.json()["user"]["plants"] == [selected]

                    headers = await login(plant_user)
                    profile = await client.get("auth/me", headers=headers)
                    assert profile.json()["role"] == "plant_user"
                    assert profile.json()["plants"] == [selected]

                    fleet = await client.get("fleet/status", headers=headers)
                    assert fleet.status_code == 200
                    assert [row["mnemonic"] for row in fleet.json()["plants"]] == [selected]

                    params = {"view": "polls", "plants": f"{first.mnemonic},{second.mnemonic}"}
                    report = await client.get("reports/rows", params=params, headers=headers)
                    assert report.status_code == 200
                    assert [row["plant"] for row in report.json()["rows"]] == [selected]
                    export = await client.get("reports/export.csv", params=params, headers=headers)
                    assert export.status_code == 200
                    rows = csv.DictReader(StringIO(export.content.decode("utf-8-sig")))
                    assert [row["Plant"] for row in rows] == [selected]

                    logo = await client.get(f"plants/{selected}/logo", headers=headers)
                    assert logo.status_code == 200
                    assert logo.json()["logo"] == saved_logos[selected]
                    assert (await client.get(f"plants/{denied.mnemonic}/logo", headers=headers)).status_code == 404
                    assert (await client.put(f"admin/plants/{selected}/logo", headers=headers, content=image)).status_code == 403

                logo_path = f"admin/plants/{second.mnemonic}/logo"
                assert (await client.put(logo_path, headers=admin_headers, content=b"<svg/>")).status_code == 400
                assert (await client.put(logo_path, headers=admin_headers, content=b"x" * (512 * 1024 + 1))).status_code == 413
                assert (await client.delete(logo_path, headers=admin_headers)).status_code == 200
                removed = await client.get(f"plants/{second.mnemonic}/logo", headers=headers)
                assert removed.json()["logo"] is None
        finally:
            await tx.rollback()
    await engine.dispose()
