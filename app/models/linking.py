"""linking 스키마 — 개인정보. 분석자 계정은 이 스키마에 접근할 수 없다.

철회 시 이 행을 물리 삭제하면 실험 데이터는 완전 익명이 된다.
⚠️ 이 모델의 값(이름·전화번호·생년월일)은 어떤 응답 DTO에도, 어떤 이벤트 payload에도 넣지 않는다.
"""
from datetime import date, datetime

from sqlalchemy import Date, DateTime, Integer, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Identity(Base):
    __tablename__ = "link_participant_identity"
    __table_args__ = {"schema": "linking"}

    participant_id: Mapped[int] = mapped_column(Integer, primary_key=True)  # PK = FK
    full_name: Mapped[str] = mapped_column(String(30))
    phone: Mapped[str] = mapped_column(String(20))          # '01012345678' 정규화. 로그인 조회 키
    date_of_birth: Mapped[date] = mapped_column(Date)
    pin_hash: Mapped[str] = mapped_column(Text)             # argon2id. 복호화 불가
    failed_login_count: Mapped[int] = mapped_column(SmallInteger, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SmsLog(Base):
    """주차별 참여 링크 발송 이력. 자동 발송은 하지 않는다 —
    연구팀이 수동 발송하고 관리자 화면에서 체크하면 status='manual_sent'."""

    __tablename__ = "link_sms_log"
    __table_args__ = {"schema": "linking"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    participant_id: Mapped[int] = mapped_column(Integer)
    week: Mapped[int] = mapped_column(SmallInteger)
    template_code: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(15), default="queued")
    provider_msg_id: Mapped[str | None] = mapped_column(String(80))
    error_message: Mapped[str | None] = mapped_column(Text)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
