from uuid import UUID
from typing import Optional, List, Tuple
import pandas as pd
import io

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func, or_

from app.models.base import Contact, User
from app.services import dashboard_service
from app.services.dashboard_service import invalidate_contacts_for_org

# Same hard cap as the leads list — see spec 023, FR-009.
LIST_HARD_CAP = 1000


class ContactService:

    # ── CREATE ────────────────────────────────────────────────────────────────

    @staticmethod
    async def create_contact(
        db: AsyncSession,
        name: str,
        current_user: User,
        phone_number: Optional[str] = None,
        email: Optional[str] = None,
        extra_data: Optional[dict] = None,
    ) -> Contact:
        contact = Contact(
            org_id=current_user.org_id,
            name=name,
            phone_number=phone_number or "",
            email=email,
            extra_data=extra_data,
        )
        db.add(contact)
        await db.commit()
        await db.refresh(contact)
        # New contact → dashboard total_contacts must invalidate.
        await dashboard_service.invalidate_for_org_data(current_user.org_id)
        await invalidate_contacts_for_org(current_user.org_id)
        return contact

    # ── PREVIEW COLUMNS ───────────────────────────────────────────────────────

    @staticmethod
    async def preview_contact_columns(contents: bytes, filename: str) -> dict:
        try:
            if filename.endswith(".csv"):
                df = pd.read_csv(io.BytesIO(contents), nrows=3)
            elif filename.endswith(".xlsx") or filename.endswith(".xls"):
                df = pd.read_excel(io.BytesIO(contents), nrows=3)
            else:
                raise HTTPException(
                    status_code=400,
                    detail="Unsupported file format. Use .csv or .xlsx only.",
                )
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Could not read file: {str(e)}")

        return {
            "columns": list(df.columns),
            "sample_rows": df.fillna("").to_dict(orient="records"),
            "total_columns": len(df.columns),
        }

    # ── UPLOAD FROM FILE (CSV / XLSX) ─────────────────────────────────────────

    @staticmethod
    async def upload_contacts(
        db: AsyncSession,
        contents: bytes,
        filename: str,
        name_column: str,
        current_user: User,
        phone_column: Optional[str] = None,
        email_column: Optional[str] = None,
    ) -> dict:
        # ── Parse file ────────────────────────────────────────────
        try:
            if filename.endswith(".csv"):
                df = pd.read_csv(io.BytesIO(contents))
            elif filename.endswith(".xlsx") or filename.endswith(".xls"):
                df = pd.read_excel(io.BytesIO(contents))
            else:
                raise HTTPException(
                    status_code=400,
                    detail="Unsupported file format. Use .csv or .xlsx only.",
                )
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Could not read file: {str(e)}")

        # ── Validate columns exist ────────────────────────────────
        for col, label in [
            (name_column,  "name_column"),
            (phone_column, "phone_column"),
            (email_column, "email_column"),
        ]:
            if col and col not in df.columns:
                raise HTTPException(
                    status_code=400,
                    detail=f"Column '{col}' ({label}) not found in file.",
                )

        mapped_columns = {name_column, phone_column, email_column} - {None}

        total_rows = len(df)
        imported = 0
        skipped = 0
        errors: List[str] = []

        for index, row in df.iterrows():
            row_num = index + 2

            raw_name = str(row.get(name_column, "")).strip() if name_column else ""
            if not raw_name or raw_name.lower() == "nan":
                errors.append(f"Row {row_num}: missing name — skipped")
                skipped += 1
                continue

            phone = (
                str(row.get(phone_column, "")).strip()
                if phone_column and pd.notna(row.get(phone_column))
                else ""
            )
            email = (
                str(row.get(email_column, "")).strip()
                if email_column and pd.notna(row.get(email_column))
                else None
            )

            extra_data = {
                col: row[col]
                for col in df.columns
                if col not in mapped_columns and pd.notna(row[col])
            }

            contact = Contact(
                org_id=current_user.org_id,
                name=raw_name,
                phone_number=phone,
                email=email,
                extra_data=extra_data if extra_data else None,
            )
            db.add(contact)
            imported += 1

        await db.commit()
        if imported > 0:
            # Bulk contact import changed dashboard total_contacts.
            await dashboard_service.invalidate_for_org_data(current_user.org_id)
            await invalidate_contacts_for_org(current_user.org_id)
        return {
            "total_rows": total_rows,
            "imported": imported,
            "skipped": skipped,
            "errors": errors[:50],
        }

    # ── LIST (paginated, feature 023) ─────────────────────────────────────────

    @staticmethod
    async def list_contacts(
        db: AsyncSession,
        current_user: User,
        page: int = 1,
        page_size: int = 50,
        all_mode: bool = False,
        q: Optional[str] = None,
    ) -> Tuple[List[Contact], int, bool]:
        """List contacts for the caller's org, paginated. Returns (items, total, truncated).

        Canonical order: created_at DESC, contact_id ASC (deterministic tiebreaker).
        """
        base_filter = Contact.org_id == current_user.org_id

        def with_search(stmt):
            if q and q.strip():
                pattern = f"%{q.strip()}%"
                return stmt.where(
                    or_(
                        Contact.name.ilike(pattern),
                        Contact.email.ilike(pattern),
                        Contact.phone_number.ilike(pattern),
                    )
                )
            return stmt

        count_stmt = with_search(select(func.count()).select_from(Contact).where(base_filter))
        total = (await db.execute(count_stmt)).scalar_one()

        items_stmt = with_search(
            select(Contact).where(base_filter)
            .order_by(Contact.created_at.desc(), Contact.contact_id.asc())
        )
        if all_mode:
            items_stmt = items_stmt.limit(LIST_HARD_CAP)
        else:
            effective_size = max(1, min(page_size, LIST_HARD_CAP))
            offset = (max(1, page) - 1) * effective_size
            items_stmt = items_stmt.limit(effective_size).offset(offset)

        items = (await db.execute(items_stmt)).scalars().all()
        truncated = bool(all_mode and total > LIST_HARD_CAP)
        return list(items), int(total), truncated

    # ── GET SINGLE ────────────────────────────────────────────────────────────

    @staticmethod
    async def get_contact(
        db: AsyncSession,
        contact_id: UUID,
        current_user: User,
    ) -> Contact:
        result = await db.execute(
            select(Contact).where(
                Contact.contact_id == contact_id,
                Contact.org_id == current_user.org_id,
            )
        )
        contact = result.scalars().first()
        if not contact:
            raise HTTPException(status_code=404, detail="Contact not found.")
        return contact

    # ── UPDATE ────────────────────────────────────────────────────────────────

    @staticmethod
    async def update_contact(
        db: AsyncSession,
        contact_id: UUID,
        current_user: User,
        name: Optional[str] = None,
        phone_number: Optional[str] = None,
        email: Optional[str] = None,
        extra_data: Optional[dict] = None,
    ) -> Contact:
        result = await db.execute(
            select(Contact).where(
                Contact.contact_id == contact_id,
                Contact.org_id == current_user.org_id,
            )
        )
        contact = result.scalars().first()
        if not contact:
            raise HTTPException(status_code=404, detail="Contact not found.")

        if name is not None:
            contact.name = name
        if phone_number is not None:
            contact.phone_number = phone_number
        if email is not None:
            contact.email = email
        if extra_data is not None:
            contact.extra_data = extra_data

        await db.commit()
        await db.refresh(contact)
        await invalidate_contacts_for_org(current_user.org_id)
        return contact

    # ── DELETE ────────────────────────────────────────────────────────────────

    @staticmethod
    async def delete_contact(
        db: AsyncSession,
        contact_id: UUID,
        current_user: User,
    ) -> dict:
        result = await db.execute(
            select(Contact).where(
                Contact.contact_id == contact_id,
                Contact.org_id == current_user.org_id,
            )
        )
        contact = result.scalars().first()
        if not contact:
            raise HTTPException(status_code=404, detail="Contact not found.")

        await db.delete(contact)
        await db.commit()
        # Contact deletion drops dashboard total_contacts.
        await dashboard_service.invalidate_for_org_data(current_user.org_id)
        await invalidate_contacts_for_org(current_user.org_id)
        return {"status": "deleted", "contact_id": str(contact_id)}
