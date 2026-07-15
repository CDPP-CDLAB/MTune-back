"""MTune 백엔드 (FastAPI).

nginx가 앞단에서 /api → 이 앱, /audio → 파일 직접 서빙, / → Nuxt 로 나눈다.
따라서 여기서는 /api/* 만 담당한다.
"""
import asyncio
import logging
import sys

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.api import active, admin, auth, enroll, events, listen, receptive, session, survey
from app.core.config import settings
from app.core.db import engine

logging.basicConfig(level=logging.INFO)

# Windows 로컬 개발 전용: psycopg async는 기본 ProactorEventLoop에서 동작하지 않는다.
# 운영(Linux 컨테이너)에는 영향이 없다.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

app = FastAPI(title="MTune API", version="0.1.0", docs_url="/api/docs", openapi_url="/api/openapi.json")

# 운영에서는 같은 도메인(nginx 프록시)이라 CORS가 필요 없다.
# 로컬 개발(Nuxt dev 3000 → 백엔드 8000)에서만 쓰인다.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(enroll.router)
app.include_router(auth.router)
app.include_router(survey.router)
app.include_router(active.router)
app.include_router(receptive.router)
app.include_router(listen.router)
app.include_router(session.router)
app.include_router(events.router)
app.include_router(admin.router)

# 오디오 파일(생성곡 · 트랙 · 시드곡).
# 운영에서는 nginx가 /audio/를 디스크에서 직접 서빙하므로 여기까지 오지 않는다.
# 로컬 개발과 nginx 없이 띄우는 경우를 위한 백업 경로다.
_audio_dir = Path(settings.AUDIO_DIR)
_audio_dir.mkdir(parents=True, exist_ok=True)
app.mount("/audio", StaticFiles(directory=_audio_dir), name="audio")


@app.on_event("startup")
async def warn_dev_flags() -> None:
    if settings.DEV_FAKE_MUSIC:
        logging.warning(
            "⚠️  DEV_FAKE_MUSIC=true — Gemini·Mureka를 호출하지 않고 가짜 곡을 만듭니다. "
            "운영 배포 전에 반드시 false로 바꾸세요."
        )


@app.get("/api/health", tags=["health"])
async def health() -> dict:
    async with engine.connect() as conn:
        db_ok = (await conn.scalar(text("SELECT 1"))) == 1
        tz = await conn.scalar(text("SHOW timezone"))
    return {"ok": True, "db": db_ok, "db_timezone": tz, "study_tz": settings.STUDY_TZ}
