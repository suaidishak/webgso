import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import current_user, hash_password, make_token, replace_password, verify_password, visible_plant_ids
from ..config import now_local
from ..db import get_session
from ..models import AppUser, LoginEvent, Organisation, Plant

router = APIRouter(prefix="/auth", tags=["auth"])
MAX_FAILURES, LOCKOUT = 5, timedelta(minutes=15)


class RegisterIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    email: EmailStr
    company: str = Field(min_length=2, max_length=200)
    company_type: str = Field(pattern="^(GSO|LSS)$")


class TourIn(BaseModel):
    show: bool


class LoginIn(BaseModel):
    email: str = Field(max_length=320)
    password: str


def user_out(u: AppUser, plants: list[str] | None = None) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name, "role": u.role, "status": u.status,
            "organisation": u.organisation.name if u.organisation else None,
            "organisation_type": u.organisation.type if u.organisation else None,
            "created_at": u.created_at, "approved_at": u.approved_at, "last_login_at": u.last_login_at,
            "plants": plants, "show_tour": u.show_tour is not False}


@router.post("/register", status_code=201)
async def register(body: RegisterIn, s: AsyncSession = Depends(get_session)):
    email = body.email.lower()
    if (await s.execute(select(AppUser).where(AppUser.email == email))).first():
        raise HTTPException(409, "An account with this email already exists")
    org = (await s.execute(select(Organisation).where(func.lower(Organisation.name) == body.company.lower())
                           )).scalar_one_or_none()
    if org is None:
        org = Organisation(name=body.company.strip(), type=body.company_type)
        s.add(org)
        await s.flush()
    s.add(AppUser(email=email, name=body.name.strip(), organisation_id=org.id,
                  password_hash=hash_password(secrets.token_urlsafe(32)), status="pending", created_at=now_local()))
    await s.commit()
    return {"status": "pending", "message": "A Super Admin will review your request and share a temporary password privately after approval."}


async def _verify_credentials(email: str, password: str, request: Request, s: AsyncSession,
                              *, temporary_only: bool = False) -> AppUser:
    now = now_local(precise=True)
    ip = request.client.host if request.client else None
    user = await s.scalar(select(AppUser).where(AppUser.email == email).with_for_update(of=AppUser))
    failures = select(func.count()).select_from(LoginEvent).where(
        LoginEvent.email == email, LoginEvent.success.is_(False), LoginEvent.ts > now - LOCKOUT)
    if user is not None:
        # Attempts made before this account existed must not lock the new account.
        failures = failures.where(LoginEvent.user_id == user.id)
        if user.approved_at is not None:
            failures = failures.where(LoginEvent.ts >= user.approved_at)
    recent_fail = await s.scalar(failures)
    if recent_fail >= MAX_FAILURES:
        raise HTTPException(429, "Too many failed attempts. Try again in 15 minutes.")
    eligible = user is not None and (not temporary_only or (user.status == "active" and user.password_is_temporary))
    ok = eligible and verify_password(password, user.password_hash)
    s.add(LoginEvent(email=email, user_id=user.id if user else None, ts=now, ip=ip, success=ok))
    if not ok:
        await s.commit()
        if temporary_only:
            raise HTTPException(400, "The email or temporary password is incorrect. Ask your Super Admin for a temporary password.")
        raise HTTPException(401, "Wrong email or password")
    return user


@router.post("/login")
async def login(body: LoginIn, request: Request, s: AsyncSession = Depends(get_session)):
    user = await _verify_credentials(body.email.lower(), body.password, request, s)
    if user.status == "pending":
        await s.commit()
        raise HTTPException(403, "Your account is waiting for admin approval")
    if user.status != "active":
        await s.commit()
        raise HTTPException(403, "Your account is disabled")
    if user.password_is_temporary:
        await s.commit()
        raise HTTPException(403, "Use Set or reset password to replace your temporary password before signing in.")
    show_tour_on_login = user.last_login_at is None and user.show_tour
    user.last_login_at = now_local()
    await s.commit()
    return {"token": make_token(user), "user": user_out(user), "show_tour_on_login": show_tour_on_login}


class ResetPasswordIn(BaseModel):
    email: str = Field(max_length=320)
    temporary_password: str
    password: str


@router.post("/reset-password")
async def reset_password(body: ResetPasswordIn, request: Request, s: AsyncSession = Depends(get_session)):
    if not 10 <= len(body.password) <= 200:
        raise HTTPException(400, "Use a password between 10 and 200 characters")
    if body.temporary_password == body.password:
        raise HTTPException(400, "Choose a password different from the temporary password")
    user = await _verify_credentials(body.email.strip().lower(), body.temporary_password, request, s, temporary_only=True)
    replace_password(user, body.password)
    await s.commit()
    return {"ok": True}


@router.get("/me")
async def me(user: AppUser = Depends(current_user), s: AsyncSession = Depends(get_session)):
    ids = await visible_plant_ids(user, s)
    plants = (await s.execute(select(Plant.mnemonic).where(Plant.id.in_(ids)).order_by(Plant.mnemonic))).scalars().all()
    return user_out(user, list(plants))


@router.put("/me/tour")
async def set_tour(body: TourIn, user: AppUser = Depends(current_user), s: AsyncSession = Depends(get_session)):
    """Save whether the account is eligible for the first-login tour."""
    u = await s.get(AppUser, user.id)
    u.show_tour = body.show
    await s.commit()
    return {"show_tour": u.show_tour}


class PasswordIn(BaseModel):
    current: str
    new: str = Field(min_length=10, max_length=200)


@router.put("/me/password")
async def change_password(body: PasswordIn, user: AppUser = Depends(current_user), s: AsyncSession = Depends(get_session)):
    """Change your own password (for example after the super admin gave you a temporary one)."""
    u = await s.scalar(select(AppUser).where(AppUser.id == user.id).with_for_update(of=AppUser)
                       .execution_options(populate_existing=True))
    if not verify_password(body.current, u.password_hash):
        raise HTTPException(400, "Your current password is wrong")
    replace_password(u, body.new)
    await s.commit()
    return {"ok": True, "token": make_token(u)}
