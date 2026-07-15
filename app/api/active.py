"""Active arm — 곡 생성(큐 + 폴링) · 공유 토글 · 타인 곡.

· 주차당 최대 3곡 (attempt_no 1–3). 실패한 곡은 시도 횟수를 소모하지 않는다.
· 공유는 곡 단위 opt-in, 취소 가능.
· 타인 곡 = is_shared인 모든 곡(시드 포함, 주차 무관 누적), 본인 곡 제외.
  **감정 텍스트는 응답 DTO에 필드 자체가 없다.**
"""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.db import get_db
from app.core.deps import CurrentUser, current_session
from app.models.song import MAX_ATTEMPTS_PER_WEEK, Song
from app.schemas.active import (
    ActiveStateOut,
    MySongOut,
    SharedSongOut,
    ShareIn,
    ShareOut,
    SongCreateIn,
    SongCreateOut,
    SongStatusOut,
)
from app.services import queue, songgen

router = APIRouter(prefix="/api/active", tags=["active"])


def _require_active(user: CurrentUser) -> None:
    if user.arm != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "WRONG_ARM", "message": "Active arm 참가자만 접근할 수 있습니다."},
        )


@router.get("/state", response_model=ActiveStateOut)
async def state(
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_session),
) -> ActiveStateOut:
    _require_active(user)
    pid, week = user.participant.participant_id, user.week
    assert week is not None

    used = await db.scalar(
        select(func.count())
        .select_from(Song)
        .where(Song.participant_id == pid, Song.week == week, Song.status != "failed")
    ) or 0

    # 1주차부터 누적 (아카이브 재청취)
    songs = (
        await db.scalars(
            select(Song)
            .where(Song.participant_id == pid, Song.is_seed.is_(False))
            .order_by(Song.week, Song.attempt_no)
        )
    ).all()

    return ActiveStateOut(
        week=week,
        attempts_used=int(used),
        attempts_max=MAX_ATTEMPTS_PER_WEEK,
        my_songs=[
            MySongOut(
                song_id=s.id,
                week=s.week,
                attempt_no=s.attempt_no,
                title_ko=s.title_ko,
                lyrics_ko=s.lyrics_ko,
                audio_url=s.audio_url,
                duration_sec=s.duration_sec,
                genre_tag=s.genre_tag,
                vocal_preference=s.vocal_preference,
                status=s.status,
                is_shared=s.is_shared,
            )
            for s in songs
        ],
    )


@router.post("/songs", response_model=SongCreateOut, status_code=status.HTTP_202_ACCEPTED)
async def create_song(
    body: SongCreateIn,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_session),
) -> SongCreateOut:
    """즉시 202로 응답하고 큐에서 처리한다 (Mureka 생성이 30~90초 걸린다)."""
    _require_active(user)
    pid, week = user.participant.participant_id, user.week
    assert week is not None and user.session is not None

    used = await db.scalar(
        select(func.count())
        .select_from(Song)
        .where(Song.participant_id == pid, Song.week == week, Song.status != "failed")
    ) or 0

    if int(used) >= MAX_ATTEMPTS_PER_WEEK:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "ATTEMPT_LIMIT",
                "message": "이번 주 생성 가능 곡을 모두 사용했습니다.",
            },
        )

    # attempt_no는 실패분을 건너뛰고 빈 번호를 채운다 (UNIQUE 제약과 충돌하지 않게)
    taken = set(
        (
            await db.scalars(
                select(Song.attempt_no).where(Song.participant_id == pid, Song.week == week)
            )
        ).all()
    )
    attempt_no = next(n for n in range(1, MAX_ATTEMPTS_PER_WEEK + 1) if n not in taken)

    song = Song(
        is_seed=False,
        participant_id=pid,
        session_id=user.session.id,
        week=week,
        attempt_no=attempt_no,
        emotion_text=body.emotion_text,
        vocal_preference=body.vocal_preference,
        genre_tag=body.genre_tag,
        status="pending",
        created_at=datetime.now(settings.tz),
    )
    db.add(song)
    await db.flush()
    song_id = song.id
    await db.commit()   # 워커가 별도 세션에서 이 행을 읽으므로 먼저 커밋한다

    queue.submit(song_id, lambda: songgen.run(song_id))

    return SongCreateOut(
        song_id=song_id,
        status="queued",
        queue_position=queue.queue_position(song_id),
        attempt_no=attempt_no,
    )


@router.get("/songs/shared", response_model=list[SharedSongOut])
async def shared_songs(
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_session),
) -> list[SharedSongOut]:
    """공유된 곡 전체(누적) — 시드곡 포함, 본인 곡 제외.

    ⚠️ 이 경로는 반드시 /songs/{song_id}보다 **먼저** 선언되어야 한다.
    그렇지 않으면 'shared'를 song_id로 파싱하려다 422가 난다.
    """
    _require_active(user)
    pid = user.participant.participant_id

    songs = (
        await db.scalars(
            select(Song)
            .where(
                Song.is_shared.is_(True),
                Song.status == "succeeded",
                or_(Song.participant_id.is_(None), Song.participant_id != pid),
            )
            .order_by(Song.created_at.desc())
        )
    ).all()

    return [
        SharedSongOut(
            song_id=s.id,
            title_ko=s.title_ko,
            lyrics_ko=s.lyrics_ko,
            audio_url=s.audio_url,
            duration_sec=s.duration_sec,
            genre_tag=s.genre_tag,
            nickname=s.share_nickname or "익명",
        )
        for s in songs
    ]


@router.get("/songs/{song_id}", response_model=SongStatusOut)
async def song_status(
    song_id: int,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_session),
) -> SongStatusOut:
    """폴링(2초 간격). blocked_crisis면 프론트가 /crisis로 보낸다."""
    _require_active(user)
    song = await _owned_song(db, song_id, user)

    elapsed = None
    if song.gen_started_at:
        end = song.gen_completed_at or datetime.now(settings.tz)
        elapsed = int((end - song.gen_started_at).total_seconds() * 1000)

    return SongStatusOut(
        song_id=song.id,
        status=song.status,
        queue_position=queue.queue_position(song.id),
        elapsed_ms=elapsed,
        title_ko=song.title_ko,
        lyrics_ko=song.lyrics_ko,
        audio_url=song.audio_url,
        duration_sec=song.duration_sec,
        error=song.error_message,
    )


@router.post("/songs/{song_id}/share", response_model=ShareOut)
async def share(
    song_id: int,
    body: ShareIn,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_session),
) -> ShareOut:
    _require_active(user)
    song = await _owned_song(db, song_id, user)

    if song.status != "succeeded":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "NOT_READY", "message": "완성된 곡만 공유할 수 있습니다."},
        )

    now = datetime.now(settings.tz)
    song.is_shared = body.shared
    if body.shared:
        song.shared_at = now
        song.share_nickname = user.participant.display_nickname
    else:
        song.unshared_at = now   # 취소하면 타인 목록에서 즉시 사라진다

    await db.flush()
    return ShareOut(is_shared=song.is_shared)


async def _owned_song(db: AsyncSession, song_id: int, user: CurrentUser) -> Song:
    song = await db.scalar(select(Song).where(Song.id == song_id))
    if song is None or song.participant_id != user.participant.participant_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "곡을 찾을 수 없습니다."},
        )
    return song
