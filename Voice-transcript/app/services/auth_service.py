import re
from datetime import datetime, timedelta
from uuid import UUID

from fastapi import HTTPException, status, Request
from sqlalchemy.future import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func

from app.models.base import Organization, User, OrgPhoneNumber
from app.core.security import (
    hash_password,
    verify_password,
    create_access_token,
    create_refresh_token,
    hash_token,
)
from app.core.config import settings
from app.core import business_types
from app.services.org_phone_number_service import OrgPhoneNumberService
from app.services import plan_service

ROLE_HIERARCHY = {"owner": 4, "admin": 3, "member": 2, "viewer": 1}
MAX_ATTEMPTS = 5
LOCKOUT_MINUTES = 15


class AuthService:

    # ── CREATE ORGANIZATION ───────────────────────────────────────────────────

    async def create_organization(
        self,
        db: AsyncSession,
        org_name: str,
        plan: str,
        bus_type: str,
        calls_destination: str,
        num_agents: int = 1,
        max_phone_numbers: int = 2,
        primary_phone_number: str = None,
        secondary_phone_number: str = None,
    ) -> Organization:

        result = await db.execute(select(Organization).where(Organization.org_name == org_name))
        if result.scalars().first():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Organization '{org_name}' already exists.",
            )

        # The plan owns the seat limit and the Free allowance; `num_agents` from
        # the caller is intentionally ignored (feature 032). apply_plan_to_org
        # sets plan, num_agents, and the Free columns consistently.
        org = Organization(
            org_name=org_name,
            # Normalize to a canonical business type (feature 036, FR-003/SC-007)
            # so every org carries one of agency/real_estate/other.
            bus_type=business_types.normalize(bus_type).value,
            calls_destination=calls_destination,
            max_phone_numbers=max_phone_numbers,
        )
        plan_service.apply_plan_to_org(org, plan)
        db.add(org)
        await db.commit()
        await db.refresh(org)

        # Create phone numbers if provided
        if primary_phone_number:
            try:
                await OrgPhoneNumberService.add_phone_number(
                    db=db,
                    org_id=org.org_id,
                    phone_number=primary_phone_number,
                    label="Primary",
                )
            except HTTPException:
                # If phone creation fails, still return org (phone is optional on creation)
                pass

        if secondary_phone_number:
            try:
                await OrgPhoneNumberService.add_phone_number(
                    db=db,
                    org_id=org.org_id,
                    phone_number=secondary_phone_number,
                    label="Secondary",
                )
            except HTTPException:
                # If phone creation fails, still return org (phone is optional on creation)
                pass

        return org

    # ── CREATE USER ───────────────────────────────────────────────────────────
    async def create_user(
    self,
    db: AsyncSession,
    org_id: UUID,
    email: str,
    full_name: str,
    password: str,
    role: str
    ) -> User:

        # Guard: owner is reserved for the platform (feature 032) — customers
        # may only be admin/member/viewer.
        if role == "owner":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="The 'owner' role is reserved for the platform; choose admin, member, or viewer.",
            )

        # Guard: org must exist
        org_result = await db.execute(select(Organization).where(Organization.org_id == org_id))
        org = org_result.scalars().first()
        if not org:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Organization '{org_id}' not found.",
            )

        # Guard: check if max agents reached
        count_result = await db.execute(
            select(func.count(User.user_id)).where(
                User.org_id == org_id,
                User.is_active == True        # only count active users
            )
        )
        current_count = count_result.scalar()
        if current_count >= org.num_agents:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Organization has reached its maximum number of agents ({org.num_agents}). "
                   f"Please upgrade your plan or increase the agent limit.",
            )


        # Guard: email must be unique
        result = await db.execute(select(User).where(User.email == email.lower()))
        if result.scalars().first():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A user with this email already exists.",
            )
        
        # Guard: cannot assign role >= your own (skip for first user registration)
        #if current_user and ROLE_HIERARCHY.get(role, 0) >= ROLE_HIERARCHY.get(current_user.role, 0):
        #    raise HTTPException(
        #        status_code=status.HTTP_403_FORBIDDEN,
        #        detail=f"Cannot assign role '{role}' — it equals or exceeds your own.",
        #    )


        user = User(
            org_id=org_id,                  # ← use the one from request
            email=email.lower(),
            full_name=full_name,
            hashed_password=hash_password(password),
            role=role,
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
        return user

    # -- SIGN UP ----------------------
    async def register(self, db: AsyncSession, payload, request: Request):

        # Platform config: the owner of every org is YOUR alias account, and you
        # control its password (feature 032). Both must be configured.
        owner_password = (settings.PLATFORM_OWNER_PASSWORD or "").strip()
        base_admin = (settings.PLATFORM_ADMIN_EMAIL or "").strip().lower()
        if not owner_password:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="PLATFORM_OWNER_PASSWORD is not configured.",
            )
        if not base_admin or "@" not in base_admin:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="PLATFORM_ADMIN_EMAIL is not configured.",
            )

        # Guard: customer email already exists
        email_result = await db.execute(select(User).where(User.email == payload.email.lower()))
        if email_result.scalars().first():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already exists.",
            )

        # Guard: org name already exists
        org_result = await db.execute(select(Organization).where(Organization.org_name == payload.org_name))
        if org_result.scalars().first():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Organization '{payload.org_name}' already exists.",
            )

        # Derive a unique owner alias from your admin email: local+<slug>@domain
        local, _, domain = base_admin.partition("@")
        slug = re.sub(r"[^a-z0-9]+", "", payload.org_name.lower())[:30] or "org"
        owner_email = f"{local}+{slug}@{domain}"
        suffix = 1
        while (await db.execute(select(User).where(User.email == owner_email))).scalars().first():
            suffix += 1
            owner_email = f"{local}+{slug}{suffix}@{domain}"
        if owner_email == payload.email.lower():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Customer email collides with the reserved owner alias; use a different one.",
            )

        # Create Organization. The plan drives the seat limit and the Free
        # allowance (feature 032); a caller-supplied num_agents is ignored.
        org = Organization(
            org_name=payload.org_name,
            # Normalize to a canonical business type (feature 036, FR-003/SC-007).
            bus_type=business_types.normalize(payload.bus_type).value,
            calls_destination=payload.calls_destination,
            max_phone_numbers=getattr(payload, 'max_phone_numbers', 2) or 2,
        )
        plan_service.apply_plan_to_org(org, payload.plan)
        db.add(org)
        await db.flush()        # get org_id before creating users

        # OWNER = your alias account (you control the password). It fills the
        # second Free seat. The customer is the provided user and is never owner.
        owner = User(
            org_id=org.org_id,
            email=owner_email,
            full_name=f"{payload.org_name} Owner",
            hashed_password=hash_password(owner_password),
            role="owner",
        )
        db.add(owner)

        user = User(
            org_id=org.org_id,
            email=payload.email.lower(),
            full_name=payload.full_name,
            hashed_password=hash_password(payload.password),
            role=(getattr(payload, "role", None) or "admin"),  # customer; never owner
        )
        db.add(user)

        await db.commit()
        await db.refresh(user)
        await db.refresh(org)

        # Create phone numbers if provided
        if getattr(payload, 'primary_phone_number', None):
            try:
                await OrgPhoneNumberService.add_phone_number(
                    db=db,
                    org_id=org.org_id,
                    phone_number=payload.primary_phone_number,
                    label="Primary",
                )
            except HTTPException:
                # If phone creation fails, still return (phone is optional on creation)
                pass

        if getattr(payload, 'secondary_phone_number', None):
            try:
                await OrgPhoneNumberService.add_phone_number(
                    db=db,
                    org_id=org.org_id,
                    phone_number=payload.secondary_phone_number,
                    label="Secondary",
                )
            except HTTPException:
                # If phone creation fails, still return (phone is optional on creation)
                pass

        # Issue tokens so user is logged in immediately
        token_data = {
            "sub": str(user.user_id),
            "org": str(user.org_id),
            "role": user.role,
        }
        access_token = create_access_token(token_data)
        refresh_token = create_refresh_token(token_data)

        user.refresh_token_hash = hash_token(refresh_token)
        await db.commit()

        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "bearer",
            "user_id": str(user.user_id),
            "org_id": str(org.org_id),
            "role": user.role,
            # Surface the org's timezone so the frontend renders org-local times
            # from first login (feature 010-org-timezone-sync).
            "org_timezone": org.timezone,
        }
    # ── SIGN IN ───────────────────────────────────────────────────────────────

    async def sign_in(
        self,
        db: AsyncSession,
        email: str,
        password: str,
        request: Request,
    ):
        result = await db.execute(select(User).where(User.email == email.lower()))
        user = result.scalars().first()

        _fail = HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

        if not user:
            raise _fail

        if user.locked_until and datetime.utcnow() < user.locked_until:
            mins = int((user.locked_until - datetime.utcnow()).total_seconds() // 60) + 1
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Account locked. Try again in {mins} min.",
            )

        if not verify_password(password, user.hashed_password):
            user.failed_login_attempts += 1
            if user.failed_login_attempts >= MAX_ATTEMPTS:
                user.locked_until = datetime.utcnow() + timedelta(minutes=LOCKOUT_MINUTES)
                user.failed_login_attempts = 0
            await db.commit()
            raise _fail

        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Account deactivated.",
            )

        user.failed_login_attempts = 0
        user.locked_until = None
        user.last_login_at = datetime.utcnow()
        user.last_login_ip = request.client.host

        token_data = {
            "sub": str(user.user_id),
            "org": str(user.org_id),
            "role": user.role,
        }
        access_token = create_access_token(token_data)
        refresh_token = create_refresh_token(token_data)

        user.refresh_token_hash = hash_token(refresh_token)
        await db.commit()

        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "bearer",
            "expires_in": settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            "org_timezone": await self.get_org_timezone(db, user.org_id),
        }

    # ── REFRESH TOKEN ─────────────────────────────────────────────────────────

    async def refresh_token(self, db: AsyncSession, refresh_token: str):
        from jose import JWTError
        from app.core.security import decode_refresh_token, verify_token_hash

        exc = HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token.",
        )

        try:
            payload = decode_refresh_token(refresh_token)
            user_id: str = payload.get("sub")
            if not user_id:
                raise exc
        except JWTError:
            raise exc

        result = await db.execute(
            select(User).where(User.user_id == UUID(user_id), User.is_active == True)
        )
        user = result.scalars().first()
        if not user or not user.refresh_token_hash:
            raise exc

        if not verify_token_hash(refresh_token, user.refresh_token_hash):
            raise exc

        # Rotate tokens
        token_data = {
            "sub": str(user.user_id),
            "org": str(user.org_id),
            "role": user.role,
        }
        new_access_token = create_access_token(token_data)
        new_refresh_token = create_refresh_token(token_data)

        user.refresh_token_hash = hash_token(new_refresh_token)
        await db.commit()

        return {
            "access_token": new_access_token,
            "refresh_token": new_refresh_token,
            "token_type": "bearer",
            "org_timezone": await self.get_org_timezone(db, user.org_id),
        }

    # ── GET ORG USERS ─────────────────────────────────────────────────────────

    async def get_org_users(self, db: AsyncSession, org_id: UUID) -> list[User]:
        result = await db.execute(
            select(User)
            .where(User.org_id == org_id)
            .order_by(User.created_at)
        )
        return result.scalars().all()

    # ── ORG TIMEZONE ──────────────────────────────────────────────────────────

    async def get_org_timezone(self, db: AsyncSession, org_id: UUID) -> str:
        """The org's IANA timezone, surfaced on auth responses so the frontend
        renders org-local times (feature 010-org-timezone-sync). Falls back to
        the system default if the org/column is somehow missing."""
        row = await db.execute(
            select(Organization.timezone).where(Organization.org_id == org_id)
        )
        return row.scalar() or "Asia/Jerusalem"

    # ── SIGN OUT ──────────────────────────────────────────────────────────────

    async def sign_out(self, db: AsyncSession, current_user: User):
        current_user.refresh_token_hash = None
        await db.commit()
        return {"message": "Signed out successfully."}