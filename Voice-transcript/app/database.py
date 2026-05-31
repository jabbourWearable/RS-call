from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlmodel import SQLModel
from app.core.config import settings

# Database may sit behind PgBouncer in transaction-pool mode (Supabase port 6543
# / Neon / similar). PgBouncer rotates each transaction onto a different backend
# connection, so asyncpg's per-connection prepared-statement cache breaks
# ("prepared statement __asyncpg_stmt_N__ does not exist" / "already exists").
# Disable BOTH caches: statement_cache_size for asyncpg itself, and
# prepared_statement_cache_size for SQLAlchemy's asyncpg wrapper.
#
# NOTE: these args MUST also be used by Alembic's engine (alembic/env.py) — the
# entrypoint runs `alembic upgrade head` BEFORE uvicorn, so a misconfigured
# Alembic engine crashes the whole container at boot. Keep them shared via this
# constant so the two engines can never drift.
ASYNCPG_CONNECT_ARGS = {
    "statement_cache_size": 0,
    "prepared_statement_cache_size": 0,
}

engine = create_async_engine(
    settings.DATABASE_URL,
    echo=False,
    pool_pre_ping=True,
    pool_recycle=1800,
    connect_args=ASYNCPG_CONNECT_ARGS,
)

async_session_maker = sessionmaker(
    engine, class_=AsyncSession, expire_on_commit=False
)

async def get_session() -> AsyncSession:
    """Dependency for FastAPI routes to get a DB session."""
    async with async_session_maker() as session:
        yield session

async def create_tables():
    """Creates all tables on startup."""
    from app.models.base import Organization, User, Contact, Call, Transcription, CallInsights

    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)

    print("✅ Database tables verified/created.")