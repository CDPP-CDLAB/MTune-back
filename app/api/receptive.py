"""Receptive arm — 플레이리스트 선택 · 트랙 · 타임스탬프 댓글 (비동기 co-listening).

· 플레이리스트는 매주 새로 고른다 (참가자 × 주차 = 1선택).
· 트랙과 댓글을 한 번에 내려준다 → 재생 중 추가 호출 없이 타임스탬프에 맞춰 댓글이 떠오른다.
· **댓글 노출 범위 = 같은 주차만.** 3주차 참가자는 1주차 댓글을 보지 않는다.
· 트랙이 하나도 없는 플레이리스트는 참가자에게 보이지 않는다 (연구팀이 아직 안 채운 상태).
"""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.db import get_db
from app.core.deps import CurrentUser, current_session
from app.models.receptive import Comment, Playlist, PlaylistSelection, Track
from app.schemas.receptive import (
    CommentIn,
    CommentOut,
    PlaylistOut,
    PlaylistsOut,
    SelectionIn,
    TrackOut,
    TracksOut,
)

router = APIRouter(prefix="/api/receptive", tags=["receptive"])


def _require_receptive(user: CurrentUser) -> None:
    if user.arm != "receptive":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "WRONG_ARM", "message": "Receptive arm 참가자만 접근할 수 있습니다."},
        )


@router.get("/playlists", response_model=PlaylistsOut)
async def playlists(
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_session),
) -> PlaylistsOut:
    _require_receptive(user)
    week = user.week
    assert week is not None

    rows = (
        await db.execute(
            select(
                Playlist,
                func.count(Track.id).label("track_count"),
                func.coalesce(func.sum(Track.duration_sec), 0).label("total_sec"),
            )
            .join(Track, Track.playlist_id == Playlist.id)      # INNER JOIN → 트랙 없는 것은 제외
            .where(Playlist.week == week, Playlist.is_active.is_(True))
            .group_by(Playlist.id)
            .order_by(Playlist.id)
        )
    ).all()

    selected = await db.scalar(
        select(PlaylistSelection.playlist_id).where(
            PlaylistSelection.participant_id == user.participant.participant_id,
            PlaylistSelection.week == week,
        )
    )

    return PlaylistsOut(
        week=week,
        selected_playlist_id=selected,
        playlists=[
            PlaylistOut(
                playlist_id=p.id,
                genre_tag=p.genre_tag,
                title=p.title,
                description=p.description,
                track_count=int(count),
                total_duration_sec=int(total),
            )
            for p, count, total in rows
        ],
    )


@router.post("/selection")
async def select_playlist(
    body: SelectionIn,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_session),
) -> dict:
    _require_receptive(user)
    week = user.week
    assert week is not None and user.session is not None

    playlist = await db.scalar(
        select(Playlist).where(Playlist.id == body.playlist_id, Playlist.week == week)
    )
    if playlist is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "이번 주차의 플레이리스트가 아닙니다."},
        )

    existing = await db.scalar(
        select(PlaylistSelection).where(
            PlaylistSelection.participant_id == user.participant.participant_id,
            PlaylistSelection.week == week,
        )
    )
    now = datetime.now(settings.tz)

    if existing is None:
        db.add(
            PlaylistSelection(
                participant_id=user.participant.participant_id,
                session_id=user.session.id,
                week=week,
                playlist_id=playlist.id,
                selected_at=now,
            )
        )
    else:
        existing.playlist_id = playlist.id   # 마음이 바뀌면 갱신 (playlist_selected is_change=true 이벤트가 남는다)
        existing.selected_at = now

    await db.flush()
    return {"ok": True}


@router.get("/playlists/{playlist_id}/tracks", response_model=TracksOut)
async def tracks(
    playlist_id: int,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_session),
) -> TracksOut:
    _require_receptive(user)
    week = user.week
    assert week is not None

    playlist = await db.scalar(
        select(Playlist).where(Playlist.id == playlist_id, Playlist.week == week)
    )
    if playlist is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "이번 주차의 플레이리스트가 아닙니다."},
        )

    track_rows = (
        await db.scalars(
            select(Track).where(Track.playlist_id == playlist_id).order_by(Track.track_order)
        )
    ).all()

    # 같은 주차 댓글만 (시드 + 다른 참가자 + 본인)
    comment_rows = (
        await db.scalars(
            select(Comment)
            .where(
                Comment.track_id.in_([t.id for t in track_rows] or [0]),
                Comment.week == week,
                Comment.deleted_at.is_(None),
            )
            .order_by(Comment.position_sec)
        )
    ).all()

    by_track: dict[int, list[CommentOut]] = {}
    for c in comment_rows:
        by_track.setdefault(c.track_id, []).append(
            CommentOut(
                comment_id=c.id,
                position_sec=c.position_sec,
                nickname=c.display_nickname,
                body=c.body,
                is_seed=c.is_seed,
            )
        )

    return TracksOut(
        playlist_id=playlist_id,
        tracks=[
            TrackOut(
                track_id=t.id,
                track_order=t.track_order,
                title=t.title,
                artist=t.artist,
                audio_url=t.audio_url,
                duration_sec=t.duration_sec,
                comments=by_track.get(t.id, []),
            )
            for t in track_rows
        ],
    )


@router.post("/tracks/{track_id}/comments", response_model=CommentOut)
async def create_comment(
    track_id: int,
    body: CommentIn,
    db: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_session),
) -> CommentOut:
    _require_receptive(user)
    week = user.week
    assert week is not None and user.session is not None

    track = await db.scalar(select(Track).where(Track.id == track_id))
    if track is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "트랙을 찾을 수 없습니다."},
        )
    if body.position_sec > track.duration_sec:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_POSITION", "message": "트랙 길이를 벗어난 시점입니다."},
        )

    comment = Comment(
        track_id=track_id,
        week=week,
        is_seed=False,
        participant_id=user.participant.participant_id,
        session_id=user.session.id,
        display_nickname=user.participant.display_nickname,
        position_sec=body.position_sec,
        body=body.body,
        created_at=datetime.now(settings.tz),
    )
    db.add(comment)
    await db.flush()

    return CommentOut(
        comment_id=comment.id,
        position_sec=comment.position_sec,
        nickname=comment.display_nickname,
        body=comment.body,
        is_seed=False,
    )
