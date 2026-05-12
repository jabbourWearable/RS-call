from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlmodel import SQLModel
from app.core.config import settings

engine = create_async_engine(
    settings.DATABASE_URL,
    echo=False,
    pool_pre_ping=True,
    pool_recycle=1800,
    # Database sits behind PgBouncer in transaction-pool mode (Supabase / Neon /
    # similar). PgBouncer rotates each transaction onto a different backend
    # connection, so asyncpg's per-connection prepared-statement cache breaks
    # ("prepared statement __asyncpg_stmt_N__ does not exist"). Disable both
    # caches: statement_cache_size for asyncpg itself, prepared_statement_cache_size
    # for SQLAlchemy's asyncpg wrapper.
    connect_args={
        "statement_cache_size": 0,
        "prepared_statement_cache_size": 0,
    },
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