"""의존성 — DB 세션, 현재 참가자, 현재 주차 세션, 관리자.

세션 쿠키에는 participant_id / week / session_id / is_synthetic만 들어 있다.
주차·arm은 **서버가 다시 확인**한다 (쿠키를 신뢰하지 않는다).
"""
from dataclasses import dataclass

from fastapi import Cookie, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.db import get_db
from app.core.security import ADMIN_COOKIE, PARTICIPANT_COOKIE, load_session
from app.models.participant import Participant, StudySession


@dataclass
class CurrentUser:
    participant: Participant
    session: StudySession | None
    week: int | None

    @property
    def arm(self) -> str | None:
        return self.participant.arm


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": "NO_SESSION", "message": "로그인이 필요합니다."},
    )


async def current_user(
    db: AsyncSession = Depends(get_db),
    mt_session: str | None = Cookie(default=None, alias=PARTICIPANT_COOKIE),
) -> CurrentUser:
    if not mt_session:
        raise _unauthorized()

    data = load_session(mt_session)
    if not data or "participant_id" not in data:
        raise _unauthorized()

    participant = await db.scalar(
        select(Participant).where(Participant.participant_id == data["participant_id"])
    )
    if participant is None or participant.status in ("withdrawn",):
        raise _unauthorized()

    sess = None
    if data.get("session_id"):
        sess = await db.scalar(select(StudySession).where(StudySession.id == data["session_id"]))

    return CurrentUser(participant=participant, session=sess, week=data.get("week"))


async def current_session(user: CurrentUser = Depends(current_user)) -> CurrentUser:
    """개입·설문 API용 — 진행 중인 주차 세션이 반드시 있어야 한다."""
    if user.session is None or user.week is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "NOT_IN_WEEK", "message": "지금은 참여 기간이 아닙니다."},
        )
    return user


async def optional_user(
    db: AsyncSession = Depends(get_db),
    mt_session: str | None = Cookie(default=None, alias=PARTICIPANT_COOKIE),
) -> CurrentUser | None:
    """이벤트 수집용 — 로그인 전(스크리닝)에도 이벤트를 받는다."""
    if not mt_session:
        return None
    try:
        return await current_user(db=db, mt_session=mt_session)
    except HTTPException:
        return None


async def require_admin(
    mt_admin: str | None = Cookie(default=None, alias=ADMIN_COOKIE),
) -> bool:
    data = load_session(mt_admin, salt="admin") if mt_admin else None
    if not data or not data.get("admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "ADMIN_REQUIRED", "message": "관리자 인증이 필요합니다."},
        )
    return True
