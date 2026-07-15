"""주차 판정 · 세션 관리.

주차는 **서버가 날짜(KST)로 단독 판정**한다. 프론트는 관여하지 않는다.
  1주차 2026-07-20 ~ 07-26 / 2주차 07-27 ~ 08-02 / 3주차 08-03 ~ 08-09
  (실제 값은 study_config에서 읽는다 — 일정이 밀리면 관리자 화면에서 수정)

그 주에 접속하지 않으면 결번(is_missed)으로 마감하고 **다음 주로 이월하지 않는다.**
2주차 기간에 처음 들어온 사람은 1주차를 건너뛰고 2주차부터 시작한다.
"""
from datetime import date, datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.participant import Participant, StudyConfig, StudySession

WindowState = Literal["in_week", "before_start", "after_end", "between_weeks"]


def today_kst() -> date:
    return datetime.now(settings.tz).date()


async def get_config(db: AsyncSession) -> StudyConfig:
    cfg = await db.scalar(select(StudyConfig).where(StudyConfig.id == 1))
    if cfg is None:
        raise RuntimeError("study_config 행이 없다. seed.sql을 적용했는지 확인할 것.")
    return cfg


def resolve_week(cfg: StudyConfig, today: date | None = None) -> tuple[int | None, WindowState]:
    """오늘이 어느 주차 구간인지 판정. 구간 밖이면 week=None."""
    d = today or today_kst()
    ranges = [
        (1, cfg.week1_start, cfg.week1_end),
        (2, cfg.week2_start, cfg.week2_end),
        (3, cfg.week3_start, cfg.week3_end),
    ]
    for week, start, end in ranges:
        if start <= d <= end:
            return week, "in_week"

    if d < cfg.week1_start:
        return None, "before_start"
    if d > cfg.week3_end:
        return None, "after_end"
    return None, "between_weeks"   # 주차 사이 공백 (현 일정에서는 발생하지 않음)


async def close_missed_weeks(db: AsyncSession, participant: Participant, current_week: int) -> None:
    """지난 주차에 세션이 없으면 결번으로 마감한다. 이월하지 않는다."""
    existing = set(
        (
            await db.scalars(
                select(StudySession.week).where(StudySession.participant_id == participant.participant_id)
            )
        ).all()
    )
    for w in range(1, current_week):
        if w not in existing:
            db.add(
                StudySession(
                    participant_id=participant.participant_id,
                    week=w,
                    arm=participant.arm or "active",   # arm 미배정 상태로 결번이 생길 일은 없다
                    started_at=datetime.now(settings.tz),
                    is_complete=False,
                    is_missed=True,
                    is_synthetic=participant.is_synthetic,
                )
            )
    await db.flush()


async def get_or_create_session(
    db: AsyncSession, participant: Participant, week: int
) -> StudySession:
    """그 주차의 세션을 가져오거나 만든다 (참가자 × 주차 = 1행)."""
    sess = await db.scalar(
        select(StudySession).where(
            StudySession.participant_id == participant.participant_id,
            StudySession.week == week,
        )
    )
    now = datetime.now(settings.tz)

    if sess is None:
        sess = StudySession(
            participant_id=participant.participant_id,
            week=week,
            arm=participant.arm or "active",
            started_at=now,
            last_seen_at=now,
            is_complete=False,
            is_missed=False,
            is_synthetic=participant.is_synthetic,
        )
        db.add(sess)
        await db.flush()
        return sess

    # 결번으로 잘못 마감된 세션에 뒤늦게 접속한 경우 되살린다
    if sess.is_missed:
        sess.is_missed = False
    sess.last_seen_at = now
    await db.flush()
    return sess
