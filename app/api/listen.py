"""청취 로그 — 한 행 = 재생 시작 ~ 정지/이탈 1회.

listened_sec = **실제 오디오가 재생된 초** (일시정지 제외). 프론트가 timeupdate로 누적해 보낸다.
ended_at - started_at = 벽시계 시간(일시정지 포함) → 둘을 비교하면 '켜두고 딴짓한 시간'이 나온다.

페이지를 그냥 닫는 경우를 대비해 /end는 sendBeacon(text/plain)으로도 받는다.
"""
import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.db import get_db
from app.core.deps import CurrentUser, current_session
from app.models.receptive import Listen, Track
from app.models.song import Song

router = APIRouter(prefix="/api/listen", tags=["listen"])


class ListenStartIn(BaseModel):
    track_id: int | None = None
    song_id: int | None = None


class ListenStartOut(BaseModel):
    listen_id: int


class ListenEndIn(BaseModel):
    listen_id: int
    listened_sec: int = Field(ge=0, le=32767)
    is_completed: bool = False


@router.post("/start", response_model=ListenStartOut)
async def start(
    body: ListenStartIn,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_session),
) -> ListenStartOut:
    if (body.track_id is None) == (body.song_id is None):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_TARGET", "message": "track_id 또는 song_id 중 하나만 지정해야 합니다."},
        )

    if body.track_id is not None:
        exists = await db.scalar(select(Track.id).where(Track.id == body.track_id))
    else:
        exists = await db.scalar(select(Song.id).where(Song.id == body.song_id))
    if exists is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "대상을 찾을 수 없습니다."},
        )

    assert user.week is not None and user.session is not None
    listen = Listen(
        participant_id=user.participant.participant_id,
        session_id=user.session.id,
        week=user.week,
        track_id=body.track_id,
        song_id=body.song_id,
        started_at=datetime.now(settings.tz),
        is_completed=False,
    )
    db.add(listen)
    await db.flush()
    return ListenStartOut(listen_id=listen.id)


@router.post("/end", status_code=status.HTTP_204_NO_CONTENT)
async def end(
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_session),
) -> Response:
    # sendBeacon은 Content-Type이 text/plain이라 직접 파싱한다
    try:
        body = ListenEndIn.model_validate(json.loads(await request.body() or b"{}"))
    except Exception:
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    listen = await db.scalar(select(Listen).where(Listen.id == body.listen_id))
    if listen is None or listen.participant_id != user.participant.participant_id:
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    listen.ended_at = datetime.now(settings.tz)
    listen.listened_sec = body.listened_sec
    listen.is_completed = body.is_completed
    await db.flush()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
