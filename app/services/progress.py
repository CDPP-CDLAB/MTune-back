"""주차 진행 상태 계산 — 프론트 라우트 가드가 이 값으로 진입 페이지를 정한다.

한 주차의 흐름:  /survey/pre → /intervention/{arm} → /survey/post → /done
"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.participant import Participant, StudySession
from app.models.receptive import Listen, PlaylistSelection
from app.models.song import Song
from app.models.survey import SurveyResponse


async def compute_progress(
    db: AsyncSession, participant: Participant, session: StudySession | None
) -> dict:
    if session is None:
        return {"pre_done": False, "intervention_done": False, "post_done": False, "completed": False}

    pid, week = participant.participant_id, session.week

    pre_done = await _survey_done(db, pid, week, "SAM", "pre")
    post_done = await _survey_done(db, pid, week, "SAM", "post")
    intervention_done = await _intervention_done(db, participant, week)

    return {
        "pre_done": pre_done,
        "intervention_done": intervention_done,
        "post_done": post_done,
        "completed": bool(session.is_complete),
    }


async def _survey_done(db: AsyncSession, pid: int, week: int, instrument: str, phase: str) -> bool:
    submitted = await db.scalar(
        select(SurveyResponse.submitted_at).where(
            SurveyResponse.participant_id == pid,
            SurveyResponse.week == week,
            SurveyResponse.instrument == instrument,
            SurveyResponse.phase == phase,
        )
    )
    return submitted is not None


async def _intervention_done(db: AsyncSession, participant: Participant, week: int) -> bool:
    """개입을 '했다'고 볼 최소 기준.
    Active   : 그 주차에 곡을 하나라도 성공적으로 만들었다
    Receptive: 그 주차에 플레이리스트를 고르고 재생을 시작했다
    (엄격한 완주 판정이 아니다 — 이탈 분석은 이벤트 로그가 담당한다)
    """
    pid = participant.participant_id

    if participant.arm == "active":
        song = await db.scalar(
            select(Song.id).where(
                Song.participant_id == pid,
                Song.week == week,
                Song.status == "succeeded",
            )
        )
        return song is not None

    if participant.arm == "receptive":
        selected = await db.scalar(
            select(PlaylistSelection.id).where(
                PlaylistSelection.participant_id == pid,
                PlaylistSelection.week == week,
            )
        )
        if selected is None:
            return False
        listened = await db.scalar(
            select(Listen.id).where(Listen.participant_id == pid, Listen.week == week)
        )
        return listened is not None

    return False


def next_path(arm: str | None, progress: dict) -> str:
    if progress.get("completed"):
        return "/done"
    if not progress.get("pre_done"):
        return "/survey/pre"
    if not progress.get("intervention_done"):
        return f"/intervention/{arm}" if arm else "/survey/pre"
    if not progress.get("post_done"):
        return "/survey/post"
    return "/done"
