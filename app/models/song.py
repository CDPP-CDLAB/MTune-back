"""study 스키마 — Active arm (AI 작곡) + LLM 호출 로그.

emotion_text는 평문 보관하되 **타인에게 절대 노출하지 않는다.**
응답 DTO(schemas/active.py)에 이 필드를 만들지 않는 것으로 유출 경로를 없앤다.
"""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, SmallInteger, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

GENRE_TAGS = ("ballad", "indie_pop", "rnb", "acoustic_folk", "city_pop", "alt_rock")
VOCALS = ("female", "male")
MAX_ATTEMPTS_PER_WEEK = 3


class Song(Base):
    __tablename__ = "study_song"
    __table_args__ = {"schema": "study"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    is_seed: Mapped[bool] = mapped_column(Boolean, default=False)      # 연구팀이 미리 심은 공유곡
    participant_id: Mapped[int | None] = mapped_column(Integer)        # 시드면 NULL
    session_id: Mapped[int | None] = mapped_column(Integer)
    week: Mapped[int | None] = mapped_column(SmallInteger)
    attempt_no: Mapped[int | None] = mapped_column(SmallInteger)       # 주차당 1~3

    emotion_text: Mapped[str | None] = mapped_column(Text)             # 타인 노출 금지
    vocal_preference: Mapped[str] = mapped_column(String(10))
    genre_tag: Mapped[str] = mapped_column(String(20))

    title_ko: Mapped[str | None] = mapped_column(String(40))
    lyrics_ko: Mapped[str | None] = mapped_column(Text)
    style_en: Mapped[str | None] = mapped_column(Text)
    crisis_flag: Mapped[bool] = mapped_column(Boolean, default=False)

    audio_url: Mapped[str | None] = mapped_column(Text)
    duration_sec: Mapped[int | None] = mapped_column(SmallInteger)

    status: Mapped[str] = mapped_column(String(20), default="pending")
    error_message: Mapped[str | None] = mapped_column(Text)
    gen_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    gen_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    is_shared: Mapped[bool] = mapped_column(Boolean, default=False)
    shared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    unshared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    share_nickname: Mapped[str | None] = mapped_column(String(30))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LlmCall(Base):
    """Gemini · Mureka 원본 호출 로그 (프롬프트 인젝션 감사 · 에러 재현)."""

    __tablename__ = "study_llm_call"
    __table_args__ = {"schema": "study"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    song_id: Mapped[int] = mapped_column(Integer)
    stage: Mapped[str] = mapped_column(String(20))          # gemini_convert | music_generate
    provider: Mapped[str] = mapped_column(String(30))
    model: Mapped[str] = mapped_column(String(40))
    attempt: Mapped[int] = mapped_column(SmallInteger, default=1)
    request_payload: Mapped[dict] = mapped_column(JSONB)
    response_raw: Mapped[str | None] = mapped_column(Text)
    is_success: Mapped[bool] = mapped_column(Boolean, default=False)
    error_message: Mapped[str | None] = mapped_column(Text)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    called_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
