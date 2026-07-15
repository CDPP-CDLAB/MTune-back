"""인증 — 로그인(이름+전화+생년월일+PIN) / 세션 조회 / 로그아웃.

로그인 성공 시 서버가 주차를 판정하고 세션을 만든다. 쿠키는 서명만 하며 개인정보를 담지 않는다.
로그인 시도(성공·실패·잠금)는 event_log에 기록하되, **payload에 전화번호·이름을 넣지 않는다.**
"""
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.db import get_db
from app.core.deps import CurrentUser, current_user
from app.core.security import PARTICIPANT_COOKIE, sign_session
from app.models.participant import Participant, StudySession
from app.schemas.auth import LoginIn, Progress, SessionOut
from app.services import auth as auth_service
from app.services import events as event_service
from app.services import progress as progress_service
from app.services import week as week_service

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _set_cookie(response: Response, participant: Participant, session: StudySession | None, week: int | None) -> None:
    token = sign_session(
        {
            "participant_id": participant.participant_id,
            "week": week,
            "session_id": session.id if session else None,
            "is_synthetic": participant.is_synthetic,
        }
    )
    response.set_cookie(
        PARTICIPANT_COOKIE,
        token,
        max_age=settings.SESSION_MAX_AGE,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite="lax",
        path="/",
    )


async def _log(db: AsyncSession, name: str, payload: dict, participant_id: int | None = None) -> None:
    await event_service.record_events(
        db,
        [{"event_name": name, "page_path": "/login", "payload": payload}],
        participant_id=participant_id,
        session_id=None,
        week=None,
        arm=None,
        is_synthetic=False,
        anon_session_key=None,
    )


@router.post("/login", response_model=SessionOut)
async def login(body: LoginIn, response: Response, db: AsyncSession = Depends(get_db)) -> SessionOut:
    result = await auth_service.authenticate(
        db, name=body.name, phone=body.phone, date_of_birth=body.date_of_birth, pin=body.pin
    )

    # ── 실패 ────────────────────────────────────────────────────────
    if isinstance(result, auth_service.LoginFailure):
        if result.locked_until:
            await _log(db, "login_locked", {"locked_until": result.locked_until.isoformat()})
            # HTTPException을 던지면 get_db가 롤백한다 → 실패 카운터·잠금이 사라진다.
            # 던지기 전에 반드시 커밋한다.
            await db.commit()
            raise HTTPException(
                status_code=status.HTTP_423_LOCKED,
                detail={
                    "code": "LOGIN_LOCKED",
                    "message": "5회 연속 실패로 10분간 잠겼습니다. 연구팀에 문의해 주세요.",
                    "detail": {"locked_until": result.locked_until.isoformat()},
                },
            )

        await _log(db, "login_failed", {"reason": result.reason, "fail_count": result.fail_count})
        await db.commit()   # 위와 같은 이유 — 롤백되면 실패 횟수가 누적되지 않는다
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "LOGIN_FAILED",
                "message": "정보가 일치하지 않습니다.",
                "detail": {"reason": result.reason, "fail_count": result.fail_count},
            },
        )

    # ── 성공 ────────────────────────────────────────────────────────
    participant = result.participant
    await _log(db, "login_success", {}, participant_id=participant.participant_id)

    cfg = await week_service.get_config(db)
    week, window = week_service.resolve_week(cfg)

    # arm 미배정(모집 마감 전) 또는 참여 기간 밖 → 세션을 만들지 않는다
    if participant.arm is None:
        _set_cookie(response, participant, None, None)
        return SessionOut(
            participant_code=participant.participant_code,
            arm=None,
            week=None,
            window="not_assigned",
            next_path="/login?pending=1",
        )

    if week is None:
        _set_cookie(response, participant, None, None)
        return SessionOut(
            participant_code=participant.participant_code,
            arm=participant.arm,
            week=None,
            window=window,
            next_path="/login?closed=1",
        )

    await week_service.close_missed_weeks(db, participant, week)
    session = await week_service.get_or_create_session(db, participant, week)

    if participant.status == "pre_participation":
        participant.status = "in_progress"

    prog = await progress_service.compute_progress(db, participant, session)
    _set_cookie(response, participant, session, week)

    return SessionOut(
        participant_code=participant.participant_code,
        arm=participant.arm,
        week=week,
        session_id=session.id,
        window="in_week",
        progress=Progress(**prog),
        next_path=progress_service.next_path(participant.arm, prog),
    )


@router.get("/me", response_model=SessionOut)
async def me(db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(current_user)) -> SessionOut:
    participant = user.participant

    if participant.arm is None:
        return SessionOut(
            participant_code=participant.participant_code,
            arm=None,
            week=None,
            window="not_assigned",
            next_path="/login?pending=1",
        )

    cfg = await week_service.get_config(db)
    week, window = week_service.resolve_week(cfg)
    if week is None:
        return SessionOut(
            participant_code=participant.participant_code,
            arm=participant.arm,
            week=None,
            window=window,
            next_path="/login?closed=1",
        )

    session = await week_service.get_or_create_session(db, participant, week)
    prog = await progress_service.compute_progress(db, participant, session)

    return SessionOut(
        participant_code=participant.participant_code,
        arm=participant.arm,
        week=week,
        session_id=session.id,
        window="in_week",
        progress=Progress(**prog),
        next_path=progress_service.next_path(participant.arm, prog),
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(response: Response) -> None:
    response.delete_cookie(PARTICIPANT_COOKIE, path="/")
