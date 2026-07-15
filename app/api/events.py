"""이벤트 배치 수집.

· 인증 없이도 받는다 (스크리닝은 로그인 전이다) → participant_id = NULL + anon_session_key
· sendBeacon은 Content-Type이 text/plain이라 JSON 파싱을 직접 한다
· 로그 유실은 치명적이지 않다 — 핵심 사실은 정식 테이블에 이미 있다.
  따라서 여기서 오류가 나도 참가자 흐름을 막지 않는다 (204를 돌려준다).
"""
import json

from fastapi import APIRouter, Depends, Header, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.deps import CurrentUser, optional_user
from app.models.participant import StudySession
from app.schemas.event import EventBatchIn
from app.services import events as event_service

router = APIRouter(prefix="/api/events", tags=["events"])


@router.post("", status_code=status.HTTP_204_NO_CONTENT)
async def collect(
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser | None = Depends(optional_user),
    x_anon_key: str | None = Header(default=None, alias="X-Anon-Key"),
) -> Response:
    raw = await request.body()
    try:
        batch = EventBatchIn.model_validate(json.loads(raw or b"{}"))
    except Exception:
        # 형식이 깨진 배치는 조용히 버린다 (재시도를 유발하지 않는다)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    events = [e.model_dump() for e in batch.events]

    participant_id = user.participant.participant_id if user else None
    session = user.session if user else None
    week = user.week if user else None
    arm = user.arm if user else None
    is_synthetic = bool(user and user.participant.is_synthetic)

    await event_service.record_events(
        db,
        events,
        participant_id=participant_id,
        session_id=session.id if session else None,
        week=week,
        arm=arm,
        is_synthetic=is_synthetic,
        anon_session_key=(x_anon_key or None),
    )

    # page_exit → study_session.exit_page 캐시 (stage 수준 이탈 지점)
    if session is not None and not session.is_complete:
        await _cache_exit_page(db, session, events)

    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _cache_exit_page(db: AsyncSession, session: StudySession, events: list[dict]) -> None:
    exits = [e for e in events if e.get("event_name") == "page_exit" and e.get("page_path")]
    if not exits:
        return
    session.exit_page = exits[-1]["page_path"][:60]
    await db.flush()
