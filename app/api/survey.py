"""설문 — 4개 도구(PHQ9 / SAM / UMUX_LITE / SOCIAL_PRESENCE) 공용.

문항은 응답할 때마다 즉시 저장한다. submitted_at IS NULL로 남으면 그게 곧 '도중 이탈'이고,
답한 문항까지만 item 행이 남으므로 **어느 문항에서 멈췄는지가 데이터로 남는다** (RQ3b).
"""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.db import get_db
from app.core.deps import CurrentUser, current_session
from app.models.survey import INSTRUMENT_ITEMS, INSTRUMENT_RANGE, SurveyItem, SurveyResponse
from app.schemas.survey import (
    SurveyItemIn,
    SurveyStartIn,
    SurveyStartOut,
    SurveySubmitIn,
    SurveySubmitOut,
)
from app.services import progress as progress_service
from app.services import scoring
from app.services.crisis import create_crisis_event

router = APIRouter(prefix="/api/survey", tags=["survey"])

# 주차 × 도구 × 시점 조합의 허용 목록 (설계 확정. 그 외는 거절한다)
ALLOWED_SUBMISSIONS: set[tuple[int, str, str]] = {
    (1, "SAM", "pre"), (1, "SAM", "post"),
    (2, "SAM", "pre"), (2, "SAM", "post"),
    (3, "SAM", "pre"), (3, "SAM", "post"),
    (3, "UMUX_LITE", "post"),
    (3, "SOCIAL_PRESENCE", "post"),
    (3, "PHQ9", "exit"),
}


def _bad(code: str, message: str, http: int = status.HTTP_400_BAD_REQUEST) -> HTTPException:
    return HTTPException(status_code=http, detail={"code": code, "message": message})


@router.post("/start", response_model=SurveyStartOut)
async def start(
    body: SurveyStartIn,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_session),
) -> SurveyStartOut:
    week = user.week
    assert week is not None and user.session is not None

    if (week, body.instrument, body.phase) not in ALLOWED_SUBMISSIONS:
        raise _bad("INVALID_SURVEY", f"{week}주차에 {body.instrument}({body.phase})는 진행하지 않습니다.")

    # Social Presence는 Receptive arm만
    if body.instrument == "SOCIAL_PRESENCE" and user.arm != "receptive":
        raise _bad("INVALID_SURVEY", "Social Presence는 Receptive arm 전용입니다.", status.HTTP_403_FORBIDDEN)

    existing = await db.scalar(
        select(SurveyResponse).where(
            SurveyResponse.participant_id == user.participant.participant_id,
            SurveyResponse.week == week,
            SurveyResponse.instrument == body.instrument,
            SurveyResponse.phase == body.phase,
        )
    )
    if existing is not None:
        return SurveyStartOut(
            response_id=existing.id, already_submitted=existing.submitted_at is not None
        )

    response = SurveyResponse(
        participant_id=user.participant.participant_id,
        session_id=user.session.id,
        week=week,
        instrument=body.instrument,
        phase=body.phase,
        started_at=datetime.now(settings.tz),
        is_complete=False,
    )
    db.add(response)
    await db.flush()
    return SurveyStartOut(response_id=response.id, already_submitted=False)


@router.post("/item", status_code=status.HTTP_204_NO_CONTENT)
async def save_item(
    body: SurveyItemIn,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_session),
) -> None:
    response = await _owned_response(db, body.response_id, user)

    if response.submitted_at is not None:
        raise _bad("ALREADY_SUBMITTED", "이미 제출된 설문입니다.", status.HTTP_409_CONFLICT)

    valid_items = INSTRUMENT_ITEMS[response.instrument]
    if body.item_code not in valid_items:
        raise _bad("INVALID_ITEM", f"{response.instrument}에 없는 문항입니다: {body.item_code}")

    lo, hi = INSTRUMENT_RANGE[response.instrument]
    if not (lo <= body.value <= hi):
        raise _bad("INVALID_VALUE", f"{response.instrument} 문항 값은 {lo}~{hi}여야 합니다.")

    now = datetime.now(settings.tz)
    stmt = (
        pg_insert(SurveyItem)
        .values(
            response_id=response.id,
            item_code=body.item_code,
            value=body.value,
            first_focus_at=body.first_focus_at,
            answered_at=now,
            change_count=body.change_count,
        )
        .on_conflict_do_update(
            index_elements=[SurveyItem.response_id, SurveyItem.item_code],
            set_={
                "value": body.value,
                "answered_at": now,
                "change_count": body.change_count,   # 망설임 지표 (프론트가 누적해서 보낸다)
            },
        )
    )
    await db.execute(stmt)


@router.post("/submit", response_model=SurveySubmitOut)
async def submit(
    body: SurveySubmitIn,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_session),
) -> SurveySubmitOut:
    response = await _owned_response(db, body.response_id, user)

    if response.submitted_at is not None:
        # 재제출은 조용히 통과시킨다 (뒤로가기·중복 클릭)
        prog = await progress_service.compute_progress(db, user.participant, user.session)
        return SurveySubmitOut(ok=True, next_path=progress_service.next_path(user.arm, prog))

    required = set(INSTRUMENT_ITEMS[response.instrument])
    answered = {
        code
        for code in (
            await db.scalars(select(SurveyItem.item_code).where(SurveyItem.response_id == response.id))
        ).all()
    }
    missing = required - answered
    if missing:
        raise _bad("INCOMPLETE", f"응답하지 않은 문항이 있습니다: {sorted(missing)}")

    now = datetime.now(settings.tz)
    response.submitted_at = now
    response.is_complete = True

    # PHQ-9 exit — 총점 캐시 + 9번 문항 확인
    if response.instrument == "PHQ9" and response.phase == "exit":
        values = {
            code: value
            for code, value in (
                await db.execute(
                    select(SurveyItem.item_code, SurveyItem.value).where(
                        SurveyItem.response_id == response.id
                    )
                )
            ).all()
        }
        answers = [values[f"phq9_q{i}"] for i in range(1, 10)]
        user.participant.phq9_exit_score = scoring.total_score(answers)

        if scoring.has_suicidal_ideation(answers):
            await create_crisis_event(
                db,
                participant_id=user.participant.participant_id,
                source="phq9-9",
                week=3,
                detail=f"종료 PHQ-9 9번 문항 = {answers[8]} (총점 {user.participant.phq9_exit_score})",
            )

    await db.flush()
    prog = await progress_service.compute_progress(db, user.participant, user.session)
    return SurveySubmitOut(ok=True, next_path=progress_service.next_path(user.arm, prog))


async def _owned_response(db: AsyncSession, response_id: int, user: CurrentUser) -> SurveyResponse:
    response = await db.scalar(select(SurveyResponse).where(SurveyResponse.id == response_id))
    if response is None or response.participant_id != user.participant.participant_id:
        raise _bad("NOT_FOUND", "설문을 찾을 수 없습니다.", status.HTTP_404_NOT_FOUND)
    return response
