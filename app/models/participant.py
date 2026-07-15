"""study 스키마 — 참가자 · 설정 · 동의 · 세션 · 위기 이벤트."""
from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Integer, SmallInteger, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class StudyConfig(Base):
    __tablename__ = "study_config"
    __table_args__ = {"schema": "study"}

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, default=1)
    capacity: Mapped[int] = mapped_column(SmallInteger)
    min_participants: Mapped[int] = mapped_column(SmallInteger)
    recruitment_open: Mapped[bool] = mapped_column(Boolean)
    recruitment_closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    close_reason: Mapped[str | None] = mapped_column(String(30))
    study_start_date: Mapped[date] = mapped_column(Date)
    week1_start: Mapped[date] = mapped_column(Date)
    week1_end: Mapped[date] = mapped_column(Date)
    week2_start: Mapped[date] = mapped_column(Date)
    week2_end: Mapped[date] = mapped_column(Date)
    week3_start: Mapped[date] = mapped_column(Date)
    week3_end: Mapped[date] = mapped_column(Date)
    phq9_exclude_threshold: Mapped[int] = mapped_column(SmallInteger)
    retention_years: Mapped[int] = mapped_column(SmallInteger)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Participant(Base):
    __tablename__ = "study_participant"
    __table_args__ = {"schema": "study"}

    participant_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    participant_code: Mapped[str] = mapped_column(String(10))          # 'P001' — 연구팀 전용
    display_nickname: Mapped[str] = mapped_column(String(30))          # 타인에게 보이는 익명 닉네임
    arm: Mapped[str | None] = mapped_column(String(10))                # 배정 전 NULL
    status: Mapped[str] = mapped_column(String(20))
    gender: Mapped[str] = mapped_column(String(20))
    birth_year: Mapped[int | None] = mapped_column(SmallInteger)
    phq9_baseline_score: Mapped[int] = mapped_column(SmallInteger)
    phq9_exit_score: Mapped[int | None] = mapped_column(SmallInteger)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    enrolled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dropped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retention_until: Mapped[date] = mapped_column(Date)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Consent(Base):
    __tablename__ = "study_consent"
    __table_args__ = {"schema": "study"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    participant_id: Mapped[int] = mapped_column(Integer)
    agreed_items: Mapped[dict] = mapped_column(JSONB)
    agreed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class StudySession(Base):
    """참가자 × 주차 = 1행. /done 도달 = 완료."""

    __tablename__ = "study_session"
    __table_args__ = {"schema": "study"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    participant_id: Mapped[int] = mapped_column(Integer)
    week: Mapped[int] = mapped_column(SmallInteger)
    arm: Mapped[str] = mapped_column(String(10))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_complete: Mapped[bool] = mapped_column(Boolean, default=False)
    is_missed: Mapped[bool] = mapped_column(Boolean, default=False)   # 결번 (이월 없음)
    exit_page: Mapped[str | None] = mapped_column(String(60))
    device_type: Mapped[str | None] = mapped_column(String(20))
    user_agent: Mapped[str | None] = mapped_column(Text)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)


class CrisisEvent(Base):
    """안전장치 통합 큐. source: phq9-9 | gemini | manual"""

    __tablename__ = "study_crisis_event"
    __table_args__ = {"schema": "study"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    participant_id: Mapped[int] = mapped_column(Integer)
    week: Mapped[int | None] = mapped_column(SmallInteger)
    source: Mapped[str] = mapped_column(String(10))
    song_id: Mapped[int | None] = mapped_column(Integer)
    detail: Mapped[str | None] = mapped_column(Text)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    researcher_notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    handled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    handled_by: Mapped[str | None] = mapped_column(String(40))
    action_note: Mapped[str | None] = mapped_column(Text)
