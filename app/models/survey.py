"""study 스키마 — 설문(4개 도구 공용, 문항 단위 저장).

(participant_id, week, instrument, phase)가 제출 1건을 유일하게 특정한다.
submitted_at IS NULL = 도중 이탈 → 답한 문항까지만 item 행이 남는다 (RQ3b item 수준 근거).
"""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

# 도구별 문항 코드와 값 범위 (schema.sql의 CHECK와 일치해야 한다)
INSTRUMENT_ITEMS: dict[str, list[str]] = {
    "PHQ9": [f"phq9_q{i}" for i in range(1, 10)],
    "SAM": ["sam_valence", "sam_arousal"],
    "UMUX_LITE": ["umux_q1", "umux_q2"],
    "SOCIAL_PRESENCE": ["sp_q1", "sp_q2", "sp_q3", "sp_q4"],
}

INSTRUMENT_RANGE: dict[str, tuple[int, int]] = {
    "PHQ9": (0, 3),
    "SAM": (1, 9),
    "UMUX_LITE": (1, 7),
    "SOCIAL_PRESENCE": (1, 7),
}


class SurveyResponse(Base):
    __tablename__ = "study_survey_response"
    __table_args__ = {"schema": "study"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    participant_id: Mapped[int] = mapped_column(Integer)
    session_id: Mapped[int | None] = mapped_column(Integer)   # week 0(스크리닝)은 NULL
    week: Mapped[int] = mapped_column(SmallInteger)
    instrument: Mapped[str] = mapped_column(String(20))
    phase: Mapped[str] = mapped_column(String(12))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_complete: Mapped[bool] = mapped_column(Boolean, default=False)


class SurveyItem(Base):
    __tablename__ = "study_survey_item"
    __table_args__ = {"schema": "study"}

    response_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_code: Mapped[str] = mapped_column(String(30), primary_key=True)
    value: Mapped[int] = mapped_column(SmallInteger)
    first_focus_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    answered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    change_count: Mapped[int] = mapped_column(SmallInteger, default=0)   # 망설임 지표
