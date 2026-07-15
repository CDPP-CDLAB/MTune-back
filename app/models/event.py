"""study 스키마 — 행동 로그 (RQ3 퍼널 · 히트맵).

payload에는 이름·전화·생년월일·PIN·감정 텍스트 원문·댓글 본문을 넣지 않는다.
프론트가 실수로 보내도 서버가 화이트리스트로 버린다 (services/events.py).
"""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, SmallInteger, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class EventLog(Base):
    __tablename__ = "study_event_log"
    __table_args__ = {"schema": "study"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    participant_id: Mapped[int | None] = mapped_column(Integer)     # 등록 전(스크리닝)은 NULL
    session_id: Mapped[int | None] = mapped_column(Integer)
    anon_session_key: Mapped[str | None] = mapped_column(String(40))
    week: Mapped[int | None] = mapped_column(SmallInteger)
    arm: Mapped[str | None] = mapped_column(String(10))
    event_name: Mapped[str] = mapped_column(String(50))
    page_path: Mapped[str | None] = mapped_column(String(60))       # stage 수준
    target_testid: Mapped[str | None] = mapped_column(String(60))   # item 수준
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)
    viewport_w: Mapped[int | None] = mapped_column(SmallInteger)
    viewport_h: Mapped[int | None] = mapped_column(SmallInteger)
    pos_x: Mapped[int | None] = mapped_column(SmallInteger)         # on-screen 수준
    pos_y: Mapped[int | None] = mapped_column(SmallInteger)
    scroll_depth_pct: Mapped[int | None] = mapped_column(SmallInteger)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    client_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # 간격 계산용
    server_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))         # 정렬 기준
