"""주차 세션 — /done 도달 처리. **이 호출이 그 주차의 '완료' 판정이다.**"""
from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.db import get_db
from app.core.deps import CurrentUser, current_session
from app.services import week as week_service

router = APIRouter(prefix="/api/session", tags=["session"])


class CompleteOut(BaseModel):
    week: int
    is_final_week: bool
    next_week_starts_at: str | None = None


@router.post("/complete", response_model=CompleteOut)
async def complete(
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_session),
) -> CompleteOut:
    session = user.session
    assert session is not None

    now = datetime.now(settings.tz)
    if not session.is_complete:
        session.completed_at = now
        session.is_complete = True
        session.last_seen_at = now

    cfg = await week_service.get_config(db)
    is_final = session.week == 3

    if is_final:
        user.participant.status = "completed"
        user.participant.completed_at = now
        next_start = None
    else:
        next_start = (cfg.week2_start if session.week == 1 else cfg.week3_start).isoformat()

    await db.flush()
    return CompleteOut(week=session.week, is_final_week=is_final, next_week_starts_at=next_start)
