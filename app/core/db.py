"""DB 엔진 / 세션.

접속 계정은 mtune_app_user (study + linking 읽기·쓰기).
분석자 계정(mtune_analyst_user)은 앱이 쓰지 않는다 — linking 접근이 막혀 있다.
"""
from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings

engine = create_async_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,
    pool_size=10,
    max_overflow=5,
    # 모든 커넥션의 타임존을 Asia/Seoul로 고정 → 조회·직렬화가 전부 KST
    connect_args={"options": f"-c timezone={settings.STUDY_TZ}"},
)

SessionLocal = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with SessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
